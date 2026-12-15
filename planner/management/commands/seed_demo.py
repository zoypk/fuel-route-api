import json
from django.conf import settings
from django.core.cache import caches
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from planner.demo.fixture import STATIONS, synthetic_boundaries
from planner.domain.prices import normalize
from planner.models import City, DatasetRevision, SavedPlan, Station
from planner.services import station_snapshot


class Command(BaseCommand):
    help = "Install an isolated SYNTHETIC fixture; requires config.demo_settings."

    def handle(self, *args, **options):
        if not getattr(settings, "DEMO_MODE", False):
            raise CommandError("Use --settings=config.demo_settings; synthetic records are forbidden in real-data mode.")
        revision = DatasetRevision.objects.filter(pk=1).first()
        if Station.objects.exists() and (not revision or not revision.import_report.get("synthetic")):
            raise CommandError("Refusing to replace a non-demo database.")
        with transaction.atomic():
            SavedPlan.objects.all().delete()
            Station.objects.all().delete()
            City.objects.all().delete()
            for row in STATIONS:
                Station.objects.create(**row, address="Invented fixture address", city="Demo", state="TX",
                    min_price=row["price"], max_price=row["price"], coordinate_method="synthetic_fixture",
                    coordinate_source="SYNTHETIC: planner/demo/fixture.py; NOT real coordinates")
            for identity, name, lon in [(1, "Demo Origin", -100), (2, "Demo Destination", -90)]:
                City.objects.create(geonames_id=identity, name=name, name_key=normalize(name),
                                    state="TX", latitude=36, longitude=lon)
            DatasetRevision.objects.update_or_create(pk=1, defaults={"import_report": {"synthetic": True}})
        settings.BOUNDARY_FILE.write_text(json.dumps(synthetic_boundaries()))
        caches["routes"].clear()
        station_snapshot.cache_clear()
        self.stdout.write("Installed SYNTHETIC demo only. Expected purchases $140; consumption cost $315 at $3.50 starting price.")
