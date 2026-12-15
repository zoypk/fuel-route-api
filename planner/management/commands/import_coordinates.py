import csv
import math
from pathlib import Path
import uuid
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from planner.domain.errors import PlanningError
from planner.infrastructure.geography import state_for_coordinate
from planner.models import DatasetRevision, Station


class Command(BaseCommand):
    help = "Import externally verified station coordinates with provenance; no city-centroid substitution."

    def add_arguments(self, parser):
        parser.add_argument("path")
        parser.add_argument("--replace", action="store_true", help="Replace existing coordinates for matching OPIS IDs.")

    def handle(self, *args, **options):
        try:
            with Path(options["path"]).open(newline="", encoding="utf-8-sig") as f:
                reader = csv.DictReader(f)
                if not {"opis_id", "latitude", "longitude", "source"} <= set(reader.fieldnames or []):
                    raise CommandError("Expected opis_id,latitude,longitude,source columns.")
                rows = list(reader)
            records = Station.objects.in_bulk()
            updates, seen = [], set()
            for number, row in enumerate(rows, 2):
                station_id = row["opis_id"].strip()
                if station_id in seen or station_id not in records:
                    raise CommandError(f"Unknown or duplicate OPIS ID on line {number}.")
                seen.add(station_id)
                s = records[station_id]
                lat, lon = float(row["latitude"]), float(row["longitude"])
                source = row["source"].strip()
                if not math.isfinite(lat) or not math.isfinite(lon) or not -90 <= lat <= 90 or not -180 <= lon <= 180 or not source or len(source) > 500:
                    raise CommandError(f"Invalid coordinates/source on line {number}.")
                state = state_for_coordinate(lat, lon, settings.BOUNDARY_FILE)
                if state != s.state:
                    raise CommandError(f"Coordinates for {station_id} are in {state}, not {s.state}.")
                if s.latitude is not None and not options["replace"]:
                    continue
                s.latitude, s.longitude = lat, lon
                method = (row.get("method") or "").strip() or "external_coordinate_csv"
                if len(method) > 100:
                    raise CommandError(f"Coordinate method too long on line {number}.")
                recorded = (row.get("geocoded_at") or "").strip()
                recorded_at = parse_datetime(recorded) if recorded else timezone.now()
                if recorded_at is None or timezone.is_naive(recorded_at):
                    raise CommandError(f"Expected an aware ISO timestamp on line {number}.")
                s.coordinate_source, s.coordinate_method = source, method
                s.geocoded_at = recorded_at
                updates.append(s)
            with transaction.atomic():
                Station.objects.bulk_update(updates, ["latitude", "longitude", "coordinate_source", "coordinate_method", "geocoded_at"], batch_size=300)
                DatasetRevision.objects.update_or_create(pk=1, defaults={"revision": uuid.uuid4()})
            self.stdout.write(f"Imported {len(updates)} coordinate records; skipped {len(rows)-len(updates)} existing records.")
        except (OSError, ValueError, KeyError, PlanningError) as exc:
            raise CommandError(str(exc)) from exc
