from functools import lru_cache
import time
from django.conf import settings
from django.core.cache import caches
from .domain.errors import PlanningError
from .domain.types import Station as DomainStation
from .domain.planning import plan_itinerary
from .infrastructure.osrm import OSRMClient
from .infrastructure.estimated_prices import read_estimated_stations
from .models import DatasetRevision, Station
from .domain.types import RouteInput
from .presentation import format_itinerary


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


def build_route(spec: RouteInput, router=None) -> dict:
    started = time.perf_counter()
    own_router = router is None
    router = router or OSRMClient(settings.OSRM_BASE_URL, settings.DATA_DIR / "http-cache",
                                 settings.APP_USER_AGENT, settings.ROUTE_CACHE_TTL_SECONDS,
                                 settings.OSRM_MIN_INTERVAL_SECONDS,
                                 cache_backend=caches["routes"])
    try:
        status = dataset_status()
        stations = list(station_snapshot(status["revision"]))
        try:
            itinerary = plan_itinerary(spec.start, spec.finish, spec.initial_gallons,
                                       spec.corridor_miles, stations, router, settings.MAX_ROUTE_WAYPOINTS,
                                       max_corridor_miles=spec.max_corridor_miles,
                                       estimated_stations=None if settings.DEMO_MODE else lambda: list(
                                           read_estimated_stations(settings.BASE_DIR / "data/assessment/fallback-stations.csv")))
        except PlanningError as exc:
            exc.details.setdefault("dataset", status)
            raise
        metrics = {"routing_network_calls": router.network_calls, "routing_cache_hits": router.cache_hits,
                   "geocoding_network_calls": 0, "planning_ms": round((time.perf_counter()-started)*1000, 2)}
        return format_itinerary(spec, itinerary, status, metrics)
    except PlanningError as exc:
        exc.details.setdefault("routing_network_calls", router.network_calls)
        raise
    finally:
        if own_router:
            router.close()
