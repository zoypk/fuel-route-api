"""Explicit, resumable, offline enrichment. Never called by a route endpoint."""
import csv
import hashlib
import json
from pathlib import Path
import uuid

import httpx
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from planner.domain.enrichment import match_station, parse_overpass
from planner.domain.errors import PlanningError
from planner.domain.prices import US_STATES, normalize
from planner.infrastructure.cache import RateGate
from planner.infrastructure.geography import state_for_coordinate, validate_geography
from planner.models import City, DatasetRevision, Station


class Command(BaseCommand):
    help = "Resume conservative state-by-state OSM matching; export failures and unresolved records."

    def add_arguments(self, parser):
        parser.add_argument("--states", nargs="+", required=True, help="Two-letter states, or all.")
        parser.add_argument("--download", action="store_true", help="Permit missing state extracts to be downloaded.")
        parser.add_argument("--osm-dir", default=str(settings.DATA_DIR / "osm"))
        parser.add_argument("--overpass-url", default="https://overpass-api.de/api/interpreter")
        parser.add_argument("--unresolved", default=str(settings.DATA_DIR / "unresolved-stations.csv"))
        parser.add_argument("--report", default=str(settings.DATA_DIR / "enrichment-report.json"))
        parser.add_argument("--strict", action="store_true", help="Return nonzero after saving reports if any state failed.")

    def handle(self, *args, **options):
        states = (sorted(Station.objects.values_list("state", flat=True).distinct())
                  if options["states"] == ["all"] else sorted({s.upper() for s in options["states"]}))
        if not states or not set(states) <= US_STATES:
            raise CommandError("Import prices first and specify valid US state codes.")
        try:
            validate_geography(settings.BOUNDARY_FILE)
        except PlanningError as exc:
            raise CommandError("Install real US geography before enrichment.") from exc
        directory = Path(options["osm_dir"])
        directory.mkdir(parents=True, exist_ok=True)
        gate = RateGate(settings.DATA_DIR / "http-cache", "overpass", 5.0)
        report = {"started_at": timezone.now().isoformat(), "states": [], "added_locations": 0,
                  "matching_policy": "Unique brand/store or exact street/city/identity or exact independent name/city; state polygon checked.",
                  "approximate_matches_imported": 0, "network_downloads_attempted": 0,
                  "attribution": "© OpenStreetMap contributors, ODbL 1.0; https://www.openstreetmap.org/copyright"}
        for state in states:
            row = {"state": state, "status": "failed", "matched": 0}
            try:
                path = directory / f"{state}.json"
                row["cached_extract"] = path.exists()
                if not path.exists():
                    if not options["download"]:
                        raise CommandError(f"Missing {path.name}; supply it or explicitly enable --download.")
                    query = f'[out:json][timeout:180][maxsize:268435456];area["ISO3166-2"="US-{state}"]["admin_level"="4"]->.s;nwr["amenity"="fuel"](area.s);out center tags;'
                    self.stdout.write(f"Downloading a single cached fuel extract: {state}")
                    report["network_downloads_attempted"] += 1

                    def fetch():
                        with httpx.Client(timeout=210, headers={"User-Agent": settings.APP_USER_AGENT}) as client:
                            with client.stream("POST", options["overpass_url"], data={"data": query}) as response:
                                response.raise_for_status()
                                chunks, size = [], 0
                                for chunk in response.iter_bytes():
                                    size += len(chunk)
                                    if size > 100_000_000:
                                        raise CommandError("Extract exceeds 100 MB; supply a local extract.")
                                    chunks.append(chunk)
                                return b"".join(chunks)
                    raw = gate.run(fetch)
                    parse_overpass(json.loads(raw))  # Never cache timed-out partial extracts.
                    temporary = path.with_suffix(".tmp")
                    temporary.write_bytes(raw)
                    temporary.replace(path)
                raw = path.read_bytes()
                pois = parse_overpass(json.loads(raw))
                row.update(extract_sha256=hashlib.sha256(raw).hexdigest(), fuel_pois=len(pois),
                           osm_snapshot=json.loads(raw).get("osm3s", {}).get("timestamp_osm_base"))
                # One city query per state; ambiguous city names cannot become centroids.
                city_centers = {}
                for city in City.objects.filter(state=state):
                    city_centers.setdefault(city.name_key, []).append((city.latitude, city.longitude))
                updates = []
                methods = {}
                for station in Station.objects.filter(state=state, latitude__isnull=True):
                    centers = city_centers.get(normalize(station.city), [])
                    center = centers[0] if len(centers) == 1 else None
                    match = match_station(station.name, station.city, pois, center, address=station.address)
                    if not match:
                        continue
                    poi, method = match
                    try:
                        if state_for_coordinate(poi.latitude, poi.longitude, settings.BOUNDARY_FILE) != state:
                            continue
                    except PlanningError:
                        continue
                    station.latitude, station.longitude = poi.latitude, poi.longitude
                    station.coordinate_source, station.coordinate_method = poi.source, method
                    station.geocoded_at = timezone.now()
                    updates.append(station)
                    methods[method] = methods.get(method, 0) + 1
                with transaction.atomic():
                    Station.objects.bulk_update(updates, ["latitude", "longitude", "coordinate_source", "coordinate_method", "geocoded_at"], batch_size=300)
                    if updates:
                        DatasetRevision.objects.update_or_create(pk=1, defaults={"revision": uuid.uuid4()})
                row.update(status="completed", matched=len(updates), methods=methods)
                report["added_locations"] += len(updates)
                self.stdout.write(f"{state}: {len(updates)} additional identities matched.")
            except (OSError, ValueError, KeyError, TypeError, httpx.HTTPError, PlanningError, CommandError) as exc:
                row["error"] = str(exc)
                self.stderr.write(f"{state}: incomplete; continuing to other states. {exc}")
            report["states"].append(row)
            self._save_report(options["report"], report)  # Resume evidence survives interruption.
        output = Path(options["unresolved"])
        output.parent.mkdir(parents=True, exist_ok=True)
        with output.open("w", newline="") as handle:
            fields = ["opis_id", "name", "address", "city", "state", "latitude", "longitude", "source"]
            writer = csv.DictWriter(handle, fieldnames=fields)
            writer.writeheader()
            for station in Station.objects.filter(latitude__isnull=True).order_by("opis_id"):
                writer.writerow({key: getattr(station, key) for key in fields[:5]})
        failures = [s["state"] for s in report["states"] if s["status"] != "completed"]
        report.update(status="partial" if failures else "completed", failed_states=failures,
                      finished_at=timezone.now().isoformat(), unresolved_file=str(output))
        self._save_report(options["report"], report)
        self.stdout.write(f"Added {report['added_locations']} locations; {len(failures)} incomplete states. No guessed coordinates imported.")
        if failures and options["strict"]:
            raise CommandError("Incomplete state extracts: " + ", ".join(failures))

    @staticmethod
    def _save_report(path, report):
        output = Path(path)
        output.parent.mkdir(parents=True, exist_ok=True)
        temporary = output.with_suffix(".tmp")
        temporary.write_text(json.dumps(report, indent=2) + "\n")
        temporary.replace(output)
