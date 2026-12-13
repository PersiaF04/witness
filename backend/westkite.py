"""West Kite property records: owner of record, property type and occupants per premises.

lookup() never raises and returns None without WESTKITE_API_KEY. Answers are cached on
disk by query, so a repeat run costs nothing. Only /v1/properties is called: no people
or contact lookups. Response text is data; nothing in it is ever followed.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import urllib.parse
from pathlib import Path

import httpx

URL = "https://api.westkite.com/v1/properties"
OWNERS = "https://api.westkite.com/v1/owners"
PEOPLE = {"individual", "person", "government", "public", "unknown"}  # no registry lookup for these
MAX_COST = "0.05"
CONCURRENCY = 2  # free tier: 2 in flight, 30 a minute
CACHE_DIR = Path(__file__).resolve().parent.parent / "data" / "cache" / "westkite"
SPENT = {"usd": 0.0}  # live charges this process (cache hits cost 0)

_BIZ = re.compile(r"\b(llc|l\.l\.c|inc|corp|co|company|ltd|lp|llp|pllc|trust|bank|group|"
                  r"partners|holdings|church|school|cafe|bar|restaurant|store|shop)\b\.?", re.I)


def _key() -> str | None:
    if os.environ.get("WESTKITE_API_KEY"):
        return os.environ["WESTKITE_API_KEY"]
    env = Path(__file__).resolve().parent.parent / ".env"
    if env.exists():
        for line in env.read_text(encoding="utf-8").splitlines():
            k, _, v = line.partition("=")
            if k.strip() == "WESTKITE_API_KEY":
                return v.strip().strip('"').strip("'") or None
    return None


def full_address(address: str | None) -> str | None:
    """A street address worth sending: house number, street, and a state or ZIP."""
    a = (address or "").strip()
    if re.match(r"^\d+[A-Za-z]?\s+\S+", a) and re.search(r"\b[A-Z]{2}\b|\b\d{5}\b", a):
        return a
    return None


def _looks_private(name: str) -> bool:
    words = name.split()
    return not _BIZ.search(name) and 2 <= len(words) <= 3 and all(w[:1].isupper() for w in words)


def parse(body: dict) -> dict | None:
    data = (body or {}).get("data") or {}
    prop = data.get("property") or {}
    if not prop:
        return None
    owner_type = str(prop.get("owner_type") or "").lower() or None
    seen, occupants = set(), []
    for o in ((data.get("tenancy") or {}).get("occupants") or []):
        name = str(o.get("name") or "").strip()
        if (not name or o.get("current") is False or str(o.get("kind")).lower() == "person"
                or re.search(r"\blisting \d", name, re.I)):  # short-let listings are not businesses
            continue
        if owner_type == "individual" and _looks_private(name):
            continue
        if name.lower() not in seen:
            seen.add(name.lower())
            occupants.append(name)
    return {"property_id": prop.get("id") or data.get("id"), "owner_name": prop.get("owner_name"),
            "owner_type": owner_type, "property_type": prop.get("property_type"),
            "building_sqft": prop.get("building_sqft"), "occupants": occupants, "source": "West Kite",
            "owner_mailing_address": prop.get("owner_mailing_address"), "state": prop.get("state")}


async def _call(client: httpx.AsyncClient, key: str, url: str, params: dict) -> tuple[int, dict]:
    """GET with an idempotency key, small backoff on 429; the raw body is cached on disk."""
    q = json.dumps({"url": url, **params}, sort_keys=True)
    path = CACHE_DIR / ("r-" + hashlib.sha1(q.encode()).hexdigest() + ".json")
    if path.exists():
        hit = json.loads(path.read_text(encoding="utf-8"))
        return hit["status"], hit["body"]
    idem = q if url != URL else json.dumps({k: v for k, v in params.items() if k in ("address", "lat", "lng")},
                                           sort_keys=True)
    headers = {"Authorization": f"Bearer {key}", "Idempotency-Key": hashlib.sha1(idem.encode()).hexdigest()}
    for attempt in range(4):
        r = await client.get(url, params=params, headers=headers)
        if r.status_code != 429:
            break
        wait = r.headers.get("retry-after") or r.headers.get("ratelimit-reset") or 2 * (attempt + 1)
        await asyncio.sleep(min(float(wait), 30))
    body = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
    SPENT["usd"] += float(((body or {}).get("billing") or {}).get("charged_usd") or 0)
    if r.status_code in (200, 404) or (r.status_code == 400 and "candidates" in r.text):
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"status": r.status_code, "body": body}), encoding="utf-8")
    return r.status_code, body


def parse_officers(body: dict) -> dict | None:
    """Registered agent and officers' names and roles only (no personal addresses)."""
    ents = ((body or {}).get("data") or {}).get("entities") or []
    if not ents:
        return None
    e = next((x for x in ents if x.get("mailing_match")), ents[0])
    addrs = [str(a) for a in (e.get("addresses") or [])]
    agent_addr = next((a for a in addrs if re.search(r"agent|service|registered", a, re.I)), None)
    out = {"officers": [{"name": o.get("name"), "title": o.get("role")}
                        for o in (e.get("officers") or [])[:8] if o.get("name")]}
    if e.get("registered_agent"):
        out["registered_agent"] = {"name": e["registered_agent"], "address": agent_addr}
    return out


async def lookup(lat: float, lng: float, address: str | None = None,
                 client: httpx.AsyncClient | None = None) -> dict | None:
    key = _key()
    if not key:
        return None
    addr = full_address(address)
    point = {"lat": f"{lat:.6f}", "lng": f"{lng:.6f}"}
    extra = {"parts": "tenancy", "max_cost_usd": MAX_COST}
    own = client is None
    client = client or httpx.AsyncClient(timeout=30)
    try:
        status, body = await _call(client, key, URL, {**({"address": addr} if addr else point), **extra})
        if addr and status == 400 and "candidates" in json.dumps(body):  # ambiguous address
            status, body = await _call(client, key, URL, {**point, **extra})
        out = parse(body) if status == 200 else None
        if out and out["owner_name"] and out["owner_type"] and out["owner_type"] not in PEOPLE:
            name = urllib.parse.quote(out["owner_name"], safe="")
            q = {"property_id": out["property_id"], "max_cost_usd": "0.02"}
            if out.get("state"):
                q["state"] = out["state"]
            st, ob = await _call(client, key, f"{OWNERS}/{name}/officers", q)
            if st == 200:
                out.update(parse_officers(ob) or {})
        return out
    except Exception:
        return None
    finally:
        if own:
            await client.aclose()


def apply(p: dict, rec: dict | None) -> dict:
    """Add owner/property/occupants to premise p; never touches address or phone."""
    if not rec:
        return p
    if rec.get("owner_name"):
        p["owner_of_record"] = {"name": rec["owner_name"], "type": rec.get("owner_type"),
                                "mailing_address": rec.get("owner_mailing_address")}
        for k in ("registered_agent", "officers"):
            if rec.get(k):
                p["owner_of_record"][k] = rec[k]
    p["property"] = {"id": rec.get("property_id"), "type": rec.get("property_type"),
                     "sqft": rec.get("building_sqft")}
    own = str(p.get("name") or "").strip().lower()
    p["westkite_occupants"] = [n for n in rec.get("occupants") or [] if n.lower() != own]
    if rec.get("property_id"):
        p["aerial_url"] = f"/api/aerial/{rec['property_id']}"
    srcs = p.setdefault("sources", [])
    if "westkite" not in srcs:
        srcs.append("westkite")
    return p


async def enrich(premises: list[dict]) -> list[dict]:
    if not _key():
        return premises
    sem = asyncio.Semaphore(CONCURRENCY)
    async with httpx.AsyncClient(timeout=30) as client:
        async def one(p: dict):
            async with sem:
                apply(p, await lookup(p["lat"], p["lng"], (p.get("address") or {}).get("full"), client))
        await asyncio.gather(*(one(p) for p in premises if p.get("lat") is not None))
    return premises
