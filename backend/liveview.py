"""Live view: stream what the AutoCua agent sees, as small JPEG frames on the scan's SSE queue.

AutoCua's headless run puts its Chrome on a debugging port of its own (browser_port). We attach
to that same browser over CDP, screenshot the agent's Maps tab about twice a second and never
close the browser: the agent owns it, we only disconnect.
"""
from __future__ import annotations

import asyncio
import base64
import io
import json
import urllib.request

FRAME_INTERVAL_S = 0.6  # under 2 frames/s per premises
FRAME_WIDTH = 640
TARGET_TIMEOUT_S = 20
LAST_FRAMES: dict = {}  # premise_id -> last raw JPEG of the agent's view (evidence fallback)


def _targets(port: int) -> list[dict]:
    with urllib.request.urlopen(f"http://127.0.0.1:{port}/json", timeout=2) as r:
        return json.loads(r.read())


async def _wait_for_page(port: int, stop_event: asyncio.Event) -> bool:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + TARGET_TIMEOUT_S
    while loop.time() < deadline and not stop_event.is_set():
        try:
            if any(t.get("type") == "page" for t in await asyncio.to_thread(_targets, port)):
                return True
        except Exception:
            pass
        await asyncio.sleep(0.5)
    return False


def _pick_page(browser):
    pages = [pg for ctx in browser.contexts for pg in ctx.pages]
    if not pages:
        return None
    maps = [pg for pg in pages if any(k in (pg.url or "") for k in ("google.com/maps", "mapillary.com"))]
    return (maps or pages)[-1]


def _to_jpeg_b64(raw: bytes) -> str:
    from PIL import Image

    with Image.open(io.BytesIO(raw)) as im:
        if im.width > FRAME_WIDTH:
            im = im.resize((FRAME_WIDTH, round(im.height * FRAME_WIDTH / im.width)))
        out = io.BytesIO()
        im.convert("RGB").save(out, "JPEG", quality=45)
    return base64.b64encode(out.getvalue()).decode("ascii")


async def _stream_once(p, port: int, premise_id, queue: asyncio.Queue, stop_event: asyncio.Event) -> int:
    browser = await p.chromium.connect_over_cdp(f"http://127.0.0.1:{port}", timeout=10000)
    sent = 0
    try:
        while not stop_event.is_set():
            page = _pick_page(browser)
            if page is not None:
                try:
                    raw = await page.screenshot(type="jpeg", quality=80, scale="css", timeout=3000)
                    LAST_FRAMES[premise_id] = raw
                    jpeg = await asyncio.to_thread(_to_jpeg_b64, raw)
                    await queue.put({"type": "frame", "premise_id": premise_id, "jpeg": jpeg,
                                     "source": "agent"})
                    sent += 1
                except Exception:
                    pass  # tab navigating or closed: try again next tick
            try:
                await asyncio.wait_for(stop_event.wait(), FRAME_INTERVAL_S)
            except asyncio.TimeoutError:
                pass
    finally:
        # Drops our CDP connection only; the agent's Chrome keeps running.
        try:
            await browser.close()
        except Exception:
            pass
    return sent


async def _mirror(p, url: str, premise_id, queue: asyncio.Queue, stop_event: asyncio.Event) -> int:
    """Fallback: our own headless page on the same view, panning slowly. Labelled "mirror"."""
    browser = await p.chromium.launch(channel="chrome", headless=True)
    sent = 0
    try:
        page = await browser.new_page(viewport={"width": 960, "height": 600})
        await page.goto(url, wait_until="domcontentloaded", timeout=20000)
        btn = page.get_by_role("button", name="Reject all")
        if await btn.count():
            await btn.first.click()
        await page.wait_for_timeout(2500)
        await page.mouse.click(480, 300)
        while not stop_event.is_set():
            try:
                raw = await page.screenshot(type="jpeg", quality=45, timeout=3000)
                jpeg = await asyncio.to_thread(_to_jpeg_b64, raw)
                await queue.put({"type": "frame", "premise_id": premise_id, "jpeg": jpeg,
                                 "source": "mirror"})
                sent += 1
                await page.keyboard.press("ArrowLeft")
            except Exception:
                pass
            try:
                await asyncio.wait_for(stop_event.wait(), 1.0)
            except asyncio.TimeoutError:
                pass
    finally:
        await browser.close()
    return sent


async def stream_frames(port: int, premise_id, queue: asyncio.Queue, stop_event: asyncio.Event,
                        url: str | None = None) -> None:
    """Put {"type":"frame","premise_id","jpeg","source"} events on queue until stop_event.

    Prefers the agent's own browser (source "agent"); if it cannot be reached, mirrors `url` in a
    browser of our own (source "mirror"). Never raises."""
    try:
        from playwright.async_api import async_playwright

        attached = await _wait_for_page(port, stop_event)
        async with async_playwright() as p:
            if attached:
                for _ in range(3):
                    if stop_event.is_set():
                        return
                    try:
                        await _stream_once(p, port, premise_id, queue, stop_event)
                        return
                    except Exception as e:
                        print(f"[witness] live view on port {port}: {type(e).__name__}: {e}", flush=True)
                        await asyncio.sleep(1)
            if url and not stop_event.is_set():
                await _mirror(p, url, premise_id, queue, stop_event)
    except Exception as e:
        print(f"[witness] live view gave up on port {port}: {type(e).__name__}: {e}", flush=True)
