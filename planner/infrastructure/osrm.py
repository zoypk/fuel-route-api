import math
from pathlib import Path
from urllib.parse import urlparse
import httpx
from planner.domain.errors import PlanningError
from planner.domain.types import Point, RoadRoute
from .cache import RouteCache, RateGate


class OSRMClient:
    def __init__(self, base_url: str, cache_dir: Path, user_agent: str,
                 ttl: int = 86400, min_interval: float = 1.05, transport=None, *, cache_backend=None):
        self.base_url = base_url.rstrip("/")
        self.cache = RouteCache(cache_dir / "routes", backend=cache_backend)
        # The public demo is at most 1 request/sec even if misconfigured.
        host = urlparse(base_url).hostname
        if host in {"router.project-osrm.org", "routing.openstreetmap.de"}:
            min_interval = max(1.05, min_interval)
        self.gate = RateGate(cache_dir, "osrm", min_interval)
        self.ttl = ttl
        self.http = httpx.Client(
            timeout=httpx.Timeout(20.0, connect=4.0), follow_redirects=False,
            headers={"User-Agent": user_agent, "Accept": "application/json"}, transport=transport,
        )
        self.network_calls = 0
        self.cache_hits = 0

    def close(self):
        self.http.close()

    def route(self, points: list[Point]) -> RoadRoute:
        if not 2 <= len(points) <= 80:
            raise PlanningError("too_many_stops", "Routing accepts 2 to 80 waypoints.")
        coordinates = ";".join(f"{p.longitude:.7f},{p.latitude:.7f}" for p in points)
        radiuses = ";".join("1000" if i in (0, len(points)-1) else "150" for i in range(len(points)))
        params = {"overview": "full", "geometries": "geojson", "annotations": "distance",
                  "steps": "false", "alternatives": "false", "radiuses": radiuses,
                  "continue_straight": "false"}
        key = self.cache.key(["osrm-v1-schema2", self.base_url, coordinates, params])

        def fetch():
            def request():
                self.network_calls += 1
                try:
                    response = self.http.get(f"{self.base_url}/route/v1/driving/{coordinates}", params=params)
                    if response.status_code == 429:
                        raise PlanningError("provider_rate_limited", "The routing provider rate-limited this request.", 503)
                    # OSRM can report NoRoute/NoSegment with HTTP 400, not just 200.
                    if response.status_code == 400:
                        problem = response.json()
                        if isinstance(problem, dict) and problem.get("code") in {"NoRoute", "NoSegment"}:
                            raise PlanningError("no_road_route", "No drivable route connects these locations.")
                    response.raise_for_status()
                    data = response.json()
                except httpx.TimeoutException as exc:
                    raise PlanningError("routing_timeout", "The routing provider timed out.", 504) from exc
                except (httpx.HTTPError, ValueError) as exc:
                    raise PlanningError("routing_unavailable", "Invalid or unavailable routing-provider response.", 502) from exc
                if not isinstance(data, dict):
                    raise PlanningError("routing_invalid_response", "The routing provider returned an invalid object.", 502)
                if data.get("code") in {"NoRoute", "NoSegment"}:
                    raise PlanningError("no_road_route", "No drivable route connects these locations.")
                if data.get("code") != "Ok":
                    raise PlanningError("routing_unavailable", "The routing provider could not compute this route.", 502)
                try:
                    r = data["routes"][0]
                    coords = r["geometry"]["coordinates"]
                    legs = [float(leg["distance"]) for leg in r["legs"]]
                    distance = float(r["distance"])
                    duration = float(r["duration"])
                    snaps = [float(p["distance"]) for p in data["waypoints"]]
                    segments = [float(d) for leg in r["legs"] for d in leg.get("annotation", {}).get("distance", [])]
                    values = [distance, duration, *legs, *snaps, *segments]
                    if (r["geometry"]["type"] != "LineString" or len(coords) < 2
                            or len(legs) != len(points)-1 or len(snaps) != len(points)
                            or not all(math.isfinite(x) and x >= 0 for x in values)
                            or abs(sum(legs)-distance) > max(1.0, distance*0.00001)):
                        raise ValueError
                    if not all(len(p) == 2 and all(math.isfinite(v) for v in p)
                               and -180 <= p[0] <= 180 and -90 <= p[1] <= 90 for p in coords):
                        raise ValueError
                    if any(d > (1000.1 if i in (0, len(points)-1) else 150.1) for i, d in enumerate(snaps)):
                        raise ValueError
                    return RoadRoute(tuple(tuple(p) for p in coords), distance, duration,
                                     tuple(legs), tuple(segments), tuple(snaps)).to_json()
                except (KeyError, IndexError, TypeError, ValueError) as exc:
                    raise PlanningError("routing_invalid_response", "The routing provider returned inconsistent geometry or distances.", 502) from exc
            return self.gate.run(request)
        payload, hit = self.cache.get_or_create(key, self.ttl, fetch)
        self.cache_hits += int(hit)
        return RoadRoute.from_json(payload)
