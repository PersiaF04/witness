"""Disk cache for the slow calls: business lists and completed scans, keyed by place."""
from __future__ import annotations

import json
from pathlib import Path

CACHE_DIR = Path(__file__).resolve().parent.parent / "data" / "cache"


def key(lat: float, lng: float, radius: int = 100) -> str:
    return f"{lat:.5f}_{lng:.5f}_{int(radius)}".replace("-", "m")


def _path(name: str) -> Path:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    return CACHE_DIR / name


def get_businesses(lat: float, lng: float, radius: int, enriched: bool) -> dict | None:
    """Enriched entry if present; the plain one only when plain is acceptable."""
    for kind in (["enriched"] if enriched else ["enriched", "plain"]):
        p = _path(f"biz-{kind}-{key(lat, lng, radius)}.json")
        if p.exists():
            return json.loads(p.read_text(encoding="utf-8"))
    return None


def put_businesses(lat: float, lng: float, radius: int, data: dict, enriched: bool) -> None:
    kind = "enriched" if enriched else "plain"
    p = _path(f"biz-{kind}-{key(lat, lng, radius)}.json")
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(data), encoding="utf-8")
    tmp.replace(p)


def get_scan(lat: float, lng: float) -> list[dict] | None:
    p = _path(f"scan-{key(lat, lng, 0)}.jsonl")
    if not p.exists():
        return None
    return [json.loads(line) for line in p.read_text(encoding="utf-8").splitlines() if line.strip()]


def put_scan(lat: float, lng: float, events: list[dict]) -> None:
    """Only a completed scan (ends with a done event) is worth replaying."""
    if not events or events[-1].get("type") != "done" or not events[0].get("total"):
        return
    if any(str(e.get("where", "")).startswith("Could not check") for e in events):
        return  # a failed check must be retried, not replayed as "no camera"
    p = _path(f"scan-{key(lat, lng, 0)}.jsonl")
    tmp = p.with_suffix(".tmp")
    tmp.write_text("".join(json.dumps(e) + "\n" for e in events), encoding="utf-8")
    tmp.replace(p)
