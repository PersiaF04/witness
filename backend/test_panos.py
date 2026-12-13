"""Offline tests: outdoor pano lookup, user-photo URL detection and heading (httpx mocked)."""
import asyncio
import os
import sys
import unittest
from unittest import mock

import httpx

sys.path.insert(0, os.path.dirname(__file__))
import panos  # noqa: E402
import scan  # noqa: E402

GOOGLE = {"status": "OK", "pano_id": "abc123", "location": {"lat": 30.2495, "lng": -97.7494},
          "copyright": "© Google"}


def _client(payload, calls):
    def handler(request):
        calls.append(request)
        return httpx.Response(200, json=payload)
    return httpx.Client(transport=httpx.MockTransport(handler))


class PanosTest(unittest.TestCase):
    def setUp(self):
        panos._cache.clear()
        self.env = mock.patch.dict(os.environ, {"GOOGLE_MAPS_API_KEY": "test-key"})
        self.env.start()

    def tearDown(self):
        self.env.stop()

    def test_parse_metadata_accepts_only_google_ok(self):
        self.assertEqual(panos.parse_metadata(GOOGLE), {"pano_id": "abc123", "lat": 30.2495, "lng": -97.7494})
        self.assertIsNone(panos.parse_metadata({**GOOGLE, "copyright": "© Jane Doe"}))
        self.assertIsNone(panos.parse_metadata({"status": "ZERO_RESULTS"}))
        self.assertIsNone(panos.parse_metadata({**GOOGLE, "location": {}}))
        self.assertIsNone(panos.parse_metadata("nope"))

    def test_find_pano_asks_for_outdoor_faces_premise_and_caches(self):
        calls = []
        with _client(GOOGLE, calls) as c:
            p = panos.find_pano(30.2496, -97.7494, client=c)
            again = panos.find_pano(30.2496, -97.7494, client=c)
        self.assertEqual(len(calls), 1)
        q = calls[0].url.params
        self.assertEqual((q["source"], q["radius"], q["location"]), ("outdoor", "50", "30.2496,-97.7494"))
        self.assertIs(p, again)
        self.assertAlmostEqual(p["heading"], 0.0, delta=1)  # premise is due north of the pano
        self.assertIn("pano=abc123", p["url"])
        self.assertIn("heading=0", p["url"])
        self.assertNotIn("viewpoint", p["url"])

    def test_find_pano_none_without_key_or_imagery(self):
        with mock.patch.object(panos, "load_key", return_value=None):
            fb = panos.find_pano(1.0, 2.0)
            self.assertTrue(fb["fallback"])
            self.assertIn("viewpoint=1.000000,2.000000", fb["url"])
        with _client({"status": "ZERO_RESULTS"}, []) as c:
            self.assertIsNone(panos.find_pano(3.0, 4.0, client=c))

    def test_heading_east(self):
        self.assertAlmostEqual(panos.bearing(0, 0, 0, 1), 90.0, places=3)

    def test_user_photo_url_detection(self):
        self.assertTrue(panos.is_user_photo_url(
            "https://www.google.com/maps/@30.2,-97.7,3a,75y,90h/data=!3m7!1e1!3m5!1sAF1Qip!2e10!6s"))
        self.assertTrue(panos.is_user_photo_url("https://lh5.googleusercontent.com/p/AF1Qip=w203"))
        self.assertFalse(panos.is_user_photo_url(
            "https://www.google.com/maps/@30.2,-97.7,3a,75y,90h/data=!3m6!1e1!3m4!1sabc!2e0!7i16384"))
        self.assertFalse(panos.is_user_photo_url(None))
        self.assertEqual(scan.screenshot_urls("https://www.google.com/maps/@1,2,3a/data=!2e10", "fb"), ["fb"])

    def test_scan_one_without_pano_is_no_imagery_not_no_camera(self):
        r = asyncio.run(scan.scan_one({"id": "p1"}, None))
        self.assertTrue(r["no_imagery"])
        self.assertFalse(r["camera_visible"])
        self.assertEqual(r["where"], "No public street imagery here")

    def test_drifted_verdict_is_discarded_for_vision_only(self):
        pano = {"url": "https://www.google.com/maps/@?api=1&map_action=pano&pano=abc", "heading": 10}
        agent = {"camera_visible": False, "confidence": 0.9, "url": "https://x/@1,2/data=!2e10"}
        shots = []

        async def fake_shot(urls, path):
            shots.append(urls)
            return True
        seen = {"camera_visible": True, "confidence": 0.8, "box": [1, 1, 5, 5], "what": "dome camera"}
        with mock.patch.object(scan, "_run_autocua", return_value=agent), \
                mock.patch.object(scan, "_parse", return_value=agent), \
                mock.patch.object(scan, "_screenshot", fake_shot), \
                mock.patch.object(scan, "vision_check", return_value=seen), \
                mock.patch.object(scan, "mark_camera", return_value=False):
            r = asyncio.run(scan.scan_one({"id": "p2"}, pano))
        self.assertEqual(shots, [[pano["url"]]])
        self.assertTrue(r["camera_visible"])
        self.assertEqual(r["confidence"], 0.8)


if __name__ == "__main__":
    unittest.main()


def test_done_marks_premises_past_the_budget_unchecked():
    done = scan.mark_unchecked({"type": "done", "cameras": 1}, [{"id": "a"}, {"id": "b"}, {"id": "c"}], ["a", "c"])
    assert done == {"type": "done", "cameras": 1, "unchecked": {"b": {"checked": False}}}
