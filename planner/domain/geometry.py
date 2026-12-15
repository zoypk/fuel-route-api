"""Local metric projection plus an STRtree; never measures miles in latitude degrees.

US road trips are projected to an azimuthal-equidistant CRS centered on the route.
Projection is used only to shortlist/order candidates. Final road legs, including
access detours, are requested from OSRM and checked by the fuel solver.
"""
from bisect import bisect_right
from decimal import Decimal
import math
from pyproj import CRS, Geod, Transformer
from shapely.geometry import LineString, Point as ShapePoint
from shapely.strtree import STRtree
from .types import Offer, RoadRoute, Station, meters_to_miles

GEOD = Geod(ellps="WGS84")


def haversine_miles(a_lat: float, a_lon: float, b_lat: float, b_lon: float) -> float:
    phi1, phi2 = math.radians(a_lat), math.radians(b_lat)
    dphi, dlambda = phi2 - phi1, math.radians(b_lon - a_lon)
    value = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2) ** 2
    return 3958.7613 * 2 * math.asin(min(1, math.sqrt(value)))


def candidates_on_route(route: RoadRoute, stations: list[Station], corridor_miles: float) -> list[Offer]:
    if not stations or route.distance_meters <= 0:
        return []
    coordinates = route.coordinates
    # An unwrapped longitude sequence handles routes near Alaska's date line.
    lons = [coordinates[0][0]]
    for lon, _ in coordinates[1:]:
        lons.append(lons[-1] + ((lon - lons[-1] + 180) % 360 - 180))
    lon0 = sum(lons) / len(lons)
    lat0 = sum(c[1] for c in coordinates) / len(coordinates)
    crs = CRS.from_proj4(f"+proj=aeqd +lat_0={lat0} +lon_0={lon0} +datum=WGS84 +units=m")
    transformer = Transformer.from_crs("EPSG:4326", crs, always_xy=True)
    xy = [transformer.transform(lon, lat) for lon, lat in coordinates]
    projected_lengths = [math.dist(a, b) for a, b in zip(xy, xy[1:])]
    route_line = LineString(xy)
    if route_line.length == 0:
        return []
    # Annotation distances are authoritative where OSRM's geometry has one vertex per edge.
    segments = route.segment_meters
    if len(segments) != len(coordinates) - 1 or sum(segments) <= 0:
        segments = tuple(abs(GEOD.inv(*a, *b)[2]) for a, b in zip(coordinates, coordinates[1:]))
    scale = route.distance_meters / sum(segments)
    cumulative_xy, cumulative_road = [0.0], [0.0]
    for xy_length, road_length in zip(projected_lengths, segments):
        cumulative_xy.append(cumulative_xy[-1] + xy_length)
        cumulative_road.append(cumulative_road[-1] + road_length * scale)
    points = [ShapePoint(*transformer.transform(s.longitude, s.latitude)) for s in stations]
    tree = STRtree(points)
    # Broad metric corridor, then verify the distance using an ellipsoidal geodesic.
    # The extra margin avoids losing candidates due to the continental-scale projection.
    indexes = tree.query(route_line.buffer(corridor_miles * 1609.344 * 1.25))
    offers = []
    for index in indexes:
        station, point = stations[int(index)], points[int(index)]
        position = route_line.project(point)
        segment = min(len(projected_lengths) - 1, max(0, bisect_right(cumulative_xy, position) - 1))
        fraction = (position - cumulative_xy[segment]) / projected_lengths[segment] if projected_lengths[segment] else 0
        a, b = coordinates[segment], coordinates[segment + 1]
        near_lon = a[0] + (((b[0] - a[0] + 180) % 360) - 180) * fraction
        near_lat = a[1] + (b[1] - a[1]) * fraction
        offset = abs(GEOD.inv(station.longitude, station.latitude, near_lon, near_lat)[2]) / 1609.344
        if offset > corridor_miles:
            continue
        miles = meters_to_miles(cumulative_road[segment] + fraction * (cumulative_road[segment + 1] - cumulative_road[segment]))
        # Avoid a tiny numerical overshoot beyond the destination.
        miles = min(route.miles, max(Decimal(0), miles))
        offers.append(Offer(station, miles, offset))
    return sorted(offers, key=lambda x: (x.miles, x.station.price, x.station.id))
