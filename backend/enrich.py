"""Fill in missing business contact details with Claude + server-side web search.

enrich(premises, crash) looks up businesses (never residences) that are missing a
phone, a website/email, or a ZIP. Values are only accepted when Claude returns
them with source URLs that the web search actually surfaced. Existing values are
never overwritten; a disagreement sets premise["contact_conflict"] = True.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
from pathlib import Path

MODELS = ["claude-sonnet-5-5", "claude-sonnet-5"]
CONCURRENCY = 4
TIMEOUT_S = 40
WEB_SEARCH_TOOL = {"type": "web_search_20250305", "name": "web_search", "max_uses": 3}

_client = None


def _load_key() -> str | None:
    if os.environ.get("ANTHROPIC_API_KEY"):
        return os.environ["ANTHROPIC_API_KEY"]
    env = Path(__file__).resolve().parent.parent / ".env"
    if env.exists():
        for line in env.read_text(encoding="utf-8").splitlines():
            k, _, v = line.partition("=")
            if k.strip() == "ANTHROPIC_API_KEY":
                return v.strip().strip('"').strip("'")
    return None


def _get_client():
    global _client
    if _client is None:
        import anthropic

        _client = anthropic.AsyncAnthropic(api_key=_load_key(), max_retries=1)
    return _client


def needs_lookup(p: dict) -> bool:
    if p.get("kind") != "business":
        return False
    addr = p.get("address") or {}
    return not p.get("phone") or not (p.get("website") or p.get("email")) or not addr.get("zip")


def _prompt(p: dict, crash: dict) -> str:
    addr = (p.get("address") or {}).get("full") or ""
    return (
        f"Find the public contact details of this exact business at this exact location.\n"
        f"Name: {p.get('name')}\nAddress (may be partial): {addr or 'unknown'}\n"
        f"Coordinates: {p.get('lat', crash.get('lat'))}, {p.get('lng', crash.get('lng'))}\n\n"
        "Search the web. Only report values you saw on a page about THIS location "
        "(not another branch). Use null for anything not found.\n"
        "Reply with ONLY a JSON object, no prose:\n"
        '{"phone": str|null, "website": str|null, "email": str|null, '
        '"address_full": "number street, city, ST ZIP"|null, "zip": "5 digits"|null, '
        '"source_urls": [urls of pages that show these values]}'
    )


def _parse_json(text: str) -> dict | None:
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        return None
    try:
        return json.loads(m.group(0))
    except json.JSONDecodeError:
        return None


async def _ask_claude(p: dict, crash: dict) -> tuple[dict | None, set[str]]:
    """Return (parsed JSON, set of URLs the web search actually returned/cited)."""
    import anthropic

    client = _get_client()
    last_err: Exception | None = None
    for model in MODELS:
        try:
            resp = await client.messages.create(
                model=model,
                max_tokens=1024,
                tools=[WEB_SEARCH_TOOL],
                messages=[{"role": "user", "content": _prompt(p, crash)}],
            )
            break
        except anthropic.NotFoundError as e:
            last_err = e
            continue
    else:
        raise last_err  # type: ignore[misc]

    seen: set[str] = set()
    texts: list[str] = []
    for block in resp.content:
        btype = getattr(block, "type", "")
        if btype == "web_search_tool_result":
            content = getattr(block, "content", None)
            if isinstance(content, list):
                for r in content:
                    url = getattr(r, "url", None)
                    if url:
                        seen.add(url)
        elif btype == "text":
            texts.append(block.text)
            for c in getattr(block, "citations", None) or []:
                url = getattr(c, "url", None)
                if url:
                    seen.add(url)
    return _parse_json("".join(texts)), seen


def _norm(field: str, v: str) -> str:
    v = str(v).strip().lower()
    if field == "phone":
        d = re.sub(r"\D", "", v)
        return d[-10:]
    if field == "website":
        v = re.sub(r"^https?://", "", v)
        v = re.sub(r"^www\.", "", v)
        return v.rstrip("/")
    if field == "zip":
        return v[:5]
    return v


def _clean(field: str, v) -> str | None:
    if v is None:
        return None
    v = str(v).strip()
    if not v or v.lower() in ("null", "none", "n/a", "unknown"):
        return None
    if field == "zip":
        m = re.search(r"\b(\d{5})(?:-\d{4})?\b", v)
        return m.group(1) if m else None
    if field == "phone" and len(re.sub(r"\D", "", v)) < 10:
        return None
    if field == "email" and "@" not in v:
        return None
    if field == "website" and not v.startswith("http"):
        v = "https://" + v
    return v


def merge(p: dict, found: dict | None, seen_urls: set[str] | None = None) -> dict:
    """Merge looked-up values into premise p (in place) under the rules above."""
    if not found:
        return p
    urls = [u for u in (found.get("source_urls") or []) if isinstance(u, str) and u.startswith("http")]
    if seen_urls is not None:
        urls = [u for u in urls if u in seen_urls]
    if not urls:
        return p  # nothing came with a verifiable source: accept nothing

    addr = p.setdefault("address", {}) or {}
    p["address"] = addr
    accepted = False
    conflict = False

    def put(field: str, current, setter):
        nonlocal accepted, conflict
        new = _clean(field, found.get(field))
        if new is None:
            return
        if current:
            if _norm(field, current) != _norm(field, new):
                conflict = True
            return
        setter(new)
        accepted = True

    put("phone", p.get("phone"), lambda v: p.__setitem__("phone", v))
    put("website", p.get("website"), lambda v: p.__setitem__("website", v))
    put("email", p.get("email"), lambda v: p.__setitem__("email", v))
    put("zip", addr.get("zip"), lambda v: addr.__setitem__("zip", v))
    # Full address only fills a gap; it never rewrites a known one.
    full = _clean("address_full", found.get("address_full"))
    if full and not addr.get("full"):
        addr["full"] = full
        accepted = True
    # Keep the mailable full address in step with a newly filled ZIP.
    if addr.get("zip") and addr.get("full") and addr["zip"] not in addr["full"]:
        addr["full"] = f'{addr["full"].rstrip(", ")} {addr["zip"]}'

    if accepted:
        srcs = p.setdefault("sources", [])
        if "web_search" not in srcs:
            srcs.append("web_search")
        p["contact_sources"] = sorted(set(p.get("contact_sources") or []) | set(urls))
    if conflict:
        p["contact_conflict"] = True
    return p


try:
    from backend import westkite
    from backend.sitescrape import scrape_contacts
except ImportError:  # tests import this module with backend/ on sys.path
    import westkite
    from sitescrape import scrape_contacts


async def enrich(premises: list[dict], crash: dict, limit: int = 15) -> list[dict]:
    # Property records (owner of record) run alongside the contact lookups.
    await asyncio.gather(_contacts(premises, crash, limit), westkite.enrich(premises))
    return premises


async def _contacts(premises: list[dict], crash: dict, limit: int) -> None:
    # Fast first: read the business's own site, then web-search what is still missing.
    await scrape_contacts(premises)
    targets = [p for p in premises if needs_lookup(p) and not (p.get("phone") and p.get("website"))]
    targets = targets[:limit]
    no_site = {id(p) for p in targets if not p.get("website")}
    sem = asyncio.Semaphore(CONCURRENCY)

    async def one(p: dict):
        async with sem:
            try:
                found, seen = await asyncio.wait_for(_ask_claude(p, crash), TIMEOUT_S)
            except Exception:  # timeout, API error, bad JSON: skip this one
                return
            merge(p, found, seen)

    await asyncio.gather(*(one(p) for p in targets))
    await scrape_contacts([p for p in targets if id(p) in no_site and p.get("website")])
