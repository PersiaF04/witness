"""Witness API: serves the frontend and the contract in CONTRACT.md.

Run from the repo root:  python -m uvicorn backend.app:app --port 8787
"""
from __future__ import annotations

import asyncio
import json
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response, StreamingResponse
from fastapi.staticfiles import StaticFiles

from backend import cache, guard
from backend import scan as scanner

ROOT = Path(__file__).resolve().parent.parent
app = FastAPI(title="Witness")
ENRICH_WAIT_S = 8.0
REPLAY_GAP_S = 1.2
_background: dict[str, asyncio.Task] = {}  # enrichment still running, by cache key
# The static frontend on Vercel calls this server through a tunnel.
app.add_middleware(CORSMiddleware, allow_origins=["https://witness-footage.vercel.app"],
                   allow_methods=["GET", "POST"], allow_headers=["*"])


@app.get("/api/health")
def health():
    return {"ok": True}


def _places():
    from backend import places  # built in its own lane (#2)

    return places


@app.get("/api/crashes")
def crashes():
    return json.loads((ROOT / "data" / "crashes.json").read_text())


@app.get("/api/geocode")
async def geocode(q: str):
    from backend.coords import CoordError

    try:
        return await _places().geocode(q)
    except CoordError as e:
        raise HTTPException(400, str(e)) from e
    except Exception as e:
        raise HTTPException(404, f"Could not find that place: {e}") from e


async def _enrich_and_cache(found: dict, lat: float, lng: float, radius: int) -> dict:
    from backend import westkite_area
    from backend.enrich import enrich as fill_contacts

    premises = await fill_contacts(found["premises"], {"lat": lat, "lng": lng})
    parcels = await westkite_area.area(premises, lat, lng, radius)  # adds parcels OSM missed
    out = {**found, "premises": premises, "parcels": parcels, "enriched": True}
    cache.put_businesses(lat, lng, radius, out, enriched=True)
    return out


@app.get("/api/area")
async def area(lat: float, lng: float, request: Request):
    """West Kite facts about the crash area, each framed as where footage is likely."""
    from backend import area as area_intel

    guard.check(request, lat, lng, (area_intel.CACHE_DIR / f"area-{area_intel.cache_key(lat, lng)}.json").exists())
    try:
        return await area_intel.area(lat, lng)
    except Exception:
        return {"lat": lat, "lng": lng, "bullets": []}


async def businesses_or_parcels(lat: float, lng: float, radius: int) -> dict:
    """OSM premises; when every Overpass mirror fails, West Kite parcels so List 1 never 500s."""
    from backend import westkite_area

    try:
        return await _places().businesses(lat, lng, radius)
    except Exception as e:
        print(f"[witness] Overpass failed ({type(e).__name__}: {e}); using West Kite parcels", flush=True)
    premises = await westkite_area.parcel_premises(lat, lng, radius)
    return {"crash": {"lat": lat, "lng": lng}, "premises": premises[:MAX_FALLBACK], "fallback": "westkite"}


MAX_FALLBACK = 20


@app.get("/api/businesses")
async def businesses(request: Request, lat: float, lng: float, radius: int = 100, enrich: bool = True,
                     fresh: bool = False):
    hit = None if fresh else cache.get_businesses(lat, lng, radius, enriched=False)
    guard.check(request, lat, lng, bool(hit and (hit.get("enriched") or not enrich)))
    if hit and (hit.get("enriched") or not enrich):
        return hit
    if hit:  # plain list on disk, enrichment never finished: skip the slow Overpass/Nominatim step
        found = {k: v for k, v in hit.items() if k != "enriched"}
    else:
        found = await businesses_or_parcels(lat, lng, radius)
        if not found.get("fallback"):  # a parcel fallback is not cached: retry Overpass next time
            cache.put_businesses(lat, lng, radius, {**found, "enriched": False}, enriched=False)
    plain = {**found, "enriched": False}
    if not enrich:
        return plain
    k = cache.key(lat, lng, radius)
    task = _background.get(k)
    if task is None or task.done():
        task = asyncio.create_task(_enrich_and_cache(found, lat, lng, radius))
        _background[k] = task
        task.add_done_callback(lambda t, k=k: _background.pop(k, None) if _background.get(k) is t else None)
    try:
        # shield: a timeout returns the plain list but enrichment carries on into the cache
        return await asyncio.wait_for(asyncio.shield(task), ENRICH_WAIT_S)
    except asyncio.TimeoutError:
        return plain
    except Exception:
        return plain


@app.get("/api/aerial/{property_id}")
async def aerial(property_id: str):
    from backend import westkite_area

    jpeg = await westkite_area.aerial(property_id)
    if not jpeg:
        raise HTTPException(404, "No aerial photo for this parcel")
    return Response(jpeg, media_type="image/jpeg", headers={"Cache-Control": "max-age=86400"})


@app.post("/api/scan")
async def scan(request: Request):
    body = await request.json()
    crash = {"lat": float(body["lat"]), "lng": float(body["lng"])}
    premises = body.get("premises") or []
    limit, parallel = int(body.get("limit", 8)), 2
    if body.get("final"):  # live final: unseen coordinate, keep it quick and sure
        premises = [p for p in premises
                    if (p.get("address") or {}).get("full") or p.get("name")]
        limit, parallel = min(limit, 6), 3

    cached = None if body.get("fresh") and not body.get("replay") else cache.get_scan(crash["lat"], crash["lng"])
    want = min(limit, len(premises)) if premises else None
    if cached and want is not None and cached[0].get("total") != want:
        cached = None  # different scope from the recorded walk: scan live
    guard.check(request, crash["lat"], crash["lng"], bool(cached))

    async def events():
        if cached:
            for i, ev in enumerate(cached):
                if i and ev.get("type") in ("walking", "done"):
                    await asyncio.sleep(REPLAY_GAP_S)
                elif ev.get("type") == "result":
                    await asyncio.sleep(REPLAY_GAP_S / 2)
                if ev.get("type") == "done":  # recordings made before "unchecked" existed
                    ev = scanner.mark_unchecked(ev, premises, [e.get("premise_id") for e in cached
                                                              if e.get("type") == "result"])
                yield f"data: {json.dumps({**ev, 'replay': True})}\n\n"
            return
        seen: list[dict] = []
        async for ev in scanner.scan(crash, premises, limit=limit, parallel=parallel,
                                          final=bool(body.get("final"))):
            if ev.get("type") != "frame":  # live frames are not worth replaying
                seen.append(ev)
            yield f"data: {json.dumps(ev)}\n\n"
        cache.put_scan(crash["lat"], crash["lng"], seen)

    return StreamingResponse(events(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.post("/api/warmup")
async def warmup():
    """Open Maps once and clear the consent page so the first live run doesn't stall."""
    try:
        return {"ok": await scanner.warmup()}
    except Exception as e:  # a failed warm-up must not look like a crash
        return {"ok": False, "error": f"{type(e).__name__}: {e}"}


app.mount("/evidence", StaticFiles(directory=str(scanner.EVIDENCE_DIR)), name="evidence")
if (ROOT / "frontend").exists():
    app.mount("/", StaticFiles(directory=str(ROOT / "frontend"), html=True), name="frontend")
