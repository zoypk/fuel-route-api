"""Regressions discovered in the independent application review."""
from dataclasses import replace
from decimal import Decimal as D
from unittest.mock import patch
import unittest
from planner.domain.errors import PlanningError
from planner.domain.planning import plan_itinerary
from planner.domain.types import Point
from .helpers import offer
from .test_planning import FakeRouter, road


class ReviewPlanningTests(unittest.TestCase):
    start, finish = Point(36, -100), Point(36, -90)

    def plan(self, candidates, routes, **kwargs):
        router = FakeRouter(routes)
        with patch("planner.domain.planning.candidates_on_route", return_value=candidates):
            result = plan_itinerary(self.start, self.finish, D(50), 3,
                                    [o.station for o in candidates], router, **kwargs)
        return result, router

    def test_cheap_pump_expensive_detour_is_replaced(self):
        candidates = [offer(400, 3, "on-route"), offer(450, "2.99", "detour")]
        result, router = self.plan(candidates, [road(900), road(470, 470), road(400, 500)])
        self.assertEqual(result.fuel.exact_cost, D(120))
        self.assertEqual(result.cost_comparison_savings, D("11.56"))
        self.assertTrue(result.cost_comparison_accepted)
        self.assertEqual([p.offer.station.id for p in result.fuel.purchases], ["on-route"])
        self.assertEqual(len(router.requests), 3)

    def test_more_expensive_alternative_never_replaces_verified_plan(self):
        result, router = self.plan([offer(400, 3, "a"), offer(450, "2.99", "b")],
                                  [road(900), road(470, 470), road(499, 499)])
        self.assertEqual(result.fuel.exact_cost, D("131.56"))
        self.assertTrue(result.cost_comparison_attempted)
        self.assertFalse(result.cost_comparison_accepted)
        self.assertEqual(len(router.requests), 3)

    def test_infeasible_alternative_preserves_verified_plan(self):
        result, _ = self.plan([offer(400, 3, "a"), offer(450, "2.99", "b")],
                             [road(900), road(470, 470), road(501, 450)])
        self.assertEqual(result.fuel.exact_cost, D("131.56"))
        self.assertEqual(result.cost_comparison_error, "no_feasible_fuel_plan")

    def test_optional_timeout_preserves_valid_plan(self):
        class TimeoutRouter(FakeRouter):
            def route(self, points):
                value = super().route(points)
                if isinstance(value, Exception):
                    raise value
                return value
        candidates = [offer(400, 3, "a"), offer(450, "2.99", "b")]
        router = TimeoutRouter([road(900), road(470, 470), PlanningError("routing_timeout", "test", 504)])
        with patch("planner.domain.planning.candidates_on_route", return_value=candidates):
            result = plan_itinerary(self.start, self.finish, D(50), 3,
                                    [o.station for o in candidates], router)
        self.assertEqual(result.cost_comparison_error, "routing_timeout")
        self.assertEqual(result.fuel.exact_cost, D("131.56"))
        self.assertEqual(len(router.requests), 3)

    def test_no_optional_call_without_detour(self):
        result, router = self.plan([offer(400, 3, "a"), offer(450, "2.99", "b")],
                                  [road(900), road(450, 450)])
        self.assertFalse(result.cost_comparison_attempted)
        self.assertEqual(len(router.requests), 2)

    def test_corridor_expands_locally_without_more_routing_calls(self):
        candidates = [replace(offer(400, 3), offset_miles=5)]
        result, router = self.plan(candidates, [road(800), road(405, 405)], max_corridor_miles=10)
        self.assertEqual(result.fuel.exact_cost, D(93))
        self.assertEqual(result.effective_corridor_miles, 6)
        self.assertTrue(result.corridor_expanded)
        self.assertEqual(len(router.requests), 2)

    def test_explicit_corridor_cap_is_respected(self):
        candidates = [replace(offer(400, 3), offset_miles=5)]
        with self.assertRaises(PlanningError) as error:
            self.plan(candidates, [road(800)], max_corridor_miles=3)
        self.assertEqual(error.exception.code, "no_feasible_fuel_plan")

    def test_corridor_never_exceeds_maximum(self):
        candidates = [replace(offer(400, 3), offset_miles=9.5)]
        result, _ = self.plan(candidates, [road(800), road(410, 410)], max_corridor_miles=10)
        self.assertEqual(result.effective_corridor_miles, 10)

    def test_cheaper_wider_corridor_is_verified_even_without_initial_detour(self):
        candidates = [offer(400, 3), replace(offer(450, 1), offset_miles=8)]
        result, router = self.plan(candidates, [road(800), road(400, 400), road(458, 358)],
                                   max_corridor_miles=10)
        self.assertTrue(result.corridor_expanded)
        self.assertEqual(result.effective_corridor_miles, 10)
        self.assertEqual(len(result.candidates), 2)
        self.assertAlmostEqual(float(result.fuel.exact_cost), 31.6)
        self.assertEqual(result.cost_comparison_savings, D("58.40"))
        self.assertTrue(result.cost_comparison_accepted)
        self.assertEqual(len(router.requests), 3)

    def test_cheaper_wider_corridor_rejected_when_road_access_is_infeasible(self):
        candidates = [offer(400, 3), replace(offer(450, 1), offset_miles=8)]
        result, router = self.plan(candidates, [road(800), road(400, 400), road(501, 315)],
                                   max_corridor_miles=10)
        self.assertEqual(result.fuel.exact_cost, D(90))
        self.assertFalse(result.cost_comparison_accepted)
        self.assertEqual(result.cost_comparison_error, "no_feasible_fuel_plan")
        self.assertEqual(len(router.requests), 3)

    def test_no_optional_call_when_wider_corridor_cannot_lower_cost(self):
        candidates = [offer(400, 3), replace(offer(450, 4), offset_miles=8)]
        result, router = self.plan(candidates, [road(800), road(400, 400)],
                                   max_corridor_miles=10)
        self.assertFalse(result.cost_comparison_attempted)
        self.assertEqual(len(router.requests), 2)

    def test_short_trip_skips_station_projection(self):
        router = FakeRouter([road(400)])
        with patch("planner.domain.planning.candidates_on_route", side_effect=AssertionError("not needed")):
            result = plan_itinerary(self.start, self.finish, D(50), 3, [offer(100, 3).station], router)
        self.assertEqual(result.fuel.exact_cost, 0)
        self.assertEqual(len(router.requests), 1)

    def test_invalid_corridor_rejected_before_provider(self):
        for radius, maximum in [(3, 2), (0, 10), (3, 11), (float("nan"), 10)]:
            router = FakeRouter([])
            with self.subTest(radius=radius), self.assertRaises(PlanningError):
                plan_itinerary(self.start, self.finish, D(50), radius, [], router, max_corridor_miles=maximum)
            self.assertEqual(len(router.requests), 0)

    def test_repair_cannot_also_start_cost_comparison(self):
        candidates = [offer(400, 4, "near"), offer(499, 2, "cheap"), offer(800, 3, "later"), offer(300, 5, "extra")]
        result, router = self.plan(candidates, [road(1000), road(501, 301, 200), road(405, 100, 300, 200)])
        self.assertTrue(result.repaired)
        self.assertFalse(result.cost_comparison_attempted)
        self.assertEqual(len(router.requests), 3)
