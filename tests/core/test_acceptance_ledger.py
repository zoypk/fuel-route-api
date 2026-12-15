from copy import deepcopy
from decimal import Decimal as D

import pytest

from planner.domain.types import RouteInput
from planner.presentation import format_itinerary
from scripts.acceptance_ledger import LedgerError, validate_result
from .cache_double import MemoryBackend
from .review_samples import execute, samples

REQUEST = {"initial_fuel_gallons": 50, "initial_fuel_price_usd_per_gallon": "3.50"}


def output(sample, tmp_path):
    itinerary, calls, hits = execute(sample, tmp_path, cache_backend=MemoryBackend())
    spec = RouteInput(sample.start, sample.finish, D(50), D("3.50"), 3, sample.max_corridor)
    result = format_itinerary(spec, itinerary, {"stations": 2, "located_stations": 2,
        "unlocated_stations": 0, "coverage_percent": 100}, {"routing_network_calls": calls,
        "routing_cache_hits": hits, "geocoding_network_calls": 0})
    result["demonstration"] = {"mode": "synthetic"}
    return result


@pytest.fixture
def result(tmp_path):
    return output(samples()[0], tmp_path)


@pytest.mark.parametrize("sample", samples(), ids=lambda s: s.name)
def test_independent_ledger_accepts_actual_production_samples(sample, tmp_path):
    result = output(sample, tmp_path)
    assert validate_result(result, expected_request=REQUEST, allow_synthetic=True)["verified"]


def test_live_gate_rejects_demo_even_when_accounting_is_correct(result):
    with pytest.raises(LedgerError, match="Synthetic"):
        validate_result(result, expected_request=REQUEST)


def test_forged_costs_with_consistent_aggregate_are_rejected(result):
    result["fuel_stops"][0]["cost_usd"] = "1.00"
    result["fuel_stops"][1]["cost_usd"] = "1.00"
    result["fuel"]["total_money_spent_usd"] = "2.00"
    result["fuel"]["total_fuel_consumption_cost_usd"] = "177.00"
    with pytest.raises(LedgerError, match="gallons × price"):
        validate_result(result, expected_request=REQUEST, allow_synthetic=True)


@pytest.mark.parametrize("section,field,value", [
    ("fuel", "consumed_gallons", "1"), ("fuel", "purchased_gallons", "1"),
    ("fuel", "arrival_gallons", "5"), ("fuel", "total_money_spent_usd", "0"),
    ("fuel", "initial_fuel_consumed_cost_usd", "0"),
    ("fuel", "total_fuel_consumption_cost_usd", "0"),
    ("route", "distance_miles", 1200), ("route", "fuel_feasibility_verified", False),
    ("vehicle", "initial_fuel_gallons", 49), ("vehicle", "mpg", 12),
    ("vehicle", "tank_gallons", 60), ("vehicle", "maximum_range_miles", 600),
    ("metrics", "routing_network_calls", 4), ("metrics", "geocoding_network_calls", 1),
    ("metrics", "routing_cache_hits", -1), ("metrics", "routing_network_calls", True),
    ("fuel", "consumed_gallons", "NaN"), ("fuel", "purchased_gallons", "Infinity"),
])
def test_detects_summary_tampering(result, section, field, value):
    result[section][field] = value
    with pytest.raises(LedgerError):
        validate_result(result, expected_request=REQUEST, allow_synthetic=True)


@pytest.mark.parametrize("field,value", [
    ("gallons_to_buy", "-1"), ("price_usd_per_gallon", "-3"),
    ("price_usd_per_gallon", "6"), ("arrival_fuel_gallons", "0"),
    ("departure_fuel_gallons", "51"), ("route_mile", 405),
    ("sequence", 2), ("opis_id", "missing"), ("cost_usd", "60.001"),
])
def test_detects_stop_tampering(result, field, value):
    result["fuel_stops"][0][field] = value
    with pytest.raises(LedgerError):
        validate_result(result, expected_request=REQUEST, allow_synthetic=True)


def test_duplicate_purchase_does_not_hide_in_dictionary(result):
    result["fuel_stops"].append(deepcopy(result["fuel_stops"][0]))
    with pytest.raises(LedgerError, match="Duplicate"):
        validate_result(result, expected_request=REQUEST, allow_synthetic=True)


def test_negative_road_leg_rejected(result):
    result["route"]["road_legs_miles"][0] = -400
    with pytest.raises(LedgerError, match="Negative"):
        validate_result(result, expected_request=REQUEST, allow_synthetic=True)
