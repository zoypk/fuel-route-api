from decimal import Decimal as D
from itertools import combinations
import pytest
from planner.domain.planning import offers_on_itinerary
from planner.domain.types import Offer, RoadRoute
from .lp_oracle import lp_optimum
from .review_samples import samples, execute, key


@pytest.mark.parametrize("sample", samples(), ids=lambda s: s.name)
def test_full_core_pipeline_with_real_projection_and_osrm_parser(sample, tmp_path):
    result, calls, hits = execute(sample, tmp_path)
    assert calls == sample.expected_calls
    assert hits == 0
    # An independently specified continuous LP verifies every returned purchase cost.
    optimal = lp_optimum(result.route.miles, result.actual_offers)
    assert float(result.fuel.exact_cost) == pytest.approx(optimal, abs=1e-7)
    assert abs(D(50) + result.fuel.purchased_gallons - result.fuel.consumed_gallons - result.fuel.final_gallons) < D("1e-9")
    assert all(0 <= p.arrival_gallons <= p.departure_gallons <= 50 for p in result.fuel.purchases)
    assert all(D(str(m))/D("1609.344") <= D("500.000000001") for m in result.route.leg_meters)
    if sample.name.startswith("900"):
        assert result.cost_comparison_savings == D("11.56")
    if sample.max_corridor > 3:
        assert result.corridor_expanded


@pytest.mark.parametrize("sample", samples(), ids=lambda s: s.name)
def test_second_run_uses_no_provider_calls_even_across_client_instances(sample, tmp_path):
    first, _, _ = execute(sample, tmp_path)
    second, calls, hits = execute(sample, tmp_path)
    assert first.fuel == second.fuel
    assert calls == 0
    assert hits == sample.expected_calls


def test_detour_sample_matches_exhaustive_all_subsets_optimum(tmp_path):
    sample = samples()[2]
    costs = []
    for n in range(len(sample.stations)+1):
        for chosen in combinations(sample.stations, n):
            raw = sample.payloads[key([sample.start, *[s.point for s in chosen], sample.finish])]["routes"][0]
            route = RoadRoute(tuple(tuple(p) for p in raw["geometry"]["coordinates"]), raw["distance"], raw["duration"], tuple(l["distance"] for l in raw["legs"]))
            offers = offers_on_itinerary(route, [Offer(s, D(0)) for s in chosen])
            cost = lp_optimum(route.miles, offers)
            if cost is not None:
                costs.append(cost)
    result, _, _ = execute(sample, tmp_path)
    assert min(costs) == pytest.approx(120)
    assert float(result.fuel.exact_cost) == pytest.approx(min(costs))


def test_exact_meter_conversion_does_not_multiply_by_a_rounded_reciprocal():
    from planner.domain.types import meters_to_miles
    assert meters_to_miles(D("1448409.6")) == D(900)
    assert meters_to_miles(D("804672")) == D(500)
