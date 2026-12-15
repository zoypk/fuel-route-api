import csv
import hashlib
from io import BytesIO, TextIOWrapper
import json
from pathlib import Path
from zipfile import ZipFile, BadZipFile
import shapefile
from pyproj import CRS, Transformer
from shapely.geometry import mapping, shape
from shapely.ops import transform
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from planner.domain.errors import PlanningError
from planner.domain.prices import US_STATES, normalize
from planner.infrastructure.downloads import download_cached
from planner.models import City

CITY_URL = "https://download.geonames.org/export/dump/cities500.zip"
BOUNDARY_URL = "https://www2.census.gov/geo/tiger/GENZ2025/shp/cb_2025_us_state_500k.zip"


class Command(BaseCommand):
    help = "Install offline US city lookup and Census state polygons; subsequent requests make zero geocoding calls."

    def add_arguments(self, parser):
        parser.add_argument("--cities-zip", help="Use an already downloaded GeoNames cities500 ZIP.")
        parser.add_argument("--boundaries-zip", help="Use a Census 500k US state shapefile ZIP.")
        parser.add_argument("--refresh", action="store_true")

    def handle(self, *args, **options):
        downloads = settings.DATA_DIR / "downloads"
        try:
            cities_path = Path(options["cities_zip"]) if options["cities_zip"] else download_cached(CITY_URL, downloads / "cities500.zip", settings.APP_USER_AGENT, refresh=options["refresh"])
            boundary_path = Path(options["boundaries_zip"]) if options["boundaries_zip"] else download_cached(BOUNDARY_URL, downloads / "us-states.zip", settings.APP_USER_AGENT, refresh=options["refresh"])
            objects = []
            with ZipFile(cities_path) as z:
                with z.open("cities500.txt") as raw:
                    for row in csv.reader(TextIOWrapper(raw, encoding="utf-8"), delimiter="\t"):
                        if len(row) != 19 or row[8] != "US" or row[10] not in US_STATES or row[7] == "PPLX":
                            continue
                        objects.append(City(geonames_id=int(row[0]), name=row[1], name_key=normalize(row[1]),
                            state=row[10], latitude=float(row[4]), longitude=float(row[5]), population=int(row[14])))
            if not objects:
                raise CommandError("No US cities found in GeoNames ZIP.")
            with ZipFile(boundary_path) as z:
                def member(extension):
                    names = [n for n in z.namelist() if n.endswith(extension)]
                    if len(names) != 1:
                        raise CommandError(f"Expected one {extension} file in the boundary ZIP.")
                    return z.read(names[0])
                reader = shapefile.Reader(shp=BytesIO(member(".shp")), shx=BytesIO(member(".shx")), dbf=BytesIO(member(".dbf")))
                crs = CRS.from_wkt(member(".prj").decode())
                transformer = Transformer.from_crs(crs, "EPSG:4326", always_xy=True)
                features = []
                for record in reader.iterShapeRecords():
                    properties = record.record.as_dict()
                    if properties["STUSPS"] in US_STATES:
                        geometry = transform(transformer.transform, shape(record.shape.__geo_interface__))
                        features.append({"type": "Feature", "properties": {"STUSPS": properties["STUSPS"], "NAME": properties["NAME"]}, "geometry": mapping(geometry)})
            if {f["properties"]["STUSPS"] for f in features} != US_STATES:
                raise CommandError("Boundary input must include all 50 states and DC.")
            settings.BOUNDARY_FILE.parent.mkdir(parents=True, exist_ok=True)
            temporary = settings.BOUNDARY_FILE.with_suffix(".tmp")
            temporary.write_text(json.dumps({"type": "FeatureCollection", "features": features}, separators=(",", ":")))
            with transaction.atomic():
                City.objects.all().delete()
                City.objects.bulk_create(objects, batch_size=1000)
            temporary.replace(settings.BOUNDARY_FILE)
            provenance = {
                "cities": {"url": CITY_URL, "sha256": hashlib.sha256(cities_path.read_bytes()).hexdigest()},
                "boundaries": {"url": BOUNDARY_URL, "sha256": hashlib.sha256(boundary_path.read_bytes()).hexdigest()},
            }
            (settings.DATA_DIR / "geography-provenance.json").write_text(json.dumps(provenance, indent=2))
            self.stdout.write(f"Installed {len(objects)} cities and {len(features)} US state/DC polygons.")
        except (OSError, ValueError, KeyError, BadZipFile, PlanningError, shapefile.ShapefileException) as exc:
            raise CommandError(str(exc)) from exc
