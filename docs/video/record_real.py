"""Record the real Austin replay (crash #1) and the hook card for the demo video.

Usage: python record_real.py OUTDIR   (app on http://127.0.0.1:8787/)
Selectors are polled with fallbacks, because the UI may move under us.
"""
import json, pathlib, sys, time
from playwright.sync_api import sync_playwright
out = pathlib.Path(sys.argv[1]); out.mkdir(parents=True, exist_ok=True)
here = pathlib.Path(__file__).resolve().parent
VW = {"width": 1440, "height": 900}
GL = ["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"]
mark = {}

def first(pg, cands, timeout=4000):
    """Return the first visible locator among candidates (CSS or text=...), or None."""
    end = time.monotonic() + timeout / 1000
    while time.monotonic() < end:
        for c in cands:
            loc = pg.locator(c).first
            try:
                if loc.count() and loc.is_visible(): return loc
            except Exception: pass
        pg.wait_for_timeout(200)
    print("not found:", cands, flush=True); return None

def tap(pg, cands, timeout=4000):
    loc = first(pg, cands, timeout)
    if loc:
        try: loc.evaluate("e => { e.scrollIntoView({block: 'center'}); e.click(); }"); return True
        except Exception as e: print("click failed", cands, e, flush=True)
    return False

with sync_playwright() as pw:
    b = pw.chromium.launch(channel="chrome", headless=True, args=GL)
    # hook card
    c = b.new_context(viewport=VW, record_video_dir=str(out), record_video_size=VW)
    t0 = time.monotonic(); q = c.new_page(); q.goto((here / "card.html").as_uri() + "?k=hook")
    q.wait_for_selector("#t i"); q.wait_for_timeout(5000)
    v = q.video; c.close(); pathlib.Path(v.path()).replace(out / "hook.webm")

    ctx = b.new_context(viewport=VW, record_video_dir=str(out), record_video_size=VW, accept_downloads=True)
    t0 = time.monotonic(); pg = ctx.new_page()
    def m(k, off=0.0): mark[k] = round(time.monotonic() - t0 + off, 2); print(k, mark[k], flush=True)
    pg.goto("http://127.0.0.1:8787/"); pg.wait_for_timeout(3000)
    m("click"); pg.click("#presets .chip >> nth=0"); m("map", 2.0)
    pg.wait_for_function("document.getElementById('status').textContent.includes('Looking at')", timeout=60000); m("walk", 4.0)
    pg.wait_for_function("/Approve|No clear|letter/.test(document.getElementById('status').textContent) && !document.getElementById('status').textContent.includes('Looking at')", timeout=180000)
    m("done"); pg.wait_for_timeout(1500)
    # Everyone nearby (new tab), else the old toggle
    m("nearby")
    tap(pg, ["role=tab[name=/Everyone nearby/i]", "text=/Everyone nearby/i", "#biztoggle"])
    pg.wait_for_timeout(1200)
    own = first(pg, ["text=/Owner of record/i"], 3000)
    if own: own.evaluate("e => e.scrollIntoView({block: 'center', behavior: 'smooth'})")
    pg.wait_for_timeout(2500)
    try:
        with pg.expect_download(timeout=8000): tap(pg, ["text=/Download lists/i"], 2000)
    except Exception as e: print("csv", e, flush=True)
    pg.wait_for_timeout(1500)
    # Tips for this area
    tip = first(pg, ["text=/Tips for this area/i", "text=/cars a day|cars\\/day/i"], 3000)
    m("tips")
    if tip: tip.evaluate("e => { e.scrollIntoView({block: 'center', behavior: 'smooth'}); const d = e.closest('details'); if (d) d.open = true; else e.click(); }")
    pg.wait_for_timeout(6000)
    # Back to cameras, open Madewell, letter drawer, cc, approve
    tap(pg, ["role=tab[name=/Cameras seen/i]", "text=/Cameras seen/i"], 2000)
    pg.wait_for_timeout(800)
    m("letter")
    if not tap(pg, [".card:has-text('Madewell') >> text=/Review letter/i", ".card:has-text('Madewell') h3", "text=Madewell"], 4000): print("no Madewell card", flush=True)
    pg.wait_for_timeout(2500)
    pg.evaluate("() => { const t = document.querySelector('#ld-text, #lettertext, .letter textarea, textarea'); if (t) t.scrollTo({top: t.scrollHeight, behavior: 'smooth'}); }")
    pg.wait_for_timeout(2500)
    ap = first(pg, ["[data-ld=approve]", "#approve", "role=button[name=/^Approve letter/i]"], 3000)
    if ap: ap.hover(); pg.wait_for_timeout(1500); ap.click()
    pg.wait_for_timeout(3000); m("end")
    v = pg.video; ctx.close(); pathlib.Path(v.path()).replace(out / "real.webm"); b.close()
(out / "marks_real.json").write_text(json.dumps(mark))
print(json.dumps(mark))
