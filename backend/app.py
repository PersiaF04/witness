"""Witness API: serves the frontend and the contract in CONTRACT.md.

Run from the repo root:  python -m uvicorn backend.app:app --port 8787
"""
from __future__ import annotations

import json
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles

from backend import scan as scanner

ROOT = Path(__file__).resolve().parent.parent
app = FastAPI(title="Witness")


def _places():
    from backend import places  # built in its own lane (#2)

    return places


@app.get("/api/crashes")
def crashes():
    return json.loads((ROOT / "data" / "crashes.json").read_text())


@app.get("/api/geocode")
async def geocode(q: str):
    try:
        return await _places().geocode(q)
    except Exception as e:
        raise HTTPException(404, f"Could not find that place: {e}") from e


@app.get("/api/businesses")
async def businesses(lat: float, lng: float, radius: int = 100, enrich: bool = True):
    found = await _places().businesses(lat, lng, radius)
    if enrich:
        from backend.enrich import enrich as fill_contacts

        found["premises"] = await fill_contacts(found["premises"], {"lat": lat, "lng": lng})
    return found


@app.post("/api/scan")
async def scan(request: Request):
    body = await request.json()
    crash = {"lat": float(body["lat"]), "lng": float(body["lng"])}
    premises = body.get("premises") or []
    limit = int(body.get("limit", 8))

    async def events():
        async for ev in scanner.scan(crash, premises, limit=limit):
            yield f"data: {json.dumps(ev)}\n\n"

    return StreamingResponse(events(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


app.mount("/evidence", StaticFiles(directory=str(scanner.EVIDENCE_DIR)), name="evidence")
if (ROOT / "frontend").exists():
    app.mount("/", StaticFiles(directory=str(ROOT / "frontend"), html=True), name="frontend")
