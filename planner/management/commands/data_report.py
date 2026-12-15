import json
from pathlib import Path
from django.core.management.base import BaseCommand
from django.db.models import Count
from planner.models import Station
from planner.readiness import readiness_report


class Command(BaseCommand):
    help = "Report readiness, coordinate coverage and provenance without calling a provider."

    def add_arguments(self, parser):
        parser.add_argument("--output", type=Path)

    def handle(self, *args, **options):
        report = readiness_report()
        if report["checks"]["database"]:
            report["located_by_state"] = list(Station.objects.filter(latitude__isnull=False)
                .values("state").annotate(count=Count("opis_id")).order_by("state"))
            report["coordinate_methods"] = list(Station.objects.filter(latitude__isnull=False)
                .values("coordinate_method").annotate(count=Count("opis_id")))
        text = json.dumps(report, indent=2)
        if options["output"]:
            options["output"].parent.mkdir(parents=True, exist_ok=True)
            options["output"].write_text(text + "\n")
        self.stdout.write(text)
