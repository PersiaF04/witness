"""Export the recorded runs for the sample crashes as static files, for hosts with no backend.

Reads a running, warm Witness server (default http://127.0.0.1:8787) and writes
frontend/static-replay/<key>/{businesses,scan,area}.json plus the evidence photos they cite.
It only replays recorded walks: a sample with no recording gets an empty scan, never a live one.

    python scripts/export_static.py [--api http://127.0.0.1:8787] [--data-root ../witness-scan]
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from backend import cache  # noqa: E402

OUT = ROOT / "frontend" / "static-replay"
EVIDENCE = ROOT / "evidence"
LIMIT, RADIUS = 8, 100


def get(api: str, path: str) -> dict:
    with urllib.request.urlopen(api + path, timeout=60) as r:
        return json.load(r)


def scan_events(api: str, lat: float, lng: float, premises: list[dict]) -> list[dict]:
    recorded = cache.get_scan(lat, lng)
    want = min(LIMIT, len(premises))
    if not recorded or recorded[0].get("total") != want:  # the server would scan live: don't
        return [{"type": "start", "total": 0},
                {"type": "done", "cameras": 0, "unchecked": {p["id"]: {"checked": False} for p in premises}}]
    body = json.dumps({"lat": lat, "lng": lng, "premises": premises, "limit": LIMIT, "replay": True}).encode()
    req = urllib.request.Request(api + "/api/scan", body, {"Content-Type": "application/json"})
    out = []
    with urllib.request.urlopen(req, timeout=300) as r:
        for line in r:
            line = line.decode().strip()
            if line.startswith("data:"):
                out.append(json.loads(line[5:]))
    return out


def recorded_at(lat: float, lng: float) -> str:
    p = cache.CACHE_DIR / f"scan-{cache.key(lat, lng, 0)}.jsonl"
    if not p.exists():
        p = next(cache.CACHE_DIR.glob(f"biz-*-{cache.key(lat, lng, RADIUS)}.json"))
    return datetime.fromtimestamp(p.stat().st_mtime, timezone.utc).date().isoformat()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--api", default="http://127.0.0.1:8787")
    ap.add_argument("--data-root", type=Path, default=ROOT, help="checkout the server runs from (data/cache, evidence/)")
    args = ap.parse_args()
    api = args.api.rstrip("/")
    global EVIDENCE
    cache.CACHE_DIR = args.data_root / "data" / "cache"
    EVIDENCE = args.data_root / "evidence"
    if OUT.exists():
        shutil.rmtree(OUT)
    (OUT / "evidence").mkdir(parents=True)
    index = {}
    for c in json.loads((ROOT / "data" / "crashes.json").read_text()):
        lat, lng = c["lat"], c["lng"]
        k = cache.key(lat, lng, 0)
        enriched = cache.get_businesses(lat, lng, RADIUS, enriched=True) is not None
        biz = get(api, f"/api/businesses?lat={lat}&lng={lng}&radius={RADIUS}&enrich={str(enriched).lower()}")
        events = scan_events(api, lat, lng, biz.get("premises") or [])
        area = get(api, f"/api/area?lat={lat}&lng={lng}")
        for ev in events:
            for f in ("evidence_url", "evidence_zoom_url"):
                u = ev.get(f)
                if u and u.startswith("/evidence/"):
                    shutil.copy2(EVIDENCE / u.split("/")[-1], OUT / "evidence" / u.split("/")[-1])
                    ev[f] = "static-replay" + u  # relative to the page
        d = OUT / k
        d.mkdir()
        for name, data in (("businesses", biz), ("scan", events), ("area", area)):
            (d / f"{name}.json").write_text(json.dumps(data), encoding="utf-8")
        index[k] = {"lat": lat, "lng": lng, "recorded": recorded_at(lat, lng)}
        print(f"{k}: {len(biz.get('premises') or [])} places, {len(events)} events")
    (OUT / "index.json").write_text(json.dumps(index, indent=1), encoding="utf-8")
    size = sum(p.stat().st_size for p in OUT.rglob("*") if p.is_file())
    print(f"total {size / 1e6:.1f} MB")


if __name__ == "__main__":
    main()
