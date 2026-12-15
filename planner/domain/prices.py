"""Strict, deterministic ingestion of the assessment CSV, without invented coordinates."""
import csv
import re
import unicodedata
from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path
from .errors import PlanningError

US_STATES = frozenset("AL AK AZ AR CA CO CT DE FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY DC".split())
REQUIRED = {"OPIS Truckstop ID", "Truckstop Name", "Address", "City", "State", "Rack ID", "Retail Price"}


def normalize(value: str) -> str:
    value = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", " ", value.casefold()).strip()

@dataclass(frozen=True)
class PriceRecord:
    opis_id: str
    name: str
    address: str
    city: str
    state: str
    price: Decimal
    min_price: Decimal
    max_price: Decimal
    source_rows: int


def read_prices(path: Path) -> tuple[list[PriceRecord], dict]:
    grouped: dict[str, list[dict]] = defaultdict(list)
    report = {"input_rows": 0, "excluded_non_us_rows": 0, "duplicate_us_rows": 0,
              "us_stations": 0, "conflicting_price_stations": 0,
              "price_policy": "arithmetic_mean_of_source_rows_per_opis_id"}
    with path.open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        if not REQUIRED <= set(reader.fieldnames or []):
            raise PlanningError("invalid_csv", "The CSV is missing required columns.", 400)
        for line, row in enumerate(reader, 2):
            report["input_rows"] += 1
            if not all(isinstance(row.get(k), str) and row[k].strip() for k in REQUIRED):
                raise PlanningError("invalid_csv", f"Empty required value at line {line}.", 400)
            row = {k: v.strip() for k, v in row.items() if k in REQUIRED}
            row["State"] = row["State"].upper()
            if row["State"] not in US_STATES:
                report["excluded_non_us_rows"] += 1
                continue
            try:
                price = Decimal(row["Retail Price"])
                if not price.is_finite() or not Decimal("0") < price <= Decimal("100"):
                    raise ValueError
            except (InvalidOperation, ValueError):
                raise PlanningError("invalid_csv", f"Invalid retail price at line {line}.", 400)
            row["price"] = price
            grouped[row["OPIS Truckstop ID"]].append(row)
    records = []
    for opis_id, rows in sorted(grouped.items()):
        addresses = {(normalize(r["Address"]), normalize(r["City"]), r["State"]) for r in rows}
        if len(addresses) != 1:
            raise PlanningError("conflicting_station_identity", f"Conflicting addresses for OPIS {opis_id}.", 400)
        prices = [r["price"] for r in rows]
        report["conflicting_price_stations"] += len(set(prices)) > 1
        r = rows[0]
        records.append(PriceRecord(opis_id, r["Truckstop Name"], r["Address"], r["City"], r["State"],
            (sum(prices) / len(prices)).quantize(Decimal("0.00000001"), rounding=ROUND_HALF_UP),
            min(prices), max(prices), len(rows)))
    report["us_stations"] = len(records)
    report["duplicate_us_rows"] = sum(len(rs) - 1 for rs in grouped.values())
    return records, report
