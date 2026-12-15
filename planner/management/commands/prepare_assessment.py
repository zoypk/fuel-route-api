"""Reproducible real-data initialization; does not silently substitute demo data."""
from pathlib import Path
from django.conf import settings
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from planner.domain.errors import PlanningError
from planner.infrastructure.geography import validate_geography
from planner.models import City


class Command(BaseCommand):
    help = "Prepare official geography, original prices and bundled sourced station coordinates."

    def add_arguments(self, parser):
        parser.add_argument("--cities-zip")
        parser.add_argument("--boundaries-zip")
        parser.add_argument("--report", type=Path, default=Path("var/assessment-data-report.json"))

    def handle(self, *args, **options):
        if getattr(settings, "DEMO_MODE", False):
            raise CommandError("Real-data preparation is forbidden in synthetic demo mode.")
        geography_ready = False
        try:
            validate_geography(settings.BOUNDARY_FILE)
            geography_ready = City.objects.exists()
        except PlanningError:
            pass
        if not geography_ready or options["cities_zip"] or options["boundaries_zip"]:
            call_command("bootstrap_geography", cities_zip=options["cities_zip"],
                         boundaries_zip=options["boundaries_zip"], stdout=self.stdout)
        call_command("import_prices", stdout=self.stdout)
        data_path = settings.BASE_DIR / "data/assessment"
        call_command("import_coordinates", str(data_path / "coordinates.csv"), stdout=self.stdout)
        matched = data_path / "matched-coordinates.csv"
        if matched.is_file():
            call_command("import_coordinates", str(matched), stdout=self.stdout)
        call_command("data_report", output=options["report"], stdout=self.stdout)
        self.stdout.write("Prepared the real-data station snapshot. See the report for coordinate coverage.")
