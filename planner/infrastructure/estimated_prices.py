"""Read the bundled station locations and published regional price estimates."""
import csv
import io
from datetime import date
from decimal import Decimal, InvalidOperation
from functools import lru_cache
import math
from pathlib import Path
from urllib.parse import urlsplit

from planner.domain.errors import PlanningError
from planner.domain.prices import US_STATES
from planner.domain.types import Station


def read_estimated_stations(path: Path, *, contents: bytes | None = None) -> tuple[Station, ...]:
    if contents is not None:
        return _parse_estimated_stations(contents)
    try:
        contents = path.read_bytes()
    except FileNotFoundError:
        return ()
    except OSError as exc:
        raise PlanningError("estimated_station_data_invalid",
                           "The bundled regional-price station data could not be loaded.", 503) from exc
    return _parse_estimated_stations(contents)


@lru_cache(maxsize=2)
def _parse_estimated_stations(contents: bytes) -> tuple[Station, ...]:
    stations = []
    seen = set()
    try:
        with io.StringIO(contents.decode("utf-8-sig"), newline="") as handle:
            for row in csv.DictReader(handle):
                station_id = row["station_id"].strip()
                lat, lon = float(row["latitude"]), float(row["longitude"])
                price = Decimal(row["price_usd_per_gallon"])
                price_date = date.fromisoformat(row["price_date"])
                source, price_source = row["source"].strip(), row["price_source"].strip()
                state = row["state"].strip()
                if (not station_id.startswith("fallback:") or len(station_id) <= len("fallback:")
                        or station_id in seen or state not in US_STATES
                        or not math.isfinite(lat) or not -90 <= lat <= 90
                        or not math.isfinite(lon) or not -180 <= lon <= 180
                        or not price.is_finite() or price <= 0
                        or any(urlsplit(url).scheme != "https" or not urlsplit(url).hostname
                               for url in (source, price_source))):
                    raise ValueError("Invalid station, price, or provenance.")
                seen.add(station_id)
                stations.append(Station(
                    station_id, row["name"].strip() or "Fuel station", row["address"].strip(),
                    row["city"].strip(), state, price, lat, lon, source, price_source, price_date))
    except (OSError, KeyError, ValueError, TypeError, AttributeError, InvalidOperation, csv.Error) as exc:
        raise PlanningError("estimated_station_data_invalid",
                            "The bundled regional-price station data could not be loaded.", 503) from exc
    return tuple(stations)
