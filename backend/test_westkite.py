"""Offline tests for the West Kite lookup (httpx mocked, cache in a temp dir)."""
import asyncio
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import httpx

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import westkite as W  # noqa: E402


def body(owner_type="llc", occupants=()):
    return {"data": {"property": {"id": "property:1", "owner_name": "1401 S CONGRESS LLC",
                                  "owner_type": owner_type, "property_type": "Retail",
                                  "building_sqft": 1099},
                     "tenancy": {"occupants": [{"kind": "establishment", "name": n, "current": True}
                                               for n in occupants]}},
            "billing": {"charged_usd": 0.02}}


class WestKiteTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.patches = [mock.patch.object(W, "CACHE_DIR", Path(self.tmp.name)),
                        mock.patch.object(W, "_key", lambda: "test-key")]
        for p in self.patches:
            p.start()
        self.requests = []

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def run_lookup(self, handler, address=None):
        def record(req):
            self.requests.append(req)
            return handler(req)

        async def go():
            async with httpx.AsyncClient(transport=httpx.MockTransport(record)) as c:
                return await W.lookup(30.2496, -97.7494, address, c)
        return asyncio.run(go())

    def test_full_address_is_sent_as_address(self):
        out = self.run_lookup(lambda r: httpx.Response(200 if "/officers" not in r.url.path else 404, json=body()),
                              "1401 S Congress Ave, Austin, TX 78704")
        q = self.requests[0].url.params
        self.assertEqual(q["address"], "1401 S Congress Ave, Austin, TX 78704")
        self.assertNotIn("lat", q)
        self.assertEqual(q["parts"], "tenancy")
        self.assertEqual(self.requests[0].headers["authorization"], "Bearer test-key")
        self.assertEqual(len(self.requests[0].headers["idempotency-key"]), 40)
        self.assertEqual(out["owner_name"], "1401 S CONGRESS LLC")
        self.assertEqual(out["source"], "West Kite")

    def test_partial_address_uses_lat_lng(self):
        self.run_lookup(lambda r: httpx.Response(200, json=body()), "S Congress Ave")
        q = self.requests[0].url.params
        self.assertNotIn("address", q)
        self.assertEqual(q["lat"], "30.249600")

    def test_ambiguous_address_falls_back_to_lat_lng(self):
        def h(r):
            if "address" in r.url.params:
                return httpx.Response(400, json={"error": {"type": "invalid_request", "candidates": [{}]}})
            return httpx.Response(200, json=body())
        out = self.run_lookup(h, "12 Main St, Austin, TX")
        self.assertEqual(len(self.requests), 3)  # address, lat/lng, owner registry
        self.assertIn("lat", self.requests[1].url.params)
        self.assertEqual(out["property_type"], "Retail")

    def test_occupants_deduped_and_private_names_dropped(self):
        occ = ["Sabah Shoes LLC", "SABAH SHOES LLC", "Jane Q Smith", "Imogene and Willie", ""]
        out = self.run_lookup(lambda r: httpx.Response(200, json=body("individual", occ)))
        self.assertEqual(out["occupants"], ["Sabah Shoes LLC", "Imogene and Willie"])
        out2 = W.parse(body("llc", occ))
        self.assertIn("Jane Q Smith", out2["occupants"])  # only filtered when the owner is a person

    def test_repeat_is_cached(self):
        self.run_lookup(lambda r: httpx.Response(200, json=body()))
        out = self.run_lookup(lambda r: httpx.Response(500))
        self.assertEqual(len(self.requests), 2)  # property + owner registry, once
        self.assertEqual(out["building_sqft"], 1099)

    def test_company_owner_gets_registered_agent_and_officers(self):
        officers = {"data": {"entities": [{"name": "X LLC", "registered_agent": "CT CORP",
                                           "addresses": ["principal: 1 A St", "registered agent: 2 B St, Austin TX"],
                                           "officers": [{"name": "A Person", "role": "Manager"}],
                                           "mailing_match": True}]}, "billing": {"charged_usd": 0.01}}

        def h(r):
            if "/officers" in r.url.path:
                self.assertEqual(r.url.params["property_id"], "property:1")
                return httpx.Response(200, json=officers)
            return httpx.Response(200, json=body())
        out = self.run_lookup(h)
        self.assertEqual(out["registered_agent"], {"name": "CT CORP", "address": "registered agent: 2 B St, Austin TX"})
        self.assertEqual(out["officers"], [{"name": "A Person", "title": "Manager"}])
        self.assertTrue(all("/research" not in str(r.url) and "/contacts" not in str(r.url) for r in self.requests))
        self.requests.clear()
        self.run_lookup(lambda r: httpx.Response(200, json=body("individual")), "9 Elm St, Austin, TX 78704")
        self.assertEqual(len(self.requests), 1)  # no registry lookup for a person

    def test_no_key_returns_none(self):
        with mock.patch.object(W, "_key", lambda: None):
            self.assertIsNone(self.run_lookup(lambda r: httpx.Response(200, json=body())))
        self.assertEqual(self.requests, [])

    def test_errors_return_none(self):
        self.assertIsNone(self.run_lookup(lambda r: httpx.Response(500, text="oops")))

        def boom(r):
            raise httpx.ConnectError("down")
        self.assertIsNone(self.run_lookup(boom))

    def test_apply_keeps_address_and_phone(self):
        p = {"address": {"full": "x"}, "phone": "1", "sources": []}
        W.apply(p, W.parse(body()))
        self.assertEqual(p["owner_of_record"], {"name": "1401 S CONGRESS LLC", "type": "llc",
                                                "mailing_address": None})
        self.assertEqual(p["property"], {"id": "property:1", "type": "Retail", "sqft": 1099})
        self.assertEqual((p["address"], p["phone"]), ({"full": "x"}, "1"))


if __name__ == "__main__":
    unittest.main()
