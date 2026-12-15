from pathlib import Path
import tempfile
import unittest
import httpx
from planner.domain.errors import PlanningError
from planner.domain.types import Point
from planner.infrastructure.osrm import OSRMClient


def good_payload():
    return {"code": "Ok", "waypoints": [{"distance": 0}, {"distance": 0}], "routes": [{
        "distance": 1000, "duration": 100,
        "geometry": {"type": "LineString", "coordinates": [[-99, 36], [-98.99, 36]]},
        "legs": [{"distance": 1000, "annotation": {"distance": [1000]}}],
    }]}

class OSRMTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.path = Path(self.temp.name)
        self.points = [Point(36, -99), Point(36, -98.99)]
    def tearDown(self):
        self.temp.cleanup()
    def client(self, handler):
        client = OSRMClient("https://routing.invalid", self.path, "FuelRoute/test", min_interval=0,
                            transport=httpx.MockTransport(handler))
        self.addCleanup(client.close)
        return client

    def test_one_call_returns_geometry_and_distance(self):
        seen = []
        def handler(request):
            seen.append(request)
            return httpx.Response(200, json=good_payload())
        client = self.client(handler)
        route = client.route(self.points)
        self.assertEqual(route.distance_meters, 1000)
        self.assertEqual(route.segment_meters, (1000,))
        self.assertIn("-99.0000000,36.0000000;-98.9900000,36.0000000", seen[0].url.path)
        self.assertEqual(seen[0].url.params["overview"], "full")
        self.assertEqual(client.network_calls, 1)

    def test_repeat_request_needs_zero_additional_calls(self):
        client = self.client(lambda _: httpx.Response(200, json=good_payload()))
        self.assertEqual(client.route(self.points), client.route(self.points))
        self.assertEqual(client.network_calls, 1)
        self.assertEqual(client.cache_hits, 1)

    def test_cache_shared_across_clients(self):
        first = self.client(lambda _: httpx.Response(200, json=good_payload()))
        first.route(self.points)
        second = self.client(lambda _: self.fail("Network called despite cache"))
        second.route(self.points)
        self.assertEqual(second.network_calls, 0)

    def test_status_errors(self):
        for status, code in [(429, "provider_rate_limited"), (500, "routing_unavailable")]:
            with self.subTest(status=status):
                client = self.client(lambda _, status=status: httpx.Response(status))
                with self.assertRaises(PlanningError) as context: client.route(self.points)
                self.assertEqual(context.exception.code, code)

    def test_timeout(self):
        def handler(request): raise httpx.ReadTimeout("test", request=request)
        with self.assertRaises(PlanningError) as context: self.client(handler).route(self.points)
        self.assertEqual(context.exception.status, 504)

    def test_no_road_route(self):
        with self.assertRaises(PlanningError) as context:
            self.client(lambda _: httpx.Response(200, json={"code": "NoRoute"})).route(self.points)
        self.assertEqual(context.exception.status, 422)

    def test_no_segment_with_http_400_is_not_a_server_error(self):
        with self.assertRaises(PlanningError) as context:
            self.client(lambda _: httpx.Response(400, json={"code": "NoSegment"})).route(self.points)
        self.assertEqual(context.exception.status, 422)
        self.assertEqual(context.exception.code, "no_road_route")

    def test_malformed_payloads(self):
        payloads = [[], {"code": "Ok"}, good_payload()]
        payloads[2]["routes"][0]["distance"] = -1
        for payload in payloads:
            with self.subTest(payload=payload), self.assertRaises(PlanningError):
                self.client(lambda _, payload=payload: httpx.Response(200, json=payload)).route(self.points)

    def test_public_service_floor(self):
        client = OSRMClient("https://router.project-osrm.org", self.path, "FuelRoute/test", min_interval=0)
        self.addCleanup(client.close)
        self.assertGreaterEqual(client.gate.interval, 1)

    def test_waypoint_limit(self):
        with self.assertRaises(PlanningError): self.client(lambda _: None).route([self.points[0]]*81)
