"""Offline tests for the "possible camera" tier: 0.35 <= confidence < 0.7 with a box."""
import asyncio
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from evidence import AMBER, possible_result, tier, vision_check_tiled
from scan import first_verdict

BOX = [300, 200, 340, 240]


class TierTest(unittest.TestCase):
    def test_tiers(self):
        self.assertEqual(tier({"camera_visible": True, "confidence": 0.7, "box": BOX}), "camera")
        self.assertEqual(tier({"camera_visible": True, "confidence": 0.69, "box": BOX}), "possible")
        self.assertEqual(tier({"camera_visible": False, "confidence": 0.4, "box": BOX}), "possible")
        self.assertIsNone(tier({"camera_visible": True, "confidence": 0.34, "box": BOX}))
        self.assertIsNone(tier({"camera_visible": True, "confidence": 0.5, "box": None}))
        # the confirm bar is unchanged: a box at 0.9 without camera_visible is not confirmed
        self.assertIsNone(tier({"camera_visible": False, "confidence": 0.9, "box": BOX}))

    def test_possible_result_rings_amber(self):
        with tempfile.TemporaryDirectory() as d:
            png, zoom = Path(d) / "e.png", Path(d) / "e-zoom.png"
            Image.new("RGB", (800, 600), "grey").save(png)
            seen = {"camera_visible": True, "confidence": 0.4, "box": BOX, "what": "small dome"}
            r = possible_result("p1", seen, png, zoom, heading=90)
            self.assertTrue(r["possible"])
            self.assertFalse(r["camera_visible"])
            self.assertEqual(r["where"], "small dome")
            self.assertEqual(r["evidence_zoom_url"], "/evidence/e-zoom.png")
            amber = tuple(int(AMBER[i:i + 2], 16) for i in (1, 3, 5))
            with Image.open(zoom) as z:
                self.assertGreater(sum(1 for px in z.convert("RGB").getdata() if px == amber), 200)
            confirmed = {**seen, "confidence": 0.9}
            self.assertIsNone(possible_result("p1", confirmed, png, zoom))

    def test_tiled_keeps_best_near_miss(self):
        none = {"camera_visible": False, "confidence": 0.0, "box": None, "what": ""}
        near = {"camera_visible": True, "confidence": 0.5, "box": [1, 1, 50, 50], "what": "dome?"}
        with tempfile.TemporaryDirectory() as d:
            png = Path(d) / "s.png"
            Image.new("RGB", (800, 600), "grey").save(png)
            out = vision_check_tiled(png, check=lambda p: none, tile_check=lambda p: near)
            self.assertEqual(tier(out), "possible")
            self.assertIn("tile", out)


class RaceTest(unittest.TestCase):
    def test_possible_beats_plain_no(self):
        async def run():
            async def val(v):
                return v
            no = {"camera_visible": False, "where": "none"}
            maybe = {"camera_visible": False, "possible": True}
            return await first_verdict([asyncio.ensure_future(val(no)),
                                        asyncio.ensure_future(val(maybe))], deadline=1)
        self.assertTrue(asyncio.run(run())["possible"])


if __name__ == "__main__":
    unittest.main()
