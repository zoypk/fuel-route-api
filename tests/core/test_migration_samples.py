"""Current OSRM/parser/planner/coordinator pipeline, using a test cache backend.

These tests do not execute Django's native persistence or DRF endpoints.
The existing test_review_samples.py retains the real Django file-backend checks.
"""
import pytest
from planner.domain.planning import billed_cost
from .cache_double import MemoryBackend
from .lp_oracle import lp_optimum
from .review_samples import samples, execute


@pytest.mark.parametrize("sample", samples(), ids=lambda s: s.name)
def test_migrated_pipeline_with_injected_backend(sample, tmp_path):
    backend = MemoryBackend()
    first, calls, hits = execute(sample, tmp_path, cache_backend=backend)
    repeat, repeat_calls, repeat_hits = execute(sample, tmp_path, cache_backend=backend)
    assert billed_cost(first.fuel) == sample.expected_cost
    assert float(first.fuel.exact_cost) == pytest.approx(lp_optimum(first.route.miles, first.actual_offers))
    assert calls == sample.expected_calls and hits == 0
    assert repeat_calls == 0 and repeat_hits == sample.expected_calls
    assert repeat.fuel == first.fuel
