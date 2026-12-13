"""Spend guard for the public demo: requests that came through the tunnel get a live-scan cap.

Cached sample coordinates replay for free. A new coordinate (live scan or uncached West Kite
lookup) counts once per hour: at most 6 an hour in total and 2 an hour per client IP.
Requests from this machine (loopback, no proxy headers) are never limited.
"""
from __future__ import annotations

import time

from fastapi import HTTPException, Request

GLOBAL_PER_HOUR = 6
PER_IP_PER_HOUR = 2
WINDOW_S = 3600.0
MESSAGE = "Live scans are limited on the public demo — try a sample crash"

_admitted: dict[str, tuple[float, str]] = {}  # coordinate key -> (time, client ip)


def client_ip(request: Request) -> str | None:
    """The caller's IP when the request came through a tunnel or proxy, else None (local)."""
    h = request.headers
    if h.get("cf-connecting-ip"):
        return h["cf-connecting-ip"].strip()
    if h.get("x-forwarded-for"):
        return h["x-forwarded-for"].split(",")[0].strip()
    host = request.client.host if request.client else ""
    if host in ("127.0.0.1", "::1", "localhost", "testclient"):
        return None
    return host or "unknown"


def coord_key(lat: float, lng: float) -> str:
    return f"{lat:.4f},{lng:.4f}"


def check(request: Request, lat: float, lng: float, cached: bool, now: float | None = None) -> None:
    """Raise 429 when a tunnelled request would start new paid work past the cap."""
    ip = client_ip(request)
    if ip is None or cached:
        return
    now = time.time() if now is None else now
    for k, (t, _) in list(_admitted.items()):
        if now - t > WINDOW_S:
            del _admitted[k]
    k = coord_key(lat, lng)
    if k in _admitted:  # same coordinate already paid for this hour: its follow-up calls are free
        return
    if len(_admitted) >= GLOBAL_PER_HOUR or sum(1 for _, i in _admitted.values() if i == ip) >= PER_IP_PER_HOUR:
        raise HTTPException(429, MESSAGE)
    _admitted[k] = (now, ip)


def reset() -> None:
    _admitted.clear()
