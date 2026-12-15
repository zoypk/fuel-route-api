"""Independent checks of public response accounting; never imports the planner.

All comparisons account for documented serialization precision. Checks use
explicit exceptions, so python -O cannot turn a failing acceptance into a pass.
"""
from datetime import date
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any

D = Decimal
CENT = D("0.01")
HALF_GALLON_UNIT = D("0.0000005")


class LedgerError(ValueError):
    """A response violates the documented fuel or money contract."""


def require(condition: bool, message: str) -> None:
    if not condition:
        raise LedgerError(message)


def number(value: Any, label: str) -> Decimal:
    try:
        require(not isinstance(value, bool), f"{label} must be numeric, not boolean")
        result = D(str(value))
        require(result.is_finite(), f"{label} must be finite")
        return result
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise LedgerError(f"Invalid {label}: {value!r}") from exc


def close(actual: Any, expected: Decimal, tolerance: Decimal, label: str) -> None:
    require(abs(number(actual, label) - expected) <= tolerance, f"{label} is inconsistent")


def receipt_matches(receipt: Decimal, quantity: Decimal, price: Decimal,
                    uncertainty: Decimal = HALF_GALLON_UNIT) -> bool:
    """A six-decimal displayed quantity can straddle a cent-rounding boundary."""
    lower = (max(D(0), quantity - uncertainty) * price).quantize(CENT, rounding=ROUND_HALF_UP)
    upper = ((quantity + uncertainty) * price).quantize(CENT, rounding=ROUND_HALF_UP)
    return receipt == receipt.quantize(CENT) and lower <= receipt <= upper


def station_id(row: dict) -> str:
    opis_id = row["opis_id"]
    identity = row.get("station_id", opis_id)
    require(isinstance(identity, str) and bool(identity), "Missing station identity")
    if opis_id is None:
        require(identity.startswith("fallback:"), "Estimated station has an invalid identity")
    else:
        require(identity == opis_id, "Station identifiers disagree")
    return identity


def validate_result(result: dict, *, expected_request: dict | None = None,
                    min_stops: int = 0, allow_synthetic: bool = False) -> dict:
    require(allow_synthetic or not result.get("demonstration"), "Synthetic output is not live evidence")
    route, vehicle, fuel = result["route"], result["vehicle"], result["fuel"]
    stops, waypoints, legs = result["fuel_stops"], route["waypoints"], route["road_legs_miles"]
    require(route["fuel_feasibility_verified"] is True, "Road feasibility must be verified")
    require(number(vehicle["mpg"], "mpg") == 10, "Expected 10 mpg")
    require(number(vehicle["tank_gallons"], "capacity") == 50, "Expected a 50-gallon tank")
    require(number(vehicle["maximum_range_miles"], "range") == 500, "Expected 500-mile range")
    require(number(vehicle["reserve_gallons"], "reserve") == 0, "Unexpected reserve policy")
    for key in ("routing_network_calls", "routing_cache_hits", "geocoding_network_calls"):
        value = result["metrics"][key]
        require(type(value) is int and value >= 0, f"Invalid {key}")
    require(result["metrics"]["routing_network_calls"] <= 3, "Routing budget exceeded")
    require(result["metrics"]["geocoding_network_calls"] == 0, "Unexpected runtime geocoding")
    require(fuel["currency"] == "USD", "Unexpected currency")
    require(len(stops) >= min_stops, "Insufficient fuel stops for this acceptance case")
    require(len(legs) == len(waypoints) + 1, "Leg/waypoint count mismatch")
    ids = [station_id(w) for w in waypoints]
    stop_ids = [station_id(s) for s in stops]
    includes_estimated_prices = False
    for stop in stops:
        estimated = stop["opis_id"] is None
        require(stop.get("price_estimated", False) is estimated, "Estimated price marking is inconsistent")
        if estimated:
            includes_estimated_prices = True
            require(isinstance(stop.get("price_source"), str)
                    and stop["price_source"].startswith("https://"), "Missing estimated price source")
            try:
                date.fromisoformat(stop["price_date"])
            except (KeyError, TypeError, ValueError) as exc:
                raise LedgerError("Missing or invalid estimated price date") from exc
    require(fuel.get("includes_estimated_prices", False) is includes_estimated_prices,
            "Fuel total estimate marking is inconsistent")
    require(len(ids) == len(set(ids)), "Duplicate waypoints are not supported by this ledger")
    require(len(stop_ids) == len(set(stop_ids)), "Duplicate purchase IDs")
    require(set(stop_ids) <= set(ids), "Purchase is missing its road waypoint")
    require([i for i in ids if i in set(stop_ids)] == stop_ids, "Purchases are out of route order")
    require([s["sequence"] for s in stops] == list(range(1, len(stops)+1)), "Invalid stop sequence")
    initial = number(vehicle["initial_fuel_gallons"], "initial fuel")
    require(0 <= initial <= 50, "Initial fuel outside tank capacity")
    expected_request = expected_request or {}
    if "initial_fuel_gallons" in expected_request:
        close(initial, number(expected_request["initial_fuel_gallons"], "requested fuel"), D(0), "Starting fuel")
    tolerance = D("0.00001") * (len(legs) + len(stops) + 1)
    distance_tolerance = D("0.0005") + D("0.00005") * len(legs)
    remaining, bought, spent, distance = initial, D(0), D(0), D(0)
    by_id = dict(zip(stop_ids, stops))
    for index, raw_miles in enumerate(legs):
        miles = number(raw_miles, "road leg")
        require(miles >= 0, "Negative road distance")
        distance += miles
        remaining -= miles / 10
        require(remaining >= -tolerance, "Insufficient fuel for road leg")
        if index == len(waypoints):
            continue
        stop = by_id.get(ids[index])
        if not stop:
            continue
        if not allow_synthetic:
            require(isinstance(stop["coordinate_source"], str) and
                    stop["coordinate_source"].startswith("https://"), "Missing coordinate provenance")
        close(stop["route_mile"], distance, distance_tolerance, "Stop route mileage")
        close(stop["arrival_fuel_gallons"], remaining, tolerance, "Stop arrival fuel")
        quantity = number(stop["gallons_to_buy"], "purchase gallons")
        price = number(stop["price_usd_per_gallon"], "station price")
        cost = number(stop["cost_usd"], "stop cost")
        require(quantity > 0 and price > 0 and cost >= 0, "Invalid purchase quantity/price/cost")
        require(receipt_matches(cost, quantity, price), "Stop cost does not equal gallons × price")
        bought += quantity
        spent += cost
        remaining += quantity
        require(remaining <= 50 + tolerance, "Tank overfilled")
        close(stop["departure_fuel_gallons"], remaining, tolerance, "Stop departure fuel")
    close(route["distance_miles"], distance, distance_tolerance, "Total road mileage")
    close(fuel["consumed_gallons"], distance / 10, tolerance, "Total consumed gallons")
    close(fuel["purchased_gallons"], bought, tolerance, "Total purchased gallons")
    close(fuel["arrival_gallons"], remaining, tolerance, "Final fuel")
    close(initial + bought - number(fuel["consumed_gallons"], "consumed gallons"),
          remaining, tolerance, "Fuel conservation")
    close(fuel["total_money_spent_usd"], spent, D(0), "Total purchase spending")
    price = expected_request.get("initial_fuel_price_usd_per_gallon")
    used = min(initial, distance / 10)
    initial_cost = fuel["initial_fuel_consumed_cost_usd"]
    total_cost = fuel["total_fuel_consumption_cost_usd"]
    if price is not None or used == 0:
        initial_price = number(price or 0, "starting price")
        require(initial_price >= 0, "Negative starting price")
        require(initial_cost is not None and total_cost is not None, "Consumed-fuel value is missing")
        require(receipt_matches(number(initial_cost, "initial consumed cost"), used,
                                initial_price, tolerance), "Starting fuel valuation is inconsistent")
        close(total_cost, spent + number(initial_cost, "initial consumed cost"), D(0), "Total consumed-fuel value")
    elif "initial_fuel_price_usd_per_gallon" in expected_request:
        require(initial_cost is None and total_cost is None, "Unknown starting price must not be invented")
    else:
        # Without the original request the price cannot be independently checked.
        require((initial_cost is None) == (total_cost is None), "Inconsistent missing-price fields")
        if initial_cost is not None:
            require(number(initial_cost, "initial consumed cost") >= 0, "Negative starting fuel value")
            close(total_cost, spent + number(initial_cost, "initial consumed cost"), D(0), "Consumed-fuel total")
    return {"verified": True, "stops": len(stops), "purchased_gallons": str(bought),
            "consumed_gallons": str(distance / 10), "purchase_cost_usd": str(spent),
            "includes_estimated_prices": includes_estimated_prices,
            "starting_price_independently_checked": price is not None or used == 0}
