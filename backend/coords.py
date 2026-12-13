"""Read a coordinate typed or pasted in any common form; None when it isn't one.

Accepts "30.2496, -97.7494", "30.2496 -97.7494", "30.2496° N, 97.7494° W",
DMS such as 30°14'58.6"N 97°44'57.8"W, and Google Maps URLs (@lat,lng / q=lat,lng / !3dLAT!4dLNG).
"""
from __future__ import annotations

import re
from urllib.parse import unquote

_NUM = r"[-+]?\d+(?:\.\d+)?"
_URL = [re.compile(rf"!3d({_NUM})!4d({_NUM})"),
        re.compile(rf"[?&](?:q|query|ll|center|destination)=({_NUM}),\s*({_NUM})"),
        re.compile(rf"@({_NUM}),({_NUM})")]
# One axis: degrees, optional minutes and seconds, optional hemisphere letter.
_AXIS = re.compile(
    rf"""({_NUM})\s*(?:°|º|deg|d)?\s*
         (?:(\d+(?:\.\d+)?)\s*(?:'|′|’|m)\s*)?
         (?:(\d+(?:\.\d+)?)\s*(?:"|″|”|''|s)\s*)?
         ([NSEW])?""", re.X | re.I)


class CoordError(ValueError):
    """The text looks like a coordinate but cannot be one."""


def _axes(text: str) -> list[float] | None:
    vals = []
    for m in _AXIS.finditer(text):
        if not m.group(0).strip():
            continue
        deg, mins, secs, hemi = m.groups()
        v = abs(float(deg)) + float(mins or 0) / 60 + float(secs or 0) / 3600
        neg = deg.startswith("-") or (hemi or "").upper() in ("S", "W")
        vals.append((-v if neg else v, (hemi or "").upper()))
    if len(vals) != 2:
        return None
    (a, ha), (b, hb) = vals
    if ha in ("E", "W") or hb in ("N", "S"):  # written longitude first
        a, b = b, a
    return [a, b]


def parse_coords(q: str) -> tuple[float, float] | None:
    s = unquote((q or "").strip())
    if not s:
        return None
    pair = None
    if "google." in s or "goo.gl" in s or s.startswith("http"):
        for rx in _URL:
            m = rx.search(s)
            if m:
                pair = [float(m.group(1)), float(m.group(2))]
                break
        if pair is None:
            return None
    elif re.fullmatch(r"[\s\d.,+\-°º′″'\"’”NSEWnsewdms]+", s) and re.search(r"\d", s):
        pair = _axes(s)
        if pair is None:
            return None
    else:
        return None
    lat, lng = pair
    if not -90 <= lat <= 90:
        raise CoordError(f"Latitude {lat:g} is out of range. It must be between -90 and 90.")
    if not -180 <= lng <= 180:
        raise CoordError(f"Longitude {lng:g} is out of range. It must be between -180 and 180.")
    return lat, lng
