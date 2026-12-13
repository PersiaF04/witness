"""Fill missing business phone/email from the business's own website (never residences).

Same merge rules as enrich.py: never overwrite; a different value sets contact_conflict.
"""
from __future__ import annotations

import asyncio
import json
import re
from collections import Counter
from html.parser import HTMLParser
from urllib.parse import urljoin, urlparse

import httpx

UA = "witness-hackathon/0.1"
PHONE_RE = re.compile(r"\(?\b([2-9]\d{2})\)?[\s.\-]*(\d{3})[\s.\-]*(\d{4})\b")
LINK_WORDS = ("contact", "location", "visit")


class _Page(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links, self.tels, self.mails, self.ld, self.text = [], [], [], [], []
        self._a = self._ld = self._skip = None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "a" and a.get("href"):
            h = a["href"].strip()
            if h.lower().startswith("tel:"):
                self.tels.append((h[4:], len(self.text)))
            elif h.lower().startswith("mailto:"):
                self.mails.append(h[7:].split("?")[0])
            self._a = [h, ""]
            self.links.append(self._a)
        elif tag == "script" and "ld+json" in (a.get("type") or ""):
            self._ld = []
        elif tag in ("script", "style"):
            self._skip = True

    def handle_endtag(self, tag):
        if tag == "script" and self._ld is not None:
            self.ld.append("".join(self._ld))
            self._ld = None
        if tag in ("script", "style"):
            self._skip = None
        if tag == "a":
            self._a = None

    def handle_data(self, data):
        if self._ld is not None:
            self._ld.append(data)
        elif not self._skip:
            self.text.append(data)
            if self._a is not None:
                self._a[1] += data


def fmt(raw: str) -> str | None:
    d = re.sub(r"\D", "", raw or "")[-10:]
    return f"({d[:3]}) {d[3:6]}-{d[6:]}" if len(d) == 10 else None


def _ld_nodes(blob):
    if isinstance(blob, list):
        for x in blob:
            yield from _ld_nodes(x)
    elif isinstance(blob, dict):
        yield blob
        for k in ("@graph", "location", "subOrganization", "department"):
            yield from _ld_nodes(blob.get(k))


def extract(html: str, street_no: str | None = None) -> tuple:
    """Return (phone, email, links) from one page, choosing the best candidate."""
    pg = _Page()
    pg.feed(html)
    cands: list[tuple[str, str]] = []  # (phone, nearby text for location matching)
    emails = list(pg.mails)
    for raw in pg.ld:
        try:
            for n in _ld_nodes(json.loads(raw)):
                addr = json.dumps(n.get("address") or "")
                if fmt(n.get("telephone")):
                    cands.append((fmt(n["telephone"]), addr))
                if isinstance(n.get("email"), str):
                    emails.append(n["email"].removeprefix("mailto:"))
        except (ValueError, AttributeError):
            continue
    for raw, i in pg.tels:
        if fmt(raw):
            cands.append((fmt(raw), " ".join(pg.text[max(0, i - 2): i + 1])))
    if not cands:
        text = " ".join(pg.text)
        for m in PHONE_RE.finditer(text):
            near = text[max(0, m.start() - 60): m.start()].lower()
            if "call" in near or "phone" in near or "tel" in near:
                cands.append((fmt(m.group(0)), text[max(0, m.start() - 200): m.end() + 200]))
    phone = None
    if cands:
        if street_no:
            local = [c for c in cands if re.search(rf"\b{re.escape(street_no)}\b", c[1])]
            cands = local or cands
        areas = Counter(c[0][1:4] for c in cands)
        phone = max(cands, key=lambda c: areas[c[0][1:4]])[0]  # max keeps first on ties
    email = next((e.strip() for e in emails if "@" in e), None)
    return phone, email, pg.links


def _merge(p: dict, phone, email, url: str) -> None:
    accepted = False
    for field, new, norm in (("phone", phone, lambda v: re.sub(r"\D", "", v)[-10:]),
                             ("email", email, lambda v: v.strip().lower())):
        if not new:
            continue
        if p.get(field):
            if norm(p[field]) != norm(new):
                p["contact_conflict"] = True
            continue
        p[field] = new
        accepted = True
    if accepted:
        srcs = p.setdefault("sources", [])
        if "website" not in srcs:
            srcs.append("website")
        p["contact_sources"] = sorted(set(p.get("contact_sources") or []) | {url})


async def _one(client: httpx.AsyncClient, p: dict) -> None:
    m = re.match(r"\s*(\d+)", (p.get("address") or {}).get("line") or "")
    street_no = m.group(1) if m else None
    url = p["website"]
    r = await client.get(url)
    phone, email, links = extract(r.text, street_no)
    if not phone and not email:
        host = urlparse(str(r.url)).netloc
        for href, text in links:
            nxt = urljoin(str(r.url), href)
            if urlparse(nxt).netloc == host and any(w in (href + text).lower() for w in LINK_WORDS):
                url = nxt
                phone, email, _ = extract((await client.get(nxt)).text, street_no)
                break
    _merge(p, phone, email, url)


def wants(p: dict) -> bool:
    return (p.get("kind") == "business" and str(p.get("website") or "").startswith("http")
            and not (p.get("phone") and p.get("email")))


async def scrape_contacts(premises: list[dict], limit: int = 20) -> list[dict]:
    targets = [p for p in premises if wants(p)][:limit]
    if not targets:
        return premises
    sem = asyncio.Semaphore(8)
    async with httpx.AsyncClient(timeout=6, follow_redirects=True, headers={"User-Agent": UA}) as client:
        async def guarded(p):
            async with sem:
                try:
                    await asyncio.wait_for(_one(client, p), 15)
                except Exception:
                    pass
        await asyncio.gather(*(guarded(p) for p in targets))
    return premises
