"""West Kite around the crash: parcels OSM missed, parcel outlines, security permits, aerials.

area() adds every parcel within the radius that no premises already sits on as a
"parcel" premises, returns the parcel outlines (GeoJSON) for the map, and sets
camera_hint on premises whose property has a security, alarm or camera permit.
A camera_hint is a hint only: it never sets camera_visible. All calls are cached.
"""
from __future__ import annotations

import math
import re

import httpx

try:
    from backend import westkite as W
except ImportError:  # tests import with backend/ on sys.path
    import westkite as W

API = "https://api.westkite.com/v1"
SECURITY = re.compile(r"security|alarm|camera|cctv|surveillance|low[ -]?voltage|access control", re.I)
KEYWORDS = ("security", "alarm", "camera", "cctv", "low voltage")


def _dist(a_lat, a_lng, b_lat, b_lng) -> float:
    dy = (a_lat - b_lat) * 111_320
    dx = (a_lng - b_lng) * 111_320 * math.cos(math.radians(a_lat))
    return math.hypot(dx, dy)


def split_address(addr: str | None) -> dict:
    """'1400 S CONGRESS AVE, TX 78704' -> {line, city, state, zip, full}."""
    a = (addr or "").strip()
    m = re.search(r"\b([A-Z]{2})\s+(\d{5})(?:-\d{4})?\s*$", a)
    parts = [x.strip() for x in a.split(",") if x.strip()]
    city = parts[1] if len(parts) >= 3 else None
    return {"line": parts[0] if parts else None, "city": city, "state": m.group(1) if m else None,
            "zip": m.group(2) if m else None, "full": a or None}


def new_parcels(rows: list[dict], premises: list[dict], crash: dict) -> list[dict]:
    """Parcels no premises sits on (same property id, or a premises within 12 m)."""
    taken = {(p.get("property") or {}).get("id") for p in premises}
    out = []
    for r in rows:
        lng, lat = (r.get("coordinates") or [None, None])[:2]
        if lat is None or r.get("id") in taken:
            continue
        if any(p.get("lat") is not None and _dist(lat, lng, p["lat"], p["lng"]) < 12 for p in premises):
            continue
        addr = split_address(r.get("address"))
        p = {"id": "wk-" + str(r["id"]).split(":")[-1], "name": (addr["line"] or "Parcel").title(),
             "kind": "parcel", "lat": lat, "lng": lng,
             "distance_m": round(_dist(lat, lng, crash["lat"], crash["lng"])),
             "address": addr, "phone": None, "website": None, "email": None, "sources": ["westkite"],
             "property": {"id": r["id"], "type": r.get("property_type"), "sqft": r.get("building_sqft")},
             "aerial_url": f"/api/aerial/{r['id']}"}
        if r.get("owner_name"):
            p["owner_of_record"] = {"name": r["owner_name"], "type": r.get("owner_type")}
        taken.add(r["id"])
        out.append(p)
    return out


def permit_hints(rows: list[dict]) -> dict[str, dict]:
    """property id -> newest security-looking permit {text, date}."""
    hints: dict[str, dict] = {}
    for r in rows:
        for pm in r.get("permits") or []:
            text = str(pm.get("description") or "")
            if not SECURITY.search(text):
                continue
            date = pm.get("issued") or pm.get("filed") or pm.get("completed")
            old = hints.get(r.get("id"))
            if not old or str(date or "") > str(old["date"] or ""):
                hints[r["id"]] = {"text": text[:200], "date": date}
    return hints


async def parcel_premises(lat: float, lng: float, radius: int = 100) -> list[dict]:
    """List 1 without OSM: every West Kite parcel within `radius` as a premises (address,
    owner of record), nearest first. [] when West Kite is unavailable."""
    key = W._key()
    if not key:
        return []
    near = {"lat": f"{lat:.6f}", "lng": f"{lng:.6f}", "radius_m": str(max(50, radius))}
    try:
        async with httpx.AsyncClient(timeout=30) as c:
            st, body = await W._call(c, key, f"{API}/find/properties",
                                     {**near, "limit": "100", "max_cost_usd": "0.15"})
    except Exception:
        return []
    rows = ((body.get("data") or {}).get("properties") or []) if st == 200 else []
    out = [p for p in new_parcels(rows, [], {"lat": lat, "lng": lng}) if p["address"]["line"]]
    for p in out:
        p["address_complete"] = bool(p["address"]["line"] and p["address"]["zip"])
    return sorted(out, key=lambda p: p["distance_m"])


async def area(premises: list[dict], lat: float, lng: float, radius: int = 100) -> list[dict]:
    """Add missed parcels and camera hints to premises in place; return parcel outlines."""
    key = W._key()
    if not key:
        return []
    near = {"lat": f"{lat:.6f}", "lng": f"{lng:.6f}", "radius_m": str(max(50, radius))}
    crash = {"lat": lat, "lng": lng}
    try:
        async with httpx.AsyncClient(timeout=60) as c:
            st, body = await W._call(c, key, f"{API}/find/properties",
                                     {**near, "limit": "100", "max_cost_usd": "0.15"})
            rows = ((body.get("data") or {}).get("properties") or []) if st == 200 else []
            premises.extend(new_parcels(rows, premises, crash))
            prows = []
            for kw in KEYWORDS:
                st, body = await W._call(c, key, f"{API}/find/permits",
                                         {**near, "limit": "50", "where": [f"description ~ {kw}", "date >= 2010-01-01"],
                                          "max_cost_usd": "0.05"})
                prows += ((body.get("data") or {}).get("properties") or []) if st == 200 else []
            hints = permit_hints(prows)
            for p in premises:
                pid = (p.get("property") or {}).get("id")
                if pid in hints:
                    p["camera_hint"] = hints[pid]
            outlines = []
            for r in rows:  # free: the aerial's JSON form carries the parcel outline
                st, body = await W._call(c, key, f"{API}/properties/{r['id']}/image",
                                         {"format": "json", "size": "512"})
                shape = ((body.get("data") or {}).get("outline")) if st == 200 else None
                if shape:
                    outlines.append({"property_id": r["id"], "owner_name": r.get("owner_name"),
                                     "address": r.get("address"), "outline": shape})
            return outlines
    except Exception:
        return []


async def aerial(property_id: str) -> bytes | None:
    """The parcel's aerial JPEG with its outline drawn (free), cached on disk."""
    key = W._key()
    if not key or not re.fullmatch(r"property:[0-9a-f-]{36}", property_id):
        return None
    path = W.CACHE_DIR / f"aerial-{property_id.split(':')[1]}.jpg"
    if path.exists():
        return path.read_bytes()
    try:
        async with httpx.AsyncClient(timeout=30) as c:
            r = await c.get(f"{API}/properties/{property_id}/image", params={"size": "512"},
                            headers={"Authorization": f"Bearer {key}"})
        if r.status_code != 200 or not r.headers.get("content-type", "").startswith("image/"):
            return None
        W.CACHE_DIR.mkdir(parents=True, exist_ok=True)
        path.write_bytes(r.content)
        return r.content
    except Exception:
        return None
