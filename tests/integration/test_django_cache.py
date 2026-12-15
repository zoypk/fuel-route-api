"""Native cache and cross-process behavior; requires installed Django, never faked."""
from concurrent.futures import ProcessPoolExecutor
from decimal import Decimal
import multiprocessing
from pathlib import Path
import tempfile
import time
from unittest.mock import patch
import httpx
from django.core.cache import caches
from django.core.cache.backends.filebased import FileBasedCache
from django.test import SimpleTestCase, override_settings
from planner.domain.types import RouteInput
from planner.infrastructure.cache import RouteCache
from tests.core.review_samples import samples, key


def worker(directory):
    cache = RouteCache(Path(directory))
    def factory():
        with (Path(directory) / "factories.txt").open("a") as file:
            file.write("called\n")
        time.sleep(.1)
        return {"ok": True}
    return cache.get_or_create(cache.key("shared-processes"), 90, factory)


class DjangoCacheTests(SimpleTestCase):
    def test_native_backend_shared_across_processes_coalesces_calls(self):
        with tempfile.TemporaryDirectory() as directory:
            with ProcessPoolExecutor(max_workers=4, mp_context=multiprocessing.get_context("spawn")) as pool:
                results = list(pool.map(worker, [directory] * 8))
            self.assertEqual(sum(not hit for _, hit in results), 1)
            self.assertEqual((Path(directory) / "factories.txt").read_text(), "called\n")
            self.assertTrue(all(value == {"ok": True} for value, _ in results))

    def test_native_backend_expires_without_custom_expiry_files(self):
        with tempfile.TemporaryDirectory() as directory:
            cache = RouteCache(Path(directory))
            self.assertIsInstance(cache.backend, FileBasedCache)
            cache_key = cache.key("expiry")
            cache.get_or_create(cache_key, -1, lambda: {"value": 1})
            self.assertEqual(cache.get_or_create(cache_key, 90, lambda: {"value": 2}), ({"value": 2}, False))
            self.assertTrue(list((Path(directory) / "values").glob("*.djcache")))
            self.assertFalse(list(Path(directory).glob("*.json")))

    def test_service_uses_configured_routes_backend_and_repeats_hit(self):
        from planner.services import build_route
        sample = samples()[1]
        payload = sample.payloads[key([sample.start, sample.finish])]
        real_client = httpx.Client
        def client_factory(*args, **kwargs):
            kwargs["transport"] = httpx.MockTransport(lambda request: httpx.Response(200, json=payload))
            return real_client(*args, **kwargs)
        spec = RouteInput(sample.start, sample.finish, Decimal(50), None, 3)
        with tempfile.TemporaryDirectory() as directory:
            data = Path(directory)
            configuration = {
                "default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"},
                "routes": {"BACKEND": "django.core.cache.backends.filebased.FileBasedCache",
                           "LOCATION": str(data / "configured-cache")},
            }
            with override_settings(DATA_DIR=data, CACHES=configuration,
                                   OSRM_BASE_URL="https://sample.invalid", OSRM_MIN_INTERVAL_SECONDS=0):
                with (
                    patch("planner.services.dataset_status", return_value={
                        "revision": "test", "unlocated_stations": 0}),
                    patch("planner.services.station_snapshot", return_value=()),
                    patch("planner.infrastructure.osrm.httpx.Client", side_effect=client_factory),
                ):
                    first, second = build_route(spec), build_route(spec)
                self.assertIsInstance(caches["routes"], FileBasedCache)
                self.assertEqual(first["metrics"]["routing_network_calls"], 1)
                self.assertEqual(second["metrics"]["routing_network_calls"], 0)
                self.assertEqual(second["metrics"]["routing_cache_hits"], 0)
                self.assertTrue(second["metrics"]["itinerary_cache_hit"])
                self.assertEqual(first["fuel"], second["fuel"])
                self.assertTrue(list((data / "configured-cache").glob("*.djcache")))
