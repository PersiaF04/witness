"""Final mode never says "Took too long": honest fallbacks when checks fail or run out of time."""
import asyncio
from unittest import mock

import httpx

from backend import evidence, mapillary, scan

P = {"id": "p1", "lat": 1.0, "lng": 2.0}
VIEW = {"id": "9", "url": "https://img/9.jpg", "viewer": "https://mly/9", "heading": 10.0,
        "captured_at": 1}


def _png_response(*_a, **_k):
    import io
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (8, 8), "gray").save(buf, "PNG")
    return httpx.Response(200, content=buf.getvalue(), request=httpx.Request("GET", "https://img"))


def test_pick_views_prefers_1024_thumb():
    im = {"id": 1, "thumb_1024_url": "s", "thumb_2048_url": "l", "is_pano": True,
          "geometry": {"coordinates": [2.0, 1.0001]}, "captured_at": None}
    assert mapillary.pick_views([im], 1.0, 2.0)[0]["url"] == "s"


def test_negative_counts_checked_photos_and_skips_failed_calls(tmp_path):
    verdicts = iter([{**evidence.parse_verdict(""), "failed": True}, evidence.parse_verdict("")])
    with mock.patch.object(mapillary, "EVIDENCE_DIR", tmp_path), \
         mock.patch.object(mapillary, "download", lambda _u: _png_response().content), \
         mock.patch.object(mapillary, "vision_check_tiled", lambda _p: next(verdicts)):
        out = mapillary.check_views(P, [VIEW, {**VIEW, "id": "10"}], 2, True)
    assert out["where"] == "No camera seen (checked 1 photo)"


def test_all_vision_failed_is_no_verdict(tmp_path):
    with mock.patch.object(mapillary, "EVIDENCE_DIR", tmp_path), \
         mock.patch.object(mapillary, "download", lambda _u: _png_response().content), \
         mock.patch.object(mapillary, "vision_check_tiled",
                           lambda _p: {**evidence.parse_verdict(""), "failed": True}):
        assert mapillary.check_views(P, [VIEW], 1, True) is None


def test_scan_final_reports_could_not_check_in_time():
    async def slow(*_a, **_k):
        await asyncio.sleep(5)

    async def nothing(*_a, **_k):
        return None

    with mock.patch.object(scan, "scan_one", slow), mock.patch.object(scan, "direct_check", nothing), \
         mock.patch.object(scan, "RACE_DEADLINE_S", 0.2), \
         mock.patch.object(scan.first_verdict, "__defaults__", (0.2, 0.2)):
        out = asyncio.run(scan.scan_final(P, {"url": "u", "heading": 0}, []))
    assert out["where"] == "Could not check in time" and out["camera_visible"] is False


def test_negative_gives_others_only_a_grace():
    async def after(s, v):
        await asyncio.sleep(s)
        return v

    async def go():
        tasks = [asyncio.ensure_future(after(0.05, {"camera_visible": False})),
                 asyncio.ensure_future(after(5, {"camera_visible": True}))]
        t0 = asyncio.get_running_loop().time()
        out = await scan.first_verdict(tasks, 3, grace=0.2)
        return out, asyncio.get_running_loop().time() - t0

    out, took = asyncio.run(go())
    assert out == {"camera_visible": False} and took < 1


def test_download_caps_whole_transfer():
    class Slow:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def raise_for_status(self):
            pass

        def iter_bytes(self):
            import time
            while True:
                time.sleep(0.05)
                yield b"x"

    with mock.patch.object(mapillary.httpx, "stream", lambda *a, **k: Slow()):
        try:
            mapillary.download("u", limit_s=0.2)
        except TimeoutError:
            return
    raise AssertionError("no timeout")
