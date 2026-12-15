from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any

METERS_PER_MILE = Decimal("1609.344")
MILES_PER_METER = Decimal("1") / METERS_PER_MILE
MPG = Decimal("10")
TANK_GALLONS = Decimal("50")

def meters_to_miles(meters: float | Decimal) -> Decimal:
    # Divide by the exact conversion instead of multiplying by a rounded reciprocal.
    return Decimal(str(meters)) / METERS_PER_MILE


@dataclass(frozen=True, slots=True)
class Point:
    latitude: float
    longitude: float
    label: str = ""

    @property
    def lonlat(self) -> tuple[float, float]:
        return (self.longitude, self.latitude)

@dataclass(frozen=True, slots=True)
class Station:
    id: str
    name: str
    address: str
    city: str
    state: str
    price: Decimal
    latitude: float
    longitude: float
    source: str = ""
    estimated_price_source: str | None = None
    estimated_price_date: date | None = None

    @property
    def point(self) -> Point:
        return Point(self.latitude, self.longitude, self.name)

@dataclass(frozen=True, slots=True)
class Offer:
    station: Station
    miles: Decimal
    offset_miles: float = 0.0

@dataclass(frozen=True, slots=True)
class Purchase:
    offer: Offer
    arrival_gallons: Decimal
    gallons: Decimal
    departure_gallons: Decimal
    exact_cost: Decimal

@dataclass(frozen=True, slots=True)
class FuelPlan:
    purchases: tuple[Purchase, ...]
    distance_miles: Decimal
    consumed_gallons: Decimal
    purchased_gallons: Decimal
    final_gallons: Decimal
    exact_cost: Decimal

@dataclass(frozen=True, slots=True)
class RoadRoute:
    coordinates: tuple[tuple[float, float], ...]
    distance_meters: float
    duration_seconds: float
    leg_meters: tuple[float, ...]
    segment_meters: tuple[float, ...] = ()
    snap_distances_meters: tuple[float, ...] = ()
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def miles(self) -> Decimal:
        return meters_to_miles(self.distance_meters)

    def to_json(self) -> dict:
        return {
            "coordinates": self.coordinates, "distance_meters": self.distance_meters,
            "duration_seconds": self.duration_seconds, "leg_meters": self.leg_meters,
            "segment_meters": self.segment_meters,
            "snap_distances_meters": self.snap_distances_meters,
        }

    @classmethod
    def from_json(cls, data: dict) -> "RoadRoute":
        return cls(
            coordinates=tuple(tuple(p) for p in data["coordinates"]),
            distance_meters=data["distance_meters"], duration_seconds=data["duration_seconds"],
            leg_meters=tuple(data["leg_meters"]), segment_meters=tuple(data["segment_meters"]),
            snap_distances_meters=tuple(data["snap_distances_meters"]),
        )


@dataclass(frozen=True, slots=True)
class RouteInput:
    """Validated request resolved into geographic points; independent of HTTP/DRF."""
    start: Point
    finish: Point
    initial_gallons: Decimal
    initial_price: Decimal | None
    corridor_miles: float
    max_corridor_miles: float = 10.0
