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

    def test_sample_frontages_both_sides_within_radius(self):
        # an east-west street through the crash, 200 m long
        way = {"geometry": [{"lat": 29.75, "lon": -95.361}, {"lat": 29.75, "lon": -95.359}]}
        pts = places.sample_frontages([way], 29.75, -95.36, 60)
        self.assertTrue(pts)
        for la, ln in pts:
            self.assertLessEqual(places.haversine_m(29.75, -95.36, la, ln), 61)
            self.assertAlmostEqual(abs(places.haversine_m(29.75, ln, la, ln)), 15, delta=1)
        self.assertTrue(any(la > 29.75 for la, _ in pts) and any(la < 29.75 for la, _ in pts))
        # nearest first
        d = [places.haversine_m(29.75, -95.36, la, ln) for la, ln in pts]
        self.assertEqual(d, sorted(d))
        # duplicate street geometry adds no new points
        self.assertEqual(len(places.sample_frontages([way, way], 29.75, -95.36, 60)), len(pts))

    def test_premise_from_reverse_and_dedupe_key(self):
        rev = {"osm_type": "way", "osm_id": 77, "lat": "29.7501", "lon": "-95.36",
               "class": "building", "type": "house",
               "address": {"house_number": "1020", "road": "West 14th Street", "city": "Houston",
                           "ISO3166-2-lvl4": "US-TX", "postcode": "77008"}}
        p = places.premise_from_reverse(rev, 29.75, -95.36)
        self.assertEqual(p["kind"], "residence")
        self.assertEqual(p["sources"], ["nominatim"])
        self.assertEqual(p["address"]["full"], "1020 West 14th Street, Houston, TX 77008")
        self.assertTrue(places._complete(p["address"]))
        self.assertEqual(places._addr_key("1020", "West  14th street"), places._addr_key("1020 ", "west 14th Street"))
        self.assertIsNone(places.premise_from_reverse({"class": "highway", "address": {"road": "X"}}, 0, 0))

    def test_commercial_labelled_business(self):
        rev = {"class": "shop", "type": "bakery", "name": "Bun", "lat": "1", "lon": "1",
               "address": {"house_number": "5", "road": "Main St"}}
        self.assertEqual(places.premise_from_reverse(rev, 1, 1)["kind"], "business")
        el = {"type": "way", "id": 1, "center": {"lat": 1, "lon": 1},
              "tags": {"building": "retail", "addr:housenumber": "5", "addr:street": "Main St"}}
        self.assertEqual(places.premise_from_element(el, 1, 1)["kind"], "business")


if __name__ == "__main__":
    unittest.main()
