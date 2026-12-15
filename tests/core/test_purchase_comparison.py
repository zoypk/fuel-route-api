from datetime import date
from dataclasses import replace
from decimal import Decimal as D
from unittest.mock import patch

import pytest

from planner.domain.comparison import fill_at_each_stop
from planner.domain.errors import PlanningError
from planner.domain.optimizer import optimize_fuel
from planner.domain.planning import Itinerary
from planner.domain.types import Point, RouteInput
from planner.presentation import format_itinerary
from .helpers import offer
from .test_planning import road


def test_cost_comparison_uses_identical_road_distance_and_tank_inventory():
    offers = [offer(400, 3), offer(700, 2)]
    optimal = optimize_fuel(D(1100), offers)
    baseline = fill_at_each_stop(optimal, offers, D(50))
    assert optimal.exact_cost == D(140)
    assert baseline.exact_cost == D(160)
    assert baseline.purchased_gallons == optimal.purchased_gallons == D(60)
    assert baseline.final_gallons == optimal.final_gallons == 0
    assert all(0 <= p.arrival_gallons <= p.departure_gallons <= 50 for p in baseline.purchases)


@pytest.mark.parametrize("distance,initial,offers", [
    (0, 0, []), (400, 50, []), (100, 10, []),
    (400, 0, [offer(0, 3), offer(200, 2)]),
    (600, 10, [offer(100, 3), offer(400, 2)]),
    (1500, 50, [offer(400, 3), offer(800, 3), offer(1200, 3)]),
    (900, 50, [offer(400, 2), offer(450, 4)]),
])
def test_baseline_is_feasible_and_conserves_fuel(distance, initial, offers):
    optimal = optimize_fuel(D(distance), offers, D(initial))
    baseline = fill_at_each_stop(optimal, offers, D(initial))
    assert abs(baseline.final_gallons - optimal.final_gallons) < D("1e-9")
    assert abs(D(initial) + baseline.purchased_gallons - baseline.consumed_gallons
               - baseline.final_gallons) < D("1e-9")
    assert baseline.exact_cost >= optimal.exact_cost - D("1e-9")


def test_estimate_at_zero_optimal_purchase_still_labels_comparison():
    # The vehicle visits both stations, but the optimal schedule skips the first.
    first = offer(400, 4)
    second = offer(450, 2)
    first = replace(first, station=replace(first.station,
        estimated_price_source="regional benchmark", estimated_price_date=date(2026, 12, 1)))
    offers = [first, second]
    fuel = optimize_fuel(D(900), offers)
    route = road(400, 50, 450)
    itinerary = Itinerary(route, route, fuel, offers, offers, 1, False)
    spec = RouteInput(Point(36, -100), Point(36, -90), D(50), D("3.50"), 3)
    result = format_itinerary(spec, itinerary, {"unlocated_stations": 0}, {})
    assert not result["fuel"]["includes_estimated_prices"]
    comparison = result["purchase_comparison"]
    assert comparison["includes_estimated_prices"]
    assert comparison["savings_usd"] == "80.00"


def test_short_trip_comparison_reports_zero_purchases_and_zero_savings():
    fuel = optimize_fuel(D(400), [])
    route = road(400)
    itinerary = Itinerary(route, route, fuel, [], [], 0, False)
    spec = RouteInput(Point(36, -100), Point(36, -90), D(50), None, 3)
    comparison = format_itinerary(spec, itinerary, {"unlocated_stations": 0}, {})["purchase_comparison"]
    assert comparison["savings_usd"] == comparison["baseline_money_spent_usd"] == "0.00"


def test_provider_rounding_at_finish_matches_solver_endpoint_convention():
    offers = [offer("500.0001", 3)]
    optimal = optimize_fuel(D(500), offers)
    baseline = fill_at_each_stop(optimal, offers, D(50))
    assert baseline.exact_cost == baseline.final_gallons == 0


def test_optional_comparison_failure_preserves_the_verified_result():
    fuel = optimize_fuel(D(400), [])
    route = road(400)
    itinerary = Itinerary(route, route, fuel, [], [], 0, False)
    spec = RouteInput(Point(36, -100), Point(36, -90), D(50), None, 3)
    with patch("planner.presentation.fill_at_each_stop",
               side_effect=PlanningError("invalid_comparison_itinerary", "Unavailable", 500)):
        result = format_itinerary(spec, itinerary, {"unlocated_stations": 0}, {})
    assert result["purchase_comparison"] is None
    assert result["fuel"]["total_money_spent_usd"] == "0.00"
    assert result["route"]["fuel_feasibility_verified"]
