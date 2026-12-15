"""DRF request contract; geography/ORM lookups run only after shape validation."""
from decimal import Decimal
from rest_framework import serializers
from .domain.errors import PlanningError
from .domain.prices import US_STATES
from .domain.types import RouteInput
from .locations import resolve_location


class NumberField(serializers.DecimalField):
    """Accept JSON numbers/numeric strings, but never silently coerce booleans."""
    def __init__(self, **kwargs):
        # Do not quantize inputs: the optimizer retains Decimal precision.
        super().__init__(max_digits=None, decimal_places=None, **kwargs)

    def validate_empty_values(self, data):
        # DRF DecimalField otherwise treats blank strings as null when allow_null=True.
        return serializers.Field.validate_empty_values(self, data)

    def to_internal_value(self, data):
        if isinstance(data, bool) or not isinstance(data, (int, float, str)):
            self.fail("invalid")
        return super().to_internal_value(data)


class LabelField(serializers.CharField):
    def to_internal_value(self, data):
        if not isinstance(data, str):
            self.fail("invalid")
        return super().to_internal_value(data)


class CoordinateSerializer(serializers.Serializer):
    latitude = NumberField(min_value=Decimal(-90), max_value=Decimal(90))
    longitude = NumberField(min_value=Decimal(-180), max_value=Decimal(180))
    label = LabelField(required=False, max_length=200, allow_blank=True, trim_whitespace=False)

    def to_internal_value(self, data):
        if set(data) - self.fields.keys() or not {"latitude", "longitude"} <= data.keys():
            raise PlanningError("invalid_location",
                                "Coordinates need latitude and longitude, with optional label.", 400)
        return super().to_internal_value(data)


class LocationField(serializers.Field):
    """The public union: a local 'City, ST' name or a coordinate object."""
    def to_internal_value(self, data):
        if isinstance(data, str):
            if len(data) > 250 or "," not in data:
                raise PlanningError("invalid_location",
                                    f'{self.field_name} must use "City, ST" or a coordinate object.', 400)
            city, state = data.rsplit(",", 1)
            if not city.strip() or state.strip().upper() not in US_STATES:
                raise PlanningError("invalid_location",
                                    f"{self.field_name} requires a US city and two-letter state code.", 400)
            return data
        if isinstance(data, dict):
            coordinates = CoordinateSerializer(data=data)
            coordinates.is_valid(raise_exception=True)
            return coordinates.validated_data
        raise PlanningError("invalid_location",
                            f"{self.field_name} must be a city string or coordinate object.", 400)

    def to_representation(self, value):
        return value


class RouteRequestSerializer(serializers.Serializer):
    start = LocationField()
    finish = LocationField()
    initial_fuel_gallons = NumberField(default=50, min_value=Decimal(0), max_value=Decimal(50))
    initial_fuel_price_usd_per_gallon = NumberField(
        default=None, allow_null=True, min_value=Decimal(0), max_value=Decimal(100))
    corridor_miles = NumberField(default=3, min_value=Decimal("0.1"), max_value=Decimal(10))
    max_corridor_miles = NumberField(default=10, min_value=Decimal("0.1"), max_value=Decimal(10))

    def to_internal_value(self, data):
        if not isinstance(data, dict):
            raise PlanningError("invalid_input", "The request body must be a JSON object.", 400)
        unknown = set(data) - self.fields.keys()
        if unknown:
            raise PlanningError("unknown_fields", "Unknown fields are not accepted.", 400,
                                {"fields": sorted(unknown)})
        if not {"start", "finish"} <= data.keys():
            raise PlanningError("missing_location", "Both start and finish are required.", 400)
        return super().to_internal_value(data)

    def validate(self, attrs):
        if attrs["max_corridor_miles"] < attrs["corridor_miles"]:
            raise serializers.ValidationError({
                "max_corridor_miles": "Must be greater than or equal to corridor_miles."})
        return attrs

    def to_route_input(self) -> RouteInput:
        """Call after is_valid(raise_exception=True); no runtime geocoding HTTP."""
        data = self.validated_data
        return RouteInput(
            resolve_location(data["start"], "start"),
            resolve_location(data["finish"], "finish"),
            Decimal(data["initial_fuel_gallons"]),
            data["initial_fuel_price_usd_per_gallon"],
            float(data["corridor_miles"]), float(data["max_corridor_miles"]),
        )
