"""Shared JSON presentation for the Django service and the offline domain demo.

No HTTP, ORM or framework imports. This lets the demo exercise the same accounting
and response representation without pretending to execute a DRF endpoint.
"""
from dataclasses import asdict
from decimal import Decimal
from .domain.optimizer import money
from .domain.comparison import fill_at_each_stop
from .domain.errors import PlanningError
from .domain.types import meters_to_miles, RouteInput, Station
from .domain.planning import Itinerary


def station_identifiers(station: Station) -> dict[str, str | None]:
    return {"station_id": station.id,
            "opis_id": None if station.estimated_price_source else station.id}


def purchase_comparison(spec: RouteInput, itinerary: Itinerary, spent: Decimal) -> dict | None:
    # Optional explanations must not discard a successfully verified plan.
    try:
        baseline = fill_at_each_stop(itinerary.fuel, itinerary.actual_offers, spec.initial_gallons)
    except PlanningError:
        return None
    baseline_spent = sum((Decimal(money(p.exact_cost)) for p in baseline.purchases), Decimal(0))
    estimated = any(p.offer.station.estimated_price_source
                    for p in (*itinerary.fuel.purchases, *baseline.purchases))
    return {
        "baseline": "fill_at_each_visited_station",
        "definition": "Top up at every visited station, capped at fuel needed to finish with the same arrival fuel.",
        "same_road_itinerary": True,
        "same_initial_and_final_fuel": True,
        "baseline_money_spent_usd": money(baseline_spent),
        "optimized_money_spent_usd": money(spent),
        "savings_usd": money(baseline_spent - spent),
        "includes_estimated_prices": bool(estimated),
        "scope": "Purchase schedule on this itinerary only; excludes alternative roads, time and wear costs. Totals sum per-purchase cent rounding.",
    }


def format_itinerary(spec: RouteInput, itinerary: Itinerary, status: dict, metrics: dict) -> dict:
    base, final_route, final_fuel = itinerary.base, itinerary.route, itinerary.fuel
    offers, actual_offers = itinerary.candidates, itinerary.actual_offers
    verification_attempts, repaired = itinerary.verification_attempts, itinerary.repaired
    spent = sum((Decimal(money(p.exact_cost)) for p in final_fuel.purchases), Decimal(0))
    initial_used = min(spec.initial_gallons, final_fuel.consumed_gallons)
    initial_cost = (Decimal(money(initial_used * spec.initial_price)) if spec.initial_price is not None else None)
    if initial_used == 0:
        initial_cost = Decimal(0)
    fuel_stops = []
    includes_estimates = any(p.offer.station.estimated_price_source for p in final_fuel.purchases)
    comparison = purchase_comparison(spec, itinerary, spent)
    for number, purchase in enumerate(final_fuel.purchases, 1):
        o, s = purchase.offer, purchase.offer.station
        fuel_stops.append({
            "sequence": number, **station_identifiers(s), "name": s.name, "address": s.address,
            "city": s.city, "state": s.state, "latitude": s.latitude, "longitude": s.longitude,
            "route_mile": round(float(o.miles), 3), "base_route_offset_miles": round(o.offset_miles, 3),
            "price_usd_per_gallon": str(s.price), "gallons_to_buy": str(round(purchase.gallons, 6)),
            "arrival_fuel_gallons": str(round(purchase.arrival_gallons, 6)),
            "departure_fuel_gallons": str(round(purchase.departure_gallons, 6)),
            "cost_usd": money(purchase.exact_cost), "coordinate_source": s.source,
            "price_estimated": s.estimated_price_source is not None,
            "price_source": s.estimated_price_source or "assessment_csv",
            "price_date": s.estimated_price_date.isoformat() if s.estimated_price_date else None,
        })
    warnings = [
        "Prices are a static assessment snapshot, not current pump prices; the source supplies no timestamp or fuel-grade field.",
        "Cost optimality is conditional on the returned itinerary and imported station locations, not all possible US road routes.",
        "OSRM driving is a car profile, not a truck-clearance or hazardous-materials route.",
        "The 500-mile range assumes constant 10 mpg and no reserve. Check current conditions before driving.",
        "Feasibility uses OSRM road-snapped waypoints; pump access beyond those points is not modeled.",
    ]
    if comparison is None:
        warnings.append("The optional purchase comparison is unavailable; the verified route and fuel purchases are retained.")
    if status["unlocated_stations"]:
        warnings.append(f'{status["unlocated_stations"]} source stations lack coordinates and were excluded; geographic coverage is incomplete.')
    if includes_estimates:
        warnings.append("The supplied prices could not cover this trip within the tank range. "
                        "Marked stops use dated regional EIA on-highway diesel estimates. "
                        "Confirm fuel availability and the current price with the station.")
    if initial_used and spec.initial_price is None:
        warnings.append("Initial fuel is treated as already paid for. Total money spent includes only purchases on this trip; supply an initial fuel price to value all consumed fuel.")
    if itinerary.corridor_expanded:
        warnings.append(f"The candidate search expanded locally to {itinerary.effective_corridor_miles:g} miles during planning, cost comparison or road-verification repair.")
    if itinerary.cost_comparison_error:
        warnings.append("The optional cheaper-itinerary comparison failed; the previously road-verified feasible plan is retained.")
    if itinerary.repair_reason == "no_road_route":
        warnings.append("The initially selected stations were not routable; one alternative itinerary was road-verified within the three-call budget.")
    if itinerary.repair_reason == "no_feasible_fuel_plan":
        warnings.append("Station selection used a conservative 450-mile planning repair; the final purchase schedule uses the actual 500-mile tank limit.")
    attribution = ["Routing: OSRM; road data © OpenStreetMap contributors (ODbL)",
                   "City lookup: GeoNames (CC BY); boundaries: US Census Bureau",
                   "Station coordinates: individual sources listed per stop; assessment prices: supplied CSV"]
    if includes_estimates:
        attribution.append("Estimated prices: US Energy Information Administration")
    return {
        "start": asdict(spec.start), "finish": asdict(spec.finish),
        "vehicle": {"mpg": 10, "tank_gallons": 50, "maximum_range_miles": 500,
                    "initial_fuel_gallons": str(spec.initial_gallons), "reserve_gallons": 0},
        "route": {
            "distance_miles": round(float(final_route.miles), 3),
            "base_distance_miles": round(float(base.miles), 3),
            "extra_miles_vs_base": round(float(final_route.miles-base.miles), 3),
            "duration_seconds": round(final_route.duration_seconds),
            "geometry": {"type": "LineString", "coordinates": final_route.coordinates},
            "road_legs_miles": [round(float(meters_to_miles(d)), 4) for d in final_route.leg_meters],
            "waypoints": [{**station_identifiers(o.station), "latitude": o.station.latitude,
                           "longitude": o.station.longitude} for o in actual_offers],
            "snapping_distances_meters": list(final_route.snap_distances_meters),
            "fuel_feasibility_verified": True,
            "distance_basis": "OSRM road-snapped waypoint distances, including routed station detours",
        },
        "fuel_stops": fuel_stops,
        "fuel": {
            "currency": "USD", "price_unit": "USD per US gallon",
            "consumed_gallons": str(round(final_fuel.consumed_gallons, 6)),
            "purchased_gallons": str(round(final_fuel.purchased_gallons, 6)),
            "arrival_gallons": str(round(final_fuel.final_gallons, 6)),
            "total_money_spent_usd": money(spent),
            "includes_estimated_prices": includes_estimates,
            "total_money_spent_definition": (
                "estimated trip purchases including regional benchmark prices; excludes prepaid initial fuel"
                if includes_estimates else "sum of rounded fuel purchases made on this trip; excludes prepaid initial fuel"),
            "initial_fuel_consumed_cost_usd": money(initial_cost) if initial_cost is not None else None,
            "total_fuel_consumption_cost_usd": money(spent + initial_cost) if initial_cost is not None else None,
        },
        "optimization": {
            "purchase_algorithm": "next-strictly-cheaper-station greedy",
            "purchase_optimality": "exact for the returned ordered itinerary before per-purchase cent rounding",
            "station_selection": "base-route corridor projection with road verification; heuristic for access detours",
            "candidate_stations": len(offers), "corridor_miles": spec.corridor_miles,
            "verification_attempts": verification_attempts, "conservative_repair_used": itinerary.repair_reason == "no_feasible_fuel_plan",
            "repair_used": repaired, "repair_reason": itinerary.repair_reason,
            "max_corridor_miles": spec.max_corridor_miles,
            "effective_corridor_miles": itinerary.effective_corridor_miles,
            "corridor_expanded": itinerary.corridor_expanded,
            "cost_comparison_attempted": itinerary.cost_comparison_attempted,
            "cost_comparison_accepted": itinerary.cost_comparison_accepted,
            "cost_comparison_error": itinerary.cost_comparison_error,
            "cost_comparison_savings_usd": money(itinerary.cost_comparison_savings),
        },
        "purchase_comparison": comparison,
        "dataset": status, "warnings": warnings,
        "attribution": attribution,
        "metrics": metrics,
    }
