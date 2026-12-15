"""Merge reviewed station match files into the bundled, reproducible snapshot."""
import argparse
from collections import Counter, defaultdict
import csv
from dataclasses import dataclass
from hashlib import sha256
from itertools import combinations
import json
import math
from pathlib import Path
import sys
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from planner.domain.errors import PlanningError  # noqa: E402
from planner.domain.geometry import haversine_miles  # noqa: E402
from planner.domain.prices import read_prices  # noqa: E402
from planner.infrastructure.geography import state_for_coordinate, validate_geography  # noqa: E402


BUNDLE = ROOT / "data/assessment"
PRICE_FILE = ROOT / "data/fuel-prices-for-be-assessment.csv"
FIELDS = ("opis_id", "latitude", "longitude", "source", "method", "source_state",
          "source_city", "source_name", "source_address")
REQUIRED = set(FIELDS[:5])
MAX_DISAGREEMENT_MILES = 0.25


@dataclass(frozen=True)
class Match:
    row: dict[str, str]
    latitude: float
    longitude: float


def digest(path: Path) -> str:
    return sha256(path.read_bytes()).hexdigest()


def read_rows(path: Path, required: set[str]) -> list[dict[str, str]]:
    with path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if not required <= set(reader.fieldnames or []):
            raise ValueError(f"{path.name} must include {', '.join(sorted(required))}")
        return [{field: (row.get(field) or "").strip() for field in FIELDS} for row in reader]


def merge(inputs: list[Path], boundaries: Path, legacy_file: Path,
          prices_file: Path) -> tuple[list[dict[str, str]], dict[str, object]]:
    validate_geography(boundaries)
    records, _ = read_prices(prices_file)
    states = {record.opis_id: record.state for record in records}
    legacy = read_rows(legacy_file, set(FIELDS[:4]))
    legacy_ids = {row["opis_id"] for row in legacy}
    legacy_locations = {(round(float(row["latitude"]), 6), round(float(row["longitude"]), 6))
                        for row in legacy}
    candidates: dict[str, list[Match]] = defaultdict(list)
    excluded: Counter[str] = Counter()
    for path in inputs:
        for row in read_rows(path, REQUIRED):
            identity = row["opis_id"]
            if identity in legacy_ids:
                excluded["kept_existing_operator_location"] += 1
                continue
            if identity not in states:
                raise ValueError(f"{path.name} includes an unknown US station ID {identity!r}")
            source = urlsplit(row["source"])
            latitude, longitude = float(row["latitude"]), float(row["longitude"])
            if (source.scheme != "https" or not source.hostname or source.username or source.password
                    or len(row["source"]) > 500 or not 1 <= len(row["method"]) <= 100
                    or not math.isfinite(latitude) or not -90 <= latitude <= 90
                    or not math.isfinite(longitude) or not -180 <= longitude <= 180):
                raise ValueError(f"{path.name} includes invalid coordinates or provenance for OPIS {identity}")
            try:
                state = state_for_coordinate(latitude, longitude, boundaries)
            except PlanningError as exc:
                if exc.code != "outside_usa":
                    raise
                excluded["outside_us_land"] += 1
                continue
            if state != states[identity] or row["source_state"] not in ("", state):
                excluded["state_mismatch"] += 1
                continue
            row["source_state"] = state
            candidates[identity].append(Match(row, latitude, longitude))

    chosen_by_location: dict[tuple[float, float], list[Match]] = defaultdict(list)
    for ranked in candidates.values():
        if any(haversine_miles(a.latitude, a.longitude, b.latitude, b.longitude) > MAX_DISAGREEMENT_MILES
               for a, b in combinations(ranked, 2)):
            excluded["conflicting_sources"] += 1
            continue
        selected = ranked[0]
        rounded = round(selected.latitude, 6), round(selected.longitude, 6)
        chosen_by_location[rounded].append(selected)

    rows = []
    for location, matches in chosen_by_location.items():
        if len(matches) > 1 or location in legacy_locations:
            excluded["location_matches_multiple_opis_ids"] += len(matches)
            continue
        rows.append(matches[0].row)

    rows.sort(key=lambda row: row["opis_id"])
    state_counts = Counter(states[identity] for identity in legacy_ids)
    state_counts.update(row["source_state"] for row in rows)
    report = {
        "source_prices_sha256": digest(prices_file),
        "boundary_file_sha256": digest(boundaries),
        "operator_coordinates_sha256": digest(legacy_file),
        "inputs_in_precedence_order": [{"name": path.name, "sha256": digest(path)} for path in inputs],
        "cross_source_max_separation_miles": MAX_DISAGREEMENT_MILES,
        "station_counts": {"matched": len(rows), "operator": len(legacy_ids), "total_in_price_csv": len(states)},
        "located_stations_by_state": dict(sorted(state_counts.items())),
        "priced_states_missing_coordinates": sorted(set(states.values()) - state_counts.keys()),
        "matched_stations_by_method": dict(sorted(Counter(row["method"] for row in rows).items())),
        "excluded": dict(sorted(excluded.items())),
    }
    return rows, report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inputs", type=Path, nargs="+", help="Verified match CSVs, strongest source first.")
    parser.add_argument("--boundaries", type=Path, default=ROOT / "var/us-states.geojson")
    parser.add_argument("--output", type=Path, default=BUNDLE / "matched-coordinates.csv")
    parser.add_argument("--report", type=Path, default=BUNDLE / "matched-provenance.json")
    args = parser.parse_args()
    rows, report = merge(args.inputs, args.boundaries, BUNDLE / "coordinates.csv", PRICE_FILE)
    with args.output.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    report["matched_coordinates_sha256"] = digest(args.output)
    args.report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
