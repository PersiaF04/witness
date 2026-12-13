"""Warm the demo cache: business list (enriched) and a full scan per crash.

Run from the repo root:  python scripts/warm.py [crash_id]
"""
from __future__ import annotations

import asyncio
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend import cache, places, scan  # noqa: E402
from backend.enrich import enrich  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
RADIUS = 100


async def warm(crash: dict) -> str:
    t0 = time.time()
    lat, lng = crash["lat"], crash["lng"]
    found = await places.businesses(lat, lng, RADIUS)
    cache.put_businesses(lat, lng, RADIUS, {**found, "enriched": False}, enriched=False)
    found["premises"] = await enrich(found["premises"], {"lat": lat, "lng": lng})
    cache.put_businesses(lat, lng, RADIUS, {**found, "enriched": True}, enriched=True)
    prem = found["premises"]
    complete = sum(1 for p in prem if (p.get("address") or {}).get("zip") and (p.get("address") or {}).get("line"))
    phones = sum(1 for p in prem if p.get("phone"))
    events = [ev async for ev in scan.scan({"lat": lat, "lng": lng}, prem, limit=8, parallel=2)]
    cache.put_scan(lat, lng, events)
    cams = events[-1].get("cameras", 0) if events else 0
    return (f"crash {crash['id']} {crash.get('area', '')}: {len(prem)} premises, {complete} complete addresses, "
            f"{phones} phones, {cams} cameras, {time.time() - t0:.0f}s")


async def main() -> None:
    crashes = json.loads((ROOT / "data" / "crashes.json").read_text())
    if len(sys.argv) > 1:
        crashes = [c for c in crashes if str(c["id"]) == sys.argv[1]]
    for c in crashes:
        try:
            print(await warm(c), flush=True)
        except Exception as e:  # keep warming the others
            print(f"crash {c['id']}: failed: {type(e).__name__}: {e}", flush=True)


if __name__ == "__main__":
    asyncio.run(main())
