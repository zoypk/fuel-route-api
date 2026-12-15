"""Reusable OFFLINE samples: synthetic roads/coordinates, real application code.

Only HTTP is mocked. Production OSRM parsing, file cache, geometry projection,
station selection, road verification, and fuel purchasing all execute normally.
These are not observations of real roads or live prices.
"""
from dataclasses import dataclass
from decimal import Decimal as D
from pathlib import Path
import httpx
from planner.domain.planning import plan_itinerary, billed_cost
from planner.domain.types import Point, Station
from planner.infrastructure.osrm import OSRMClient


@dataclass
class Sample:
    name: str
    start: Point
    finish: Point
    stations: list[Station]
    payloads: dict
    expected_cost: D
    expected_calls: int
    max_corridor: float = 3


def station(identity, lon, price, lat=36):
    return Station(identity, "SYNTHETIC " + identity, "TEST DATA - not a real address",
                   "Test fixture", "TX", D(str(price)), lat, lon, "synthetic-review-fixture")


def payload(coords, legs, segments=None):
    meters = lambda x: float(D(str(x)) * D("1609.344"))
    leg_records = []
    for i, miles in enumerate(legs):
        annotations = segments if segments is not None and len(legs) == 1 else [miles]
        leg_records.append({"distance": meters(miles), "annotation": {"distance": [meters(x) for x in annotations]}})
    return {"code": "Ok", "waypoints": [{"distance": 0} for _ in range(len(legs)+1)],
            "routes": [{"distance": sum(meters(x) for x in legs), "duration": float(sum(legs))*60,
                        "geometry": {"type": "LineString", "coordinates": coords}, "legs": leg_records}]}


def key(points):
    return tuple((round(p.longitude, 7), round(p.latitude, 7)) for p in points)


def samples():
    start, finish = Point(36, -100, "Synthetic origin"), Point(36, -90, "Synthetic finish")
    s1, s2 = station("A", -97, 3), station("B", -94, 2)
    standard = Sample("1100-mile partial-purchase optimum", start, finish, [s1, s2], {
        key([start, finish]): payload([start.lonlat, s1.point.lonlat, s2.point.lonlat, finish.lonlat], [1100], [400, 300, 400]),
        key([start, s1.point, s2.point, finish]): payload([start.lonlat, s1.point.lonlat, s2.point.lonlat, finish.lonlat], [400, 300, 400]),
    }, D("140.00"), 2)
    short = Sample("400-mile no-purchase trip", start, finish, [s1, s2], {
        key([start, finish]): payload([start.lonlat, finish.lonlat], [400]),
    }, D("0.00"), 1)
    end = Point(36, -91, "Synthetic finish")
    a, b = station("on-route-A", -96, 3), station("detour-B", -95.5, "2.99", 36.02)
    detour = Sample("900-mile cheaper-pump detour trap", start, end, [a, b], {
        key([start, end]): payload([start.lonlat, a.point.lonlat, (-95.5, 36), end.lonlat], [900], [400, 50, 450]),
        key([start, b.point, end]): payload([start.lonlat, b.point.lonlat, end.lonlat], [470, 470]),
        key([start, a.point, end]): payload([start.lonlat, a.point.lonlat, end.lonlat], [400, 500]),
        key([start, a.point, b.point, end]): payload([start.lonlat, a.point.lonlat, b.point.lonlat, end.lonlat], [400, 70, 470]),
    }, D("120.00"), 3)
    end = Point(36, -92, "Synthetic finish")
    far = station("expanded-corridor-A", -96, 3, 36.075)
    expansion = Sample("800-mile route needing corridor expansion", start, end, [far], {
        key([start, end]): payload([start.lonlat, (-96, 36), end.lonlat], [800], [400, 400]),
        key([start, far.point, end]): payload([start.lonlat, far.point.lonlat, end.lonlat], [405, 405]),
    }, D("93.00"), 2, 10)
    return [standard, short, detour, expansion]


def make_router(sample, path, *, cache_backend=None):
    def handler(request):
        path_coords = request.url.path.rsplit("/", 1)[-1]
        route_key = tuple(tuple(float(v) for v in item.split(",")) for item in path_coords.split(";"))
        if route_key not in sample.payloads:
            raise AssertionError(f"Unexpected sample route: {route_key}")
        return httpx.Response(200, json=sample.payloads[route_key])
    return OSRMClient("https://sample.invalid", Path(path), "FuelRoute/OfflineReview",
                      min_interval=0, transport=httpx.MockTransport(handler), cache_backend=cache_backend)


def execute(sample, path, *, cache_backend=None):
    router = make_router(sample, path, cache_backend=cache_backend)
    try:
        result = plan_itinerary(sample.start, sample.finish, D(50), 3, sample.stations, router,
                                max_corridor_miles=sample.max_corridor)
        assert billed_cost(result.fuel) == sample.expected_cost
        assert router.network_calls <= sample.expected_calls
        return result, router.network_calls, router.cache_hits
    finally:
        router.close()
