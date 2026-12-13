"""Mapillary street-level imagery: a second source for List 2 that needs only a free token.

Google's nearest pano is often a user photosphere (a shop interior); Mapillary images are
street-level photos with a known camera position and compass heading, so we can keep only
the ones that point at the premises. The evidence path needs no browser: download the image,
run the same Claude vision check, ring the camera.
"""
from __future__ import annotations

import io
import math
import os
import re
import time
from pathlib import Path

import httpx

try:
    from .evidence import mark_camera, possible_result, vision_check_tiled
    from .panos import bearing
except ImportError:  # run as a script from backend/
    from evidence import mark_camera, possible_result, vision_check_tiled
    from panos import bearing

GRAPH = "https://graph.mapillary.com/images"
FIELDS = "id,thumb_1024_url,thumb_2048_url,computed_compass_angle,compass_angle,geometry,captured_at,is_pano"
MAX_ANGLE = 35.0
MIN_CONFIDENCE = 0.7
DOWNLOAD_TIMEOUT_S = 10.0  # a stalled image download must not eat the premises' budget
EVIDENCE_DIR = Path(__file__).resolve().parent.parent / "evidence"


def load_token() -> str | None:
    """MAPILLARY_TOKEN from the environment or the nearest .env above this file. Never printed."""
    if os.environ.get("MAPILLARY_TOKEN"):
        return os.environ["MAPILLARY_TOKEN"]
    for d in Path(__file__).resolve().parents:
        env = d / ".env"
        if env.is_file():
            for line in env.read_text(encoding="utf-8", errors="ignore").splitlines():
                k, _, v = line.partition("=")
                if k.strip() == "MAPILLARY_TOKEN" and v.strip():
                    os.environ["MAPILLARY_TOKEN"] = v.strip().strip('"').strip("'")
                    return os.environ["MAPILLARY_TOKEN"]
    return None


def bbox(lat: float, lng: float, radius_m: float) -> tuple[float, float, float, float]:
    """(west, south, east, north) of a box radius_m around the point."""
    dlat = radius_m / 111_320.0
    dlng = radius_m / (111_320.0 * max(0.01, math.cos(math.radians(lat))))
    return (lng - dlng, lat - dlat, lng + dlng, lat + dlat)


def distance_m(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = (math.sin((p2 - p1) / 2) ** 2
         + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lng2 - lng1) / 2) ** 2)
    return 2 * 6_371_000 * math.asin(math.sqrt(a))


def angle_diff(a: float, b: float) -> float:
    return abs((a - b + 180) % 360 - 180)


def score(angle_err: float, dist: float, captured_at_ms: float | None, now: float | None = None) -> float:
    """Lower is better: angle error, distance outside 8-30 m, and age each add a penalty."""
    s = angle_err / MAX_ANGLE
    if dist < 8:
        s += (8 - dist) / 8
    elif dist > 30:
        s += (dist - 30) / 10
    if captured_at_ms:
        years = max(0.0, ((now or time.time()) - captured_at_ms / 1000) / (365.25 * 86400))
        s += min(years, 10) * 0.1
    else:
        s += 1.0
    return s


def pick_views(images: list[dict], lat: float, lng: float, max_n: int = 3,
               now: float | None = None) -> list[dict]:
    """Keep images that face the premises (panos always), best scored first."""
    out = []
    for im in images:
        try:
            ilng, ilat = (float(v) for v in im["geometry"]["coordinates"][:2])
        except (KeyError, TypeError, ValueError):
            continue
        url = im.get("thumb_1024_url") or im.get("thumb_2048_url")  # 1024 px: quicker, enough
        if not url or not im.get("id"):
            continue
        to_premise = bearing(ilat, ilng, lat, lng)
        cam = im.get("computed_compass_angle")
        if cam is None:
            cam = im.get("compass_angle")
        if im.get("is_pano"):
            err, heading = MAX_ANGLE / 2, to_premise  # can face anywhere; a flat photo is clearer
        elif cam is None:
            continue
        else:
            err, heading = angle_diff(float(cam), to_premise), float(cam)
            if err > MAX_ANGLE:
                continue
        dist = distance_m(ilat, ilng, lat, lng)
        out.append((score(err, dist, im.get("captured_at"), now), {
            "id": str(im["id"]), "url": url, "lat": ilat, "lng": ilng,
            "heading": round(heading, 1), "captured_at": im.get("captured_at"),
            "is_pano": bool(im.get("is_pano")), "distance_m": round(dist, 1),
            "viewer": viewer_url(im["id"], ilat, ilng)}))
    out.sort(key=lambda t: t[0])
    return [v for _, v in out[:max_n]]


def viewer_url(image_id, lat: float, lng: float) -> str:
    """The Mapillary app opened on the photo itself (focus=photo), not the zoomed-out world map."""
    return (f"https://www.mapillary.com/app/?lat={lat}&lng={lng}&z=17"
            f"&pKey={image_id}&focus=photo")


def find_views(lat: float, lng: float, radius_m: float = 40, max_n: int = 3,
               client: httpx.Client | None = None) -> list[dict]:
    """Best Mapillary images of the premises; [] without a token or on any failure."""
    token = load_token()
    if not token:
        return []
    params = {"access_token": token, "fields": FIELDS, "limit": 50,
              "bbox": ",".join(f"{v:.6f}" for v in bbox(lat, lng, radius_m))}
    t0 = time.monotonic()
    try:
        if client is None:
            with httpx.Client(timeout=10) as c:
                r = c.get(GRAPH, params=params)
        else:
            r = client.get(GRAPH, params=params)
        r.raise_for_status()
        images = r.json().get("data") or []
    except Exception as e:  # never echo the request URL: it holds the token
        print(f"[witness] mapillary lookup failed: {type(e).__name__}", flush=True)
        return []
    views = pick_views(images, lat, lng, max_n)
    print(f"[timing] mly find_views {time.monotonic() - t0:.1f}s ({len(views)} views)", flush=True)
    return views


def viewer_pano(view: dict) -> dict:
    """A pano-shaped dict so AutoCua can walk the Mapillary viewer when Google has no pano."""
    return {"pano_id": None, "lat": view["lat"], "lng": view["lng"], "heading": view["heading"],
            "url": view["viewer"], "source": "mapillary"}


def download(url: str, limit_s: float = DOWNLOAD_TIMEOUT_S) -> bytes:
    """GET with a cap on the whole transfer: httpx's timeout is per read, and a CDN trickling
    bytes once held a download for 50 s."""
    end, chunks = time.monotonic() + limit_s, []
    with httpx.stream("GET", url, timeout=limit_s, follow_redirects=True) as r:
        r.raise_for_status()
        for chunk in r.iter_bytes():
            chunks.append(chunk)
            if time.monotonic() > end:
                raise TimeoutError("download ran past its limit")
    return b"".join(chunks)


def check_views(premise: dict, views: list[dict], tries: int = 2,
                negative: bool = False) -> dict | None:
    """Vision-check the best 1-2 images; a contract result when a camera is found, else None
    (or, with `negative`, a no-camera result carrying the first checked image as evidence)."""
    miss, checked, maybe = None, 0, None
    stem_id = re.sub(r"[^a-zA-Z0-9-]", "_", str(premise["id"]))
    for view in views[:tries]:
        try:
            from PIL import Image

            t0 = time.monotonic()
            body = download(view["url"])
            print(f"[timing] mly download {premise['id']} {time.monotonic() - t0:.1f}s "
                  f"{len(body) // 1024} KB", flush=True)
            stem = f"{stem_id}-mly-{view['id']}-{int(time.time())}"
            png, zoom = EVIDENCE_DIR / f"{stem}.png", EVIDENCE_DIR / f"{stem}-zoom.png"
            EVIDENCE_DIR.mkdir(exist_ok=True)
            Image.open(io.BytesIO(body)).convert("RGB").save(png)
        except Exception as e:  # the signed thumb URL holds no token, but keep logs terse
            print(f"[witness] mapillary image download failed: {type(e).__name__}", flush=True)
            continue
        t0 = time.monotonic()
        seen = vision_check_tiled(png)
        print(f"[timing] mly vision {premise['id']} {time.monotonic() - t0:.1f}s", flush=True)
        if seen.get("failed"):  # no answer from the model is not a no-camera finding
            continue
        checked += 1
        if not (seen["camera_visible"] and seen["box"] and seen["confidence"] >= MIN_CONFIDENCE):
            near = possible_result(premise["id"], seen, png, zoom, source="mapillary",
                                   captured_at=view.get("captured_at"),
                                   street_view_url=view["viewer"], heading=view["heading"])
            if near and maybe is None:  # keep looking: a later photo may confirm it
                maybe = near
                continue
            if negative and miss is None:
                miss = {"type": "result", "premise_id": premise["id"], "camera_visible": False,
                        "where": "No camera seen",
                        "confidence": seen["confidence"], "evidence_url": f"/evidence/{png.name}",
                        "evidence_zoom_url": None, "source": "mapillary",
                        "captured_at": view.get("captured_at"),
                        "street_view_url": view["viewer"], "heading": view["heading"]}
            continue
        zoomed = mark_camera(png, seen["box"], zoom)
        return {"type": "result", "premise_id": premise["id"], "camera_visible": True,
                "where": seen.get("what") or "", "confidence": seen["confidence"],
                "evidence_url": f"/evidence/{png.name}",
                "evidence_zoom_url": f"/evidence/{zoom.name}" if zoomed else None,
                "source": "mapillary", "captured_at": view.get("captured_at"),
                "street_view_url": view["viewer"], "heading": view["heading"]}
    if miss:
        miss["where"] = f"No camera seen (checked {checked} photo{'s' if checked != 1 else ''})"
    return maybe or miss
