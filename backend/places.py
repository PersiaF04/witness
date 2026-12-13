"""Geocoding and nearby-premises lookup from free public data (OSM Nominatim + Overpass).

No API keys. Network use is kept small: one Overpass query per lookup and at most
15 rate-limited (1 req/s), cached Nominatim reverse calls.
"""
from __future__ import annotations

import asyncio
import math
import re
import time
from typing import Any

import httpx

UA = {"User-Agent": "witness-hackathon/0.1"}
NOMINATIM = "https://nominatim.openstreetmap.org"
OVERPASS_URLS = [
    "https://maps.mail.ru/osm/tools/overpass/api/interpreter",  # fastest in testing
    "https://overpass-api.de/api/interpreter",  # often at capacity (502)
    "https://overpass.kumi.systems/api/interpreter",
]
# The five crash locations Swans gave (hardcoded copy for GET /api/crashes; #1 is the default/demo).
CRASHES = [
    {"id": 1, "label": "Austin · South Congress", "lat": 30.2496, "lng": -97.7494,
     "address": "South Congress Ave, Austin TX", "area": "commercial"},
    {"id": 2, "label": "Phoenix · Camelback & 16th", "lat": 33.5093, "lng": -112.0475,
     "address": "Camelback Rd & 16th St, Phoenix AZ", "area": "commercial"},
    {"id": 3, "label": "Atlanta · Midtown", "lat": 33.7815, "lng": -84.3836,
     "address": "Peachtree St, Midtown Atlanta GA", "area": "commercial"},
    {"id": 4, "label": "Houston · Heights", "lat": 29.7966, "lng": -95.3985,
     "address": "W 14th St, Houston Heights TX", "area": "residential"},
    {"id": 5, "label": "Columbus · Clintonville", "lat": 40.0384, "lng": -83.0153,
     "address": "Arden Rd, Clintonville, Columbus OH", "area": "residential"},
]

MAX_PREMISES = 25
MAX_REVERSE = 15
RESIDENTIAL_BUILDINGS = {"house", "residential", "detached", "apartments", "semidetached_house", "terrace", "bungalow"}
BUSINESS_KEYS = ("shop", "amenity", "office", "craft", "tourism")

_LATLNG = re.compile(r"^\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*$")
_reverse_cache: dict[tuple[float, float], dict] = {}
_reverse_lock = asyncio.Lock()
_last_nominatim = 0.0


def haversine_m(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    r = 6371008.8
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


async def _nominatim_get(client: httpx.AsyncClient, path: str, params: dict) -> Any:
    """GET from Nominatim, spaced at least 1 s apart (usage policy)."""
    global _last_nominatim
    async with _reverse_lock:
        wait = 1.0 - (time.monotonic() - _last_nominatim)
        if wait > 0:
            await asyncio.sleep(wait)
        try:
            resp = await client.get(f"{NOMINATIM}/{path}", params=params, headers=UA, timeout=15)
            resp.raise_for_status()
            return resp.json()
        finally:
            _last_nominatim = time.monotonic()


async def geocode(q: str) -> dict:
    from backend.coords import parse_coords  # raises CoordError when out of range

    pair = parse_coords(q)
    if pair:
        lat, lng = pair
        return {"lat": lat, "lng": lng, "label": f"{lat:.6f}, {lng:.6f}"}
    async with httpx.AsyncClient() as client:
        data = await _nominatim_get(
            client, "search", {"q": q, "format": "json", "countrycodes": "us", "limit": 1}
        )
    if not data:
        raise ValueError(f"No match for {q!r}")
    hit = data[0]
    return {"lat": float(hit["lat"]), "lng": float(hit["lon"]), "label": hit.get("display_name", q)}


def _kind(tags: dict) -> str:
    if any(k in tags for k in BUSINESS_KEYS):
        return "business"
    return "residence"


def _full(addr: dict) -> str | None:
    tail = " ".join(x for x in (addr.get("state"), addr.get("zip")) if x)
    parts = [x for x in (addr.get("line"), addr.get("city"), tail) if x]
    return ", ".join(parts) or None


def premise_from_element(el: dict, crash_lat: float, crash_lng: float) -> dict | None:
    """Map one Overpass element (node or way with center) to a contract premise."""
    tags = el.get("tags") or {}
    if el.get("type") == "node":
        lat, lng = el.get("lat"), el.get("lon")
    else:
        c = el.get("center") or {}
        lat, lng = c.get("lat"), c.get("lon")
    if lat is None or lng is None:
        return None
    num, street = tags.get("addr:housenumber"), tags.get("addr:street")
    line = f"{num} {street}" if num and street else None
    address = {
        "line": line,
        "city": tags.get("addr:city"),
        "state": tags.get("addr:state"),
        "zip": tags.get("addr:postcode"),
    }
    address["full"] = _full(address)
    kind = _kind(tags)
    name = tags.get("name")
    if not name:
        name = line or ("Residence" if kind == "residence" else "Unnamed premises")
    return {
        "id": f"osm-{el.get('type')}-{el.get('id')}",
        "name": name,
        "kind": kind,
        "lat": lat,
        "lng": lng,
        "distance_m": round(haversine_m(crash_lat, crash_lng, lat, lng)),
        "address": address,
        "phone": tags.get("phone") or tags.get("contact:phone"),
        "website": tags.get("website") or tags.get("contact:website"),
        "email": tags.get("email") or tags.get("contact:email"),
        "sources": ["openstreetmap"],
        "_housenumber": num,
        "_street": street,
    }


def _overpass_query(lat: float, lng: float, radius: int) -> str:
    a = f"(around:{int(radius)},{lat},{lng})"
    biz = "".join(f'nwr["name"]["{k}"]{a};' for k in BUSINESS_KEYS)
    return f'[out:json][timeout:25];({biz}nwr["building"]["addr:housenumber"]{a};);out center tags;'


async def _overpass(client: httpx.AsyncClient, query: str) -> list[dict]:
    """Try each mirror; mirrors return 200 + HTML on internal errors, so require JSON."""
    last: Exception | None = None
    for attempt in range(2):
        for url in OVERPASS_URLS:
            try:
                resp = await client.post(url, data={"data": query}, headers=UA, timeout=40)
                resp.raise_for_status()
                if "json" not in resp.headers.get("content-type", ""):
                    raise RuntimeError(f"{url} returned non-JSON (server error)")
                return resp.json().get("elements", [])
            except Exception as exc:  # try the next mirror
                last = exc
        if attempt == 0:
            await asyncio.sleep(3)
    raise RuntimeError(f"Overpass unavailable: {last}")


async def _reverse(client: httpx.AsyncClient, lat: float, lng: float) -> dict:
    key = (round(lat, 5), round(lng, 5))
    if key in _reverse_cache:
        return _reverse_cache[key]
    data = await _nominatim_get(
        client, "reverse",
        {"format": "json", "lat": lat, "lon": lng, "zoom": 18, "addressdetails": 1},
    )
    addr = (data or {}).get("address") or {}
    _reverse_cache[key] = addr
    return addr


def _merge_reverse(p: dict, rev: dict) -> bool:
    """Fill missing address parts from a Nominatim address dict. Returns True if anything changed."""
    a, changed = p["address"], False
    num = p["_housenumber"] or rev.get("house_number")
    street = p["_street"] or rev.get("road")
    if not a["line"] and num and street:
        a["line"], changed = f"{num} {street}", True
        p["_housenumber"], p["_street"] = num, street
    city = rev.get("city") or rev.get("town") or rev.get("village") or rev.get("hamlet")
    state_code = (rev.get("ISO3166-2-lvl4") or "").removeprefix("US-") or rev.get("state")
    for field, val in (("city", city), ("state", state_code), ("zip", rev.get("postcode"))):
        if not a[field] and val:
            a[field], changed = val, True
    if changed:
        a["full"] = _full(a)
        if "nominatim" not in p["sources"]:
            p["sources"].append("nominatim")
    return changed


def _complete(a: dict) -> bool:
    return all(a.get(k) for k in ("line", "city", "state", "zip"))


async def businesses(lat: float, lng: float, radius: int = 100) -> dict:
    async with httpx.AsyncClient() as client:
        elements = await _overpass(client, _overpass_query(lat, lng, radius))
        seen, premises = set(), []
        for el in elements:
            p = premise_from_element(el, lat, lng)
            if p and p["id"] not in seen and p["distance_m"] <= radius * 1.5:
                seen.add(p["id"])
                premises.append(p)
        premises.sort(key=lambda p: p["distance_m"])
        premises = premises[: MAX_PREMISES * 2]

        calls = 0
        for p in premises:
            if _complete(p["address"]):
                continue
            key = (round(p["lat"], 5), round(p["lng"], 5))
            if key not in _reverse_cache:
                if calls >= MAX_REVERSE:
                    continue
                calls += 1
            try:
                _merge_reverse(p, await _reverse(client, p["lat"], p["lng"]))
            except Exception:
                pass

    out = []
    for p in premises:
        mailable = bool(p["address"]["line"])
        is_named_biz = p["kind"] == "business" and p["name"] and not p["name"].startswith("Unnamed")
        if not mailable and not is_named_biz:
            continue
        p["address_complete"] = _complete(p["address"])
        p.pop("_housenumber", None)
        p.pop("_street", None)
        out.append(p)
        if len(out) >= MAX_PREMISES:
            break
    return {"crash": {"lat": lat, "lng": lng}, "premises": out}
