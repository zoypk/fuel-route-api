"""Promote previously bundled operator locations with an unambiguous OPIS match."""
import argparse
from collections import Counter, defaultdict
import csv
import json
import math
from pathlib import Path
import re
from urllib.parse import urlsplit

from scripts.merge_matched_coordinates import FIELDS, digest, read_rows
from planner.domain.errors import PlanningError
from planner.domain.prices import normalize, read_prices
from planner.infrastructure.geography import state_for_coordinate, validate_geography


OPERATOR_NAMES = {
    "pilot_flying_j": r"^(?:pilot|flying j)\b",
    "travelcenters_of_america_us": r"^(?:ta|petro|travelcenters? of america)\b",
    "loves_us": r"^(?:loves|love s)\b",
}
OPERATOR_DOMAINS = {
    "pilot_flying_j": "pilotcompany.com",
    "travelcenters_of_america_us": "ta-petro.com",
    "loves_us": "loves.com",
}
STORE_NUMBER = re.compile(r"#\s*([0-9]+)\b")
FALLBACK_FIELDS = ("station_id", "name", "address", "city", "state", "latitude",
                   "longitude", "source", "price_usd_per_gallon", "price_source", "price_date")
METHOD = "atp_operator_store_number_city_state"


def operator_key(name: str, city: str, state: str):
    operator = next((key for key, prefix in OPERATOR_NAMES.items()
                     if re.match(prefix, normalize(name))), None)
    numbers = STORE_NUMBER.findall(name)
    if operator and len(numbers) == 1 and city:
        return operator, state, normalize(city).replace(" ", ""), int(numbers[0])
    return None


def fallback_key(row: dict[str, str]):
    parts = row["station_id"].split(":")
    if len(parts) != 5 or parts[:2] != ["fallback", "atp"]:
        return None
    operator, state, number = parts[2:]
    source = urlsplit(row["source"])
    domain = OPERATOR_DOMAINS.get(operator)
    if not (domain and source.scheme == "https" and source.hostname in {domain, f"www.{domain}"}
            and not source.username and not source.password and state == row["state"]
            and re.fullmatch(r"[0-9]+", number) and row["city"] and row["address"]):
        return None
    number = int(number)
    path = source.path.rstrip("/")
    if operator == "pilot_flying_j" and path != f"/locations/{number}":
        return None
    if operator == "loves_us" and not (path.startswith("/locations/") and path.endswith(f"-{number}")):
        return None
    if operator == "travelcenters_of_america_us" and (
            not path.startswith("/location/") or [int(n) for n in STORE_NUMBER.findall(row["name"])] != [number]):
        return None
    return operator, state, normalize(row["city"]).replace(" ", ""), number


def candidates(records, fallback, existing_ids):
    price_keys = defaultdict(list)
    point_keys = defaultdict(list)
    for record in records:
        key = operator_key(record.name, record.city, record.state)
        if key is not None:
            price_keys[key].append(record)
    for row in fallback:
        key = fallback_key(row)
        if key is not None:
            point_keys[key].append(row)
    for key, stations in price_keys.items():
        locations = point_keys.get(key, [])
        if len(stations) == len(locations) == 1 and stations[0].opis_id not in existing_ids:
            yield stations[0], locations[0]


def write_csv(path, fields, rows):
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def promote(prices, boundaries, original, output):
    validate_geography(boundaries)
    records, _ = read_prices(prices)
    legacy = read_rows(original / "coordinates.csv", set(FIELDS[:4]))
    matches_path = original / "matched-coordinates.csv"
    matches = read_rows(matches_path, set(FIELDS))
    fallback_path = original / "fallback-stations.csv"
    with fallback_path.open(newline="", encoding="utf-8-sig") as handle:
        fallback = list(csv.DictReader(handle))
    matched_report = json.loads((original / "matched-provenance.json").read_text())
    fallback_report = json.loads((original / "fallback-provenance.json").read_text())
    if (matched_report["matched_coordinates_sha256"] != digest(matches_path)
            or fallback_report["fallback_csv_sha256"] != digest(fallback_path)
            or matched_report["source_prices_sha256"] != digest(prices)):
        raise ValueError("The input CSV digests do not match the source reports.")

    occupied = {(round(float(row["latitude"]), 6), round(float(row["longitude"]), 6))
                for row in [*legacy, *matches]}
    existing_ids = {row["opis_id"] for row in [*legacy, *matches]}
    valid = defaultdict(list)
    excluded = Counter()
    for record, row in candidates(records, fallback, existing_ids):
        latitude, longitude = float(row["latitude"]), float(row["longitude"])
        if not math.isfinite(latitude) or not math.isfinite(longitude):
            excluded["nonfinite"] += 1
            continue
        try:
            state = state_for_coordinate(latitude, longitude, boundaries)
        except PlanningError as exc:
            if exc.code != "outside_usa":
                raise
            excluded["outside_us_land"] += 1
            continue
        if state != record.state:
            excluded["state_mismatch"] += 1
            continue
        valid[(round(latitude, 6), round(longitude, 6))].append((record, row))

    promoted = []
    for point, values in valid.items():
        if point in occupied or len(values) != 1:
            excluded["location_matches_multiple_opis_ids"] += len(values)
            continue
        promoted.append(values[0])
    if not promoted:
        raise ValueError("No new unambiguous operator matches were found.")
    promoted_ids = {row["station_id"] for _, row in promoted}
    for record, row in promoted:
        matches.append({"opis_id": record.opis_id, "latitude": row["latitude"],
                        "longitude": row["longitude"], "source": row["source"], "method": METHOD,
                        "source_state": row["state"], "source_city": row["city"],
                        "source_name": row["name"], "source_address": row["address"]})
    matches.sort(key=lambda row: row["opis_id"])
    remaining = [row for row in fallback if row["station_id"] not in promoted_ids]

    output.mkdir(parents=True, exist_ok=True)
    write_csv(output / matches_path.name, FIELDS, matches)
    write_csv(output / fallback_path.name, FALLBACK_FIELDS, remaining)
    states = Counter(matched_report["located_stations_by_state"])
    states.update(record.state for record, _ in promoted)
    matched_report["located_stations_by_state"] = dict(sorted(states.items()))
    matched_report["station_counts"]["matched"] = len(matches)
    matched_report["matched_stations_by_method"][METHOD] = len(promoted)
    matched_report["matched_coordinates_sha256"] = digest(output / matches_path.name)
    matched_report["operator_promotion"] = {
        "source_release": fallback_report["source_release"],
        "license": "CC0-1.0",
        "license_url": "https://github.com/alltheplaces/alltheplaces#license",
        "input_matched_coordinates_sha256": digest(matches_path),
        "input_fallback_csv_sha256": digest(fallback_path),
        "boundary_sha256": digest(boundaries),
        "promoted": len(promoted),
        "excluded": dict(sorted(excluded.items())),
        "rule": "Unique operator store number and normalized city in the CSV state, validated against the state boundary.",
    }
    by_state = Counter(row["state"] for row in remaining)
    by_source = Counter(row["station_id"].split(":")[2] for row in remaining)
    fallback_report["by_state"] = dict(sorted(by_state.items()))
    fallback_report["by_source"] = {key: by_source[key] for key in fallback_report["by_source"]}
    fallback_report["fallback_states"] = len(by_state)
    fallback_report["fallback_station_count"] = len(remaining)
    fallback_report["fallback_csv_sha256"] = digest(output / fallback_path.name)
    fallback_report["excluded"]["promoted to CSV-priced operator stations"] = len(promoted)
    for name, report in (("matched-provenance.json", matched_report),
                         ("fallback-provenance.json", fallback_report)):
        (output / name).write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return len(promoted)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prices", type=Path, required=True)
    parser.add_argument("--boundaries", type=Path, required=True)
    parser.add_argument("--original", type=Path, required=True, help="Prior assessment bundle.")
    parser.add_argument("--output", type=Path, required=True, help="Directory for the four regenerated files.")
    args = parser.parse_args()
    if args.original.resolve() == args.output.resolve():
        parser.error("The input and output directories must differ.")
    count = promote(args.prices, args.boundaries, args.original, args.output)
    print(f"Promoted {count} operator locations to CSV-priced stations.")


if __name__ == "__main__":
    main()
