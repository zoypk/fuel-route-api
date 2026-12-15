from decimal import Decimal as D
from functools import lru_cache
from pathlib import Path
import random
import pytest
from planner.domain.errors import PlanningError
from planner.domain.optimizer import optimize_fuel
from planner.domain.prices import read_prices
from .helpers import offer
from .lp_oracle import lp_optimum


@pytest.mark.parametrize("seed", range(1000))
def test_fractional_continuous_optimum_against_independent_linear_program(seed):
    rng = random.Random(86000 + seed)
    initial = D(rng.randrange(0, 50001)) / 1000
    count = rng.randrange(1, 25)
    # Alternate covered routes and sparse/infeasible routes, with fractional miles.
    positions = [D(0)] if seed % 2 == 0 else [D(rng.randrange(1, 650001))/1000]
    for _ in range(count - 1):
        positions.append(positions[-1] + D(rng.randrange(1, 650001 if seed % 2 else 450001))/1000)
    distance = positions[-1] + D(rng.randrange(1, 650001 if seed % 2 else 450001))/1000
    offers = [offer(p, D(rng.randrange(10000, 80001))/10000, f"{i}") for i, p in enumerate(positions)]
    rng.shuffle(offers)  # Caller order must not affect the result.
    optimum = lp_optimum(distance, offers, initial=initial)
    if optimum is None:
        with pytest.raises(PlanningError, match="fuel gap"):
            optimize_fuel(distance, offers, initial)
    else:
        plan = optimize_fuel(distance, offers, initial)
        assert float(plan.exact_cost) == pytest.approx(optimum, abs=1e-7)
        assert initial + plan.purchased_gallons - plan.consumed_gallons == plan.final_gallons
        assert all(0 <= p.arrival_gallons <= p.departure_gallons <= 50 for p in plan.purchases)


@lru_cache(maxsize=1)
def source_prices():
    return read_prices(Path(__file__).resolve().parents[2] / "data/fuel-prices-for-be-assessment.csv")[0]


@pytest.mark.parametrize("seed", range(100))
def test_actual_uploaded_csv_prices_on_synthetic_itineraries(seed):
    rng = random.Random(seed + 7300)
    records = rng.sample(source_prices(), 12)
    offers = [offer(D(i)*D("245.125"), record.price, record.opis_id)
              for i, record in enumerate(records)]
    distance = D("2900.75")
    plan = optimize_fuel(distance, offers)
    assert float(plan.exact_cost) == pytest.approx(lp_optimum(distance, offers), abs=1e-7)


def test_graph_edge_cost_model_loses_carried_initial_fuel():
    # Published station-only edge formula: start->station free,
    # station->destination = distance/MPG * station price.
    # It does not credit the 10 gallons left on arrival at mile 400.
    offers = [offer(400, 3)]
    graph_estimate = D(700-400)/10*3
    result = optimize_fuel(D(700), offers)
    assert graph_estimate == 90
    assert result.exact_cost == D(60)
    assert float(result.exact_cost) == pytest.approx(lp_optimum(D(700), offers))
