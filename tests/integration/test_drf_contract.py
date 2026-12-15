"""HTTP contract checks using real DRF dispatch, parser, renderer, and exception handling."""
import json
import uuid
from unittest.mock import patch
from django.test import SimpleTestCase, override_settings
from django.urls import resolve
from rest_framework.test import APIClient
from rest_framework.views import APIView
from planner.domain.errors import PlanningError


@override_settings(DEBUG=True, ALLOWED_HOSTS=["testserver"])
class DRFContractTests(SimpleTestCase):
    def setUp(self):
        self.client = APIClient(enforce_csrf_checks=True)
        self.payload = {"start": {"latitude": 36, "longitude": -100},
                        "finish": {"latitude": 36, "longitude": -90}}

    def assert_error(self, response, status, code):
        self.assertEqual(response.status_code, status, response.content)
        body = response.json()
        self.assertEqual(body["error"]["code"], code)
        self.assertEqual(response["Cache-Control"], "no-store")
        self.assertEqual(response["X-Request-ID"], body["request_id"])
        uuid.UUID(body["request_id"])
        return body

    def test_json_urls_are_actual_drf_views(self):
        for url in ["/api/v1/routes/", f"/api/v1/routes/{uuid.uuid4()}/", "/health/"]:
            self.assertTrue(issubclass(resolve(url).func.view_class, APIView))

    def test_invalid_payload_does_not_call_geography_or_router(self):
        with patch("planner.serializers.resolve_location") as geo, patch("planner.views.build_route") as build:
            response = self.client.post("/api/v1/routes/", {**self.payload, "initial_fuel_gallons": True}, format="json")
        self.assert_error(response, 400, "invalid_input")
        geo.assert_not_called()
        build.assert_not_called()

    def test_field_errors_are_structured(self):
        response = self.client.post("/api/v1/routes/", {**self.payload, "corridor_miles": -1}, format="json")
        body = self.assert_error(response, 400, "invalid_input")
        self.assertIn("corridor_miles", body["error"]["details"]["fields"])

    def test_unknown_fields_and_missing_location_codes(self):
        for data, code in [({"start": "Test, TX"}, "missing_location"),
                           ({**self.payload, "extra": 1}, "unknown_fields")]:
            self.assert_error(self.client.post("/api/v1/routes/", data, format="json"), 400, code)

    def test_invalid_json_and_non_finite_literals(self):
        for raw in ['{"start":', '{"x":NaN}', '{"x":Infinity}', '{"x":-Infinity}']:
            with self.subTest(raw=raw):
                response = self.client.generic("POST", "/api/v1/routes/", raw, content_type="application/json")
                self.assert_error(response, 400, "invalid_json")

    def test_nonobject_json(self):
        for raw in ['null', '[]', '1', 'true', '"text"']:
            response = self.client.generic("POST", "/api/v1/routes/", raw, content_type="application/json")
            self.assert_error(response, 400, "invalid_input")

    def test_media_type_including_empty_wrong_type_body(self):
        for raw in ["", "hello"]:
            response = self.client.generic("POST", "/api/v1/routes/", raw, content_type="text/plain")
            self.assert_error(response, 415, "unsupported_media_type")

    def test_json_charset_is_accepted(self):
        # Missing location proves the parser ran; this must not return 415.
        response = self.client.generic("POST", "/api/v1/routes/", "{}",
                                       content_type="application/json; charset=utf-8")
        self.assert_error(response, 400, "missing_location")

    def test_body_size_limit(self):
        response = self.client.generic("POST", "/api/v1/routes/", json.dumps({"x": "x" * 20000}),
                                       content_type="application/json")
        self.assert_error(response, 413, "request_too_large")

    def test_method_not_allowed_is_json(self):
        response = self.client.get("/api/v1/routes/")
        self.assert_error(response, 405, "method_not_allowed")
        self.assertIn("POST", response["Allow"])

    def test_unsupported_accept_header_is_json_error(self):
        response = self.client.post("/api/v1/routes/", {}, format="json", HTTP_ACCEPT="text/html")
        self.assert_error(response, 406, "not_acceptable")

    def test_provider_busy_preserves_retry_after(self):
        with patch("planner.serializers.resolve_location", side_effect=PlanningError("provider_busy", "Retry.", 503)):
            response = self.client.post("/api/v1/routes/", self.payload, format="json")
        self.assert_error(response, 503, "provider_busy")
        self.assertEqual(response["Retry-After"], "5")

    def test_unexpected_error_is_not_misreported_as_invalid_json(self):
        with patch("planner.serializers.resolve_location", side_effect=ValueError("secret-local-path")):
            with self.assertLogs("planner.api", level="ERROR"):
                response = self.client.post("/api/v1/routes/", self.payload, format="json")
        self.assert_error(response, 500, "internal_error")
        self.assertNotIn("secret-local-path", response.content.decode())

    def test_options_uses_drf_without_running_planner(self):
        with patch("planner.views.build_route") as build:
            response = self.client.options("/api/v1/routes/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Cache-Control"], "no-store")
        self.assertIn("POST", response["Allow"])
        build.assert_not_called()

    def test_authentication_is_explicitly_stateless(self):
        view = resolve("/api/v1/routes/").func.view_class()
        self.assertEqual(view.get_authenticators(), [])
        # With enforce_csrf_checks=True this still reaches validation, not CSRF 403.
        self.assert_error(self.client.post("/api/v1/routes/", {}, format="json"), 400, "missing_location")
