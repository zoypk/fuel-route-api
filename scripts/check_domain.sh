#!/bin/sh
# Partial checks without Django/DRF; native cache and HTTP endpoints are NOT checked.
set -eu
mkdir -p var/test-evidence
python -m pytest tests/core -q \
  --ignore=tests/core/test_cache.py \
  --ignore=tests/core/test_osrm.py \
  --ignore=tests/core/test_review_samples.py
python scripts/review_samples.py --memory-cache --output var/test-evidence/sample-results-memory.json
