"""Final mode: the verdict race, the band-cropped downscale, and List 1's parcel fallback."""
import asyncio
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend import app as app_mod, evidence, scan  # noqa: E402


async def _after(s, value, boom=False):
    await asyncio.sleep(s)
    if boom:
        raise RuntimeError("x")
    return value


def _race(specs, deadline):
    async def go():
        tasks = [asyncio.ensure_future(_after(*s)) for s in specs]
        loop = asyncio.get_running_loop()
        t0 = loop.time()
        out = await scan.first_verdict(tasks, deadline)
        return out, loop.time() - t0, tasks
    return asyncio.run(go())


class Race(unittest.TestCase):
    def test_confident_camera_returns_at_once(self):
        out, took, tasks = _race([(5, {"camera_visible": False}), (0.05, {"camera_visible": True})], 3)
        self.assertTrue(out["camera_visible"])
        self.assertLess(took, 1)
        self.assertTrue(tasks[0].cancelled())

    def test_deadline_returns_existing_negative_verdict(self):
        out, took, _ = _race([(5, {"camera_visible": True}), (0.05, {"camera_visible": False, "w": 1})], 0.3)
        self.assertEqual(out, {"camera_visible": False, "w": 1})
        self.assertLess(took, 1)

    def test_both_finish_prefers_first_task_and_skips_failures(self):
        out, _, _ = _race([(0.1, {"camera_visible": False, "w": "walk"}), (0.01, None),
                           (0.01, None, True), (0.02, {"camera_visible": False, "w": "mly"})], 3)
        self.assertEqual(out["w"], "walk")

    def test_no_verdict_is_none(self):
        out, _, _ = _race([(0.01, None), (0.01, None, True)], 3)
        self.assertIsNone(out)


class Downscale(unittest.TestCase):
    def test_band_crop_and_box_maps_back(self):
        from PIL import Image

        with tempfile.TemporaryDirectory() as d:
            png = Path(d) / "a.png"
            Image.new("RGB", (2560, 1000)).save(png)
            data, size, back = evidence.prepare_image(png, band=True)
            self.assertEqual(size, (1280, 250))  # rows 150..650 at half scale
            self.assertTrue(data.startswith(b"\xff\xd8"))
            self.assertEqual(back([10, 10, 20, 20]), [20, 170, 40, 190])


class ParcelFallback(unittest.TestCase):
    def test_all_mirrors_fail_gives_westkite_parcels(self):
        parcels = [{"id": "wk-1", "address": {"line": "1 MAIN ST"}, "distance_m": 9}]
        places = mock.Mock()
        places.businesses = mock.AsyncMock(side_effect=RuntimeError("Overpass unavailable"))
        with mock.patch.object(app_mod, "_places", return_value=places), \
                mock.patch("backend.westkite_area.parcel_premises", mock.AsyncMock(return_value=parcels)):
            out = asyncio.run(app_mod.businesses_or_parcels(39.98, -83.004, 100))
        self.assertEqual(out["premises"], parcels)
        self.assertEqual(out["fallback"], "westkite")

    def test_parcel_premises_from_rows(self):
        from backend import westkite_area as wa

        rows = [{"id": "property:1", "coordinates": [-83.004, 39.9802], "address": "5 HIGH ST, COLUMBUS, OH 43215",
                 "owner_name": "ACME LLC"}, {"id": "property:2", "coordinates": [-83.004, 39.9801]}]
        with mock.patch.object(wa.W, "_key", return_value="k"), \
                mock.patch.object(wa.W, "_call", mock.AsyncMock(return_value=(200, {"data": {"properties": rows}}))):
            out = asyncio.run(wa.parcel_premises(39.98, -83.004))
        self.assertEqual([p["address"]["line"] for p in out], ["5 HIGH ST"])
        self.assertEqual(out[0]["owner_of_record"]["name"], "ACME LLC")
        self.assertTrue(out[0]["address_complete"])


if __name__ == "__main__":
    unittest.main()
