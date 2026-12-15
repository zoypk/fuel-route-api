"""Conservative OSM identity matching. Never use a city center as a station coordinate."""
from dataclasses import dataclass
import re
import math
from .geometry import haversine_miles
from .prices import normalize


@dataclass(frozen=True)
class FuelPOI:
    osm_type: str
    osm_id: int
    latitude: float
    longitude: float
    tags: dict[str, str]

    @property
    def source(self):
        return f"https://www.openstreetmap.org/{self.osm_type}/{self.osm_id}"


def brand(value: str) -> str:
    text = normalize(value)
    if "flying j" in text:
        return "flying-j"
    if "pilot" in text:
        return "pilot"
    if text.startswith(("loves ", "love s ")) or text in {"loves", "love s"}:
        return "loves"
    if "travelcenters of america" in text or text == "ta" or text.startswith("ta "):
        return "ta"
    if "petro" in text and "petrol" not in text:
        return "petro"
    if "circle k" in text:
        return "circle-k"
    return ""


def store_number(name: str) -> str | None:
    match = re.search(r"#\s*(\d+)", name)
    return str(int(match[1])) if match else None


def poi_numbers(poi: FuelPOI) -> set[str]:
    numbers = set()
    named = store_number(poi.tags.get("name", ""))
    if named:
        numbers.add(named)
    for key in ("ref", "ref:store", "branch", "store_number"):
        value = poi.tags.get(key, "").strip()
        if re.fullmatch(r"#?\d+", value):
            numbers.add(str(int(value.lstrip("#"))))
    return numbers


_STREET_WORDS = {
    "street": "st", "road": "rd", "avenue": "ave", "boulevard": "blvd",
    "drive": "dr", "lane": "ln", "highway": "hwy", "parkway": "pkwy",
    "north": "n", "south": "s", "east": "e", "west": "w",
}


def street_address(value: str):
    """Conservative physical-address key; no exits, intersections or PO boxes."""
    if re.search(r"[&/#]|\b(?:exit|mile|po box|p o box)\b", value, re.I):
        return None
    text = normalize(value)
    match = re.fullmatch(r"(\d+[a-z]?) ([a-z][a-z0-9 ]+)", text)
    if not match:
        return None
    return match[1], " ".join(_STREET_WORDS.get(w, w) for w in match[2].split())


def match_station(name: str, city: str, pois: list[FuelPOI], city_center=None, *, address=""):
    """Returns (unique POI, method), or None. The caller supplies POIs from the same state."""
    station_brand, number = brand(name), store_number(name)
    exact = []
    for poi in pois:
        poi_name = poi.tags.get("name", "")
        poi_brand = brand(poi_name) or brand(poi.tags.get("brand", ""))
        nearby = city_center is None or haversine_miles(city_center[0], city_center[1], poi.latitude, poi.longitude) <= 60
        if number and station_brand and poi_brand == station_brand and number in poi_numbers(poi) and nearby:
            exact.append(poi)
    if len(exact) == 1:
        return exact[0], "osm_same_state_brand_and_store_number"
    if exact:
        return None  # Ambiguous brand/store identities must not be downgraded.
    # A complete street address can identify a missing store reference. Reject
    # any conflicting reference and require city plus the same brand/full name.
    address_key = street_address(address)
    if address_key:
        address_matches = []
        for poi in pois:
            tags = poi.tags
            poi_brand = brand(tags.get("name", "")) or brand(tags.get("brand", ""))
            same_identity = (station_brand and poi_brand == station_brand) or (
                normalize(tags.get("name", "")) == normalize(name))
            conflicting_number = number and poi_numbers(poi) and number not in poi_numbers(poi)
            full_address = tags.get("addr:housenumber", "") + " " + tags.get("addr:street", "")
            near = city_center is None or haversine_miles(*city_center, poi.latitude, poi.longitude) <= 60
            if (same_identity and not conflicting_number and near
                    and normalize(tags.get("addr:city", "")) == normalize(city)
                    and street_address(full_address) == address_key):
                address_matches.append(poi)
        if len(address_matches) == 1:
            return address_matches[0], "osm_exact_street_city_and_identity"
        if address_matches:
            return None
    if number:
        return None  # Never use a vague chain/city or centroid fallback.
    # Independent stations: exact full name AND explicit OSM address city.
    matches = [p for p in pois if normalize(p.tags.get("name", "")) == normalize(name)
               and normalize(p.tags.get("addr:city", "")) == normalize(city)]
    if len(matches) == 1:
        return matches[0], "osm_exact_name_and_address_city"
    return None


def parse_overpass(data: dict) -> list[FuelPOI]:
    if (not isinstance(data, dict) or not isinstance(data.get("elements"), list)
            or data.get("remark")):
        raise ValueError("Incomplete or invalid Overpass response; not safe to import.")
    result = []
    for element in data["elements"]:
        if not isinstance(element, dict):
            raise ValueError("OSM elements must be objects.")
        if element.get("type") not in {"node", "way", "relation"}:
            continue
        tags = element.get("tags", {})
        if not isinstance(tags, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in tags.items()):
            raise ValueError("OSM tags must be string key/value pairs.")
        if tags.get("amenity") != "fuel":
            continue
        center = element if element["type"] == "node" else element.get("center", {})
        if not isinstance(center, dict) or "lat" not in center or "lon" not in center:
            raise ValueError("A fuel POI is missing its coordinate/center.")
        try:
            lat, lon = float(center["lat"]), float(center["lon"])
            identity = element["id"]
            if (not math.isfinite(lat) or not math.isfinite(lon) or abs(lat) > 90 or abs(lon) > 180
                    or isinstance(identity, bool) or not isinstance(identity, int) or identity <= 0
                    or isinstance(center["lat"], bool) or isinstance(center["lon"], bool)):
                raise ValueError("Invalid OSM fuel identity or coordinate.")
        except (KeyError, TypeError, OverflowError) as exc:
            raise ValueError("Invalid OSM fuel element.") from exc
        result.append(FuelPOI(element["type"], identity, lat, lon, tags))
    return result
