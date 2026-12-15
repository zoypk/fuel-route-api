"""Explicit offline fixture mode; isolated database and cache, loopback routing only."""
import os
from pathlib import Path
from .settings import *  # noqa: F403

DEMO_MODE = True
DEBUG = True
SECRET_KEY = "synthetic-local-demo-not-a-deployment-secret"
ALLOWED_HOSTS = ["localhost", "127.0.0.1", "[::1]", "testserver"]
DATA_DIR = Path(os.environ.get("DEMO_DATA_DIR", BASE_DIR / "var-demo"))  # noqa: F405
DATA_DIR.mkdir(parents=True, exist_ok=True)
DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": DATA_DIR / "db.sqlite3",
                         "OPTIONS": {"timeout": 20, "transaction_mode": "IMMEDIATE"}}}
BOUNDARY_FILE = DATA_DIR / "synthetic-boundaries.geojson"
STATIC_ROOT = DATA_DIR / "static"
OSRM_BASE_URL = "http://127.0.0.1:" + os.environ.get("DEMO_ROUTER_PORT", "8999")
OSRM_MIN_INTERVAL_SECONDS = 0
TILE_URL = ""
CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"},
          "routes": {"BACKEND": "django.core.cache.backends.filebased.FileBasedCache",
                     "LOCATION": str(DATA_DIR / "http-cache/routes/values"),
                     "TIMEOUT": 86400, "KEY_PREFIX": "synthetic-demo-v1"}}
