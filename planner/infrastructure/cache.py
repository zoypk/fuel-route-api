"""Django cache storage plus per-key request coalescing for a single host.

Django handles persistence/TTL/culling. FileLock and RateGate remain explicit:
Django get_or_set() and DRF throttles are not strict outbound-call coordination.
FileBasedCache uses pickle: its directory must be private and trusted.
"""
import hashlib
import json
import logging
from pathlib import Path
import pickle
import time
import zlib
from collections.abc import Callable
from filelock import FileLock, Timeout
from planner.domain.errors import PlanningError

logger = logging.getLogger(__name__)


def file_backend(directory: Path):
    # Lazy import keeps the pure planning modules usable without Django setup.
    from django.core.cache.backends.filebased import FileBasedCache
    return FileBasedCache(str(directory), {
        "TIMEOUT": 86400, "KEY_PREFIX": "fuel-route-v2",
        "OPTIONS": {"MAX_ENTRIES": 2048, "CULL_FREQUENCY": 3},
    })


class RouteCache:
    def __init__(self, directory: Path, *, backend=None, lock_timeout: float = 30):
        self.directory = Path(directory)
        self.lock_directory = self.directory / "locks"
        self.lock_directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.backend = backend if backend is not None else file_backend(self.directory / "values")
        self.lock_timeout = lock_timeout

    @staticmethod
    def key(value) -> str:
        encoded = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
        return hashlib.sha256(encoded).hexdigest()

    def _read(self, key: str):
        try:
            return self.backend.get(key)
        except (OSError, EOFError, pickle.UnpicklingError, zlib.error):
            # Recover accidentally truncated/corrupt trusted files, not untrusted data.
            try:
                self.backend.delete(key)
            except OSError:
                logger.warning("cache_delete_failed")
            return None

    def get_or_create(self, key: str, ttl: float, factory: Callable) -> tuple[dict, bool]:
        cached = self._read(key)
        if cached is not None:
            return cached, True
        lock = FileLock(str(self.lock_directory / f"{key}.lock"), timeout=self.lock_timeout)
        try:
            lock.acquire()
        except Timeout as exc:
            raise PlanningError("provider_busy",
                                "Another request is using the routing provider. Retry shortly.", 503) from exc
        except OSError:
            logger.warning("cache_lock_unavailable")
            return factory(), False
        try:
            cached = self._read(key)
            if cached is not None:
                return cached, True
            value = factory()  # Exceptions never enter the cache.
            try:
                self.backend.set(key, value, timeout=ttl)
            except OSError:
                logger.warning("cache_write_failed")
            return value, False
        finally:
            try:
                lock.release()
            except OSError:
                logger.warning("cache_lock_release_failed")


class RateGate:
    """Serializes network calls, with a minimum start-to-start interval, across workers."""
    def __init__(self, directory: Path, name: str, interval: float):
        directory.mkdir(parents=True, exist_ok=True)
        self.path = directory / f"gate-{name}"
        self.interval = max(0.0, interval)

    def run(self, function: Callable):
        try:
            with FileLock(str(self.path) + ".lock", timeout=30):
                try:
                    last = float(self.path.read_text())
                except (OSError, ValueError):
                    last = 0.0
                time.sleep(max(0.0, self.interval - (time.time() - last)))
                self.path.write_text(str(time.time()))
                return function()
        except Timeout as exc:
            raise PlanningError("provider_busy", "The shared routing-provider quota is busy. Retry shortly.", 503) from exc
