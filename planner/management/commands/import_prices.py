import hashlib
import json
from pathlib import Path
import uuid
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from planner.domain.errors import PlanningError
from planner.domain.prices import normalize, read_prices
from planner.models import DatasetRevision, Station


class Command(BaseCommand):
    help = "Atomically import the supplied prices; deduplicate OPIS IDs and exclude non-US records."

    def add_arguments(self, parser):
        parser.add_argument("path", nargs="?", default=str(settings.BASE_DIR / "data/fuel-prices-for-be-assessment.csv"))

    def handle(self, *args, **options):
        path = Path(options["path"])
        try:
            records, report = read_prices(path)
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
        except (OSError, PlanningError) as exc:
            raise CommandError(str(exc)) from exc
        if not records:
            raise CommandError("No usable US stations; refusing to erase the existing dataset.")
        with transaction.atomic():
            existing = Station.objects.in_bulk()
            objects = []
            for r in records:
                old = existing.get(r.opis_id)
                same = old and (normalize(old.address), normalize(old.city), old.state) == (normalize(r.address), normalize(r.city), r.state)
                objects.append(Station(
                    opis_id=r.opis_id, name=r.name, address=r.address, city=r.city, state=r.state,
                    price=r.price, min_price=r.min_price, max_price=r.max_price, source_rows=r.source_rows,
                    latitude=old.latitude if same else None, longitude=old.longitude if same else None,
                    coordinate_source=old.coordinate_source if same else "",
                    coordinate_method=old.coordinate_method if same else "",
                    geocoded_at=old.geocoded_at if same else None,
                ))
            Station.objects.bulk_create(objects, batch_size=300, update_conflicts=True,
                unique_fields=["opis_id"], update_fields=["name", "address", "city", "state", "price", "min_price",
                    "max_price", "source_rows", "latitude", "longitude", "coordinate_source", "coordinate_method", "geocoded_at"])
            Station.objects.exclude(opis_id__in=[r.opis_id for r in records]).delete()
            DatasetRevision.objects.update_or_create(pk=1, defaults={"revision": uuid.uuid4(), "import_report": report, "source_sha256": digest})
        report["source_sha256"] = digest
        self.stdout.write(json.dumps(report, indent=2))
