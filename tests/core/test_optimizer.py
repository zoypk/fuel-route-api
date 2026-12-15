from decimal import Decimal as D
import random
import unittest
from planner.domain.errors import PlanningError
from planner.domain.optimizer import money, optimize_fuel
from .helpers import offer


def discrete_oracle(distance, stations, initial, capacity):
    """Independent exhaustive DP on integer fuel states, not the greedy algorithm."""
    points = sorted(stations) + [(distance, None)]
    costs = {initial: D(0)}
    previous = 0
    for position, price in points:
        gap = position - previous
        arrivals = {fuel-gap: cost for fuel, cost in costs.items() if fuel >= gap}
        if not arrivals:
            return None
        if price is None:
            return min(arrivals.values())
        costs = {}
        for fuel, cost in arrivals.items():
            for target in range(fuel, capacity+1):
                candidate = cost + (target-fuel)*price
                costs[target] = min(costs.get(target, D("Infinity")), candidate)
        previous = position


class OptimizerTests(unittest.TestCase):
    def test_short_trip_needs_no_purchase(self):
        plan = optimize_fuel(D(350), [offer(100, 2)])
        self.assertEqual(plan.exact_cost, 0)
        self.assertEqual(plan.final_gallons, 15)

    def test_example_partial_purchases(self):
        plan = optimize_fuel(D(1100), [offer(400, 3), offer(700, 2)])
        self.assertEqual([p.gallons for p in plan.purchases], [D(20), D(40)])
        self.assertEqual(plan.exact_cost, 140)
        self.assertEqual(plan.consumed_gallons, 110)
        self.assertEqual(plan.final_gallons, 0)

    def test_initial_fuel_is_not_charged_twice(self):
        self.assertEqual(optimize_fuel(D(500), []).exact_cost, 0)

    def test_exactly_500_miles_between_purchases(self):
        plan = optimize_fuel(D(1500), [offer(500, 3), offer(1000, 2)])
        self.assertEqual(plan.purchased_gallons, 100)
        self.assertEqual(plan.exact_cost, 250)

    def test_over_range_gap_rejected(self):
        with self.assertRaises(PlanningError):
            optimize_fuel(D("1000.0001"), [offer(500, 3)])

    def test_no_stations_long_route(self):
        with self.assertRaises(PlanningError):
            optimize_fuel(D(501), [])

    def test_partial_initial_tank(self):
        plan = optimize_fuel(D(600), [offer(100, 4), offer(400, 2)], D(10))
        self.assertEqual(plan.purchased_gallons, 50)
        self.assertEqual(plan.exact_cost, 160)

    def test_cannot_reach_first_station(self):
        with self.assertRaises(PlanningError):
            optimize_fuel(D(600), [offer(101, 4)], D(10))

    def test_empty_tank_origin_station(self):
        plan = optimize_fuel(D(100), [offer(0, 3)], D(0))
        self.assertEqual(plan.exact_cost, 30)

    def test_cheaper_station_beyond_range(self):
        plan = optimize_fuel(D(1200), [offer(100, 5), offer(500, 4), offer(1050, 1), offer(900, 6)])
        self.assertTrue(all(p.departure_gallons <= 50 for p in plan.purchases))
        self.assertEqual(plan.final_gallons, 0)

    def test_duplicate_positions_choose_cheapest(self):
        plan = optimize_fuel(D(700), [offer(400, 4, "a"), offer(400, 2, "b")])
        self.assertEqual(plan.purchases[0].offer.station.id, "b")
        self.assertEqual(plan.exact_cost, 40)

    def test_equal_price_ties_do_not_force_extra_purchases(self):
        plan = optimize_fuel(D(700), [offer(300, 3), offer(400, 3), offer(500, 3)])
        self.assertEqual(len(plan.purchases), 1)
        self.assertEqual(plan.exact_cost, 60)

    def test_dense_equal_price_offers_do_not_exhaust_waypoint_budget(self):
        plan = optimize_fuel(D(1500), [offer(mile, "6.942") for mile in range(10, 1500, 10)])
        self.assertEqual([purchase.offer.miles for purchase in plan.purchases], [D(500), D(1000)])
        self.assertEqual(plan.purchased_gallons, D(100))
        self.assertEqual(plan.exact_cost, D("694.20"))

    def test_out_of_trip_stations_are_ignored(self):
        plan = optimize_fuel(D(100), [offer(-1, 1), offer(101, 1), offer(100, 1)])
        self.assertFalse(plan.purchases)

    def test_zero_trip(self):
        plan = optimize_fuel(D(0), [], D(0))
        self.assertEqual(plan.consumed_gallons, 0)
        self.assertEqual(plan.final_gallons, 0)

    def test_invalid_inputs(self):
        for distance, initial, capacity, mpg in [(D(-1), D(1), D(50), D(10)), (D(10), D(51), D(50), D(10)),
                (D(10), D(0), D(50), D(0)), (D("NaN"), D(0), D(50), D(10)), (D(10), D("Infinity"), D(50), D(10))]:
            with self.subTest(distance=distance, initial=initial, mpg=mpg):
                with self.assertRaises(PlanningError):
                    optimize_fuel(distance, [], initial, capacity, mpg)

    def test_invalid_price(self):
        for price in [0, -1, "NaN", "Infinity"]:
            with self.subTest(price=price), self.assertRaises(PlanningError):
                optimize_fuel(D(700), [offer(400, price)])

    def test_currency_uses_half_up(self):
        self.assertEqual(money(D("1.005")), "1.01")
        self.assertEqual(money(D("2.004")), "2.00")

    def test_against_independent_dp_500_random_cases(self):
        rng = random.Random(2048)
        for case in range(500):
            capacity = rng.randint(2, 9)
            initial = rng.randint(0, capacity)
            distance = rng.randint(1, 35)
            positions = sorted(rng.sample(range(distance), rng.randint(0, min(10, distance))))
            stations = [(position, D(rng.randint(1, 12))/2) for position in positions]
            optimum = discrete_oracle(distance, stations, initial, capacity)
            with self.subTest(case=case, stations=stations, capacity=capacity, initial=initial):
                if optimum is None:
                    with self.assertRaises(PlanningError):
                        optimize_fuel(D(distance), [offer(m, p) for m, p in stations], D(initial), D(capacity), D(1))
                else:
                    plan = optimize_fuel(D(distance), [offer(m, p) for m, p in stations], D(initial), D(capacity), D(1))
                    self.assertEqual(plan.exact_cost, optimum)
                    self.assertEqual(D(initial) + plan.purchased_gallons - plan.consumed_gallons, plan.final_gallons)
                    self.assertTrue(all(D(0) <= p.arrival_gallons <= p.departure_gallons <= capacity for p in plan.purchases))
