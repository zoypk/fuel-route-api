"""HTTP/SQLite/map acceptance tests for review samples.

Requires real Django. Only boundary lookup and upstream HTTP are mocked;
production geometry, cache, planner, view, persistence, and templates execute.
"""
from decimal import Decimal as D
import json
from pathlib import Path
import tempfile
from unittest.mock import patch
from django.test import TestCase, override_settings
from planner.models import DatasetRevision, SavedPlan, Station
from planner.services import station_snapshot
from tests.core.review_samples import samples, make_router


@override_settings(DEBUG=True, ALLOWED_HOSTS=["testserver"])
class ReviewSampleAPITests(TestCase):
    def setUp(self):
        station_snapshot.cache_clear()
        self.addCleanup(station_snapshot.cache_clear)
        DatasetRevision.objects.create(pk=1)
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        boundary = patch("planner.locations.state_for_coordinate", return_value="TX")
        boundary.start()
        self.addCleanup(boundary.stop)

    def install(self, sample):
        for s in sample.stations:
            Station.objects.create(opis_id=s.id, name=s.name, address=s.address, city=s.city,
                state=s.state, price=s.price, min_price=s.price, max_price=s.price,
                latitude=s.latitude, longitude=s.longitude, coordinate_source=s.source)

    def post(self, sample, **extra):
        data = {"start": {"latitude": sample.start.latitude, "longitude": sample.start.longitude},
                "finish": {"latitude": sample.finish.latitude, "longitude": sample.finish.longitude},
                **extra}
        factory = lambda *args, **kwargs: make_router(sample, Path(self.directory.name))
        with patch("planner.services.OSRMClient", side_effect=factory):
            return self.client.post("/api/v1/routes/", json.dumps(data), content_type="application/json")

    def test_standard_sample_has_exact_response_cost_and_stops(self):
        sample = samples()[0]
        self.install(sample)
        response = self.post(sample)
        self.assertEqual(response.status_code, 201, response.content)
        result = response.json()
        self.assertEqual(result["fuel"]["total_money_spent_usd"], "140.00")
        self.assertEqual([D(s["gallons_to_buy"]) for s in result["fuel_stops"]], [D(20), D(40)])
        self.assertEqual(result["metrics"]["routing_network_calls"], 2)

    def test_detour_improvement_is_exposed_in_api(self):
        sample = samples()[2]
        self.install(sample)
        response = self.post(sample)
        self.assertEqual(response.status_code, 201, response.content)
        result = response.json()
        self.assertEqual(result["fuel"]["total_money_spent_usd"], "120.00")
        self.assertEqual(result["optimization"]["cost_comparison_savings_usd"], "11.56")
        self.assertTrue(result["optimization"]["cost_comparison_accepted"])
        self.assertEqual(result["metrics"]["routing_network_calls"], 3)

    def test_default_corridor_expansion_is_reported(self):
        sample = samples()[3]
        self.install(sample)
        response = self.post(sample)
        self.assertEqual(response.status_code, 201, response.content)
        result = response.json()
        self.assertTrue(result["optimization"]["corridor_expanded"])
        self.assertEqual(result["optimization"]["effective_corridor_miles"], 6)
        self.assertEqual(result["fuel"]["total_money_spent_usd"], "93.00")
        self.assertEqual(result["metrics"]["routing_network_calls"], 2)

    def test_strict_corridor_cap_returns_no_feasible_plan(self):
        sample = samples()[3]
        self.install(sample)
        response = self.post(sample, corridor_miles=3, max_corridor_miles=3)
        self.assertEqual(response.status_code, 422, response.content)
        self.assertEqual(response.json()["error"]["code"], "no_feasible_fuel_plan")

    def test_invalid_corridor_maximum_is_rejected(self):
        sample = samples()[0]
        for invalid in [True, "NaN", 2, 11]:
            with self.subTest(value=invalid):
                response = self.post(sample, max_corridor_miles=invalid)
                self.assertEqual(response.status_code, 400)

    def test_repeat_post_uses_persistent_route_cache(self):
        sample = samples()[0]
        self.install(sample)
        first, second = self.post(sample), self.post(sample)
        self.assertEqual(first.status_code, 201, first.content)
        self.assertEqual(second.status_code, 201, second.content)
        self.assertEqual(second.json()["metrics"]["routing_network_calls"], 0)
        self.assertEqual(second.json()["metrics"]["routing_cache_hits"], 0)
        self.assertTrue(second.json()["metrics"]["itinerary_cache_hit"])
        self.assertEqual(first.json()["fuel"], second.json()["fuel"])
        self.assertNotEqual(first.json()["id"], second.json()["id"])
        self.assertNotEqual(first.json()["request_id"], second.json()["request_id"])
        self.assertNotEqual(first.json()["map_url"], second.json()["map_url"])
        self.assertNotEqual(first.json()["expires_at"], second.json()["expires_at"])

    def test_saved_map_and_result_match_the_api(self):
        sample = samples()[2]
        self.install(sample)
        response = self.post(sample)
        self.assertEqual(response.status_code, 201, response.content)
        result = response.json()
        self.assertEqual(SavedPlan.objects.count(), 1)
        self.assertEqual(self.client.get(result["result_url"]).json()["fuel"], result["fuel"])
        html = self.client.get(result["map_url"])
        self.assertEqual(html.status_code, 200)
        self.assertContains(html, 'id="plan-data"')
        self.assertContains(html, 'on-route-A')

    def test_initial_fuel_value_is_separate_from_purchases(self):
        sample = samples()[0]
        self.install(sample)
        response = self.post(sample, initial_fuel_price_usd_per_gallon="3.50")
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(response.json()["fuel"]["total_money_spent_usd"], "140.00")
        self.assertEqual(response.json()["fuel"]["total_fuel_consumption_cost_usd"], "315.00")
