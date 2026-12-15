"""Test-only cache interface double. No persistence or TTL claims are made."""
from copy import deepcopy
from threading import Lock


class MemoryBackend:
    def __init__(self):
        self.values = {}
        self.timeouts = []
        self.lock = Lock()

    def get(self, key):
        with self.lock:
            return deepcopy(self.values.get(key))

    def set(self, key, value, timeout=None):
        with self.lock:
            self.values[key] = deepcopy(value)
            self.timeouts.append(timeout)

    def delete(self, key):
        with self.lock:
            return self.values.pop(key, None) is not None
