import csv
from decimal import Decimal
from pathlib import Path
import tempfile
import unittest
from planner.domain.errors import PlanningError
from planner.domain.prices import read_prices, normalize

DATA = Path(__file__).resolve().parents[2] / "data/fuel-prices-for-be-assessment.csv"

class PriceTests(unittest.TestCase):
    def test_exact_uploaded_file_profile(self):
        records, report = read_prices(DATA)
        self.assertEqual(report["input_rows"], 8151)
        self.assertEqual(report["excluded_non_us_rows"], 620)
        self.assertEqual(report["duplicate_us_rows"], 905)
        self.assertEqual(report["us_stations"], 6626)
        self.assertEqual(report["conflicting_price_stations"], 487)
        self.assertEqual(len({r.opis_id for r in records}), len(records))
        self.assertTrue(all(r.min_price <= r.price <= r.max_price for r in records))

    def test_deduplication_is_deterministic(self):
        first, _ = read_prices(DATA)
        second, _ = read_prices(DATA)
        self.assertEqual(first, second)
        record = next(r for r in first if r.opis_id == "20")
        self.assertEqual(record.source_rows, 2)
        self.assertEqual(record.price, Decimal("3.89900000"))

    def test_missing_columns(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d)/"bad.csv"; path.write_text("name,price\nx,3\n")
            with self.assertRaises(PlanningError):
                read_prices(path)

    def test_nan_price_and_conflicting_identity(self):
        with DATA.open() as f:
            reader = csv.DictReader(f); row = next(reader); fields = reader.fieldnames
        with tempfile.TemporaryDirectory() as d:
            path = Path(d)/"bad.csv"
            for bad_row in [{**row, "Retail Price": "NaN"}, {**row, "City": "A completely different city"}]:
                with path.open("w", newline="") as f:
                    writer = csv.DictWriter(f, fieldnames=fields); writer.writeheader(); writer.writerows([row, bad_row])
                with self.assertRaises(PlanningError):
                    read_prices(path)

    def test_unicode_normalization(self):
        self.assertEqual(normalize("  San José, CA! "), "san jose ca")
