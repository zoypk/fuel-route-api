from io import StringIO
from pathlib import Path
import tempfile
from unittest.mock import patch
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase
from planner.models import DatasetRevision, Station


class ImportCommandTests(TestCase):
    def test_price_import_is_idempotent_and_preserves_coordinate_provenance(self):
        call_command("import_prices", stdout=StringIO())
        self.assertEqual(Station.objects.count(), 6626)
        station = Station.objects.get(pk="20")
        station.latitude, station.longitude = 32.95, -112.72
        station.coordinate_source = "synthetic-test-only"
        station.save()
        first_revision = DatasetRevision.objects.get(pk=1).revision
        call_command("import_prices", stdout=StringIO())
        station.refresh_from_db()
        self.assertEqual(Station.objects.count(), 6626)
        self.assertEqual(station.coordinate_source, "synthetic-test-only")
        self.assertNotEqual(DatasetRevision.objects.get(pk=1).revision, first_revision)

    def test_coordinate_import_and_country_check(self):
        Station.objects.create(opis_id="x", name="Test", address="Test", city="Test", state="TX",
                               price=3, min_price=3, max_price=3)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)/"coordinates.csv"
            path.write_text("opis_id,latitude,longitude,source\nx,36,-100,synthetic-test-only\n")
            with patch("planner.management.commands.import_coordinates.state_for_coordinate", return_value="TX"):
                call_command("import_coordinates", str(path), stdout=StringIO())
            self.assertEqual(Station.objects.get(pk="x").latitude, 36)
            path.write_text("opis_id,latitude,longitude,source\nx,36,-90,synthetic-test-only\n")
            with patch("planner.management.commands.import_coordinates.state_for_coordinate", return_value="LA"):
                with self.assertRaises(CommandError):
                    call_command("import_coordinates", str(path), replace=True, stdout=StringIO())
            self.assertEqual(Station.objects.get(pk="x").longitude, -100)

    def test_invalid_price_import_does_not_erase_existing_data(self):
        Station.objects.create(opis_id="x", name="Test", address="Test", city="Test", state="TX",
                               price=3, min_price=3, max_price=3)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)/"bad.csv"
            path.write_text("bad,data\nx,y\n")
            with self.assertRaises(CommandError): call_command("import_prices", str(path), stdout=StringIO())
            self.assertTrue(Station.objects.filter(pk="x").exists())

    def test_coordinate_roundtrip_retains_original_method_and_timestamp(self):
        from django.utils.dateparse import parse_datetime
        Station.objects.create(opis_id="x", name="Test", address="Test", city="Test", state="TX",
                               price=3, min_price=3, max_price=3)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "coordinates.csv"
            path.write_text("opis_id,latitude,longitude,source,method,geocoded_at\n"
                            "x,36,-100,https://example.com/record,reviewed-store-id,2026-12-01T12:00:00+00:00\n")
            with patch("planner.management.commands.import_coordinates.state_for_coordinate", return_value="TX"):
                call_command("import_coordinates", str(path), stdout=StringIO())
        station = Station.objects.get(pk="x")
        self.assertEqual(station.coordinate_method, "reviewed-store-id")
        self.assertEqual(station.geocoded_at, parse_datetime("2026-12-01T12:00:00+00:00"))

    def test_coordinate_import_rejects_naive_timestamp_atomically(self):
        Station.objects.create(opis_id="x", name="Test", address="Test", city="Test", state="TX",
                               price=3, min_price=3, max_price=3)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "coordinates.csv"
            path.write_text("opis_id,latitude,longitude,source,geocoded_at\n"
                            "x,36,-100,https://example.com/record,2026-12-01T12:00:00\n")
            with patch("planner.management.commands.import_coordinates.state_for_coordinate", return_value="TX"):
                with self.assertRaises(CommandError):
                    call_command("import_coordinates", str(path), stdout=StringIO())
        self.assertIsNone(Station.objects.get(pk="x").latitude)
