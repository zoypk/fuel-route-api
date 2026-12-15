from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import tempfile
import time
import unittest
from planner.infrastructure.cache import RouteCache, RateGate

class CacheTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name)
        self.cache = RouteCache(self.path)
    def tearDown(self):
        self.temp.cleanup()

    def test_persistent_hit(self):
        key = self.cache.key([1, 2])
        self.assertEqual(self.cache.get_or_create(key, 10, lambda: {"x": 3}), ({"x": 3}, False))
        self.assertEqual(RouteCache(self.path).get_or_create(key, 10, lambda: {"x": 4}), ({"x": 3}, True))

    def test_expiry(self):
        key = self.cache.key("expired")
        self.cache.get_or_create(key, -1, lambda: {"x": 3})
        self.assertEqual(self.cache.get_or_create(key, 10, lambda: {"x": 4}), ({"x": 4}, False))

    def test_corrupt_entry_is_rebuilt(self):
        key = self.cache.key("bad")
        Path(self.cache.backend._key_to_file(key)).write_bytes(b"not a pickle")
        self.assertEqual(self.cache.get_or_create(key, 10, lambda: {"ok": True}), ({"ok": True}, False))

    def test_failures_not_cached(self):
        def fail():
            raise ValueError("upstream failure")
        key = self.cache.key("failed")
        with self.assertRaises(ValueError): self.cache.get_or_create(key, 10, fail)
        self.assertIsNone(self.cache.backend.get(key))

    def test_concurrent_identical_requests_coalesce(self):
        calls = []
        def factory():
            calls.append(1); time.sleep(.04); return {"ok": True}
        key = self.cache.key("shared")
        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(lambda _: self.cache.get_or_create(key, 10, factory), range(8)))
        self.assertEqual(len(calls), 1)
        self.assertEqual(sum(not hit for _, hit in results), 1)

    def test_rate_gate_shared_between_instances(self):
        a, b = RateGate(self.path, "test", .02), RateGate(self.path, "test", .02)
        t1 = a.run(time.time); t2 = b.run(time.time)
        self.assertGreaterEqual(t2-t1, .018)
