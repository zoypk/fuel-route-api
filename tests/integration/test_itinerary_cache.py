"""Completed computations are reusable; HTTP identities and telemetry are not."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
import time
from unittest.mock import patch

from django.test import SimpleTestCase, override_settings

from planner.domain.errors import PlanningError
from planner.domain.types import Point, RouteInput
from planner.services import build_route


class ItineraryCacheTests(SimpleTestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name)
        configuration = {"routes": {
            "BACKEND": "django.core.cache.backends.filebased.FileBasedCache",
            "LOCATION": str(self.path / "values"),
        }, "default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
        override = override_settings(DATA_DIR=self.path, BASE_DIR=self.path, CACHES=configuration,
                                     ITINERARY_CACHE_TTL_SECONDS=900)
        override.enable()
        self.addCleanup(override.disable)
        self.status = {"revision": "dataset-1", "unlocated_stations": 0}
        self.spec = RouteInput(Point(36, -100, "Start"), Point(36, -90, "Finish"),
                               Decimal(50), None, 3, 10)
        status = patch("planner.services.dataset_status", side_effect=lambda: dict(self.status))
        status.start()
        self.addCleanup(status.stop)
        self.payload = {"fuel": {"total_money_spent_usd": "140.00"},
                        "route": {"geometry": {"coordinates": [[-100, 36], [-90, 36]]}},
                        "metrics": {"routing_network_calls": 2, "routing_cache_hits": 0,
                                    "geocoding_network_calls": 0}}
        compute = patch("planner.services._build_uncached", side_effect=lambda *a, **kw: deepcopy(self.payload))
        self.compute = compute.start()
        self.addCleanup(compute.stop)

    def test_hit_skips_planning_and_router_and_has_fresh_metrics(self):
        first = build_route(self.spec)
        with (patch("planner.services.OSRMClient", side_effect=AssertionError("No router on hit")),
              patch("planner.services.station_snapshot", side_effect=AssertionError("No station scan on hit"))):
            second = build_route(self.spec)
        self.assertEqual(self.compute.call_count, 1)
        self.assertFalse(first["metrics"]["itinerary_cache_hit"])
        self.assertTrue(second["metrics"]["itinerary_cache_hit"])
        self.assertEqual(second["metrics"]["routing_network_calls"], 0)
        self.assertEqual(second["metrics"]["routing_cache_hits"], 0)
        self.assertIn("planning_ms", second["metrics"])
        self.assertEqual(first["fuel"], second["fuel"])

    def test_returned_objects_cannot_mutate_cached_payload(self):
        first = build_route(self.spec)
        first["fuel"]["total_money_spent_usd"] = "wrong"
        first["route"]["geometry"]["coordinates"][0][0] = 0
        second = build_route(self.spec)
        self.assertEqual(second["fuel"]["total_money_spent_usd"], "140.00")
        self.assertEqual(second["route"]["geometry"]["coordinates"][0][0], -100)

    def test_dataset_revision_change_invalidates_completed_plan(self):
        build_route(self.spec)
        self.status["revision"] = "dataset-2"
        self.assertFalse(build_route(self.spec)["metrics"]["itinerary_cache_hit"])
        self.assertEqual(self.compute.call_count, 2)

    def test_all_result_affecting_inputs_are_isolated(self):
        build_route(self.spec)
        variants = [replace(self.spec, initial_gallons=Decimal(49)),
                    replace(self.spec, initial_price=Decimal("3.50")),
                    replace(self.spec, start=Point(36, -100, "Other label")),
                    replace(self.spec, finish=Point(36, -91, "Finish")),
                    replace(self.spec, corridor_miles=4),
                    replace(self.spec, max_corridor_miles=8)]
        for spec in variants:
            with self.subTest(spec=spec):
                self.assertFalse(build_route(spec)["metrics"]["itinerary_cache_hit"])
        self.assertEqual(self.compute.call_count, len(variants) + 1)

    def test_equivalent_decimal_representations_share_a_key(self):
        build_route(replace(self.spec, initial_price=Decimal("3.50")))
        result = build_route(replace(self.spec, initial_gallons=Decimal("50.000"),
                                    initial_price=Decimal("3.5000")))
        self.assertTrue(result["metrics"]["itinerary_cache_hit"])

    def test_fallback_content_change_invalidates_even_at_same_path(self):
        path = self.path / "data/assessment/fallback-stations.csv"
        path.parent.mkdir(parents=True)
        path.write_text("first snapshot")
        build_route(self.spec)
        path.write_text("second snapshot")
        self.assertFalse(build_route(self.spec)["metrics"]["itinerary_cache_hit"])
        self.assertEqual(self.compute.call_count, 2)

    def test_high_precision_values_do_not_alias_after_decimal_rounding(self):
        a = replace(self.spec, initial_gallons=Decimal("49.12345678901234567890123456781"))
        b = replace(self.spec, initial_gallons=Decimal("49.12345678901234567890123456782"))
        build_route(a)
        self.assertFalse(build_route(b)["metrics"]["itinerary_cache_hit"])
        self.assertEqual(self.compute.call_count, 2)

    def test_provider_and_algorithm_changes_invalidate(self):
        build_route(self.spec)
        with override_settings(OSRM_BASE_URL="https://different-provider.invalid"):
            self.assertFalse(build_route(self.spec)["metrics"]["itinerary_cache_hit"])
        with patch("planner.services.ITINERARY_CACHE_VERSION", "next-algorithm"):
            self.assertFalse(build_route(self.spec)["metrics"]["itinerary_cache_hit"])

    def test_expiry_recomputes_with_fresh_request_metrics(self):
        with override_settings(ITINERARY_CACHE_TTL_SECONDS=1):
            build_route(self.spec)
            time.sleep(1.1)
            self.assertFalse(build_route(self.spec)["metrics"]["itinerary_cache_hit"])
        self.assertEqual(self.compute.call_count, 2)

    def test_zero_ttl_and_injected_routers_disable_completed_cache(self):
        with override_settings(ITINERARY_CACHE_TTL_SECONDS=0):
            build_route(self.spec)
            self.assertFalse(build_route(self.spec)["metrics"]["itinerary_cache_hit"])
        build_route(self.spec, router=object())
        self.assertEqual(self.compute.call_count, 3)

    def test_failures_are_not_cached(self):
        self.compute.side_effect = [PlanningError("routing_timeout", "Timeout", 504), deepcopy(self.payload)]
        with self.assertRaises(PlanningError):
            build_route(self.spec)
        self.assertFalse(build_route(self.spec)["metrics"]["itinerary_cache_hit"])
        self.assertEqual(self.compute.call_count, 2)

    def test_simultaneous_cold_computations_are_coalesced(self):
        def slow(*args, **kwargs):
            time.sleep(0.1)
            return deepcopy(self.payload)
        self.compute.side_effect = slow
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(lambda _: build_route(self.spec), range(4)))
        self.assertEqual(self.compute.call_count, 1)
        self.assertEqual(sum(not result["metrics"]["itinerary_cache_hit"] for result in results), 1)

    def test_unwritable_cache_keeps_result_without_repeating_computation(self):
        with patch("django.core.cache.backends.filebased.FileBasedCache.set", side_effect=OSError("disk full")):
            with self.assertLogs("planner.infrastructure.cache", level="WARNING"):
                result = build_route(self.spec)
        self.assertEqual(result["fuel"], self.payload["fuel"])
        self.assertEqual(self.compute.call_count, 1)

    def test_lowered_ttl_does_not_reuse_an_older_policy_entry(self):
        build_route(self.spec)
        with override_settings(ITINERARY_CACHE_TTL_SECONDS=1):
            self.assertFalse(build_route(self.spec)["metrics"]["itinerary_cache_hit"])
        self.assertEqual(self.compute.call_count, 2)

    def test_lock_access_failure_runs_factory_once_without_caching(self):
        with patch("planner.infrastructure.cache.FileLock.acquire", side_effect=OSError("read-only")):
            with self.assertLogs("planner.infrastructure.cache", level="WARNING"):
                result = build_route(self.spec)
        self.assertEqual(result["fuel"], self.payload["fuel"])
        self.assertEqual(self.compute.call_count, 1)

    def test_key_and_computation_share_one_immutable_fallback_snapshot(self):
        path = self.path / "data/assessment/fallback-stations.csv"
        path.parent.mkdir(parents=True)
        path.write_bytes(b"snapshot one")
        def update_file(*args, **kwargs):
            path.write_bytes(b"snapshot two")
            self.assertEqual(kwargs["fallback_contents"], b"snapshot one")
            return deepcopy(self.payload)
        self.compute.side_effect = update_file
        build_route(self.spec)
        path.write_bytes(b"snapshot one")
        self.assertTrue(build_route(self.spec)["metrics"]["itinerary_cache_hit"])
        self.assertEqual(self.compute.call_count, 1)
