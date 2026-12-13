"""Offline tests for the tiled vision check: tile layout and box remapping (vision mocked)."""
import os
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image

sys.path.insert(0, os.path.dirname(__file__))
from evidence import TILE_WIDTH, remap_box, tile_boxes, vision_check_tiled  # noqa: E402

NONE = {"camera_visible": False, "confidence": 0.0, "box": None, "what": ""}


class TileTest(unittest.TestCase):
    def test_tiles_cover_building_band_with_overlap(self):
        tiles = tile_boxes((2048, 1536))
        self.assertEqual(len(tiles), 6)
        self.assertEqual(min(t[0] for t in tiles), 0)
        self.assertGreaterEqual(max(t[2] for t in tiles), 2047)
        self.assertEqual(min(t[1] for t in tiles), int(1536 * 0.15))
        self.assertLessEqual(max(t[3] for t in tiles), int(1536 * 0.65))
        self.assertLess(tiles[1][0], tiles[0][2])  # neighbours overlap

    def test_remap_box(self):
        self.assertEqual(remap_box([100, 50, 200, 150], (700, 230, 1340, 600), 2.0),
                         [750, 255, 800, 305])

    def test_tile_hit_maps_back_to_full_image(self):
        with tempfile.TemporaryDirectory() as d:
            png = Path(d) / "s.png"
            Image.new("RGB", (2048, 1536), "grey").save(png)
            tiles = tile_boxes((2048, 1536))
            calls = []

            def tile_check(p):
                calls.append(p)
                if p.name == "tile-4.png":  # bottom-middle tile
                    return {"camera_visible": True, "confidence": 0.9, "box": [640, 100, 700, 160],
                            "what": "dome camera"}
                return NONE

            out = vision_check_tiled(png, check=lambda p: NONE, tile_check=tile_check)
            self.assertEqual(len(calls), 6)
            t = tiles[4]
            s = TILE_WIDTH / (t[2] - t[0])
            self.assertEqual(out["box"], remap_box([640, 100, 700, 160], t, s))
            self.assertTrue(t[0] <= out["box"][0] < out["box"][2] <= t[2])
            self.assertEqual(out["what"], "dome camera")

    def test_whole_image_hit_skips_tiles(self):
        hit = {"camera_visible": True, "confidence": 0.8, "box": [1, 1, 9, 9], "what": "x"}
        out = vision_check_tiled(Path("unused.png"), check=lambda p: hit,
                                 tile_check=lambda p: self.fail("tiles should not run"))
        self.assertIs(out, hit)

    def test_low_confidence_tile_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            png = Path(d) / "s.png"
            Image.new("RGB", (800, 600), "grey").save(png)
            low = {"camera_visible": True, "confidence": 0.5, "box": [1, 1, 50, 50], "what": "lamp"}
            out = vision_check_tiled(png, check=lambda p: NONE, tile_check=lambda p: low)
            # not a confirmed camera; kept only as a "possible camera" near miss
            self.assertLess(out["confidence"], 0.7)
            self.assertTrue(out.get("tile"))


if __name__ == "__main__":
    unittest.main()
