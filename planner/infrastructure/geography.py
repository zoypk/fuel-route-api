from functools import lru_cache
import json
from pathlib import Path
from shapely.geometry import Point, shape
from shapely.prepared import prep
from planner.domain.errors import PlanningError
from planner.domain.prices import US_STATES


@lru_cache(maxsize=2)
def _load(path: str, modification_time: int, allow_synthetic: bool = False):
    try:
        data = json.loads(Path(path).read_text())
        if data.get("synthetic") and not allow_synthetic:
            raise ValueError("Synthetic geography is not allowed in real-data mode.")
        states = [(f["properties"]["STUSPS"], prep(shape(f["geometry"])))
                  for f in data["features"] if f["properties"].get("STUSPS") in US_STATES]
        if {state for state, _ in states} != US_STATES:
            raise ValueError("All 50 states and DC are required.")
        return states
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise PlanningError("geography_not_ready", "Run bootstrap_geography to install US boundary data.", 503) from exc


def validate_geography(boundary_file: Path, *, allow_synthetic: bool = False):
    """Load and validate prepared geography without an arbitrary probe point."""
    try:
        return _load(str(boundary_file), boundary_file.stat().st_mtime_ns, allow_synthetic)
    except OSError as exc:
        raise PlanningError("geography_not_ready", "Run bootstrap_geography before accepting locations.", 503) from exc


def state_for_coordinate(latitude: float, longitude: float, boundary_file: Path,
                         *, allow_synthetic: bool = False) -> str:
    try:
        modification_time = boundary_file.stat().st_mtime_ns
    except OSError as exc:
        raise PlanningError("geography_not_ready", "Run bootstrap_geography before accepting locations.", 503) from exc
    point = Point(longitude, latitude)
    for state, polygon in _load(str(boundary_file), modification_time, allow_synthetic):
        if polygon.covers(point):
            return state
    raise PlanningError("outside_usa", "Locations must be on US land in the 50 states or Washington, DC.", 400)
