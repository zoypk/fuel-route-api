"""Local geography operations, after DRF has validated the input shape and bounds."""
from django.conf import settings
from .domain.errors import PlanningError
from .domain.prices import normalize
from .domain.types import Point
from .infrastructure.geography import state_for_coordinate
from .models import City


def resolve_location(value: str | dict, field: str) -> Point:
    if isinstance(value, str):
        name, state = value.rsplit(",", 1)
        state = state.strip().upper()
        name_key = normalize(name)
        cities = City.objects.filter(state=state).order_by("-population")
        matches = list(cities.filter(name_key=name_key)[:2])
        # GeoNames lists "New York" as an alternate name for New York City.
        if not matches and (name_key, state) == ("new york", "NY"):
            matches = list(cities.filter(geonames_id=5128581)[:1])
        if not matches:
            if not City.objects.exists():
                raise PlanningError("geography_not_ready",
                                    "Run bootstrap_geography to install the city gazetteer.", 503)
            raise PlanningError("location_not_found",
                                f"No local match for {value}. Provide latitude and longitude.")
        if len(matches) > 1:
            raise PlanningError("ambiguous_location",
                                f"{value} matches multiple places. Supply coordinates.")
        city = matches[0]
        point = Point(city.latitude, city.longitude, f"{city.name}, {city.state}")
    else:
        latitude, longitude = float(value["latitude"]), float(value["longitude"])
        point = Point(latitude, longitude, value.get("label", f"{latitude:.5f}, {longitude:.5f}"))
    state_for_coordinate(point.latitude, point.longitude, settings.BOUNDARY_FILE,
                         allow_synthetic=getattr(settings, "DEMO_MODE", False))
    return point
