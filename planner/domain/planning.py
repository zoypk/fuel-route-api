"""Road-verified planning, with at most three routing lookups per request.

Purchases are exact on a fixed itinerary. Station selection remains a bounded
heuristic: local corridor expansion and one optional road-verified alternative
improve robustness without claiming a global road-network optimum.
"""
from collections.abc import Callable
from dataclasses import dataclass, replace
from decimal import Decimal
import math
from typing import Protocol
from .errors import PlanningError
from .geometry import candidates_on_route
from .optimizer import money, optimize_fuel
from .types import FuelPlan, Offer, Point, RoadRoute, Station, meters_to_miles, MPG


class Router(Protocol):
    def route(self, points: list[Point]) -> RoadRoute: ...


@dataclass(frozen=True)
class Itinerary:
    base: RoadRoute
    route: RoadRoute
    fuel: FuelPlan
    actual_offers: list[Offer]
    candidates: list[Offer]
    verification_attempts: int
    repaired: bool
    effective_corridor_miles: float = 0.0
    corridor_expanded: bool = False
    cost_comparison_attempted: bool = False
    cost_comparison_accepted: bool = False
    cost_comparison_error: str | None = None
    cost_comparison_savings: Decimal = Decimal(0)
    repair_reason: str | None = None


def offers_on_itinerary(route: RoadRoute, selected: list[Offer]) -> list[Offer]:
    if len(route.leg_meters) != len(selected) + 1:
        raise PlanningError("routing_invalid_response", "Road-leg count does not match the selected stations.", 502)
    running = Decimal(0)
    output = []
    for offer, leg in zip(selected, route.leg_meters):
        running += meters_to_miles(leg)
        output.append(Offer(offer.station, running, offer.offset_miles))
    return output


def billed_cost(plan: FuelPlan) -> Decimal:
    """The API's objective: sum of individually cent-rounded purchases."""
    return sum((Decimal(money(p.exact_cost)) for p in plan.purchases), Decimal(0))


def _alternative_selection(itinerary: Itinerary, initial: Decimal,
                           max_waypoints: int, candidates: list[Offer]) -> list[Offer] | None:
    """Rank the full permitted corridor and single-stop removals locally.

    A projected estimate is a ranking heuristic, NOT a bound on road costs.
    Never replace a verified result until the replacement itself is verified.
    Work is bounded by the waypoint limit; no additional HTTP calls here.
    """
    selected_ids = tuple(o.station.id for o in itinerary.actual_offers)
    incumbent_cost = billed_cost(itinerary.fuel)
    best_key = None
    best = None
    # A feasible narrow corridor can miss cheaper stations farther from the road.
    exclusions = [None]
    if itinerary.route.miles > itinerary.base.miles + Decimal("0.01"):
        exclusions.extend(sorted(set(selected_ids)))
    for excluded in exclusions:
        remaining = [o for o in candidates if o.station.id != excluded]
        try:
            projected = optimize_fuel(itinerary.base.miles, remaining, initial)
        except PlanningError as exc:
            if exc.code != "no_feasible_fuel_plan":
                raise
            continue
        replacement = [p.offer for p in projected.purchases]
        if not replacement or len(replacement) + 2 > max_waypoints:
            continue
        if tuple(o.station.id for o in replacement) == selected_ids:
            continue
        # A cent is the smallest observable saving in the response.
        if billed_cost(projected) >= incumbent_cost:
            continue
        key = (billed_cost(projected), sum(o.offset_miles for o in replacement),
               len(replacement), tuple(o.station.id for o in replacement))
        if best_key is None or key < best_key:
            best_key, best = key, replacement
    return best


def _compare_one_alternative(itinerary: Itinerary, start: Point, finish: Point,
                             initial: Decimal, router: Router,
                             max_waypoints: int, candidates: list[Offer],
                             corridor_miles: float) -> Itinerary:
    selected = _alternative_selection(itinerary, initial, max_waypoints, candidates)
    if selected is None:
        return itinerary
    attempted = replace(itinerary, verification_attempts=2, cost_comparison_attempted=True)
    try:
        route = router.route([start, *[o.station.point for o in selected], finish])
        actual = offers_on_itinerary(route, selected)
        fuel = optimize_fuel(route.miles, actual, initial)
    except PlanningError as exc:
        # Optional improvement failure must not discard an already verified plan.
        return replace(attempted, cost_comparison_error=exc.code)
    old_cost, new_cost = billed_cost(itinerary.fuel), billed_cost(fuel)
    if (new_cost, fuel.exact_cost, route.distance_meters) < (
            old_cost, itinerary.fuel.exact_cost, itinerary.route.distance_meters):
        return replace(attempted, route=route, fuel=fuel, actual_offers=actual,
                       candidates=candidates, effective_corridor_miles=corridor_miles,
                       corridor_expanded=(itinerary.corridor_expanded or
                                          corridor_miles > itinerary.effective_corridor_miles),
                       cost_comparison_accepted=True,
                       cost_comparison_savings=old_cost-new_cost)
    return attempted


def _repair_selection(base: RoadRoute, candidates: list[Offer], selected: list[Offer],
                      initial: Decimal, reason: str, max_waypoints: int) -> list[Offer] | None:
    """Choose one different itinerary locally; the caller has one lookup left.

    NoRoute/NoSegment does not identify the bad stop. Try deleting one selected
    station at a time and rank feasible variants; do not pretend to know which
    stop is inaccessible. Range failures use a conservative 450-mile projection.
    Neither heuristic is a promise of recovery; actual roads must still verify.
    """
    selected_ids = tuple(o.station.id for o in selected)
    exclusions = sorted(set(selected_ids)) if reason == "no_road_route" else [None]
    best = None
    best_key = None
    for excluded in exclusions:
        remaining = [o for o in candidates if o.station.id != excluded]
        try:
            if reason == "no_road_route":
                projected = optimize_fuel(base.miles, remaining, initial)
            else:
                projected = optimize_fuel(base.miles, remaining,
                                          min(initial * Decimal("0.9"), Decimal(45)),
                                          Decimal(45))
        except PlanningError as exc:
            if exc.code != "no_feasible_fuel_plan":
                raise
            continue
        replacement = [p.offer for p in projected.purchases]
        identities = tuple(o.station.id for o in replacement)
        if not replacement or identities == selected_ids or len(replacement) + 2 > max_waypoints:
            continue
        key = (billed_cost(projected), sum(o.offset_miles for o in replacement),
               len(replacement), identities)
        if best_key is None or key < best_key:
            best_key, best = key, replacement
    return best


def plan_itinerary(start: Point, finish: Point, initial_gallons: Decimal,
                   corridor_miles: float, stations: list[Station], router: Router,
                   max_waypoints: int = 80,
                   max_corridor_miles: float | None = None, *,
                   estimated_stations: Callable[[], list[Station]] | None = None) -> Itinerary:
    limit = corridor_miles if max_corridor_miles is None else max_corridor_miles
    if (not math.isfinite(corridor_miles) or not math.isfinite(limit)
            or not 0 < corridor_miles <= limit <= 10):
        raise PlanningError("invalid_corridor", "Require 0 < corridor_miles <= max_corridor_miles <= 10.", 400)
    if start.lonlat == finish.lonlat:
        base = RoadRoute((start.lonlat, finish.lonlat), 0, 0, (0,), (0,), (0, 0))
    else:
        base = router.route([start, finish])
    # No search, projection, or station detour can improve a zero-purchase trip.
    if base.miles <= initial_gallons * MPG:
        fuel = optimize_fuel(base.miles, [], initial_gallons)
        return Itinerary(base, base, fuel, [], [], 0, False,
                         effective_corridor_miles=corridor_miles)
    if not stations:
        raise PlanningError("station_data_not_ready", "No stations have usable coordinates. Run enrich_stations or import_coordinates.", 503)

    # Build the spatial projection once, then widen locally only on infeasibility.
    broad = candidates_on_route(base, stations, limit)
    estimates = None
    radius = corridor_miles
    while True:
        candidates = [o for o in broad if o.offset_miles <= radius]
        try:
            preliminary = optimize_fuel(base.miles, candidates, initial_gallons)
            break
        except PlanningError as exc:
            if exc.code != "no_feasible_fuel_plan":
                raise
            if radius < limit:
                radius = min(limit, radius * 2)
                continue
            # Retain the quoted price plan whenever the supplied stations can span the route.
            estimates = candidates_on_route(base, estimated_stations(), limit) if estimated_stations else []
            if not estimates:
                raise
            broad.extend(estimates)
            candidates = broad
            preliminary = optimize_fuel(base.miles, candidates, initial_gallons)
            break
    selected = [p.offer for p in preliminary.purchases]
    repair_reason = None
    for attempt in range(2):
        if len(selected) + 2 > max_waypoints:
            raise PlanningError("too_many_stops", "The fuel plan exceeds the provider waypoint limit.")
        try:
            route = router.route([start, *[o.station.point for o in selected], finish])
            actual = offers_on_itinerary(route, selected)
            fuel = optimize_fuel(route.miles, actual, initial_gallons)
        except PlanningError as exc:
            # Only station accessibility and actual fuel gaps are repairable.
            # Never spend another request on a timeout, rate limit or bad schema.
            if exc.code not in {"no_road_route", "no_feasible_fuel_plan"}:
                raise
            details = {"base_route_available": True, "verification_error": exc.code,
                       "candidate_stations": len(candidates), "last_gap": exc.details}
            if attempt == 1:
                raise PlanningError("no_verified_fuel_plan",
                    "The base route exists, but fuel stops could not be verified within the three-call budget.",
                    details=details) from exc
            # Projection may have looked feasible inside the narrow corridor.
            # Road verification can invalidate it, so include ALL candidates the
            # request permits before choosing the single bounded repair.
            radius = limit
            candidates = [o for o in broad if o.offset_miles <= radius]
            replacement = _repair_selection(base, candidates, selected, initial_gallons,
                                            exc.code, max_waypoints)
            if replacement is None and estimates is None and estimated_stations:
                estimates = candidates_on_route(base, estimated_stations(), limit)
                if estimates:
                    candidates.extend(estimates)
                    replacement = _repair_selection(base, candidates, selected, initial_gallons,
                                                    exc.code, max_waypoints)
            if replacement is None:
                details.update(candidate_stations=len(candidates), effective_corridor_miles=radius)
                raise PlanningError("no_verified_fuel_plan",
                    "The base route exists, but no different feasible fuel-stop repair is available.",
                    details=details) from exc
            selected, repair_reason = replacement, exc.code
            continue
        result = Itinerary(base, route, fuel, actual, candidates, attempt + 1,
                           repair_reason is not None,
                           effective_corridor_miles=radius,
                           corridor_expanded=radius > corridor_miles,
                           repair_reason=repair_reason)
        # A repair has already consumed call three; never compare after a repair.
        if attempt == 0:
            return _compare_one_alternative(result, start, finish, initial_gallons,
                                            router, max_waypoints, broad, limit)
        return result
    raise AssertionError("Unreachable: the bounded verification loop must return or raise")
