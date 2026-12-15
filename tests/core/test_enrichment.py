import unittest
from planner.domain.enrichment import FuelPOI, brand, match_station, parse_overpass, store_number

class EnrichmentTests(unittest.TestCase):
    def poi(self, name="Pilot Travel Center", ref="1243", **tags):
        return FuelPOI("node", 123, 32.9, -112.7, {"amenity": "fuel", "name": name, "ref": ref, **tags})

    def test_exact_chain_store_id(self):
        match = match_station("PILOT #1243", "Gila Bend", [self.poi()], (32.95, -112.72))
        self.assertEqual(match[0].osm_id, 123)

    def test_mismatch_is_not_a_city_centroid_fallback(self):
        self.assertIsNone(match_station("PILOT #9999", "Gila Bend", [self.poi()], (32.95, -112.72)))

    def test_ambiguous_matches_rejected(self):
        self.assertIsNone(match_station("PILOT #1243", "Gila Bend", [self.poi(), self.poi()]))

    def test_far_away_store_rejected(self):
        self.assertIsNone(match_station("PILOT #1243", "Gila Bend", [self.poi()], (40, -80)))

    def test_independent_requires_exact_name_and_city(self):
        poi = self.poi("WOODS TRUCK STOP", "", **{"addr:city": "Big Cabin"})
        self.assertIsNotNone(match_station("WOODS TRUCK STOP", "Big Cabin", [poi]))
        self.assertIsNone(match_station("WOODS TRUCK STOP", "Different City", [poi]))

    def test_store_number_and_brands(self):
        self.assertEqual(store_number("LOVES #00272"), "272")
        self.assertEqual(brand("Love's Travel Stop"), "loves")
        self.assertEqual(brand("Flying J Travel Plaza"), "flying-j")
        self.assertEqual(brand("Pilot Travel Center"), "pilot")

    def test_parse_nodes_and_way_centers(self):
        data = {"elements": [{"type": "node", "id": 1, "lat": 36, "lon": -99, "tags": {"amenity": "fuel"}},
            {"type": "way", "id": 2, "center": {"lat": 36.1, "lon": -99}, "tags": {"amenity": "fuel"}},
            {"type": "node", "id": 3, "lat": 36, "lon": -99, "tags": {"amenity": "cafe"}}]}
        self.assertEqual(len(parse_overpass(data)), 2)
        self.assertEqual(parse_overpass(data)[1].source, "https://www.openstreetmap.org/way/2")

    def test_partial_overpass_response_rejected(self):
        with self.assertRaises(ValueError): parse_overpass({"elements": [], "remark": "runtime timeout"})
