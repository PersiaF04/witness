import asyncio
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sitescrape as S  # noqa: E402

LD = '<script type="application/ld+json">{"@type":"Restaurant","telephone":"+1 512-555-0100","email":"hi@jo.com"}</script>'
MULTI = ('<p>2000 Lamar Blvd <a href="tel:5125550111">call</a></p>'
         '<p>1300 S Congress Ave <a href="tel:512.555.0199">call</a></p>')


class Extract(unittest.TestCase):
    def test_tel_and_mailto(self):
        ph, em, _ = S.extract('<a href="tel:+15125550100">x</a><a href="mailto:a@b.com?s=1">m</a>')
        self.assertEqual((ph, em), ("(512) 555-0100", "a@b.com"))

    def test_json_ld(self):
        self.assertEqual(S.extract(LD)[:2], ("(512) 555-0100", "hi@jo.com"))

    def test_regex_fallback_needs_call_word(self):
        self.assertEqual(S.extract("<p>Call us: 512.555.0100</p>")[0], "(512) 555-0100")
        self.assertIsNone(S.extract("<p>Order 512 555 0100 items</p>")[0])

    def test_multi_location_prefers_street_number(self):
        self.assertEqual(S.extract(MULTI, "1300")[0], "(512) 555-0199")


class Scrape(unittest.TestCase):
    def test_merge_rules_and_contact_page(self):
        pages = {"https://jo.com/": '<a href="/contact-us">Contact</a>',
                 "https://jo.com/contact-us": LD}

        async def fake_get(self, url):
            return mock.Mock(text=pages[url], url=url)

        prem = [{"kind": "business", "website": "https://jo.com/", "phone": "512 555 9999",
                 "email": None, "sources": ["openstreetmap"]},
                {"kind": "residence", "website": "https://jo.com/", "phone": None}]
        with mock.patch("httpx.AsyncClient.get", fake_get):
            out = asyncio.run(S.scrape_contacts(prem))
        self.assertEqual(out[0]["phone"], "512 555 9999")
        self.assertTrue(out[0]["contact_conflict"])
        self.assertEqual(out[0]["email"], "hi@jo.com")
        self.assertEqual(out[0]["contact_sources"], ["https://jo.com/contact-us"])
        self.assertIn("website", out[0]["sources"])
        self.assertIsNone(out[1]["phone"])


if __name__ == "__main__":
    unittest.main()
