"""Record Witness's practice run for the demo video.

Usage: python record.py OUTDIR   (app must be running on http://127.0.0.1:8787/)
Writes OUTDIR/app.webm, OUTDIR/{title,problem,end}.png and OUTDIR/marks.json
(seconds from video start for each scene boundary).
"""
import json, pathlib, sys, time
from playwright.sync_api import sync_playwright

out = pathlib.Path(sys.argv[1]); out.mkdir(parents=True, exist_ok=True)
here = pathlib.Path(__file__).resolve().parent
VW = {"width": 1440, "height": 900}

with sync_playwright() as pw:
    b = pw.chromium.launch(channel="chrome", headless=True, args=["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"])
    pg = b.new_page(viewport=VW)
    for k in ("title", "problem", "end"):
        pg.goto((here / "card.html").as_uri() + "?k=" + k)
        pg.wait_for_timeout(1200)
        pg.screenshot(path=str(out / f"{k}.png"))
    pg.close()
    for k, secs in (("hook", 5.5), ("close", 8)):
        c = b.new_context(viewport=VW, record_video_dir=str(out), record_video_size=VW)
        q = c.new_page(); q.goto((here / "card.html").as_uri() + "?k=" + k); q.wait_for_timeout(int(secs * 1000))
        v = q.video; c.close(); pathlib.Path(v.path()).replace(out / ("end.webm" if k == "close" else "hook.webm"))

    ctx = b.new_context(viewport=VW, record_video_dir=str(out), record_video_size=VW)
    t0 = time.monotonic()
    pg = ctx.new_page()
    mark = {}
    def m(name): mark[name] = round(time.monotonic() - t0, 2)
    pg.goto("http://127.0.0.1:8787/?demo")
    pg.wait_for_timeout(4000)
    m("s3")
    pg.click("#addr", click_count=3)
    pg.keyboard.type("South Congress Ave, Austin", delay=80)
    pg.wait_for_timeout(400)
    pg.click("#go")
    pg.wait_for_function("document.getElementById('status').textContent.includes('Looking at')", timeout=20000)
    m("walk")
    pg.wait_for_function("document.getElementById('status').textContent.includes('Approve')", timeout=60000)
    m("done")
    pg.wait_for_timeout(1800)
    m("s5")
    pg.click(".card [data-zoom]")
    pg.wait_for_timeout(3000)
    pg.keyboard.press("Escape")
    pg.wait_for_timeout(600)
    pg.click(".card .cbody h3")
    pg.wait_for_timeout(1500)
    pg.hover("#approve"); pg.wait_for_timeout(5000)
    pg.click("#approve")
    pg.wait_for_timeout(3500)
    m("end")
    vid = pg.video
    ctx.close()
    pathlib.Path(vid.path()).replace(out / "app.webm")
    b.close()
(out / "marks.json").write_text(json.dumps(mark))
print(json.dumps(mark))
