"""DRF serializer contract. No database or routing calls are permitted here."""
from decimal import Decimal
from unittest.mock import patch
from django.test import SimpleTestCase
from rest_framework.exceptions import ValidationError
from planner.domain.errors import PlanningError
from planner.domain.types import Point
from planner.serializers import RouteRequestSerializer


class SerializerContractTests(SimpleTestCase):
    def payload(self, **extra):
        return {"start": {"latitude": 36, "longitude": -100},
                "finish": {"latitude": 36, "longitude": -90}, **extra}

    def validate(self, payload):
        serializer = RouteRequestSerializer(data=payload)
        serializer.is_valid(raise_exception=True)
        return serializer

    def test_defaults_and_explicit_null_price(self):
        for payload in [self.payload(), self.payload(initial_fuel_price_usd_per_gallon=None)]:
            with self.subTest(payload=payload):
                data = self.validate(payload).validated_data
                self.assertEqual(data["initial_fuel_gallons"], 50)
                self.assertEqual(data["corridor_miles"], 3)
                self.assertEqual(data["max_corridor_miles"], 10)
                self.assertIsNone(data["initial_fuel_price_usd_per_gallon"])

    def test_numeric_strings_preserve_decimal_precision(self):
        data = self.validate(self.payload(initial_fuel_gallons="12.123456789",
                             initial_fuel_price_usd_per_gallon="3.12345678")).validated_data
        self.assertEqual(data["initial_fuel_gallons"], Decimal("12.123456789"))
        self.assertEqual(data["initial_fuel_price_usd_per_gallon"], Decimal("3.12345678"))

    def test_invalid_scalar_types_and_nonfinite_numbers(self):
        for field in ["initial_fuel_gallons", "initial_fuel_price_usd_per_gallon",
                      "corridor_miles", "max_corridor_miles"]:
            for value in [True, False, {}, [], "", " ", "NaN", "Infinity", "-Infinity", float("inf")]:
                with self.subTest(field=field, value=value):
                    with self.assertRaises(ValidationError):
                        self.validate(self.payload(**{field: value}))

    def test_bounds_and_corridor_order(self):
        for extra in [dict(initial_fuel_gallons=-1), dict(initial_fuel_gallons=51),
                      dict(initial_fuel_price_usd_per_gallon=-1),
                      dict(initial_fuel_price_usd_per_gallon=101),
                      dict(corridor_miles=.09), dict(corridor_miles=11),
                      dict(max_corridor_miles=11), dict(corridor_miles=5, max_corridor_miles=4)]:
            with self.subTest(extra=extra):
                with self.assertRaises(ValidationError):
                    self.validate(self.payload(**extra))
        self.validate(self.payload(initial_fuel_gallons=0, corridor_miles="0.1",
                                   max_corridor_miles="0.1"))

    def test_unknown_fields_and_missing_locations_keep_domain_codes(self):
        for payload, code in [({"start": "Test, TX"}, "missing_location"),
                              (self.payload(typo=1), "unknown_fields")]:
            with self.subTest(code=code):
                with self.assertRaises(PlanningError) as problem:
                    self.validate(payload)
                self.assertEqual(problem.exception.code, code)

    def test_body_must_be_object(self):
        for value in [[], [1], "x", 12, True, None]:
            with self.subTest(value=value):
                with self.assertRaises((PlanningError, ValidationError)):
                    self.validate(value)

    def test_coordinate_strings_accepted_but_booleans_and_bounds_rejected(self):
        self.validate(self.payload(start={"latitude": "36", "longitude": "-100"}))
        for lat, lon in [(True, -100), (91, -100), (-91, -100), (36, 181), (36, -181), ("NaN", -100)]:
            with self.subTest(lat=lat, lon=lon):
                with self.assertRaises(ValidationError):
                    self.validate(self.payload(start={"latitude": lat, "longitude": lon}))

    def test_unknown_and_missing_coordinate_fields(self):
        for point in [{"latitude": 36}, {"latitude": 36, "longitude": -100, "extra": 1}]:
            with self.assertRaises(PlanningError) as problem:
                self.validate(self.payload(start=point))
            self.assertEqual(problem.exception.code, "invalid_location")

    def test_label_is_a_string_and_is_not_trimmed(self):
        for label in [None, True, 123, [], {}, "x" * 201]:
            with self.subTest(label=label):
                with self.assertRaises(ValidationError):
                    self.validate(self.payload(start={"latitude": 36, "longitude": -100, "label": label}))
        data = self.validate(self.payload(start={"latitude": 36, "longitude": -100, "label": "  test  "})).validated_data
        self.assertEqual(data["start"]["label"], "  test  ")

    def test_city_syntax_is_validated_without_database_lookup(self):
        self.validate({"start": "Austin, tx", "finish": "Dallas, TX"})
        for value in ["Austin", "Austin, ZZ", ", TX", "x" * 251, 3, []]:
            with self.subTest(value=value):
                with self.assertRaises(PlanningError):
                    self.validate(self.payload(start=value))

    def test_geography_resolution_is_explicit_and_separate(self):
        with patch("planner.serializers.resolve_location", return_value=Point(36, -100)) as resolve:
            serializer = self.validate(self.payload())
            resolve.assert_not_called()
            spec = serializer.to_route_input()
            self.assertEqual(resolve.call_count, 2)
            self.assertIsInstance(spec.initial_gallons, Decimal)
            self.assertEqual(spec.max_corridor_miles, 10)
