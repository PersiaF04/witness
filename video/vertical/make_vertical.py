"""Make the 9:16 social cut from the rendered 16:9 film (letterboxed over a blurred copy).
Usage: python video/vertical/make_vertical.py FILM_16x9.mp4 OUT_9x16.mp4"""
import pathlib, subprocess, sys
from playwright.sync_api import sync_playwright
here = pathlib.Path(__file__).resolve().parent
src, out = sys.argv[1], sys.argv[2]
png = here / "overlay.png"
with sync_playwright() as pw:
    b = pw.chromium.launch(channel="chrome", headless=True)
    pg = b.new_page(viewport={"width": 1080, "height": 1920})
    pg.goto((here / "overlay.html").as_uri()); pg.wait_for_timeout(800)
    pg.screenshot(path=str(png), omit_background=True); b.close()
fc = ("[0:v]split[a][b];"
      "[a]scale=-2:1920,crop=1080:1920,boxblur=24:2,eq=brightness=-0.32:saturation=0.8[bg];"
      "[b]scale=1080:-2:flags=lanczos[fg];"
      "[bg][fg]overlay=0:656[v1];[v1][1:v]overlay=0:0,format=yuv420p[v]")
subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", src, "-i", str(png), "-filter_complex", fc,
                "-map", "[v]", "-map", "0:a", "-c:v", "libx264", "-preset", "slow", "-crf", "21", "-threads", "4",
                "-c:a", "copy", "-movflags", "+faststart", out], check=True)
