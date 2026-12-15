"""Local readiness checks; no provider call and no claim of nationwide coverage."""
from django.conf import settings
from django.db import DatabaseError
from .domain.errors import PlanningError
from .infrastructure.geography import validate_geography
from .models import City
from .services import dataset_status


def readiness_report() -> dict:
    checks = {"database": False, "geography": False, "city_lookup": False,
              "prices": False, "station_coordinates": False}
    dataset = None
    demo = getattr(settings, "DEMO_MODE", False)
    try:
        dataset = dataset_status()
        checks.update(database=True, city_lookup=City.objects.exists(),
                      prices=dataset["stations"] > 0,
                      station_coordinates=dataset["located_stations"] > 0)
    except DatabaseError:
        pass  # Report missing migrations/unavailable database without exposing internals.
    try:
        validate_geography(settings.BOUNDARY_FILE, allow_synthetic=demo)
        checks["geography"] = True
    except PlanningError:
        pass
    ready = all(checks.values())
    return {"status": "ready" if ready else "not_ready", "ready": ready,
            "data_mode": "synthetic-demo" if demo else "real-data",
            "checks": checks, "missing": [k for k, ok in checks.items() if not ok],
            "dataset": dataset,
            "scope": "Local prerequisites only; does not guarantee route feasibility, nationwide coverage, or provider availability."}
