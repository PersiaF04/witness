"""List 2: AutoCua walks Street View at each premises and judges whether a camera is visible.

Each premises becomes one headless AutoCua browser run, started straight in Street View
facing the building. AutoCua pans if it needs to and reports JSON plus the final Maps URL.
We then take our own screenshot of that exact view as the evidence image.
"""
from __future__ import annotations

import asyncio
import json
import math
import re
import time
from pathlib import Path

try:
    from .evidence import mark_camera, vision_check
except ImportError:  # run as a script from backend/
    from evidence import mark_camera, vision_check

EVIDENCE_DIR = Path(__file__).resolve().parent.parent / "evidence"
EVIDENCE_DIR.mkdir(exist_ok=True)
MODEL = "claude-sonnet-5.5"
MIN_CONFIDENCE = 0.7


def bearing(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Compass bearing in degrees from point 1 to point 2."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dl = math.radians(lng2 - lng1)
    x = math.sin(dl) * math.cos(p2)
    y = math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dl)
    return (math.degrees(math.atan2(x, y)) + 360) % 360


def offset(lat: float, lng: float, metres: float, heading: float) -> tuple[float, float]:
    """Point `metres` away from (lat, lng) along `heading`."""
    r = 6371000.0
    d = metres / r
    h = math.radians(heading)
    p1, l1 = math.radians(lat), math.radians(lng)
    p2 = math.asin(math.sin(p1) * math.cos(d) + math.cos(p1) * math.sin(d) * math.cos(h))
    l2 = l1 + math.atan2(math.sin(h) * math.sin(d) * math.cos(p1), math.cos(d) - math.sin(p1) * math.sin(p2))
    return math.degrees(p2), math.degrees(l2)


def street_view_url(premise: dict, crash: dict) -> tuple[str, float, tuple[float, float]]:
    """Stand ~18 m from the building on the crash side and face it."""
    toward_crash = bearing(premise["lat"], premise["lng"], crash["lat"], crash["lng"])
    vlat, vlng = offset(premise["lat"], premise["lng"], 18, toward_crash)
    heading = (toward_crash + 180) % 360
    url = (
        "https://www.google.com/maps/@?api=1&map_action=pano"
        f"&viewpoint={vlat:.6f},{vlng:.6f}&heading={heading:.0f}&pitch=5&fov=80"
    )
    return url, heading, (vlat, vlng)


TASK = """You are checking one building for a security camera, for a law firm that must ask
the owner to preserve crash footage. Public imagery only. Do not sign in. Do not contact anyone.

1. Open this exact Street View link: {url}
   It should open full street-level imagery facing: {name}, {address}.
   If a photo gallery or a user photo opens instead of the street view, close it and open the link again.
2. Look at the building front. Pan left and right a little if needed (at most 4 pans). Zoom in on anything that might be a camera.
3. Finish with done, whose value is ONLY this JSON:
{{"camera_visible": true or false, "where": "where on the building, in plain words",
 "confidence": 0.0-1.0, "url": "the full Google Maps URL in the address bar at the end"}}
Say camera_visible true only if a security camera (dome, bullet, doorbell camera) is clearly visible."""


def _run_autocua(task: str) -> dict:
    from AutoCua.agent_launcher import run_agent  # imported lazily: heavy

    return run_agent(mode="browser", provider="anthropic", model=MODEL, headless=True, task=task)


def _parse(result) -> dict:
    text = json.dumps(result, default=str) if not isinstance(result, str) else result
    for blob in re.findall(r"\{[^{}]*camera_visible[^{}]*\}", text.replace('\\"', '"')):
        try:
            return json.loads(blob)
        except json.JSONDecodeError:
            continue
    return {"camera_visible": False, "where": "Could not read the agent's answer", "confidence": 0.0}


NO_IMAGERY = re.compile(r"No Street View imagery|imagery (is )?not available", re.I)
STREET_VIEW_URL = re.compile(r",\d+a,|!1e1")  # @lat,lng,3a,... or data=!3m..!1e1 means a panorama


def screenshot_urls(final_url: str | None, fallback: str) -> list[str]:
    """AutoCua's final @lat,lng,...,h,t/data=!3m URL pins the exact panorama: try it first."""
    urls = []
    if final_url and "google.com/maps" in final_url and "/@" in final_url:
        urls.append(final_url)
    urls.append(fallback)
    return list(dict.fromkeys(urls))


async def _shoot(page, url: str, path: Path) -> bool:
    await page.goto(url, wait_until="domcontentloaded", timeout=30000)
    for label in ("Reject all", "Accept all"):  # consent wall, decline where offered
        btn = page.get_by_role("button", name=label)
        if await btn.count():
            await btn.first.click()
            await page.wait_for_load_state("domcontentloaded")
            await page.goto(url, wait_until="domcontentloaded", timeout=30000)  # consent drops the URL
            break
    await page.wait_for_timeout(6000)
    if not STREET_VIEW_URL.search(page.url):
        print(f"[witness] not a Street View page for {url} (landed on {page.url[:120]})", flush=True)
        return False
    # Maps shows the "No Street View imagery" toast even over real user panoramas, so hide it
    # and judge by the pixels below: a black frame means there really is no imagery.
    await page.get_by_text(NO_IMAGERY).evaluate_all(
        "els => els.forEach(e => { const t = e.closest('[role=alert],[role=status]');"
        " if (t) t.style.visibility = 'hidden'; })")
    await page.mouse.move(640, 790)  # park the pointer so no hover tooltips cover the view
    await page.add_style_tag(content="#omnibox-container,#titlecard,[role=tooltip]"
                             "{visibility:hidden!important}")
    await page.wait_for_timeout(800)
    await page.screenshot(path=str(path))
    from PIL import Image, ImageStat

    with Image.open(path) as im:
        lum = ImageStat.Stat(im.convert("L")).mean[0]
        if lum < 25 or lum > 245:
            print(f"[witness] blank frame (luminance {lum:.0f}), no Street View imagery at {url}", flush=True)
            return False
    return True


async def _screenshot(urls: list[str], path: Path) -> bool:
    """Screenshot the first URL that shows real Street View imagery. Logs every failure."""
    try:
        from playwright.async_api import async_playwright

        async with async_playwright() as p:
            browser = await p.chromium.launch(channel="chrome", headless=True)
            try:
                page = await browser.new_page(viewport={"width": 1280, "height": 800}, locale="en-GB")
                for url in urls:
                    try:
                        if await _shoot(page, url, path):
                            return True
                    except Exception as e:
                        print(f"[witness] screenshot of {url} failed: {type(e).__name__}: {e}", flush=True)
            finally:
                await browser.close()
    except Exception as e:
        print(f"[witness] evidence screenshot failed: {type(e).__name__}: {e}", flush=True)
    return False


async def scan_one(premise: dict, crash: dict) -> dict:
    url, heading, _ = street_view_url(premise, crash)
    task = TASK.format(url=url, name=premise.get("name") or "the building",
                       address=(premise.get("address") or {}).get("full", ""))
    verdict = _parse(await asyncio.to_thread(_run_autocua, task))
    urls = screenshot_urls(verdict.get("url"), url)
    stem = f"{re.sub(r'[^a-zA-Z0-9-]', '_', str(premise['id']))}-{int(time.time())}"
    evidence, zoom = EVIDENCE_DIR / f"{stem}.png", EVIDENCE_DIR / f"{stem}-zoom.png"
    shot = await _screenshot(urls, evidence)
    seen = await asyncio.to_thread(vision_check, evidence) if shot else {"camera_visible": False,
                                                                        "confidence": 0.0, "box": None}
    zoomed = bool(shot and seen["camera_visible"] and seen["box"]
                  and await asyncio.to_thread(mark_camera, evidence, seen["box"], zoom))
    confidence = min(float(verdict.get("confidence") or 0), seen["confidence"])
    both = bool(verdict.get("camera_visible")) and seen["camera_visible"]
    return {
        "type": "result",
        "premise_id": premise["id"],
        "camera_visible": both and confidence >= MIN_CONFIDENCE and shot,
        "where": seen.get("what") or verdict.get("where", ""),
        "confidence": confidence,
        "evidence_url": f"/evidence/{evidence.name}" if shot else None,
        "evidence_zoom_url": f"/evidence/{zoom.name}" if zoomed else None,
        "street_view_url": urls[0],
        "heading": heading,
    }


PREMISE_TIMEOUT_S = 90


async def warmup() -> bool:
    """Open headless Chrome on Google Maps once and press "Reject all" if the consent page shows."""
    from playwright.async_api import async_playwright

    async with async_playwright() as p:
        browser = await p.chromium.launch(channel="chrome", headless=True)
        try:
            page = await browser.new_page()
            await page.goto("https://www.google.com/maps", wait_until="domcontentloaded", timeout=30000)
            btn = page.get_by_role("button", name="Reject all")
            if await btn.count():
                await btn.first.click()
                await page.wait_for_timeout(1500)
        finally:
            await browser.close()
    return True


async def scan(crash: dict, premises: list[dict], limit: int = 8, parallel: int = 2):
    """Yield contract events. Nearest premises first; `parallel` agents at once."""
    todo = sorted(premises, key=lambda p: p.get("distance_m", 0))[:limit]
    yield {"type": "start", "total": len(todo)}
    queue: asyncio.Queue = asyncio.Queue()
    sem = asyncio.Semaphore(parallel)

    async def worker(i: int, p: dict):
        async with sem:
            _, heading, (vlat, vlng) = street_view_url(p, crash)
            await queue.put({"type": "walking", "premise_id": p["id"], "lat": vlat, "lng": vlng,
                             "heading": round(heading), "index": i + 1, "total": len(todo),
                             "name": p.get("name"), "step": "Opening Street View"})
            try:
                await queue.put(await asyncio.wait_for(scan_one(p, crash), PREMISE_TIMEOUT_S))
            except asyncio.TimeoutError:  # the walk always moves on
                await queue.put({"type": "result", "premise_id": p["id"], "camera_visible": False,
                                 "where": "Took too long, skipped", "confidence": 0.0,
                                 "evidence_url": None})
            except Exception as e:  # one bad premises must not stop the walk
                await queue.put({"type": "result", "premise_id": p["id"], "camera_visible": False,
                                 "where": f"Could not check: {type(e).__name__}", "confidence": 0.0,
                                 "evidence_url": None})

    tasks = [asyncio.create_task(worker(i, p)) for i, p in enumerate(todo)]
    finished, cameras = 0, 0
    while finished < len(todo):
        ev = await queue.get()
        if ev["type"] == "result":
            finished += 1
            cameras += 1 if ev["camera_visible"] else 0
        yield ev
    await asyncio.gather(*tasks)
    yield {"type": "done", "cameras": cameras}
