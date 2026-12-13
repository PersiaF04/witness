"""Google's own outdoor Street View panorama for a premises.

Maps `viewpoint=` links snap to user-contributed photospheres (shop interiors, lobbies) on
dense streets. The free Street View metadata API with source=outdoor gives us a Google pano id
instead, and we open that exact panorama facing the building.
"""
from __future__ import annotations

import math
import os
from pathlib import Path

import httpx

METADATA = "https://maps.googleapis.com/maps/api/streetview/metadata"
RADIUS_M = 50
_cache: dict[tuple[float, float], dict | None] = {}


def bearing(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Compass bearing in degrees from point 1 to point 2."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dl = math.radians(lng2 - lng1)
    x = math.sin(dl) * math.cos(p2)
    y = math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dl)
    return (math.degrees(math.atan2(x, y)) + 360) % 360


def load_key() -> str | None:
    """GOOGLE_MAPS_API_KEY from the environment or the nearest .env above this file."""
    if os.environ.get("GOOGLE_MAPS_API_KEY"):
        return os.environ["GOOGLE_MAPS_API_KEY"]
    for d in Path(__file__).resolve().parents:
        env = d / ".env"
        if env.is_file():
            for line in env.read_text(encoding="utf-8", errors="ignore").splitlines():
                k, _, v = line.partition("=")
                if k.strip() == "GOOGLE_MAPS_API_KEY" and v.strip():
                    os.environ["GOOGLE_MAPS_API_KEY"] = v.strip().strip('"').strip("'")
                    return os.environ["GOOGLE_MAPS_API_KEY"]
    return None


def parse_metadata(data: dict) -> dict | None:
    """{pano_id, lat, lng} for a Google-owned panorama; None for anything else."""
    if not isinstance(data, dict) or data.get("status") != "OK":
        return None
    loc = data.get("location") or {}
    if not data.get("pano_id") or "google" not in str(data.get("copyright", "")).lower():
        return None
    try:
        return {"pano_id": data["pano_id"], "lat": float(loc["lat"]), "lng": float(loc["lng"])}
    except (KeyError, TypeError, ValueError):
        return None


def pano_url(pano_id: str, heading: float) -> str:
    return ("https://www.google.com/maps/@?api=1&map_action=pano"
            f"&pano={pano_id}&heading={heading:.0f}&pitch=5&fov=70")


def is_user_photo_url(url: str | None) -> bool:
    """True when a Maps URL shows a user-contributed photo rather than Google's Street View."""
    return bool(url) and ("!2e10" in url or "googleusercontent" in url)


def find_pano(lat: float, lng: float, client: httpx.Client | None = None) -> dict | None:
    """Nearest Google outdoor pano to the premises, facing it: {pano_id, lat, lng, heading, url}.

    None when there is no key, no outdoor imagery, or the lookup fails. Cached per point."""
    key = (round(lat, 6), round(lng, 6))
    if key in _cache:
        return _cache[key]
    api_key = load_key()
    if not api_key:
        return fallback_view(lat, lng)
    params = {"location": f"{lat},{lng}", "radius": RADIUS_M, "source": "outdoor", "key": api_key}
    try:
        if client is None:
            with httpx.Client(timeout=10) as c:
                r = c.get(METADATA, params=params)
        else:
            r = client.get(METADATA, params=params)
        r.raise_for_status()
        pano = parse_metadata(r.json())
    except Exception as e:  # never echo the request URL: it holds the key
        print(f"[witness] street view metadata failed: {type(e).__name__}", flush=True)
        return None  # a transient failure is not cached
    if pano:
        pano["heading"] = bearing(pano["lat"], pano["lng"], lat, lng)
        pano["url"] = pano_url(pano["pano_id"], pano["heading"])
    _cache[key] = pano
    return pano


def fallback_view(lat: float, lng: float) -> dict:
    """No Maps key: let Google pick the nearest pano at the premises (may be a user photo;
    scan.py's user-photo guard and the vision check still apply)."""
    url = ("https://www.google.com/maps/@?api=1&map_action=pano"
           f"&viewpoint={lat:.6f},{lng:.6f}&pitch=5&fov=70")
    return {"pano_id": None, "lat": lat, "lng": lng, "heading": 0.0, "url": url, "fallback": True}
