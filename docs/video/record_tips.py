"""Record the Tips for this area card (the long list is hidden for this shot so the open card fits on screen) into OUTDIR/tips.webm."""
import json, pathlib, sys, time
from playwright.sync_api import sync_playwright
out = pathlib.Path(sys.argv[1]); VW = {"width": 1440, "height": 900}
GL = ["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"]
with sync_playwright() as pw:
    b = pw.chromium.launch(channel="chrome", headless=True, args=GL)
    ctx = b.new_context(viewport=VW, record_video_dir=str(out), record_video_size=VW)
    t0 = time.monotonic(); pg = ctx.new_page()
    pg.goto("http://127.0.0.1:8787/"); pg.wait_for_timeout(2000); pg.click("#presets .chip >> nth=0")
    pg.wait_for_selector("[data-letter]", timeout=240000); pg.wait_for_timeout(1500)
    pg.locator("text=/Everyone nearby/i").first.click(); pg.wait_for_timeout(800)
    pg.evaluate("""() => { const l = document.getElementById('list'); if (l) l.style.display = 'none';
      const s = [...document.querySelectorAll('summary')].find(e => /Tips for this area/i.test(e.textContent));
      if (s) { s.closest('details').open = true; s.scrollIntoView({block: 'start'}); } }""")
    t = round(time.monotonic() - t0, 2); pg.wait_for_timeout(9000)
    v = pg.video; ctx.close(); pathlib.Path(v.path()).replace(out / "tips.webm"); b.close()
(out / "marks_tips.json").write_text(json.dumps({"tips": t})); print(t)
