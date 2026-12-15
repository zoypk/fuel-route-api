from decimal import Decimal
from planner.domain.types import Offer, Station

def offer(miles, price, station_id=None, latitude=36.0, longitude=-99.0):
    identity = str(station_id if station_id is not None else miles)
    return Offer(Station(identity, "Synthetic test station " + identity, "test", "test", "TX",
                         Decimal(str(price)), latitude, longitude, "synthetic-test-only"), Decimal(str(miles)))
