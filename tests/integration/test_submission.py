import json
from io import StringIO
from pathlib import Path
import tempfile
from unittest.mock import patch
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import OperationalError
from django.test import TestCase, override_settings
from planner.models import City, DatasetRevision, Station
from planner.services import station_snapshot
from tests.integration.test_api import FakeOSRM, road
from tests.core.helpers import offer


@override_settings(DEBUG=True,ALLOWED_HOSTS=["testserver"])
class SubmissionTests(TestCase):
    def setUp(self):
        station_snapshot.cache_clear()
        self.addCleanup(station_snapshot.cache_clear)

    def test_liveness_does_not_require_database(self):
        with patch("planner.readiness.dataset_status",side_effect=OperationalError("offline")):
            self.assertEqual(self.client.get("/health/").status_code,200)
            response=self.client.get("/ready/")
            self.assertEqual(response.status_code,503)
            self.assertIn("database",response.json()["missing"])

    def test_readiness_rejects_missing_data(self):
        with tempfile.TemporaryDirectory() as directory, override_settings(BOUNDARY_FILE=Path(directory)/"missing.json"):
            response=self.client.get("/ready/")
        self.assertEqual(response.status_code,503)
        self.assertFalse(response.json()["ready"])
        self.assertIn("station_coordinates",response.json()["missing"])
        self.assertIn("geography",response.json()["missing"])

    def test_readiness_accepts_prerequisites_but_disclaims_national_coverage(self):
        DatasetRevision.objects.create(pk=1)
        Station.objects.create(opis_id="x",name="test",address="fixture",city="test",state="TX",
                               price=3,min_price=3,max_price=3,latitude=36,longitude=-100)
        City.objects.create(geonames_id=1,name="test",name_key="test",state="TX",latitude=36,longitude=-100)
        with patch("planner.readiness.validate_geography",return_value=[]):
            response=self.client.get("/ready/")
        self.assertEqual(response.status_code,200)
        self.assertEqual(response.json()["data_mode"],"real-data")
        self.assertIn("does not guarantee",response.json()["scope"])

    def test_seed_demo_forbidden_in_normal_settings(self):
        with self.assertRaises(CommandError):
            call_command("seed_demo",stdout=StringIO())

    @override_settings(DEMO_MODE=True)
    def test_demo_seeding_cannot_erase_real_dataset(self):
        DatasetRevision.objects.create(pk=1)
        Station.objects.create(opis_id="real",name="test",address="test",city="test",state="TX",price=3,min_price=3,max_price=3)
        with self.assertRaises(CommandError):
            call_command("seed_demo",stdout=StringIO())
        self.assertTrue(Station.objects.filter(pk="real").exists())

    @override_settings(DEMO_MODE=True)
    def test_real_preparation_forbidden_in_demo_mode(self):
        with self.assertRaises(CommandError):
            call_command("prepare_assessment",stdout=StringIO())

    def test_unroutable_station_recovers_through_actual_drf_endpoint(self):
        from planner.domain.errors import PlanningError
        candidates=[offer(400,3,"good"),offer(450,2,"bad")]
        DatasetRevision.objects.create(pk=1)
        for o in candidates:
            s=o.station
            Station.objects.create(opis_id=s.id,name=s.name,address=s.address,city=s.city,state=s.state,
                price=s.price,min_price=s.price,max_price=s.price,latitude=s.latitude,longitude=s.longitude)
        router=FakeOSRM([road(900),PlanningError("no_road_route","NoSegment"),road(400,500)])
        request={"start":{"latitude":36,"longitude":-100},"finish":{"latitude":36,"longitude":-90},
                 "initial_fuel_price_usd_per_gallon":"3.50"}
        with patch("planner.locations.state_for_coordinate",return_value="TX"), patch("planner.domain.planning.candidates_on_route",return_value=candidates), patch("planner.services.OSRMClient",return_value=router):
            response=self.client.post("/api/v1/routes/",json.dumps(request),content_type="application/json")
        self.assertEqual(response.status_code,201,response.content)
        result=response.json()
        self.assertEqual(result["fuel"]["total_money_spent_usd"],"120.00")
        self.assertEqual(result["metrics"]["routing_network_calls"],3)
        self.assertTrue(result["optimization"]["repair_used"])
        self.assertFalse(result["optimization"]["conservative_repair_used"])
        self.assertEqual(result["optimization"]["repair_reason"],"no_road_route")


    def test_actual_road_gap_widens_allowed_corridor_through_drf(self):
        from dataclasses import replace
        candidates = [replace(offer(499, 2, "edge"), offset_miles=1),
                      replace(offer(400, 3, "wider"), offset_miles=5)]
        DatasetRevision.objects.create(pk=1)
        for o in candidates:
            s = o.station
            Station.objects.create(opis_id=s.id, name=s.name, address=s.address, city=s.city,
                state=s.state, price=s.price, min_price=s.price, max_price=s.price,
                latitude=s.latitude, longitude=s.longitude)
        router = FakeOSRM([road(900), road(501, 401), road(405, 100, 400)])
        payload = {"start": {"latitude": 36, "longitude": -100},
                   "finish": {"latitude": 36, "longitude": -90},
                   "corridor_miles": 3, "max_corridor_miles": 10}
        with patch("planner.locations.state_for_coordinate", return_value="TX"), \
             patch("planner.domain.planning.candidates_on_route", return_value=candidates), \
             patch("planner.services.OSRMClient", return_value=router):
            response = self.client.post("/api/v1/routes/", json.dumps(payload),
                                        content_type="application/json")
        self.assertEqual(response.status_code, 201, response.content)
        result = response.json()
        self.assertEqual(result["fuel"]["total_money_spent_usd"], "81.50")
        self.assertEqual(result["metrics"]["routing_network_calls"], 3)
        self.assertTrue(result["optimization"]["corridor_expanded"])
        self.assertTrue(result["optimization"]["conservative_repair_used"])
        self.assertEqual(result["optimization"]["effective_corridor_miles"], 10)
