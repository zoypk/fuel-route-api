"""Coordinator tests with a cache double; native Django backend tests are separate."""
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import Mock
import time
import pytest
from filelock import FileLock
from planner.domain.errors import PlanningError
from planner.infrastructure.cache import RouteCache, RateGate
from .cache_double import MemoryBackend


def test_delegates_storage_and_ttl_to_backend(tmp_path):
    backend = MemoryBackend()
    cache = RouteCache(tmp_path, backend=backend)
    key = cache.key([1, 2])
    assert cache.get_or_create(key, 90, lambda: {"ok": True}) == ({"ok": True}, False)
    assert backend.timeouts == [90]
    assert backend.values[key] == {"ok": True}


def test_cache_hit_does_not_run_factory_or_reset_expiry(tmp_path):
    backend = MemoryBackend()
    cache = RouteCache(tmp_path, backend=backend)
    key = cache.key("repeat")
    cache.get_or_create(key, 90, lambda: {})
    factory = Mock(side_effect=AssertionError("Unexpected factory"))
    assert cache.get_or_create(key, 100, factory) == ({}, True)
    factory.assert_not_called()
    assert backend.timeouts == [90]


def test_shared_backend_coalesces_across_coordinator_instances(tmp_path):
    backend, calls = MemoryBackend(), []
    def factory():
        calls.append(1)
        time.sleep(.03)
        return {"ok": True}
    def work(_):
        cache = RouteCache(tmp_path, backend=backend)
        return cache.get_or_create(cache.key("shared"), 90, factory)
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(work, range(8)))
    assert len(calls) == 1
    assert sum(not hit for _, hit in results) == 1


def test_failed_factory_never_reaches_backend(tmp_path):
    backend = MemoryBackend()
    cache = RouteCache(tmp_path, backend=backend)
    key = cache.key("failure")
    def factory():
        raise ValueError("Failure")
    with pytest.raises(ValueError):
        cache.get_or_create(key, 90, factory)
    assert backend.values == {}
    assert cache.get_or_create(key, 90, lambda: {"ok": True})[1] is False


def test_lock_timeout_becomes_retryable_domain_error(tmp_path):
    cache = RouteCache(tmp_path, backend=MemoryBackend(), lock_timeout=.01)
    key = cache.key("locked")
    with FileLock(str(cache.lock_directory / f"{key}.lock")):
        with pytest.raises(PlanningError) as problem:
            cache.get_or_create(key, 90, lambda: {})
    assert problem.value.status == 503
    assert problem.value.code == "provider_busy"


def test_key_is_deterministic_and_order_independent():
    assert RouteCache.key({"a": 1, "b": 2}) == RouteCache.key({"b": 2, "a": 1})
    assert len(RouteCache.key("x")) == 64


def test_keys_reject_non_finite_values():
    with pytest.raises(ValueError):
        RouteCache.key([float("nan")])


def test_provider_rate_gate_still_shares_timing(tmp_path):
    first, second = RateGate(tmp_path, "test", .02), RateGate(tmp_path, "test", .02)
    t1, t2 = first.run(time.time), second.run(time.time)
    assert t2 - t1 >= .018
