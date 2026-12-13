"""Evidence images a judge can read: a Claude vision check of the screenshot, then a magenta
ring around the camera and a 2x zoomed crop of it."""
from __future__ import annotations

import base64
import json
import os
import re
import time
from pathlib import Path

MAGENTA = "#d6127e"
AMBER = "#f0a020"  # "possible camera": a near miss a human should look at
CONFIRM_MIN, POSSIBLE_MIN = 0.7, 0.35
# Haiku 5.5 first: the vision call sat at ~96 s on Sonnet during a slow-API dry run.
MODELS = ("claude-haiku-5-5", "claude-sonnet-5-5")
MAX_WIDTH, JPEG_QUALITY = 1280, 80
API_TIMEOUT_S, API_RETRIES = 25.0, 1
FINAL_API_TIMEOUT_S = 20.0  # final mode: one try, capped, so a slow call cannot stall the race
FINAL_MODE = False  # set by scan.scan(final=True): no tiling, whole building band only
PROMPT = """This is a Google Street View screenshot of a building. Is a security camera
(dome, bullet, PTZ or doorbell camera) clearly visible on the building? Answer ONLY with JSON:
{"camera_visible": true|false, "confidence": 0.0-1.0,
 "box": [x0, y0, x1, y1] pixel box around the camera in this image, or null,
 "what": "short plain words, e.g. dome camera above door"}
confidence is how likely it is that the thing in the box is a camera. If something might be a
camera but you are unsure, still give its box with a low confidence (e.g. 0.4)."""


def _load_env_key() -> str | None:
    """ANTHROPIC_API_KEY from the environment or the nearest .env above this file."""
    if os.environ.get("ANTHROPIC_API_KEY"):
        return os.environ["ANTHROPIC_API_KEY"]
    for d in Path(__file__).resolve().parents:
        env = d / ".env"
        if env.is_file():
            for line in env.read_text(encoding="utf-8", errors="ignore").splitlines():
                k, _, v = line.partition("=")
                if k.strip() == "ANTHROPIC_API_KEY" and v.strip():
                    os.environ["ANTHROPIC_API_KEY"] = v.strip().strip('"').strip("'")
                    return os.environ["ANTHROPIC_API_KEY"]
    return None


def parse_verdict(text: str, size: tuple[int, int] | None = None) -> dict:
    """Pull the JSON verdict out of the model's reply; clamp the box to the image."""
    out = {"camera_visible": False, "confidence": 0.0, "box": None, "what": ""}
    m = re.search(r"\{.*\}", text or "", re.S)
    if not m:
        return out
    try:
        data = json.loads(m.group(0))
    except json.JSONDecodeError:
        return out
    out["camera_visible"] = bool(data.get("camera_visible"))
    try:
        out["confidence"] = max(0.0, min(1.0, float(data.get("confidence") or 0)))
    except (TypeError, ValueError):
        pass
    out["what"] = str(data.get("what") or "")
    box = data.get("box")
    if isinstance(box, (list, tuple)) and len(box) == 4:
        try:
            x0, y0, x1, y1 = (float(v) for v in box)
            x0, x1 = sorted((x0, x1))
            y0, y1 = sorted((y0, y1))
            if size:
                w, h = size
                x0, x1 = max(0, x0), min(w, x1)
                y0, y1 = max(0, y0), min(h, y1)
            if x1 - x0 >= 2 and y1 - y0 >= 2:
                out["box"] = [int(x0), int(y0), int(x1), int(y1)]
        except (TypeError, ValueError):
            pass
    return out


def prepare_image(png: Path, band: bool = False):
    """JPEG bytes (max MAX_WIDTH wide, q80) plus a function mapping a box in those pixels back
    to the original image. `band` crops to the building band (no sky, no road)."""
    import io
    from PIL import Image

    with Image.open(png) as im:
        img = im.convert("RGB")
    w, h = img.size
    y0 = int(h * BAND_TOP) if band else 0
    if band:
        img = img.crop((0, y0, w, int(h * BAND_BOTTOM)))
    scale = min(1.0, MAX_WIDTH / img.width)
    if scale < 1.0:
        img = img.resize((int(img.width * scale), max(1, int(img.height * scale))), Image.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=JPEG_QUALITY)

    def back(box):
        if not box:
            return box
        x0, by0, x1, by1 = box
        return [int(x0 / scale), int(by0 / scale + y0), int(x1 / scale), int(by1 / scale + y0)]

    return buf.getvalue(), img.size, back


def vision_check(png: Path, prompt: str = PROMPT, band: bool | None = None) -> dict:
    """Ask Claude whether a camera is visible. Never raises; failures read as 'not visible'."""
    try:
        import anthropic

        if not _load_env_key():
            print("[witness] vision check skipped: no ANTHROPIC_API_KEY", flush=True)
            return parse_verdict("")
        data, size, back = prepare_image(png, FINAL_MODE if band is None else band)
        client = (anthropic.Anthropic(timeout=FINAL_API_TIMEOUT_S, max_retries=0) if FINAL_MODE
                  else anthropic.Anthropic(timeout=API_TIMEOUT_S, max_retries=API_RETRIES))
        content = [
            {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                         "data": base64.b64encode(data).decode()}},
            {"type": "text", "text": prompt},
        ]
        for model in MODELS:
            try:
                t0 = time.monotonic()
                msg = client.messages.create(model=model, max_tokens=300,
                                             messages=[{"role": "user", "content": content}])
            except anthropic.NotFoundError:
                continue
            print(f"[timing] vision api {model} {time.monotonic() - t0:.1f}s", flush=True)
            text = "".join(b.text for b in msg.content if getattr(b, "type", "") == "text")
            v = parse_verdict(text, size)
            return {**v, "box": back(v["box"])}
        print("[witness] vision check failed: no model available", flush=True)
    except Exception as e:
        print(f"[witness] vision check failed: {type(e).__name__}: {e}", flush=True)
    return {**parse_verdict(""), "failed": True}


def tier(v: dict) -> str | None:
    """'camera' (box and >= CONFIRM_MIN, camera_visible), 'possible' (box and
    POSSIBLE_MIN <= confidence < CONFIRM_MIN) or None."""
    conf = float(v.get("confidence") or 0)
    if not v.get("box"):
        return None
    if v.get("camera_visible") and conf >= CONFIRM_MIN:
        return "camera"
    return "possible" if POSSIBLE_MIN <= conf < CONFIRM_MIN else None


def possible_result(premise_id, seen: dict, png: Path, zoom: Path, **extra) -> dict | None:
    """A 'possible camera' result: amber ring + zoom, camera_visible False. None if not a near miss."""
    if tier(seen) != "possible" or not mark_camera(png, seen["box"], zoom, AMBER):
        return None
    return {"type": "result", "premise_id": premise_id, "camera_visible": False, "possible": True,
            "where": seen.get("what") or "something camera-like", "confidence": seen["confidence"],
            "evidence_url": f"/evidence/{png.name}", "evidence_zoom_url": f"/evidence/{zoom.name}",
            **extra}


def mark_camera(png: Path, box: list[int], zoom_path: Path, color: str = MAGENTA) -> bool:
    """Draw a thick rounded ring (magenta; amber for a possible camera) around `box` in place;
    save a 2x zoom crop."""
    try:
        from PIL import Image, ImageDraw

        img = Image.open(png).convert("RGB")
        w, h = img.size
        x0, y0, x1, y1 = box
        pad = max(10, (x1 - x0) // 3, (y1 - y0) // 3)
        ring = [max(0, x0 - pad), max(0, y0 - pad), min(w - 1, x1 + pad), min(h - 1, y1 + pad)]
        # The zoom is cut after ringing, so the ring shows in it too.
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        half_w = max(80, (x1 - x0) * 2)
        half_h = max(60, (y1 - y0) * 2)
        crop_box = (int(max(0, cx - half_w)), int(max(0, cy - half_h)),
                    int(min(w, cx + half_w)), int(min(h, cy + half_h)))
        ImageDraw.Draw(img).rounded_rectangle(ring, radius=pad, outline=color, width=6)
        img.save(png)
        crop = img.crop(crop_box)
        crop.resize((crop.width * 2, crop.height * 2), Image.LANCZOS).save(zoom_path)
        return True
    except Exception as e:
        print(f"[witness] marking evidence failed: {type(e).__name__}: {e}", flush=True)
        return False


# Cameras are tiny in 2048px street photos: if the whole-image check misses, look again tile by
# tile over the building band (no road at the bottom, no sky at the top), each tile upscaled.
TILE_COLS, TILE_ROWS, TILE_OVERLAP = 3, 2, 0.15
BAND_TOP, BAND_BOTTOM = 0.15, 0.65  # fractions of image height
TILE_WIDTH = 1280
TILE_PROMPT = PROMPT.replace("Google Street View screenshot of a building",
                             "zoomed-in crop of a street photo of a building") + """
Only a CCTV housing (dome or bullet camera) or a doorbell camera mounted on the building
facade counts. Lamps, lights, signs, speakers, alarms, sensors and smoke detectors do NOT."""


def tile_boxes(size: tuple[int, int], cols: int = TILE_COLS, rows: int = TILE_ROWS,
               overlap: float = TILE_OVERLAP) -> list[tuple[int, int, int, int]]:
    """Overlapping (x0, y0, x1, y1) tiles covering the building band of an image."""
    w, h = size
    top, bottom = int(h * BAND_TOP), int(h * BAND_BOTTOM)
    band_h = bottom - top
    tw = w / (cols - (cols - 1) * overlap)
    th = band_h / (rows - (rows - 1) * overlap)
    out = []
    for r in range(rows):
        for c in range(cols):
            x0 = c * tw * (1 - overlap)
            y0 = top + r * th * (1 - overlap)
            out.append((int(x0), int(y0), min(w, int(round(x0 + tw))), min(bottom, int(round(y0 + th)))))
    return out


def remap_box(box: list[int], tile: tuple[int, int, int, int], scale: float) -> list[int]:
    """A box in an upscaled tile's pixels -> full-image pixels."""
    tx0, ty0 = tile[0], tile[1]
    return [int(round(tx0 + box[0] / scale)), int(round(ty0 + box[1] / scale)),
            int(round(tx0 + box[2] / scale)), int(round(ty0 + box[3] / scale))]


def _accepted(v: dict, min_conf: float = 0.7) -> bool:
    return bool(v.get("camera_visible") and v.get("box") and v.get("confidence", 0) >= min_conf)


def vision_check_tiled(png: Path, check=None, tile_check=None, max_workers: int = 3) -> dict:
    """Whole-image check first; if it finds no camera, check each building-band tile
    (upscaled, max_workers at once) and return the best hit with its box in full-image pixels."""
    check = check or vision_check
    tile_check = tile_check or (lambda p: check(p, TILE_PROMPT))
    whole = check(png)
    if _accepted(whole) or FINAL_MODE:  # final mode: one band-cropped call, no tiles
        return whole
    try:
        import tempfile
        from concurrent.futures import ThreadPoolExecutor
        from PIL import Image

        img = Image.open(png).convert("RGB")
        tiles = tile_boxes(img.size)
        tmp = Path(tempfile.mkdtemp(prefix="witness-tiles-"))
        jobs = []
        for i, t in enumerate(tiles):
            crop = img.crop(t)
            scale = TILE_WIDTH / crop.width
            crop = crop.resize((TILE_WIDTH, round(crop.height * scale)), Image.LANCZOS)
            p = tmp / f"tile-{i}.png"
            crop.save(p)
            jobs.append((p, t, scale))
        with ThreadPoolExecutor(max_workers=max_workers) as pool:
            verdicts = list(pool.map(lambda j: tile_check(j[0]), jobs))
        hits = [(v, t, s) for v, (_, t, s) in zip(verdicts, jobs) if _accepted(v)]
        for p, _, _ in jobs:
            p.unlink(missing_ok=True)
        tmp.rmdir()
        if not hits:  # keep the best near miss for the "possible camera" tier
            near = [(v, t, s) for v, (_, t, s) in zip(verdicts, jobs) if tier(v) == "possible"]
            best = max(near, key=lambda h: h[0]["confidence"]) if near else None
            if not best or tier(whole) == "camera" or (
                    tier(whole) and whole["confidence"] >= best[0]["confidence"]):
                return whole
            v, t, s = best
            return {**v, "box": remap_box(v["box"], t, s), "tile": list(t)}
        v, t, s = max(hits, key=lambda h: h[0]["confidence"])
        return {**v, "box": remap_box(v["box"], t, s), "tile": list(t)}
    except Exception as e:
        print(f"[witness] tiled vision check failed: {type(e).__name__}: {e}", flush=True)
        return whole
