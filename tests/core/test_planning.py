from decimal import Decimal as D
from unittest.mock import patch
import unittest
from planner.domain.errors import PlanningError
from planner.domain.planning import offers_on_itinerary, plan_itinerary
from planner.domain.types import Point, RoadRoute
from .helpers import offer


def road(*legs):
    meters = tuple(float(D(str(d))*D("1609.344")) for d in legs)
    return RoadRoute(((-100, 36), (-90, 36)), sum(meters), 20000, meters)

class FakeRouter:
    def __init__(self, routes):
        self.routes = list(routes)
        self.requests = []
    def route(self, points):
        self.requests.append(points)
        if len(self.requests) > len(self.routes):
            raise AssertionError("Unexpected extra routing call")
        return self.routes[len(self.requests)-1]

class PlanningTests(unittest.TestCase):
    def setUp(self):
        self.start, self.finish = Point(36, -100), Point(36, -90)
    def run_plan(self, router, candidates, initial=D(50), **kwargs):
        with patch("planner.domain.planning.candidates_on_route", return_value=candidates):
            return plan_itinerary(self.start, self.finish, initial, 3,
                                  [o.station for o in candidates], router, **kwargs)

    def test_one_call_without_fuel_purchase(self):
        router = FakeRouter([road(400)])
        plan = self.run_plan(router, [])
        self.assertEqual(len(router.requests), 1)
        self.assertFalse(plan.fuel.purchases)
        self.assertEqual(plan.fuel.final_gallons, D(10))

    def test_two_calls_verify_all_stops_in_one_request(self):
        router = FakeRouter([road(1100), road(405, 300, 405)])
        plan = self.run_plan(router, [offer(400, 3), offer(700, 2)])
        self.assertEqual(len(router.requests), 2)
        self.assertEqual(len(router.requests[1]), 4)
        self.assertAlmostEqual(float(plan.fuel.consumed_gallons), 111)
        self.assertAlmostEqual(float(plan.fuel.exact_cost), 142.5)
        self.assertTrue(all(p.departure_gallons <= 50 for p in plan.fuel.purchases))

    def test_conservative_repair_uses_third_and_final_call(self):
        # Cheap projected station at mile 499 looks reachable, but its access road
        # makes the first actual leg 501 miles. A 450-mile plan includes mile 400.
        candidates = [offer(400, 4, "near"), offer(499, 2, "cheap"), offer(800, 3, "later")]
        router = FakeRouter([road(1000), road(501, 301, 200), road(405, 100, 300, 200)])
        plan = self.run_plan(router, candidates)
        self.assertEqual(len(router.requests), 3)
        self.assertTrue(plan.repaired)
        self.assertEqual(plan.verification_attempts, 2)
        self.assertTrue(all(p.departure_gallons <= 50 for p in plan.fuel.purchases))
        self.assertAlmostEqual(float(plan.fuel.final_gallons), 0)

    def test_failed_repair_never_emits_infeasible_success(self):
        candidates = [offer(400, 4), offer(499, 2), offer(800, 3)]
        router = FakeRouter([road(1000), road(501, 301, 200), road(501, 100, 300, 200)])
        with self.assertRaises(PlanningError) as context: self.run_plan(router, candidates)
        self.assertEqual(context.exception.code, "no_verified_fuel_plan")
        self.assertEqual(len(router.requests), 3)

    def test_unrepairable_candidate_gap_stops_after_second_call(self):
        router = FakeRouter([road(900), road(501, 400)])
        with self.assertRaises(PlanningError) as context: self.run_plan(router, [offer(499, 2)])
        self.assertEqual(context.exception.code, "no_verified_fuel_plan")
        self.assertEqual(len(router.requests), 2)

    def test_missing_coordinate_data_explicit(self):
        router = FakeRouter([road(900)])
        with self.assertRaises(PlanningError) as context: self.run_plan(router, [])
        self.assertEqual(context.exception.code, "station_data_not_ready")

    def test_coincident_endpoints_need_zero_network_calls(self):
        router = FakeRouter([])
        plan = plan_itinerary(self.start, self.start, D(0), 3, [], router)
        self.assertEqual(plan.fuel.exact_cost, 0)
        self.assertFalse(router.requests)

    def test_partial_initial_fuel_checked_on_actual_first_leg(self):
        router = FakeRouter([road(600), road(101, 300, 201)])
        with self.assertRaises(PlanningError):
            self.run_plan(router, [offer(100, 3), offer(400, 2)], initial=D(10))
        # The repair may reuse the same selected stations; FakeRouter detects any
        # unbudgeted call, while the production client coalesces identical routes.

    def test_waypoint_budget_before_verification(self):
        router = FakeRouter([road(1100)])
        with self.assertRaises(PlanningError) as context:
            self.run_plan(router, [offer(400, 3), offer(700, 2)], max_waypoints=3)
        self.assertEqual(context.exception.code, "too_many_stops")
        self.assertEqual(len(router.requests), 1)

    def test_wrong_road_leg_count(self):
        with self.assertRaises(PlanningError): offers_on_itinerary(road(100), [offer(50, 3)])
