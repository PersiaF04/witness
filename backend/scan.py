"""List 2: AutoCua walks Street View at each premises and judges whether a camera is visible.

Each premises becomes one headless AutoCua browser run, started in Google's own outdoor
Street View panorama (found by panos.find_pano) facing the building. AutoCua pans if it needs to and reports JSON plus the final Maps URL.
We then take our own screenshot of that exact view as the evidence image.
"""
from __future__ import annotations

import asyncio
import json
import re
import os
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

try:
    from .evidence import mark_camera, vision_check
    from .liveview import LAST_FRAMES, stream_frames
    from .panos import find_pano, is_user_photo_url
    from . import mapillary
    from . import evidence as _evidence
except ImportError:  # run as a script from backend/
    from evidence import mark_camera, vision_check
    from liveview import LAST_FRAMES, stream_frames
    from panos import find_pano, is_user_photo_url
    import mapillary
    import evidence as _evidence

EVIDENCE_DIR = Path(__file__).resolve().parent.parent / "evidence"
EVIDENCE_DIR.mkdir(exist_ok=True)
MODEL = "claude-sonnet-5.5"
MIN_CONFIDENCE = 0.7


TASK = """You are checking one building for a security camera, for a law firm that must ask
the owner to preserve crash footage. Public imagery only. Do not sign in. Do not contact anyone.

1. Open this exact Street View link: {url}
   This link opens Google's own outdoor Street View facing the building: {name}, {address}.
   Do not leave this panorama; only pan and zoom.
2. Look at the building front. Pan left and right a little if needed (at most 4 pans). Zoom in on anything that might be a camera.
3. Finish with done, whose value is ONLY this JSON:
{{"camera_visible": true or false, "where": "where on the building, in plain words",
 "confidence": 0.0-1.0, "url": "the full Google Maps URL in the address bar at the end"}}
Say camera_visible true only if a security camera (dome, bullet, doorbell camera) is clearly visible."""


BASE_PORT = int(os.environ.get("WITNESS_CUA_BASE_PORT", "9300")) # each concurrent run gets its own headless Chrome on BASE_PORT + slot
# AutoCua's share of PREMISE_TIMEOUT_S: past this its premises is judged by the vision check
# alone, leaving time for the screenshot and the check, so a slow walk still yields a result.
AGENT_BUDGET_S = 55.0
MLY_GRACE_S = 10.0  # how long a finished walk waits for the Mapillary vision check
RUNNING_AGENTS: dict[int, asyncio.Future] = {}  # agents still running past their budget, by port


def _run_autocua(task: str, port: int | None = None) -> dict:
    from AutoCua.agent_launcher import run_agent  # imported lazily: heavy

    extra = {"browser_port": port, "browser_profile": f"witness-{port}"} if port else {}
    return run_agent(mode="browser", provider="anthropic", model=MODEL, headless=True, task=task,
                     **extra)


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
    """AutoCua's final @lat,lng,...,h,t/data=!3m URL pins the exact panorama: try it first,
    unless it drifted onto a user-contributed photo."""
    urls = []
    if (final_url and "google.com/maps" in final_url and "/@" in final_url
            and not is_user_photo_url(final_url)):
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
    # The WebGL canvas can paint late: poll until the frame is not blank (up to ~8 s).
    loop = asyncio.get_running_loop()
    deadline = loop.time() + BLANK_WAIT_S
    while True:
        await page.screenshot(path=str(path))
        lum = luminance(path)
        if not is_blank(lum):
            return True
        if loop.time() >= deadline:
            print(f"[witness] blank frame (luminance {lum:.0f}), no Street View imagery at {url}", flush=True)
            return False
        await page.wait_for_timeout(1000)


BLANK_WAIT_S = 8
# Headless Chrome has no GPU: SwiftShader gives Street View's WebGL canvas something to draw on.
CHROME_ARGS = ["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader",
               "--ignore-gpu-blocklist"]


def luminance(path: Path) -> float:
    from PIL import Image, ImageStat

    with Image.open(path) as im:
        return ImageStat.Stat(im.convert("L")).mean[0]


def is_blank(lum: float) -> bool:
    return lum < 25 or lum > 245


def save_agent_frame(premise_id, path: Path) -> bool:
    """Fallback evidence: the last frame the live view caught from AutoCua's own browser."""
    raw = LAST_FRAMES.pop(premise_id, None)
    if not raw:
        return False
    try:
        import io
        from PIL import Image

        Image.open(io.BytesIO(raw)).convert("RGB").save(path)
        if is_blank(luminance(path)):
            return False
        print(f"[witness] using AutoCua's last live frame as evidence for {premise_id}", flush=True)
        return True
    except Exception as e:
        print(f"[witness] agent frame fallback failed: {type(e).__name__}: {e}", flush=True)
        return False


async def _screenshot(urls: list[str], path: Path) -> bool:
    """Screenshot the first URL that shows real Street View imagery. Logs every failure."""
    try:
        from playwright.async_api import async_playwright

        async with async_playwright() as p:
            browser = await p.chromium.launch(channel="chrome", headless=True, args=CHROME_ARGS)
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


def no_imagery_result(premise: dict) -> dict:
    """No Google outdoor imagery: unknown, not a no-camera finding."""
    return {"type": "result", "premise_id": premise["id"], "camera_visible": False,
            "no_imagery": True, "where": "No public street imagery here", "confidence": 0.0,
            "evidence_url": None, "evidence_zoom_url": None}


async def scan_one(premise: dict, pano: dict | None, port: int | None = None,
                   queue: asyncio.Queue | None = None) -> dict:
    if not pano:
        return no_imagery_result(premise)
    url, heading = pano["url"], pano["heading"]
    task = TASK.format(url=url, name=premise.get("name") or "the building",
                       address=(premise.get("address") or {}).get("full", ""))
    if pano.get("source") == "mapillary":
        task = task.replace("Google's own outdoor Street View", "Mapillary street-level imagery") + (
            "\nNote: This is street-level imagery of the building; pan/zoom only. The page opens "
            "on the street photo full-screen; wait for it to load. If a map fills the view with "
            "the photo as a small thumbnail, click the thumbnail to maximise the photo.")
    stop = asyncio.Event()
    live = (asyncio.create_task(stream_frames(port, premise["id"], queue, stop, url))
            if port and queue is not None else None)
    agent = asyncio.ensure_future(asyncio.to_thread(_run_autocua, task, port))
    try:
        try:
            done, _ = await asyncio.wait({agent}, timeout=AGENT_BUDGET_S)
        except asyncio.CancelledError:  # the race already has a verdict: the slot waits for it
            if port:
                RUNNING_AGENTS[port] = agent
            raise
        if done:
            verdict = _parse(agent.result())
        else:  # keep the walk moving: judge our own view; the slot waits for the agent to end
            print(f"[witness] AutoCua ran past {AGENT_BUDGET_S:.0f}s at {premise['id']}; "
                  "using the vision check alone", flush=True)
            if port:
                RUNNING_AGENTS[port] = agent
            verdict = {"url": None, "timed_out": True}
    finally:
        stop.set()
        if live:
            try:
                await asyncio.wait_for(live, 5)
            except Exception:
                live.cancel()
    # AutoCua drifted onto a user photo (shop interior): its verdict is about the wrong image.
    # Re-shoot our own pano and let the vision check alone decide.
    drifted = is_user_photo_url(verdict.get("url")) or bool(verdict.get("timed_out"))
    if drifted and not verdict.get("timed_out"):
        print(f"[witness] AutoCua left the panorama for a user photo at {premise['id']}; "
              "using the vision check on our pano only", flush=True)
    urls = [url] if drifted else screenshot_urls(verdict.get("url"), url)
    stem = f"{re.sub(r'[^a-zA-Z0-9-]', '_', str(premise['id']))}-{int(time.time())}"
    evidence, zoom = EVIDENCE_DIR / f"{stem}.png", EVIDENCE_DIR / f"{stem}-zoom.png"
    # a Mapillary viewer is never a Google Street View page: go straight to the agent's frame
    shot = pano.get("source") != "mapillary" and await _screenshot(urls, evidence)
    if not shot:  # headless WebGL stayed black: the agent's own view is the next best evidence
        shot = save_agent_frame(premise["id"], evidence)
    else:
        LAST_FRAMES.pop(premise["id"], None)
    seen = await _in_pool(vision_check, evidence) if shot else {"camera_visible": False,
                                                                        "confidence": 0.0, "box": None}
    if seen.get("failed") and _evidence.FINAL_MODE:  # no answer is not a no-camera finding
        return None
    if shot and _evidence.tier(seen) == "possible":  # near miss: amber ring, a human decides
        near = await asyncio.to_thread(_evidence.possible_result, premise["id"], seen, evidence,
                                       zoom, street_view_url=urls[0], heading=heading)
        if near:
            return near
    zoomed = bool(shot and seen["camera_visible"] and seen["box"]
                  and await asyncio.to_thread(mark_camera, evidence, seen["box"], zoom))
    if drifted:
        confidence = seen["confidence"]
        both = seen["camera_visible"] and bool(seen["box"])
    else:
        confidence = min(float(verdict.get("confidence") or 0), seen["confidence"])
        both = bool(verdict.get("camera_visible")) and seen["camera_visible"]
    return {
        "type": "result",
        "premise_id": premise["id"],
        "camera_visible": both and confidence >= MIN_CONFIDENCE and shot,
        "where": seen.get("what") or ("" if drifted else verdict.get("where", "")),
        "confidence": confidence,
        "evidence_url": f"/evidence/{evidence.name}" if shot else None,
        "evidence_zoom_url": f"/evidence/{zoom.name}" if zoomed else None,
        "street_view_url": urls[0],
        "heading": heading,
    }


PREMISE_TIMEOUT_S = 90


async def mapillary_hook(p: dict, pano: dict | None) -> tuple[dict | None, list[dict]]:
    """Mapillary views of the premises; when Google has no outdoor pano (or no key), AutoCua
    walks the best Mapillary view instead."""
    views = await asyncio.to_thread(mapillary.find_views, p["lat"], p["lng"])
    if views and (not pano or pano.get("fallback")):
        pano = mapillary.viewer_pano(views[0])
    return pano, views


async def scan_with_mapillary(p: dict, pano: dict, views: list[dict], port: int | None = None,
                              queue: asyncio.Queue | None = None) -> dict:
    """AutoCua's walk and the browser-free Mapillary vision check run side by side;
    a camera found by either counts, with evidence from that source."""
    if not views:
        return await scan_one(p, pano, port, queue)
    mly_task = asyncio.ensure_future(asyncio.to_thread(mapillary.check_views, p, views))
    try:
        walk = await scan_one(p, pano, port, queue)
    except Exception as e:  # noqa: BLE001 - same as gather(return_exceptions=True)
        walk = e
    # the walk is back: give the Mapillary check a short grace, not the rest of the budget
    done, _ = await asyncio.wait({mly_task}, timeout=MLY_GRACE_S)
    mly = (mly_task.exception() or mly_task.result()) if done else None
    if isinstance(walk, dict) and walk.get("camera_visible") and pano.get("source") != "mapillary":
        return walk
    walk_cam = isinstance(walk, dict) and walk.get("camera_visible")
    walk_maybe = isinstance(walk, dict) and walk.get("possible")
    if isinstance(mly, dict) and (mly.get("camera_visible") or not (
            walk_maybe or (walk_cam and mly.get("possible")))):
        return mly
    if isinstance(walk, BaseException):
        raise walk
    return walk


RACE_DEADLINE_S = 60.0  # final mode: a premises reports by then, from whatever has a verdict
# Vision checks get their own threads: long AutoCua runs (and late ones still finishing) fill
# asyncio's default pool, and a queued check would miss the race deadline.
VISION_POOL = ThreadPoolExecutor(max_workers=12, thread_name_prefix="witness-vision")


def _in_pool(fn, *args):
    return asyncio.get_running_loop().run_in_executor(VISION_POOL, fn, *args)


NEGATIVE_GRACE_S = 20.0  # once a no-camera verdict is in, others get this long to find a camera


async def first_verdict(tasks: list, deadline: float = RACE_DEADLINE_S,
                        grace: float = NEGATIVE_GRACE_S) -> dict | None:
    """Race verdict tasks: a confident camera from any returns at once; otherwise wait until all
    finish or `deadline` passes and return the first no-camera verdict in `tasks` order.
    Tasks still running are cancelled. Failed tasks and None results count as no verdict."""
    loop = asyncio.get_running_loop()
    end = loop.time() + deadline
    pending, results = set(tasks), {}
    try:
        while pending:
            left = end - loop.time()
            if left <= 0:
                break
            done, pending = await asyncio.wait(pending, timeout=left,
                                               return_when=asyncio.FIRST_COMPLETED)
            for t in done:
                r = None if t.cancelled() or t.exception() else t.result()
                if isinstance(r, dict):
                    if r.get("camera_visible"):
                        return r
                    if not results:  # first negative: the rest get a short grace, not the deadline
                        end = min(end, loop.time() + grace)
                    results[t] = r
    finally:
        for t in pending:
            t.cancel()
    ordered = [results[t] for t in tasks if t in results]  # a possible camera beats a plain no
    return next((r for r in ordered if r.get("possible")), ordered[0] if ordered else None)


async def direct_check(p: dict, pano: dict) -> dict | None:
    """Browser-free of AutoCua: screenshot our own Google pano and vision-check it from t=0."""
    if pano.get("source") == "mapillary":
        return None
    stem = f"{re.sub(r'[^a-zA-Z0-9-]', '_', str(p['id']))}-direct-{int(time.time())}"
    evidence, zoom = EVIDENCE_DIR / f"{stem}.png", EVIDENCE_DIR / f"{stem}-zoom.png"
    t0 = time.monotonic()
    ok = await _screenshot([pano["url"]], evidence)
    print(f"[timing] direct screenshot {p['id']} {time.monotonic() - t0:.1f}s ok={ok}", flush=True)
    if not ok:
        return None
    seen = await _in_pool(vision_check, evidence)
    if seen.get("failed"):
        return None
    hit = bool(seen["camera_visible"] and seen["box"] and seen["confidence"] >= MIN_CONFIDENCE)
    if not hit and _evidence.tier(seen) == "possible":
        near = await asyncio.to_thread(_evidence.possible_result, p["id"], seen, evidence, zoom,
                                       street_view_url=pano["url"], heading=pano["heading"])
        if near:
            return near
    zoomed = hit and await asyncio.to_thread(mark_camera, evidence, seen["box"], zoom)
    return {"type": "result", "premise_id": p["id"], "camera_visible": hit,
            "where": seen.get("what") or ("" if hit else "No camera seen in Street View"),
            "confidence": seen["confidence"], "evidence_url": f"/evidence/{evidence.name}",
            "evidence_zoom_url": f"/evidence/{zoom.name}" if zoomed else None,
            "street_view_url": pano["url"], "heading": pano["heading"]}


async def scan_final(p: dict, pano: dict, views: list[dict], port: int | None = None,
                     queue: asyncio.Queue | None = None) -> dict | None:
    """Final mode: AutoCua's walk, a direct vision check of our pano and the Mapillary check
    all start at t=0; first confident camera wins, else the best verdict by RACE_DEADLINE_S."""
    # the browser-free Mapillary check starts first: it is the quickest to a verdict
    mly = asyncio.ensure_future(_in_pool(mapillary.check_views, p, views, 2, True)) if views else None
    # a no-camera verdict prefers a real photo (Mapillary, our pano) over AutoCua's last frame
    tasks = ([mly] if mly else []) + [asyncio.ensure_future(direct_check(p, pano)),
                                      asyncio.ensure_future(scan_one(p, pano, port, queue))]
    return await first_verdict(tasks) or not_in_time_result(p)


def not_in_time_result(premise: dict) -> dict:
    """No check reached a verdict by the deadline: say so plainly, not "no camera"."""
    return {"type": "result", "premise_id": premise["id"], "camera_visible": False,
            "where": "Could not check in time", "confidence": 0.0, "evidence_url": None,
            "evidence_zoom_url": None}


_PRELOADED = False


def preload() -> None:
    """Import AutoCua, the Anthropic SDK and PIL's codecs once, on one thread, before any
    parallel run. On a cold server the Mapillary vision check spent ~258 s waiting on these
    first imports while three AutoCua runs started (the API call itself took 2 s)."""
    global _PRELOADED
    if _PRELOADED:
        return
    t0 = time.monotonic()
    try:
        import anthropic  # noqa: F401
        from PIL import Image

        Image.init()
        from AutoCua.agent_launcher import run_agent  # noqa: F401
    except Exception as e:  # noqa: BLE001 - the runs report their own import errors
        print(f"[witness] preload failed: {type(e).__name__}: {e}", flush=True)
    _PRELOADED = True
    print(f"[timing] preload {time.monotonic() - t0:.1f}s", flush=True)


async def warmup() -> bool:
    """Open headless Chrome on Google Maps once and press "Reject all" if the consent page shows."""
    await asyncio.to_thread(preload)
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


async def scan(crash: dict, premises: list[dict], limit: int = 8, parallel: int = 2,
               final: bool = False):
    """Yield contract events. Nearest premises first; `parallel` agents at once.
    `final`: race every check per premises (scan_final), one band-cropped vision call each."""
    _evidence.FINAL_MODE = final
    await asyncio.to_thread(preload)
    todo = sorted(premises, key=lambda p: p.get("distance_m", 0))[:limit]
    yield {"type": "start", "total": len(todo)}
    queue: asyncio.Queue = asyncio.Queue()
    slots: asyncio.Queue = asyncio.Queue()  # also caps concurrency at `parallel`
    for n in range(parallel):
        slots.put_nowait(n)

    async def _walk(i: int, p: dict, port: int):
        pano = await asyncio.to_thread(find_pano, p["lat"], p["lng"])
        pano, views = await mapillary_hook(p, pano)
        if not pano:
            await queue.put(no_imagery_result(p))
            return
        await queue.put({"type": "walking", "premise_id": p["id"], "lat": pano["lat"],
                         "lng": pano["lng"], "heading": round(pano["heading"]), "index": i + 1,
                         "total": len(todo), "name": p.get("name"), "step": "Opening Street View"})
        try:
            run = (scan_final(p, pano, views, port, queue) if final
                   else scan_with_mapillary(p, pano, views, port, queue))
            t0 = time.monotonic()
            res = await asyncio.wait_for(run, PREMISE_TIMEOUT_S)
            print(f"[timing] premise {p['id']} {time.monotonic() - t0:.1f}s "
                  f"source={(res or {}).get('source', 'google')} verdict={res is not None}", flush=True)
            if res is None:
                raise asyncio.TimeoutError
            await queue.put(res)
        except asyncio.TimeoutError:  # the walk always moves on
            await queue.put({"type": "result", "premise_id": p["id"], "camera_visible": False,
                             "where": "Took too long, skipped", "confidence": 0.0,
                             "evidence_url": None})
        except Exception as e:  # one bad premises must not stop the walk
            await queue.put({"type": "result", "premise_id": p["id"], "camera_visible": False,
                             "where": f"Could not check: {type(e).__name__}", "confidence": 0.0,
                             "evidence_url": None})

    async def worker(i: int, p: dict):
        slot = await slots.get()
        try:
            await _walk(i, p, BASE_PORT + slot)
        finally:
            late = RUNNING_AGENTS.pop(BASE_PORT + slot, None)
            if late is not None:  # never start a second agent on a Chrome port still in use
                try:
                    await asyncio.wait_for(asyncio.shield(late), 60)
                except BaseException:
                    pass
            slots.put_nowait(slot)

    tasks = [asyncio.create_task(worker(i, p)) for i, p in enumerate(todo)]
    finished, cameras = 0, 0
    while finished < len(todo):
        ev = await queue.get()
        if ev["type"] == "result":
            finished += 1
            cameras += 1 if ev["camera_visible"] else 0
        yield ev
    await asyncio.gather(*tasks)
    yield mark_unchecked({"type": "done", "cameras": cameras}, premises, [p["id"] for p in todo])


def mark_unchecked(done: dict, premises: list[dict], checked_ids) -> dict:
    """The done event names every premises the walk never reached (past the time budget),
    so the map can show it as "not checked" rather than "not checked yet"."""
    checked = set(checked_ids)
    return {**done, "unchecked": {p["id"]: {"checked": False} for p in premises if p["id"] not in checked}}
