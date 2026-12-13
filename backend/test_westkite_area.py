"""Offline tests for West Kite area parsing: missed parcels, permit hints, addresses."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import westkite as W  # noqa: E402
import westkite_area as A  # noqa: E402

CRASH = {"lat": 30.2496, "lng": -97.7494}


def row(pid, lat, lng, **kw):
    return {"id": pid, "coordinates": [lng, lat], "address": "1400 S CONGRESS AVE, TX 78704",
            "property_type": "Retail", "building_sqft": 100, "owner_name": "X LLC", "owner_type": "llc", **kw}


class AreaTest(unittest.TestCase):
    def test_split_address(self):
        a = A.split_address("1400 S CONGRESS AVE, TX 78704")
        self.assertEqual((a["line"], a["state"], a["zip"]), ("1400 S CONGRESS AVE", "TX", "78704"))
        self.assertEqual(A.split_address("92 ARDEN RD, COLUMBUS, OH 43214-3718")["city"], "COLUMBUS")

    def test_new_parcels_skip_matched_and_nearby(self):
        premises = [{"lat": 30.2500, "lng": -97.7500, "property": {"id": "property:a"}}]
        rows = [row("property:a", 30.2490, -97.7490),       # same property id
                row("property:b", 30.25001, -97.75001),     # ~1 m from a premises
                row("property:c", 30.2490, -97.7490),       # new
                row("property:c", 30.2490, -97.7490)]       # duplicate row
        out = A.new_parcels(rows, premises, CRASH)
        self.assertEqual([p["property"]["id"] for p in out], ["property:c"])
        p = out[0]
        self.assertEqual(p["kind"], "parcel")
        self.assertEqual(p["owner_of_record"], {"name": "X LLC", "type": "llc"})
        self.assertEqual(p["address"]["zip"], "78704")
        self.assertEqual(p["aerial_url"], "/api/aerial/property:c")
        self.assertNotIn("camera_visible", p)

    def test_permit_hints_security_only_newest(self):
        rows = [{"id": "property:a", "permits": [
            {"description": "Electrical Permit - Low Voltage - CCTV install", "issued": "2021-03-01"},
            {"description": "Burglar alarm system", "issued": "2024-05-02"},
            {"description": "Re-roof existing retail", "issued": "2025-01-01"}]},
            {"id": "property:b", "permits": [{"description": "Water heater", "issued": "2020-01-01"}]}]
        hints = A.permit_hints(rows)
        self.assertEqual(list(hints), ["property:a"])
        self.assertEqual(hints["property:a"], {"text": "Burglar alarm system", "date": "2024-05-02"})

    def test_listing_occupants_dropped(self):
        body = {"data": {"property": {"id": "property:x", "owner_type": "individual"},
                         "tenancy": {"occupants": [{"name": "Airbnb listing 92388"}, {"name": "Joe's Cafe"}]}}}
        self.assertEqual(W.parse(body)["occupants"], ["Joe's Cafe"])

    def test_apply_dedupes_premise_name_and_sets_aerial(self):
        p = {"name": "Chick-fil-A", "sources": []}
        W.apply(p, {"owner_name": "SEC II LLC", "property_id": "property:x", "occupants": ["Chick-fil-A", "CVS"]})
        self.assertEqual(p["westkite_occupants"], ["CVS"])
        self.assertEqual(p["aerial_url"], "/api/aerial/property:x")


if __name__ == "__main__":
    unittest.main()
