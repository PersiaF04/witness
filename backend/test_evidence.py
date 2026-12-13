"""Offline tests: verdict parsing, URL order and the magenta evidence ring (no network)."""
import os
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image

sys.path.insert(0, os.path.dirname(__file__))
from evidence import MAGENTA, mark_camera, parse_verdict  # noqa: E402
from scan import screenshot_urls  # noqa: E402


class EvidenceTest(unittest.TestCase):
    def test_parse_verdict_reads_json_inside_prose_and_clamps_box(self):
        text = ('Sure: {"camera_visible": true, "confidence": 0.92, "box": [1250, 10, 1300, 60], '
                '"what": "dome camera above door"}')
        v = parse_verdict(text, (1280, 800))
        self.assertTrue(v["camera_visible"])
        self.assertEqual(v["confidence"], 0.92)
        self.assertEqual(v["box"], [1250, 10, 1280, 60])
        self.assertEqual(v["what"], "dome camera above door")

    def test_parse_verdict_handles_garbage_and_null_box(self):
        self.assertFalse(parse_verdict("no json here")["camera_visible"])
        v = parse_verdict('{"camera_visible": false, "confidence": "x", "box": null}')
        self.assertEqual(v, {"camera_visible": False, "confidence": 0.0, "box": None, "what": ""})

    def test_screenshot_urls_prefers_pinned_panorama(self):
        pinned = "https://www.google.com/maps/@30.24,-97.74,3a,75y,95h,90t/data=!3m6!1e1"
        pano = "https://www.google.com/maps/@?api=1&map_action=pano&viewpoint=30.24,-97.74"
        self.assertEqual(screenshot_urls(pinned, pano), [pinned, pano])
        self.assertEqual(screenshot_urls("not a url", pano), [pano])
        self.assertEqual(screenshot_urls(None, pano), [pano])

    def test_mark_camera_draws_magenta_ring_and_2x_zoom(self):
        with tempfile.TemporaryDirectory() as d:
            png, zoom = Path(d) / "shot.png", Path(d) / "zoom.png"
            Image.new("RGB", (640, 400), "white").save(png)
            self.assertTrue(mark_camera(png, [300, 180, 340, 210], zoom))
            img = Image.open(png).convert("RGB")
            magenta = tuple(int(MAGENTA[i:i + 2], 16) for i in (1, 3, 5))
            self.assertGreater(sum(1 for px in img.getdata() if px == magenta), 200)
            self.assertEqual(img.getpixel((320, 195)), (255, 255, 255))  # camera not covered
            with Image.open(zoom) as z:
                self.assertEqual(z.size, (2 * 160, 2 * 120))


if __name__ == "__main__":
    unittest.main()
