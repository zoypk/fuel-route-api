"""Django/SQLite integration tests. Upstream HTTP is mocked; no public API quota is used."""
from datetime import timedelta
from decimal import Decimal as D
import gzip
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from django.test import TestCase, override_settings
from django.utils import timezone
from planner.domain.errors import PlanningError
from planner.domain.types import Offer, RoadRoute, Station as DomainStation
from planner.infrastructure.estimated_prices import read_estimated_stations
from planner.models import City, DatasetRevision, SavedPlan, Station
from planner.services import station_snapshot
from scripts.acceptance_ledger import validate_result


def road(*legs):
    values = tuple(float(D(str(d))*D("1609.344")) for d in legs)
    return RoadRoute(((-100, 36), (-90, 36)), sum(values), 20000, values)


class FakeOSRM:
    def __init__(self, routes):
        self.routes = routes
        self.requests = []
        self.network_calls = 0
        self.cache_hits = 0
    def route(self, points):
        self.requests.append(points)
        self.network_calls += 1
        if self.network_calls > len(self.routes):
            raise AssertionError("Unexpected routing call")
        value = self.routes[self.network_calls-1]
        if isinstance(value, Exception):
            raise value
        return value
    def close(self):
        pass


@override_settings(DEBUG=True, ALLOWED_HOSTS=["testserver"])
class RouteAPITests(TestCase):
    def setUp(self):
        station_snapshot.cache_clear()
        DatasetRevision.objects.create(pk=1)
        self.offers = []
        for identity, miles, price, lon in [("s1", 400, "3", -97), ("s2", 700, "2", -94)]:
            Station.objects.create(opis_id=identity, name=f"Test station {identity}", address="Synthetic test address",
                city="Test City", state="TX", price=D(price), min_price=D(price), max_price=D(price),
                latitude=36, longitude=lon, coordinate_source="synthetic-test-fixture")
            self.offers.append(Offer(DomainStation(identity, f"Test station {identity}", "Synthetic test address",
                "Test City", "TX", D(price), 36, lon, "synthetic-test-fixture"), D(miles)))
        City.objects.create(geonames_id=1, name="Origin", name_key="origin", state="TX", latitude=36, longitude=-100)
        City.objects.create(geonames_id=2, name="Destination", name_key="destination", state="TX", latitude=36, longitude=-90)
        self.payload = {"start": {"latitude": 36, "longitude": -100}, "finish": {"latitude": 36, "longitude": -90}}
        self.geo = patch("planner.locations.state_for_coordinate", return_value="TX")
        self.geo.start(); self.addCleanup(self.geo.stop)
        self.candidates = patch("planner.domain.planning.candidates_on_route", return_value=self.offers)
        self.candidates.start(); self.addCleanup(self.candidates.stop)

    def post(self, payload=None, routes=None):
        router = FakeOSRM(routes or [road(1100), road(400, 300, 400)])
        with patch("planner.services.OSRMClient", return_value=router):
            response = self.client.post("/api/v1/routes/", json.dumps(payload if payload is not None else self.payload), content_type="application/json")
        return response, router

    def test_creates_persisted_map_and_exact_cost(self):
        with patch("planner.services.read_estimated_stations") as estimates:
            response, router = self.post()
        estimates.assert_not_called()
        self.assertEqual(response.status_code, 201, response.content)
        result = response.json()
        self.assertEqual(result["fuel"]["total_money_spent_usd"], "140.00")
        self.assertIsNone(result["fuel"]["total_fuel_consumption_cost_usd"])
        self.assertEqual(result["metrics"]["routing_network_calls"], 2)
        self.assertEqual(len(result["fuel_stops"]), 2)
        self.assertTrue(result["route"]["fuel_feasibility_verified"])
        self.assertEqual(SavedPlan.objects.count(), 1)
        self.assertEqual(self.client.get(result["map_url"]).status_code, 200)
        self.assertEqual(self.client.get(result["result_url"]).json()["id"], result["id"])

    def test_saved_route_json_and_map_negotiate_gzip(self):
        response, _ = self.post()
        route = response.json()
        for url in (route["result_url"], route["map_url"]):
            with self.subTest(url=url):
                plain = self.client.get(url)
                compressed = self.client.get(url, headers={"accept-encoding": "gzip"})
                self.assertEqual(plain.status_code, 200)
                self.assertEqual(compressed.status_code, 200)
                self.assertNotIn("Content-Encoding", plain)
                self.assertEqual(compressed["Content-Encoding"], "gzip")
                self.assertEqual(gzip.decompress(compressed.content), plain.content)
                self.assertLess(len(compressed.content), len(plain.content))
                self.assertIn("accept-encoding", compressed["Vary"].lower())
                self.assertEqual(compressed["Cache-Control"], "no-store")
                for accepted in ("gzip;q=0", "br, gzip;q=0.000, *;q=1", "br"):
                    refused = self.client.get(url, headers={"accept-encoding": accepted})
                    self.assertNotIn("Content-Encoding", refused)
                    self.assertEqual(refused.content, plain.content)
                    self.assertIn("accept-encoding", refused["Vary"].lower())
        health = self.client.get("/health/", headers={"accept-encoding": "gzip"})
        self.assertEqual(health.status_code, 200)
        self.assertNotIn("Content-Encoding", health)

    def test_mixed_route_discloses_estimates_and_uses_two_routing_calls(self):
        with TemporaryDirectory() as tmp:
            base = Path(tmp)
            stations = base / "data/assessment/fallback-stations.csv"
            stations.parent.mkdir(parents=True)
            stations.write_text(
                "station_id,name,address,city,state,latitude,longitude,source,price_usd_per_gallon,price_source,price_date\n"
                "fallback:test,Station name,,Test City,TX,36,-93,https://example.com/station,"
                "4,https://www.eia.gov/petroleum/gasdiesel/,2026-12-07\n", encoding="utf-8")
            estimated_offer = Offer(read_estimated_stations(stations)[0], D(800))
            with (override_settings(BASE_DIR=base),
                  patch("planner.domain.planning.candidates_on_route", side_effect=[self.offers[:1], [estimated_offer]])):
                response, _ = self.post(routes=[road(1100), road(400, 400, 300)])
        self.assertEqual(response.status_code, 201, response.content)
        result = response.json()
        first, estimated = result["fuel_stops"]
        self.assertFalse(first["price_estimated"])
        self.assertTrue(estimated["price_estimated"])
        self.assertIsNone(estimated["opis_id"])
        self.assertEqual(estimated["station_id"], "fallback:test")
        self.assertEqual(estimated["price_date"], "2026-12-07")
        self.assertTrue(result["fuel"]["includes_estimated_prices"])
        self.assertEqual(result["fuel"]["total_money_spent_usd"], "200.00")
        self.assertEqual(result["metrics"]["routing_network_calls"], 2)
        self.assertTrue(validate_result(result, allow_synthetic=True)["includes_estimated_prices"])
        self.assertContains(self.client.get(result["map_url"]), 'id="spending-label"')

    def test_cost_of_all_consumed_fuel_when_initial_price_supplied(self):
        response, _ = self.post({**self.payload, "initial_fuel_price_usd_per_gallon": "3.50"})
        result = response.json()
        self.assertEqual(result["fuel"]["initial_fuel_consumed_cost_usd"], "175.00")
        self.assertEqual(result["fuel"]["total_fuel_consumption_cost_usd"], "315.00")

    def test_city_inputs_use_local_gazetteer(self):
        response, _ = self.post({"start": "Origin, TX", "finish": "Destination, TX"})
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()["metrics"]["geocoding_network_calls"], 0)

    def test_new_york_alias_resolves_to_geonames_city(self):
        City.objects.create(geonames_id=5128581, name="New York City", name_key="new york city",
                            state="NY", latitude=40.71427, longitude=-74.00597)
        response, _ = self.post({"start": "New York, NY", "finish": "Destination, TX"}, routes=[road(100)])
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(response.json()["start"]["label"], "New York City, NY")
        self.assertEqual(response.json()["metrics"]["geocoding_network_calls"], 0)

    def test_ambiguous_city_rejected(self):
        City.objects.create(geonames_id=3, name="Origin", name_key="origin", state="TX", latitude=35, longitude=-100)
        response, router = self.post({"start": "Origin, TX", "finish": "Destination, TX"})
        self.assertEqual(response.json()["error"]["code"], "ambiguous_location")
        self.assertFalse(router.requests)

    def test_short_trip_has_no_purchase(self):
        response, router = self.post(routes=[road(100)])
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()["fuel"]["total_money_spent_usd"], "0.00")
        self.assertEqual(len(router.requests), 1)

    def test_same_location_zero_calls(self):
        response, router = self.post({"start": self.payload["start"], "finish": self.payload["start"]})
        self.assertEqual(response.status_code, 201)
        self.assertFalse(router.requests)

    def test_missing_location_and_unknown_fields(self):
        for payload in [{"start": "Origin, TX"}, {**self.payload, "maximum_range": 10000}]:
            with self.subTest(payload=payload):
                response, router = self.post(payload)
                self.assertEqual(response.status_code, 400)
                self.assertFalse(router.requests)

    def test_bad_numbers_rejected_before_network(self):
        for value in [True, -1, 51, "NaN", "Infinity", {}, []]:
            with self.subTest(value=value):
                response, router = self.post({**self.payload, "initial_fuel_gallons": value})
                self.assertEqual(response.status_code, 400)
                self.assertFalse(router.requests)

    def test_outside_usa_rejected(self):
        with patch("planner.locations.state_for_coordinate", side_effect=PlanningError("outside_usa", "Not US land.", 400)):
            response, router = self.post()
        self.assertEqual(response.status_code, 400)
        self.assertFalse(router.requests)

    def test_out_of_range_coordinates(self):
        response, _ = self.post({**self.payload, "start": {"latitude": 91, "longitude": -100}})
        self.assertEqual(response.status_code, 400)

    def test_bad_json(self):
        for data in ['{"start":', '{"x":NaN}', 'null', '[]']:
            response = self.client.post("/api/v1/routes/", data, content_type="application/json")
            self.assertEqual(response.status_code, 400)

    def test_media_type_and_method(self):
        self.assertEqual(self.client.post("/api/v1/routes/", "hello", content_type="text/plain").status_code, 415)
        self.assertEqual(self.client.get("/api/v1/routes/").status_code, 405)

    def test_oversized_body(self):
        response = self.client.post("/api/v1/routes/", json.dumps({"x": "a" * 20000}), content_type="application/json")
        self.assertEqual(response.status_code, 413)

    def test_provider_timeout_is_504(self):
        response, router = self.post(routes=[PlanningError("routing_timeout", "Provider timeout.", 504)])
        self.assertEqual(response.status_code, 504)
        self.assertEqual(response.json()["error"]["details"]["routing_network_calls"], 1)
        self.assertEqual(SavedPlan.objects.count(), 0)

    def test_expired_maps_and_json_return_404(self):
        response, _ = self.post()
        result = response.json()
        SavedPlan.objects.update(expires_at=timezone.now()-timedelta(seconds=1))
        self.assertEqual(self.client.get(result["map_url"]).status_code, 404)
        self.assertEqual(self.client.get(result["result_url"]).status_code, 404)

    def test_labels_are_safely_embedded_in_map(self):
        attack = '</script><img src=x onerror="alert(1)">'
        response, _ = self.post({**self.payload, "start": {**self.payload["start"], "label": attack}})
        self.assertEqual(response.status_code, 201)
        html = self.client.get(response.json()["map_url"]).content.decode()
        self.assertNotIn(attack, html)
        self.assertIn("\\u003C/script\\u003E", html)

    def test_unlocated_station_coverage_is_visible(self):
        Station.objects.create(opis_id="missing", name="Unlocated", address="test", city="Test", state="TX",
                               price=3, min_price=3, max_price=3)
        response, _ = self.post()
        self.assertEqual(response.json()["dataset"]["unlocated_stations"], 1)
        self.assertTrue(any("coverage is incomplete" in w for w in response.json()["warnings"]))

    def test_missing_coordinates_do_not_produce_fake_success(self):
        Station.objects.update(latitude=None, longitude=None)
        response, _ = self.post()
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["error"]["code"], "station_data_not_ready")

    def test_health_and_openapi(self):
        self.assertEqual(self.client.get("/health/").status_code, 200)
        self.assertIn(b"openapi: 3.1.0", self.client.get("/openapi.yaml").content)
