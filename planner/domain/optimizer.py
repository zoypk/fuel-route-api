"""Exact continuous-fuel optimization on an ordered, fixed one-dimensional itinerary.

Sort O(n log n); monotone stacks O(n); simulation O(n).
No HTTP, database, discretized fuel states, or approximation inside the solver.
"""
from decimal import Decimal, ROUND_HALF_UP
from .errors import PlanningError
from .types import FuelPlan, Offer, Purchase, MPG, TANK_GALLONS

ZERO = Decimal("0")
EPSILON = Decimal("0.000000001")


def money(value: Decimal) -> str:
    return str(value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def optimize_fuel(
    distance_miles: Decimal,
    offers: list[Offer],
    initial_gallons: Decimal = TANK_GALLONS,
    tank_gallons: Decimal = TANK_GALLONS,
    mpg: Decimal = MPG,
) -> FuelPlan:
    numeric = (distance_miles, initial_gallons, tank_gallons, mpg)
    if not all(x.is_finite() for x in numeric):
        raise PlanningError("invalid_fuel_model", "Fuel-model inputs must be finite.", 400)
    if distance_miles < 0 or mpg <= 0 or tank_gallons <= 0:
        raise PlanningError("invalid_fuel_model", "Invalid distance, capacity, or efficiency.", 400)
    if not ZERO <= initial_gallons <= tank_gallons:
        raise PlanningError("invalid_initial_fuel", "Initial fuel must fit in the tank.", 400)

    # The cheapest offer at a coincident position dominates all others.
    by_position: dict[Decimal, Offer] = {}
    for offer in offers:
        if not offer.miles.is_finite() or not offer.station.price.is_finite():
            raise PlanningError("invalid_station", "Non-finite station price or position.", 500)
        if offer.station.price <= 0:
            raise PlanningError("invalid_station", "Station prices must be positive.", 500)
        if not ZERO <= offer.miles < distance_miles:
            continue
        previous = by_position.get(offer.miles)
        if previous is None or (offer.station.price, offer.station.id) < (
            previous.station.price, previous.station.id
        ):
            by_position[offer.miles] = offer
    ordered = [by_position[x] for x in sorted(by_position)]
    positions = [o.miles for o in ordered] + [distance_miles]
    prices = [o.station.price for o in ordered] + [ZERO]  # Destination is a zero-price sentinel.
    cheaper: list[int | None] = [None] * len(positions)
    affordable: list[int | None] = [None] * len(positions)
    stack: list[int] = []
    tie_stack: list[int] = []
    for i in range(len(positions) - 1, -1, -1):
        while stack and prices[stack[-1]] >= prices[i]:
            stack.pop()
        cheaper[i] = stack[-1] if stack else None
        stack.append(i)
        while tie_stack and prices[tie_stack[-1]] > prices[i]:
            tie_stack.pop()
        affordable[i] = tie_stack[-1] if tie_stack else None
        tie_stack.append(i)

    fuel, previous_miles = initial_gallons, ZERO
    purchases: list[Purchase] = []
    for i, position in enumerate(positions):
        needed = (position - previous_miles) / mpg
        if needed > fuel + EPSILON:
            raise PlanningError("no_feasible_fuel_plan", "No reachable priced station bridges a fuel gap.",
                details={"from_mile": str(previous_miles), "to_mile": str(position),
                         "available_range_miles": str(fuel * mpg)})
        fuel = max(ZERO, fuel - needed)
        previous_miles = position
        if i == len(ordered):
            break
        # Defer a purchase when the same price or better is within current fuel range.
        next_affordable = affordable[i]
        if next_affordable is not None and (positions[next_affordable] - position) / mpg <= fuel + EPSILON:
            continue
        next_i = cheaper[i]
        if next_i is not None and positions[next_i] - position <= tank_gallons * mpg:
            target = (positions[next_i] - position) / mpg
        else:
            target = min(tank_gallons, (distance_miles - position) / mpg)
        buy = max(ZERO, target - fuel)
        if buy > EPSILON:
            purchases.append(Purchase(ordered[i], fuel, buy, fuel + buy, buy * prices[i]))
            fuel += buy
    return FuelPlan(
        tuple(purchases), distance_miles, distance_miles / mpg,
        sum((p.gallons for p in purchases), ZERO), fuel,
        sum((p.exact_cost for p in purchases), ZERO),
    )
