"""Assessment regressions: real planner, synthetic projections and road responses."""
from dataclasses import replace
from decimal import Decimal as D
from unittest.mock import patch
import pytest
from planner.domain.errors import PlanningError
from planner.domain.planning import plan_itinerary, billed_cost
from planner.domain.types import Point
from .helpers import offer
from .test_planning import FakeRouter, road


class ErrorRouter(FakeRouter):
    def route(self, points):
        value = super().route(points)
        if isinstance(value, Exception):
            raise value
        return value


def plan(candidates, router, maximum=10):
    with patch("planner.domain.planning.candidates_on_route", return_value=candidates):
        return plan_itinerary(Point(36, -100), Point(36, -90), D(50), 3,
                              [o.station for o in candidates], router,
                              max_corridor_miles=maximum)


def test_unroutable_selected_station_recovers_in_three_calls():
    candidates = [offer(400, 3, "good"), offer(450, 2, "bad")]
    router = ErrorRouter([road(900), PlanningError("no_road_route", "NoSegment"), road(400, 500)])
    result = plan(candidates, router)
    assert billed_cost(result.fuel) == D("120")
    assert [p.offer.station.id for p in result.fuel.purchases] == ["good"]
    assert len(router.requests) == 3
    assert result.repair_reason == "no_road_route"
    assert not result.cost_comparison_attempted


def test_verification_failure_expands_candidate_corridor_before_repair():
    candidates = [replace(offer(499, 2, "edge"), offset_miles=1),
                  replace(offer(400, 3, "wider"), offset_miles=5)]
    router = ErrorRouter([road(900), road(501, 401), road(405, 100, 400)])
    result = plan(candidates, router)
    assert billed_cost(result.fuel) == D("81.50")
    assert len(router.requests) == 3
    assert result.corridor_expanded
    assert result.effective_corridor_miles == 10
    assert result.repair_reason == "no_feasible_fuel_plan"
    assert not result.cost_comparison_attempted


def test_repair_still_honors_explicit_corridor_cap():
    candidates = [replace(offer(499, 2, "edge"), offset_miles=1),
                  replace(offer(400, 3, "wider"), offset_miles=5)]
    router = ErrorRouter([road(900), road(501, 401)])
    with pytest.raises(PlanningError, match="no different feasible") as error:
        plan(candidates, router, maximum=3)
    assert error.value.code == "no_verified_fuel_plan"
    assert len(router.requests) == 2


@pytest.mark.parametrize("code,status", [("routing_timeout", 504), ("provider_rate_limited", 503),
                                         ("routing_invalid_response", 502), ("routing_unavailable", 502)])
def test_station_verification_does_not_retry_unrelated_provider_errors(code, status):
    router = ErrorRouter([road(900), PlanningError(code, "test", status)])
    with pytest.raises(PlanningError) as error:
        plan([offer(400, 3), offer(450, 2)], router)
    assert error.value.code == code
    assert len(router.requests) == 2


def test_unroutable_repair_failure_is_distinguished_from_base_route_failure():
    router = ErrorRouter([road(900), PlanningError("no_road_route", "first"),
                          PlanningError("no_road_route", "second")])
    with pytest.raises(PlanningError) as error:
        plan([offer(400, 3), offer(450, 2)], router)
    assert error.value.code == "no_verified_fuel_plan"
    assert error.value.details["base_route_available"] is True
    assert len(router.requests) == 3


def test_base_no_route_never_triggers_station_repair():
    router = ErrorRouter([PlanningError("no_road_route", "base")])
    with pytest.raises(PlanningError) as error:
        plan([offer(400, 3)], router)
    assert error.value.code == "no_road_route"
    assert len(router.requests) == 1


def test_no_different_accessibility_repair_stops_after_two_calls():
    router = ErrorRouter([road(900), PlanningError("no_road_route", "station")])
    with pytest.raises(PlanningError) as error:
        plan([offer(400, 3)], router)
    assert error.value.code == "no_verified_fuel_plan"
    assert len(router.requests) == 2
