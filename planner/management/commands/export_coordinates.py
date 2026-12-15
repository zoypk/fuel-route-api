"""Portable coordinate artifact and coverage evidence from the actual database."""
import csv
import hashlib
import json
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from planner.domain.coverage import coverage_report
from planner.models import Station
from planner.services import dataset_status


class Command(BaseCommand):
    help = "Export actual station coordinates/provenance and an auditable coverage report."

    def add_arguments(self, parser):
        parser.add_argument("--output", type=Path, required=True)
        parser.add_argument("--min-coverage", type=float, default=90)
        parser.add_argument("--enforce", action="store_true", help="Fail when the explicit coverage policy is not met.")

    def handle(self, *args, **options):
        rows = [{"opis_id": s.opis_id, "state": s.state, "latitude": s.latitude, "longitude": s.longitude,
                 "source": s.coordinate_source, "method": s.coordinate_method,
                 "geocoded_at": s.geocoded_at.isoformat() if s.geocoded_at else ""}
                for s in Station.objects.order_by("opis_id")]
        report = coverage_report(rows, minimum_percent=options["min_coverage"])
        output = options["output"]
        output.mkdir(parents=True, exist_ok=True)
        fields = ["opis_id", "latitude", "longitude", "source", "method", "geocoded_at", "state"]
        path = output / "coordinates.csv"
        with path.open("w", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=fields)
            writer.writeheader()
            for row in rows:
                if row["latitude"] is not None:
                    writer.writerow(row)
        report.update(exported_at=timezone.now().isoformat(), dataset=dataset_status(),
                      coordinates_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                      attribution="OSM-derived rows: © OpenStreetMap contributors, ODbL 1.0. Operator-source rows retain their source URLs.")
        (output / "coverage.json").write_text(json.dumps(report, indent=2) + "\n")
        self.stdout.write(json.dumps(report, indent=2))
        if options["enforce"] and report["status"] != "passed":
            raise CommandError("Coverage policy failed. Review coverage.json and unresolved stations; do not claim nationwide readiness.")
