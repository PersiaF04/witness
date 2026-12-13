"""Evidence images a judge can read: a Claude vision check of the screenshot, then a magenta
ring around the camera and a 2x zoomed crop of it."""
from __future__ import annotations

import base64
import json
import os
import re
from pathlib import Path

MAGENTA = "#d6127e"
MODELS = ("claude-sonnet-5-5", "claude-sonnet-5")
PROMPT = """This is a Google Street View screenshot of a building. Is a security camera
(dome, bullet, PTZ or doorbell camera) clearly visible on the building? Answer ONLY with JSON:
{"camera_visible": true|false, "confidence": 0.0-1.0,
 "box": [x0, y0, x1, y1] pixel box around the camera in this image, or null,
 "what": "short plain words, e.g. dome camera above door"}"""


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


def vision_check(png: Path) -> dict:
    """Ask Claude whether a camera is visible. Never raises; failures read as 'not visible'."""
    try:
        import anthropic
        from PIL import Image

        if not _load_env_key():
            print("[witness] vision check skipped: no ANTHROPIC_API_KEY", flush=True)
            return parse_verdict("")
        size = Image.open(png).size
        client = anthropic.Anthropic()
        content = [
            {"type": "image", "source": {"type": "base64", "media_type": "image/png",
                                         "data": base64.b64encode(png.read_bytes()).decode()}},
            {"type": "text", "text": PROMPT},
        ]
        for model in MODELS:
            try:
                msg = client.messages.create(model=model, max_tokens=300,
                                             messages=[{"role": "user", "content": content}])
            except anthropic.NotFoundError:
                continue
            text = "".join(b.text for b in msg.content if getattr(b, "type", "") == "text")
            return parse_verdict(text, size)
        print("[witness] vision check failed: no model available", flush=True)
    except Exception as e:
        print(f"[witness] vision check failed: {type(e).__name__}: {e}", flush=True)
    return parse_verdict("")


def mark_camera(png: Path, box: list[int], zoom_path: Path) -> bool:
    """Draw a thick magenta rounded ring around `box` in place; save a 2x zoom crop."""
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
        ImageDraw.Draw(img).rounded_rectangle(ring, radius=pad, outline=MAGENTA, width=6)
        img.save(png)
        crop = img.crop(crop_box)
        crop.resize((crop.width * 2, crop.height * 2), Image.LANCZOS).save(zoom_path)
        return True
    except Exception as e:
        print(f"[witness] marking evidence failed: {type(e).__name__}: {e}", flush=True)
        return False
