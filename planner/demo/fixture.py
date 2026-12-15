"""Invented geometry and distances for an independently calculable $140 example."""
from decimal import Decimal
from planner.domain.prices import US_STATES

COORDINATES = [(-100, 36), (-97, 36), (-94, 36), (-90, 36)]
LEGS_MILES = [400, 300, 400]
REQUEST = {"start": "Demo Origin, TX", "finish": "Demo Destination, TX",
           "initial_fuel_gallons": 50, "initial_fuel_price_usd_per_gallon": "3.50"}
STATIONS = [
    {"opis_id": "DEMO-A", "name": "SYNTHETIC Station A", "latitude": 36, "longitude": -97,
     "price": "3.00"},
    {"opis_id": "DEMO-B", "name": "SYNTHETIC Station B", "latitude": 36, "longitude": -94,
     "price": "2.00"},
]


def osrm_response(coordinates):
    """Only known forward paths are served; never invent roads for arbitrary inputs."""
    try:
        indexes = [COORDINATES.index(tuple(p)) for p in coordinates]
    except ValueError:
        return {"code": "NoSegment", "message": "Synthetic demo only supports its fixture coordinates."}
    if len(indexes) < 2 or any(b <= a for a, b in zip(indexes, indexes[1:])):
        return {"code": "NoRoute"}
    legs = []
    for a, b in zip(indexes, indexes[1:]):
        segments = [float(Decimal(m) * Decimal("1609.344")) for m in LEGS_MILES[a:b]]
        legs.append({"distance": sum(segments), "annotation": {"distance": segments}})
    return {"code": "Ok", "waypoints": [{"distance": 0} for _ in indexes], "routes": [{
        "distance": sum(leg["distance"] for leg in legs), "duration": 66000,
        "legs": legs, "geometry": {"type": "LineString",
                                    "coordinates": COORDINATES[indexes[0]:indexes[-1]+1]}}]}


def synthetic_boundaries():
    """NOT real state borders. Production geography loader rejects this marker."""
    features = []
    for i, state in enumerate(sorted(US_STATES)):
        x, y = (-100.5, 35.5) if state == "TX" else (-124 + i % 10, 25 + i // 10)
        width, height = (11, 1) if state == "TX" else (0.25, 0.25)
        ring = [[x, y], [x+width, y], [x+width, y+height], [x, y+height], [x, y]]
        features.append({"type": "Feature", "properties": {"STUSPS": state},
                         "geometry": {"type": "Polygon", "coordinates": [ring]}})
    return {"type": "FeatureCollection", "synthetic": True, "features": features}


def mark_synthetic(result: dict, *, framework_executed: bool) -> None:
    """Make fixture scope unmistakable in API output and the rendered page."""
    result["demonstration"] = {"mode": "synthetic", "not_for_navigation": True,
                               "framework_executed": framework_executed}
    result["route"]["distance_basis"] = "Invented fixture roads and distances, NOT a real US journey"
    result["warnings"] = [
        "SYNTHETIC DEMO: invented roads, stations, prices and geography. Not for navigation.",
        "The 1,100-mile fixture checks 50-gallon capacity, 10 mpg, partial purchases and cost accounting.",
        "The $140 purchase cost and $315 consumption cost assume 50 starting gallons valued at $3.50/gallon.",
        "This example does not demonstrate live routing, real station coverage or globally optimal road selection.",
    ]
    if not framework_executed:
        result["demonstration"]["cache"] = "in-memory test double"
        result["warnings"].insert(0, "STATIC UI PREVIEW: production planner and presentation executed; Django/DRF and native cache did NOT execute.")
    result["attribution"] = ["Synthetic assessment fixture only; no real-world road or fuel observations"]
