from dataclasses import replace
import unittest
from planner.domain.geometry import candidates_on_route, haversine_miles
from planner.domain.types import RoadRoute
from .helpers import offer


class GeometryTests(unittest.TestCase):
    def setUp(self):
        self.route = RoadRoute(((-100, 36), (-99, 36), (-98, 36)), 160934.4, 7200,
                               (160934.4,), (40233.6, 120700.8))

    def test_uses_road_distance_not_degree_distance(self):
        s = offer(0, 3, latitude=36, longitude=-99).station
        candidate = candidates_on_route(self.route, [s], 1)[0]
        self.assertAlmostEqual(float(candidate.miles), 25, places=2)

    def test_corridor_filters_far_stations(self):
        near = offer(0, 3, "near", latitude=36.005, longitude=-99.5).station
        far = offer(0, 1, "far", latitude=37, longitude=-99.5).station
        candidates = candidates_on_route(self.route, [near, far], 1)
        self.assertEqual([x.station.id for x in candidates], ["near"])
        self.assertGreater(candidates[0].offset_miles, .3)

    def test_fallback_when_annotations_missing(self):
        route = replace(self.route, segment_meters=())
        s = offer(0, 3, latitude=36, longitude=-99).station
        self.assertAlmostEqual(float(candidates_on_route(route, [s], 1)[0].miles), 50, places=2)

    def test_no_candidates(self):
        self.assertEqual(candidates_on_route(self.route, [], 3), [])

    def test_zero_length_route(self):
        route = replace(self.route, distance_meters=0)
        self.assertEqual(candidates_on_route(route, [offer(0, 3).station], 3), [])

    def test_repeated_vertices(self):
        route = RoadRoute(((-100, 36), (-100, 36), (-98, 36)), 160934.4, 7200, (160934.4,), (0, 160934.4))
        s = offer(0, 3, latitude=36, longitude=-99).station
        self.assertAlmostEqual(float(candidates_on_route(route, [s], 3)[0].miles), 50, places=1)

    def test_haversine_identity_and_known_distance(self):
        self.assertEqual(haversine_miles(36, -99, 36, -99), 0)
        self.assertAlmostEqual(haversine_miles(0, 0, 0, 1), 69.0934, places=3)
