"""Capture clean UI clips of Witness's recorded Atlanta run for the launch film.

Usage: python video/capture/capture.py OUTDIR
Needs the frontend served statically on http://127.0.0.1:8811/ (python -m http.server 8811 in frontend/).
'?demo' keeps the page offline: the sample crash replays its recorded run (no API calls, no spend).
Frames come from Chrome's screencast at 2x scale; build_clips.py turns them into 30 fps MP4s.
"""
import base64, json, pathlib, sys, time
from playwright.sync_api import sync_playwright

out = pathlib.Path(sys.argv[1]); out.mkdir(parents=True, exist_ok=True)
URL = "http://127.0.0.1:8811/?demo"
GL = ["--use-angle=d3d11", "--enable-gpu", "--ignore-gpu-blocklist"]
VW = {"width": 1440, "height": 810}

# A visible cursor: headless screencasts don't draw one.
CURSOR = """(() => {
  const c = document.createElement('div'); c.id = '__cur';
  c.innerHTML = '<svg width="34" height="44" viewBox="0 0 17 22"><path d="M1 1 L1 17 L5 13 L8 20 L11 19 L8 12 L14 12 Z" fill="#fff" stroke="#111" stroke-width="1.3" stroke-linejoin="round"/></svg>';
  Object.assign(c.style, {position:'fixed', left:'-60px', top:'-60px', zIndex: 2147483647, pointerEvents:'none', transition:'transform .12s', filter:'drop-shadow(0 2px 3px rgba(0,0,0,.5))'});
  document.documentElement.appendChild(c);
  addEventListener('mousemove', e => { c.style.left = e.clientX + 'px'; c.style.top = e.clientY + 'px'; }, true);
  addEventListener('mousedown', () => { c.style.transform = 'scale(.82)'; }, true);
  addEventListener('mouseup', () => { c.style.transform = ''; }, true);
})()"""

frames, marks = [], {}
with sync_playwright() as pw:
    b = pw.chromium.launch(channel="chrome", headless=True, args=GL)
    ctx = b.new_context(viewport=VW, device_scale_factor=2)
    pg = ctx.new_page()
    # warm-up run so map tiles and 3D buildings are cached
    pg.goto(URL); pg.wait_for_timeout(2500)
    pg.click("#presets .chip >> nth=2"); pg.wait_for_selector("[data-letter]", timeout=120000)
    pg.goto(URL); pg.wait_for_timeout(3500)
    pg.evaluate(CURSOR)
    pg.mouse.move(1500, 900)

    cdp = ctx.new_cdp_session(pg)
    t0 = [None]
    def on_frame(p):
        ts = p["metadata"]["timestamp"]
        if t0[0] is None: t0[0] = ts
        i = len(frames)
        (out / f"f{i:05d}.jpg").write_bytes(base64.b64decode(p["data"]))
        frames.append(ts - t0[0])
        cdp.send("Page.screencastFrameAck", {"sessionId": p["sessionId"]})
    cdp.on("Page.screencastFrame", on_frame)
    cdp.send("Page.startScreencast", {"format": "jpeg", "quality": 92, "maxWidth": 2880, "maxHeight": 1620, "everyNthFrame": 1})
    wall0 = time.monotonic()
    def m(k): marks[k] = round(time.monotonic() - wall0, 2); print(k, marks[k], flush=True)
    def glide(sel, steps=28):
        box = pg.locator(sel).first.bounding_box()
        x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
        pg.mouse.move(x, y, steps=steps); return x, y

    pg.wait_for_timeout(1200)
    m("idle")
    glide("#presets .chip >> nth=2", 34); pg.wait_for_timeout(350)
    m("click"); pg.mouse.down(); pg.mouse.up(); pg.locator("#presets .chip >> nth=2").click()
    pg.mouse.move(1500, 860, steps=20)
    pg.wait_for_function("document.getElementById('status').textContent.includes('Looking at')", timeout=60000); m("walk")
    pg.wait_for_selector("[data-letter]", timeout=120000); m("done")
    pg.wait_for_timeout(2500)
    m("zoom"); glide("[data-zoom] >> nth=0"); pg.wait_for_timeout(300)
    pg.locator("[data-zoom] >> nth=0").click(); pg.wait_for_timeout(3200)
    pg.keyboard.press("Escape"); pg.wait_for_timeout(800)
    m("review"); glide("[data-letter]"); pg.wait_for_timeout(300)
    pg.locator("[data-letter]").click(); pg.wait_for_timeout(2600)
    m("scroll")
    pg.evaluate("() => { const t = document.querySelector('#ld-text'); if (t) t.scrollTo({top: t.scrollHeight, behavior: 'smooth'}); }")
    pg.wait_for_timeout(3000)
    m("approve"); glide("[data-ld=approve]"); pg.wait_for_timeout(500)
    pg.locator("[data-ld=approve]").click(); pg.wait_for_timeout(3000)
    m("end")
    cdp.send("Page.stopScreencast"); pg.wait_for_timeout(300)
    b.close()
# screencast timestamps and wall marks share an origin within ~0.1 s
(out / "frames.json").write_text(json.dumps({"t": frames, "marks": marks}))
print(len(frames), "frames", marks)
