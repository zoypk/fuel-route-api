from copy import deepcopy
from functools import lru_cache
from hashlib import sha256
import logging
import time
from django.conf import settings
from django.core.cache import caches
from .domain.errors import PlanningError
from .domain.types import Station as DomainStation
from .domain.planning import plan_itinerary
from .infrastructure.osrm import OSRMClient
from .infrastructure.cache import RouteCache
from .infrastructure.estimated_prices import read_estimated_stations
from .models import DatasetRevision, Station
from .domain.types import RouteInput
from .presentation import format_itinerary

logger = logging.getLogger(__name__)
ITINERARY_CACHE_VERSION = "verified-itinerary-v1.6.0"


@lru_cache(maxsize=2)
def station_snapshot(revision: str) -> tuple[DomainStation, ...]:
    return tuple(DomainStation(s.opis_id, s.name, s.address, s.city, s.state, s.price,
                              s.latitude, s.longitude, s.coordinate_source)
                 for s in Station.objects.filter(latitude__isnull=False, longitude__isnull=False).iterator())


def dataset_status() -> dict:
    revision = DatasetRevision.objects.filter(pk=1).first()
    total = Station.objects.count()
    located = Station.objects.filter(latitude__isnull=False, longitude__isnull=False).count()
    return {"revision": str(revision.revision) if revision else "empty", "stations": total,
            "located_stations": located, "unlocated_stations": total - located,
            "coverage_percent": round(100 * located / total, 2) if total else 0,
            "source_sha256": revision.source_sha256 if revision else None,
            "import_report": revision.import_report if revision else {}}


def _build_uncached(spec: RouteInput, status: dict, router=None, *, fallback_contents=None) -> dict:
    own_router = router is None
    router = router or OSRMClient(settings.OSRM_BASE_URL, settings.DATA_DIR / "http-cache",
                                 settings.APP_USER_AGENT, settings.ROUTE_CACHE_TTL_SECONDS,
                                 settings.OSRM_MIN_INTERVAL_SECONDS,
                                 cache_backend=caches["routes"])
    try:
        stations = list(station_snapshot(status["revision"]))
        try:
            itinerary = plan_itinerary(spec.start, spec.finish, spec.initial_gallons,
                                       spec.corridor_miles, stations, router, settings.MAX_ROUTE_WAYPOINTS,
                                       max_corridor_miles=spec.max_corridor_miles,
                                       estimated_stations=None if settings.DEMO_MODE else lambda: list(
                                           read_estimated_stations(settings.BASE_DIR / "data/assessment/fallback-stations.csv",
                                                                   contents=fallback_contents)))
        except PlanningError as exc:
            exc.details.setdefault("dataset", status)
            raise
        metrics = {"routing_network_calls": router.network_calls, "routing_cache_hits": router.cache_hits,
                   "geocoding_network_calls": 0}
        return format_itinerary(spec, itinerary, status, metrics)
    except PlanningError as exc:
        exc.details.setdefault("routing_network_calls", router.network_calls)
        raise
    finally:
        if own_router:
            router.close()


def _decimal_key(value):
    # Decimal.normalize() rounds in the active context; it can alias distinct
    # high-precision validated inputs. Canonicalize the coefficient exactly.
    if value is None or not value.is_finite():
        return None if value is None else str(value)
    sign, digits, exponent = value.as_tuple()
    digits = list(digits)
    if not any(digits):
        return [0, [0], 0]
    while digits[-1] == 0:
        digits.pop()
        exponent += 1
    return [sign, digits, exponent]


def itinerary_cache_key(spec: RouteInput, status: dict, fallback_revision: str, ttl: int) -> str:
    return RouteCache.key({
        "kind": ITINERARY_CACHE_VERSION,
        "dataset_revision": status["revision"],
        "fallback_revision": fallback_revision,
        "ttl_seconds": ttl,
        "provider": settings.OSRM_BASE_URL,
        "max_waypoints": settings.MAX_ROUTE_WAYPOINTS,
        "demo": settings.DEMO_MODE,
        "start": [spec.start.latitude, spec.start.longitude, spec.start.label],
        "finish": [spec.finish.latitude, spec.finish.longitude, spec.finish.label],
        "initial_gallons": _decimal_key(spec.initial_gallons),
        "initial_price": _decimal_key(spec.initial_price),
        "corridor_miles": spec.corridor_miles,
        "max_corridor_miles": spec.max_corridor_miles,
    })


def build_route(spec: RouteInput, router=None) -> dict:
    """Cache successful computations, never HTTP identities or request metrics.

    Dataset, fallback data, algorithm and provider revisions isolate results.
    RouteCache provides cross-worker locking; failures never enter the cache.
    Explicitly injected routers bypass this layer for isolated domain tests.
    """
    started = time.perf_counter()
    status = dataset_status()
    ttl = min(settings.ITINERARY_CACHE_TTL_SECONDS, settings.ROUTE_CACHE_TTL_SECONDS,
              settings.PLAN_TTL_SECONDS)
    key, fallback_contents = None, None
    if router is None and ttl > 0:
        try:
            fallback_contents = (settings.BASE_DIR / "data/assessment/fallback-stations.csv").read_bytes()
        except FileNotFoundError:
            fallback_contents = b""
        except OSError:
            # An unreadable optional input disables caching, not short trips.
            pass
        if fallback_contents is not None:
            key = itinerary_cache_key(spec, status, sha256(fallback_contents).hexdigest(), ttl)
    hit, age = False, 0.0
    if key is None:
        result = _build_uncached(spec, status, router)
    else:
        try:
            cache = RouteCache(settings.DATA_DIR / "itinerary-cache", backend=caches["routes"])
        except OSError:
            logger.warning("itinerary_cache_unavailable")
            result = _build_uncached(spec, status)
        else:
            def compute():
                return {"payload": _build_uncached(spec, status, fallback_contents=fallback_contents),
                        "computed_at": time.time()}
            entry, hit = cache.get_or_create(key, ttl, compute)
            result = deepcopy(entry["payload"])
            age = max(0.0, time.time() - entry["computed_at"]) if hit else 0.0
            if hit:
                # No router was instantiated and no routing-cache lookups ran.
                result["metrics"] = {"routing_network_calls": 0, "routing_cache_hits": 0,
                                     "geocoding_network_calls": 0}
    result["metrics"].update(itinerary_cache_hit=hit,
                             itinerary_cache_age_seconds=round(age, 3),
                             planning_ms=round((time.perf_counter() - started) * 1000, 2))
    return result
