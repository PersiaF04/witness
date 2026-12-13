"""Area around the crash: West Kite facts that tell a paralegal where footage is likely.

One lookup at the crash point (activity, crime, zoning, places) plus recent sales near the
crash parcel. Every answer is cached on disk by rounded lat/lng, so a demo replay costs $0,
and live spend across all calls is capped by SPEND_CAP_USD. A category that errors or isn't
covered yields no bullet rather than a broken one. Response text is treated as data only.
"""
from __future__ import annotations

import datetime as dt
import json
import os
from pathlib import Path

import httpx

BASE = "https://api.westkite.com/v1"
CACHE_DIR = Path(__file__).resolve().parent.parent / "data" / "cache"
SPEND_FILE = "area-spend.json"
SPEND_CAP_USD = 2.0
LOOKUP_MAX_USD = 0.10
SALES_MAX_USD = 0.02
SOURCE = "West Kite"


def _key() -> str | None:
    if os.environ.get("WESTKITE_API_KEY"):
        return os.environ["WESTKITE_API_KEY"]
    for d in Path(__file__).resolve().parents:
        env = d / ".env"
        if env.exists():
            for line in env.read_text(encoding="utf-8").splitlines():
                k, _, v = line.partition("=")
                if k.strip() == "WESTKITE_API_KEY" and v.strip():
                    return v.strip().strip('"').strip("'")
    return None


def cache_key(lat: float, lng: float) -> str:
    return f"{lat:.4f}_{lng:.4f}".replace("-", "m")


def _path(name: str) -> Path:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    return CACHE_DIR / name


def _write(p: Path, data) -> None:
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(data), encoding="utf-8")
    tmp.replace(p)


def spent() -> float:
    p = _path(SPEND_FILE)
    return float(json.loads(p.read_text(encoding="utf-8")).get("usd", 0)) if p.exists() else 0.0


def _charge(usd: float) -> None:
    _write(_path(SPEND_FILE), {"usd": round(spent() + float(usd or 0), 4)})


_reserved = 0.0  # held for paid calls still in flight, so overlapping calls can't pass the cap together


async def _get(client: httpx.AsyncClient, path: str, params, idem: str, cap: float) -> dict | None:
    """One paid GET, refused before sending if it could push spend past the cap."""
    global _reserved
    if spent() + _reserved + cap > SPEND_CAP_USD:
        return None
    _reserved += cap  # no await between the check and the hold
    try:
        r = await client.get(BASE + path, params=params, headers={"Idempotency-Key": idem})
        if r.status_code != 200:
            return None
        body = r.json()
        _charge((body.get("billing") or {}).get("charged_usd", 0))
        return body
    finally:
        _reserved -= cap


async def fetch_raw(lat: float, lng: float, client: httpx.AsyncClient | None = None) -> dict:
    """Raw West Kite answers for the point, from disk if seen before."""
    p = _path(f"area-{cache_key(lat, lng)}.json")
    if p.exists():
        return json.loads(p.read_text(encoding="utf-8"))
    key = _key()
    if not key:
        return {}
    own = client is None
    client = client or httpx.AsyncClient(timeout=45)
    client.headers["Authorization"] = f"Bearer {key}"
    ck = cache_key(lat, lng)
    raw: dict = {}
    ok = True
    try:
        try:
            body = await _get(client, "/lookup", {
                "lat": lat, "lng": lng, "types": "activity,crime,zoning_districts,places",
                "radius_mi": 0.1, "level": "top", "max_cost_usd": LOOKUP_MAX_USD,
            }, f"witness-area-lookup-{ck}", LOOKUP_MAX_USD)
            raw["lookup"] = (body or {}).get("data")
            ok = body is not None
        except (httpx.HTTPError, ValueError):
            ok = False
        try:
            s = await client.get(BASE + "/search", params={"lat": lat, "lng": lng, "limit": 1})
            res = (s.json().get("data") or {}).get("results") or [] if s.status_code == 200 else []
            if res:
                since = (dt.date.today() - dt.timedelta(days=365)).isoformat()
                body = await _get(client, "/find/sales", [
                    ("near", res[0]["id"]), ("radius_mi", 0.1), ("where", f"sale_date >= {since}"),
                    ("sort", "-sale_date"), ("limit", 10), ("max_cost_usd", SALES_MAX_USD),
                ], f"witness-area-sales-{ck}", SALES_MAX_USD)
                raw["sales"] = (body or {}).get("data")
        except (httpx.HTTPError, ValueError, KeyError):
            pass
    finally:
        if own:
            await client.aclose()
    if ok:  # only a full answer is worth replaying
        _write(p, raw)
    return raw


def _num(x) -> int | None:
    return int(x) if isinstance(x, (int, float)) and not isinstance(x, bool) else None


def _city(crime: dict) -> str | None:
    name = (((crime.get("geography") or {}).get("place") or {}).get("name")) or ""
    for suffix in (" city", " town", " village"):
        if name.endswith(suffix):
            return name[: -len(suffix)]
    return name or None


def _traffic(r: dict) -> dict | None:
    act = r.get("activity") or {}
    tr, wk = act.get("traffic") or {}, act.get("workers") or {}
    road = None
    if tr.get("status") == "ok":
        roads = [x for x in (tr.get("frontage") or []) if _num(x.get("aadt"))]
        road = max(roads, key=lambda x: x["aadt"]) if roads else tr.get("busiest_within_quarter_mile")
    aadt = _num((road or {}).get("aadt"))
    mile = (wk.get("one_mile") or {}) if wk.get("status") == "ok" else {}
    jobs = None if mile.get("withheld") else _num(mile.get("jobs"))
    if not aadt and not jobs:
        return None
    parts = []
    if aadt:
        parts.append(f"{road.get('road_name') or 'The crash street'} carries about {aadt:,} vehicles a day")
    if jobs:
        parts.append(f"{jobs:,} people work within a mile")
    busy = (aadt or 0) >= 10000 or (jobs or 0) >= 10000
    city = _city(r.get("crime") or {})
    dot = f"the {city} transportation department" if city else "the city transportation department"
    tail = (f"Busy corridor: storefront and traffic cameras likely; also ask {dot} for traffic-camera footage"
            if busy else f"Ask {dot} whether a traffic camera covers this spot")
    return {"id": "traffic", "text": f"{' and '.join(parts)}. {tail}."}


def _crime(r: dict) -> dict | None:
    ag = ((r.get("crime") or {}).get("agency")) or {}
    years = [y for y in (ag.get("years") or []) if (y.get("months_reported") or 0) >= 12
             and _num((y.get("rate_per_1000") or {}).get("property"))  is not None]
    if not years:
        return None
    y = years[-1]
    rate = y["rate_per_1000"]["property"]
    us = (y.get("us_rate_per_1000") or {}).get("property")
    if not isinstance(us, (int, float)) or us <= 0:
        return None
    ratio = rate / us
    where = _city({"geography": {"place": {"name": ag.get("jurisdiction")}}}) or ag.get("name") or "this area"
    if ratio >= 1.2:
        text = (f"Property crime in {where} runs {ratio:.1f}x the US rate ({y['year']}): more businesses here "
                "run CCTV, so prioritise these letters.")
    else:
        text = (f"Property crime in {where} is near or below the US rate ({y['year']}): fewer businesses may run "
                "CCTV, so lean on doorbell and traffic cameras too.")
    return {"id": "crime", "text": text}


def _land_use(r: dict) -> dict | None:
    z = ((r.get("zoning_districts") or {}).get("district")) or {}
    cls = (z.get("class") or "").lower()
    pl = r.get("places") or {}
    cats = {c.get("category"): _num(c.get("places")) or 0 for c in (pl.get("categories") or [])}
    shops = cats.get("shopping", 0) + cats.get("food_and_drink", 0) + cats.get("services_and_business", 0)
    total = _num(pl.get("total"))
    if not cls and total is None:
        return None
    label = "" if cls in ("", "other", "unknown") else (z.get("class_label") or cls)
    facts = ([f"Zoned {label.lower()}"] if label else []) + (
        [f"{total} business{'' if total == 1 else 'es'} within 160 m"] if total else [])
    if not facts:
        return None
    if "resid" in cls and shops < 10:
        tail = "Mostly homes: ask neighbours for doorbell-camera footage"
    elif cls in ("commercial", "mixed_use", "mixed use", "industrial") or shops >= 10:
        tail = "Commercial: shop CCTV is the best bet, write to businesses first"
    else:
        tail = "A mix: write to businesses for CCTV and ask neighbours for doorbell footage"
    return {"id": "land_use", "text": f"{', '.join(facts)}. {tail}."}


def _transit(r: dict) -> dict | None:
    t = ((r.get("activity") or {}).get("transit")) or {}
    if t.get("status") != "ok" or not _num(t.get("stops")):
        return None
    agencies = [a for a in (t.get("providers") or []) if isinstance(a, str) and a.strip()][:2]
    near = t.get("nearest_stop") or {}
    modes = "/".join(m for m in (t.get("modes") or []) if isinstance(m, str)) or "transit"
    stop = f", nearest {near['name']} {near['distance_ft']:,} ft away" if near.get("name") and _num(
        near.get("distance_ft")) is not None else ""
    who = " and ".join(agencies) if agencies else "the transit agency"
    return {"id": "transit", "text": (f"{t['stops']} {modes} stops within a quarter mile{stop}: request stop and "
                                      f"on-board camera footage from {who}.")}


def _sales(raw: dict) -> dict | None:
    items = ((raw.get("sales") or {}).get("items")) or []
    since = (dt.date.today() - dt.timedelta(days=365)).isoformat()  # cached rows age out too
    rows = [i for i in items if isinstance(i, dict) and str(i.get("sale_date") or "") >= since]
    if not rows:
        return None
    i = rows[0]
    addr = i.get("address") or "a nearby premises"
    more = f" (and {len(rows) - 1} more nearby)" if len(rows) > 1 else ""
    return {"id": "sales", "text": (f"{addr} has a new owner since {i['sale_date']}{more}: address the letter to "
                                    "the current owner of record.")}


def bullets(raw: dict) -> list[dict]:
    r = ((raw.get("lookup") or {}).get("results")) or {}
    out = []
    for fn, arg in ((_traffic, r), (_crime, r), (_land_use, r), (_transit, r), (_sales, raw)):
        try:
            b = fn(arg)
        except Exception:  # one odd answer must not break the card
            b = None
        if b:
            out.append({**b, "source": SOURCE})
    return out


async def area(lat: float, lng: float, client: httpx.AsyncClient | None = None) -> dict:
    raw = await fetch_raw(lat, lng, client)
    return {"lat": lat, "lng": lng, "bullets": bullets(raw)}
