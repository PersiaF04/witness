"""Offline tests for enrich merge rules (Claude call mocked)."""
import asyncio
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import enrich as E  # noqa: E402

SRC = "https://example.com/biz"


def biz(**kw):
    p = {"id": "b1", "name": "Joe's", "kind": "business", "lat": 30.0, "lng": -97.0,
         "address": {"line": "1 Main St", "city": "Austin", "state": "TX", "zip": None,
                     "full": "1 Main St, Austin, TX"},
         "phone": None, "website": None, "email": None, "sources": ["openstreetmap"]}
    p.update(kw)
    return p


class MergeRules(unittest.TestCase):
    def test_fills_missing_with_source(self):
        p = E.merge(biz(), {"phone": "(512) 555-1234", "website": "joes.com", "zip": "78704",
                            "source_urls": [SRC]}, {SRC})
        self.assertEqual(p["phone"], "(512) 555-1234")
        self.assertEqual(p["website"], "https://joes.com")
        self.assertEqual(p["address"]["zip"], "78704")
        self.assertEqual(p["address"]["full"], "1 Main St, Austin, TX 78704")
        self.assertIn("web_search", p["sources"])
        self.assertEqual(p["contact_sources"], [SRC])
        self.assertNotIn("contact_conflict", p)

    def test_rejects_without_source(self):
        p = E.merge(biz(), {"phone": "512 555 1234", "source_urls": []}, set())
        self.assertIsNone(p["phone"])
        self.assertNotIn("web_search", p["sources"])

    def test_rejects_url_not_seen_in_search(self):
        p = E.merge(biz(), {"phone": "512 555 1234", "source_urls": ["https://made.up"]}, {SRC})
        self.assertIsNone(p["phone"])

    def test_never_overwrites_and_flags_conflict(self):
        p = E.merge(biz(phone="+1 512 555 0000"),
                    {"phone": "512-555-9999", "email": "hi@joes.com", "source_urls": [SRC]}, {SRC})
        self.assertEqual(p["phone"], "+1 512 555 0000")
        self.assertEqual(p["email"], "hi@joes.com")
        self.assertTrue(p["contact_conflict"])

    def test_same_value_different_format_no_conflict(self):
        p = E.merge(biz(phone="+1 512 555 1234", website="https://www.joes.com/"),
                    {"phone": "(512) 555-1234", "website": "joes.com", "source_urls": [SRC]}, {SRC})
        self.assertNotIn("contact_conflict", p)

    def test_enrich_skips_residences_and_errors(self):
        calls = []

        async def fake(p, crash):
            calls.append(p["id"])
            if p["id"] == "bad":
                raise RuntimeError("boom")
            return {"phone": "512 555 1234", "zip": "78704", "source_urls": [SRC]}, {SRC}

        prem = [biz(), biz(id="r1", kind="residence"), biz(id="bad"),
                biz(id="full", phone="1", website="x", address={"zip": "78704"})]
        with mock.patch.object(E, "_ask_claude", fake), mock.patch.object(E.westkite, "_key", lambda: None):
            out = asyncio.run(E.enrich(prem, {"lat": 30, "lng": -97}))
        self.assertEqual(sorted(calls), ["b1", "bad"])
        self.assertEqual(out[0]["address"]["zip"], "78704")
        self.assertIsNone(out[1]["phone"])
        self.assertIsNone(out[2]["phone"])


if __name__ == "__main__":
    unittest.main()
