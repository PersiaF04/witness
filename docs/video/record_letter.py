"""Record only the letter part of the real Austin replay into OUTDIR/letter.webm (marks in marks_letter.json)."""
import json, pathlib, sys, time
from playwright.sync_api import sync_playwright
out = pathlib.Path(sys.argv[1]); VW = {"width": 1440, "height": 900}
GL = ["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"]
with sync_playwright() as pw:
    b = pw.chromium.launch(channel="chrome", headless=True, args=GL)
    ctx = b.new_context(viewport=VW, record_video_dir=str(out), record_video_size=VW)
    t0 = time.monotonic(); pg = ctx.new_page(); mark = {}
    pg.goto("http://127.0.0.1:8787/"); pg.wait_for_timeout(2000); pg.click("#presets .chip >> nth=0")
    pg.wait_for_selector("[data-review]", timeout=180000)
    pg.wait_for_function("!document.getElementById('status').textContent.includes('Looking at')", timeout=120000)
    pg.wait_for_timeout(1500)
    mark["letter"] = round(time.monotonic() - t0, 2)
    pg.locator("[data-review]").first.evaluate("e => { e.scrollIntoView({block: 'center'}); e.click(); }")
    pg.wait_for_timeout(3000)
    pg.evaluate("() => { const t = document.querySelector('#ld-text'); if (t) t.scrollTo({top: t.scrollHeight, behavior: 'smooth'}); }")
    pg.wait_for_timeout(3000)
    ap = pg.locator("[data-ld=approve]").first
    if ap.count(): ap.hover(); pg.wait_for_timeout(1200); ap.click()
    else: print("no approve")
    pg.wait_for_timeout(3000); mark["end"] = round(time.monotonic() - t0, 2)
    v = pg.video; ctx.close(); pathlib.Path(v.path()).replace(out / "letter.webm"); b.close()
(out / "marks_letter.json").write_text(json.dumps(mark)); print(mark)
