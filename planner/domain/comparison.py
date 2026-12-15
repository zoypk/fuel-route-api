"""A simple fuel-purchase baseline on the exact same verified road itinerary."""
from decimal import Decimal

from .errors import PlanningError
from .optimizer import EPSILON
from .types import FuelPlan, Offer, Purchase, MPG, TANK_GALLONS


def fill_at_each_stop(optimized: FuelPlan, offers: list[Offer],
                      initial_gallons: Decimal) -> FuelPlan:
    """Top up at each visited station, capped at fuel needed for the same finish.

    This is a named behavioral baseline, not another route optimization. Keeping
    the road itinerary AND final tank inventory equal avoids counting unused
    fuel as savings. All positions come from verified road legs, not projection.
    """
    fuel, previous_miles = initial_gallons, Decimal(0)
    purchases = []
    for offer in offers:
        # Apply the solver's endpoint convention despite provider leg rounding.
        if not Decimal(0) <= offer.miles < optimized.distance_miles:
            continue
        needed = (offer.miles - previous_miles) / MPG
        if needed < 0 or needed > fuel + EPSILON:
            raise PlanningError("invalid_comparison_itinerary", "Comparison requires reachable ordered stations.", 500)
        fuel = max(Decimal(0), fuel - needed)
        remaining = (optimized.distance_miles - offer.miles) / MPG + optimized.final_gallons
        target = min(TANK_GALLONS, remaining)
        buy = max(Decimal(0), target - fuel)
        if buy > EPSILON:
            purchases.append(Purchase(offer, fuel, buy, fuel + buy, buy * offer.station.price))
            fuel += buy
        previous_miles = offer.miles
    fuel -= (optimized.distance_miles - previous_miles) / MPG
    if abs(fuel - optimized.final_gallons) > EPSILON:
        raise PlanningError("invalid_comparison_itinerary", "Comparison must finish with matching fuel.", 500)
    return FuelPlan(tuple(purchases), optimized.distance_miles, optimized.consumed_gallons,
                    sum((p.gallons for p in purchases), Decimal(0)), max(Decimal(0), fuel),
                    sum((p.exact_cost for p in purchases), Decimal(0)))
