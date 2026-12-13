"""Record the real Austin replay (crash #1) for the demo video. Usage: python record_real.py OUTDIR"""
import json, pathlib, sys, time
from playwright.sync_api import sync_playwright
out = pathlib.Path(sys.argv[1]); out.mkdir(parents=True, exist_ok=True)
VW = {"width": 1440, "height": 900}
GL = ["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"]
with sync_playwright() as pw:
    b = pw.chromium.launch(channel="chrome", headless=True, args=GL)
    ctx = b.new_context(viewport=VW, record_video_dir=str(out), record_video_size=VW, accept_downloads=True)
    t0 = time.monotonic(); pg = ctx.new_page(); mark = {}
    def m(k): mark[k] = round(time.monotonic() - t0, 2); print(k, mark[k], flush=True)
    pg.goto("http://127.0.0.1:8787/"); pg.wait_for_timeout(3000)
    m("click"); pg.click("#presets .chip >> nth=0")
    pg.wait_for_function("document.getElementById('status').textContent.includes('Looking at')", timeout=60000); m("walk")
    pg.wait_for_function("/Approve|No clear|letter/.test(document.getElementById('status').textContent) && !document.getElementById('status').textContent.includes('Looking at')", timeout=180000); m("done")
    pg.wait_for_timeout(1500)
    m("list"); pg.click("#biztoggle"); pg.wait_for_timeout(1500)
    pg.mouse.move(1100, 500); 
    for _ in range(6): pg.mouse.wheel(0, 250); pg.wait_for_timeout(500)
    pg.wait_for_timeout(800)
    try:
        with pg.expect_download(timeout=5000): pg.get_by_text("Download lists (CSV)").click()
    except Exception as e: print("csv", e)
    pg.wait_for_timeout(2000)
    pg.click("#biztoggle"); pg.wait_for_timeout(800)
    for _ in range(8): pg.mouse.wheel(0, -400)
    pg.wait_for_timeout(1000)
    m("cam"); pg.locator(".card", has_text="Madewell").first.locator("h3").click(); pg.wait_for_timeout(2500)
    m("letter"); pg.hover("#approve"); pg.wait_for_timeout(3000); pg.click("#approve"); pg.wait_for_timeout(3000)
    m("end"); v = pg.video; ctx.close(); pathlib.Path(v.path()).replace(out / "real.webm"); b.close()
(out / "marks_real.json").write_text(json.dumps(mark))
