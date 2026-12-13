"""Offline tests for places.py (no network)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(__file__))
import places  # noqa: E402


class PlacesTest(unittest.TestCase):
    def test_haversine(self):
        self.assertEqual(places.haversine_m(29.75, -95.36, 29.75, -95.36), 0)
        # 0.001 deg latitude is about 111 m
        self.assertAlmostEqual(places.haversine_m(29.75, -95.36, 29.751, -95.36), 111.2, delta=0.5)

    def test_business_node_mapping(self):
        el = {"type": "node", "id": 123, "lat": 29.7501, "lon": -95.36, "tags": {
            "name": "Westheimer Shell", "amenity": "fuel", "addr:housenumber": "1001",
            "addr:street": "Westheimer Rd", "addr:city": "Houston", "addr:state": "TX",
            "addr:postcode": "77006", "contact:phone": "+1 713 555 0100", "website": "https://x.test"}}
        p = places.premise_from_element(el, 29.75, -95.36)
        self.assertEqual(p["id"], "osm-node-123")
        self.assertEqual(p["kind"], "business")
        self.assertEqual(p["address"]["full"], "1001 Westheimer Rd, Houston, TX 77006")
        self.assertEqual(p["phone"], "+1 713 555 0100")
        self.assertEqual(p["website"], "https://x.test")
        self.assertIsNone(p["email"])
        self.assertEqual(p["distance_m"], 11)

    def test_residence_way_and_reverse_fill(self):
        el = {"type": "way", "id": 9, "center": {"lat": 29.75, "lon": -95.3601},
              "tags": {"building": "house", "addr:housenumber": "12", "addr:street": "Elm St"}}
        p = places.premise_from_element(el, 29.75, -95.36)
        self.assertEqual(p["kind"], "residence")
        self.assertEqual(p["name"], "12 Elm St")
        places._merge_reverse(p, {"city": "Houston", "ISO3166-2-lvl4": "US-TX", "postcode": "77006"})
        self.assertEqual(p["address"]["full"], "12 Elm St, Houston, TX 77006")
        self.assertEqual(p["sources"], ["openstreetmap", "nominatim"])
        self.assertTrue(places._complete(p["address"]))


if __name__ == "__main__":
    unittest.main()
