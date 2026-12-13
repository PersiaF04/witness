"""Offline tests for the area card: West Kite is mocked with httpx.MockTransport."""
import asyncio

import httpx
import pytest

from backend import area

LOOKUP = {"data": {"results": {
    "activity": {
        "workers": {"status": "ok", "one_mile": {"withheld": False, "jobs": 30714}},
        "traffic": {"status": "ok", "frontage": [{"road_name": "Congress Ave S", "aadt": 12437}]},
        "transit": {"status": "ok", "stops": 4, "modes": ["bus"], "providers": ["Capital Metro"],
                    "nearest_stop": {"name": "Soco Station (NB)", "distance_ft": 330}},
    },
    "crime": {"geography": {"place": {"name": "Austin city"}}, "agency": {"jurisdiction": "Austin city", "years": [
        {"year": 2025, "months_reported": 12, "rate_per_1000": {"property": 30.9},
         "us_rate_per_1000": {"property": 15.42}},
        {"year": 2026, "months_reported": 11, "rate_per_1000": {"property": 1.0},
         "us_rate_per_1000": {"property": 15.42}}]}},
    "zoning_districts": {"district": {"class": "commercial", "class_label": "Commercial"}},
    "places": {"total": 97, "categories": [{"category": "shopping", "places": 33}]},
}}, "billing": {"charged_usd": 0.022}}
SALES = {"data": {"items": [{"address": "1401 S CONGRESS AVE", "sale_date": "2026-05-02"}]},  # keep within a year
         "billing": {"charged_usd": 0.001}}


@pytest.fixture(autouse=True)
def tmp_cache(tmp_path, monkeypatch):
    monkeypatch.setattr(area, "CACHE_DIR", tmp_path)
    monkeypatch.setenv("WESTKITE_API_KEY", "test-key")


def _client(handler):
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def _handler(calls, lookup_status=200):
    def h(req: httpx.Request):
        calls.append(req)
        assert req.headers["Authorization"] == "Bearer test-key"
        if req.url.path.endswith("/lookup"):
            assert "max_cost_usd" in req.url.params and "Idempotency-Key" in req.headers
            return httpx.Response(lookup_status, json=LOOKUP if lookup_status == 200 else {"error": "x"})
        if req.url.path.endswith("/search"):
            return httpx.Response(200, json={"data": {"results": [{"id": "property:abc"}]}})
        if req.url.path.endswith("/find/sales"):
            assert req.url.params["near"] == "property:abc" and "max_cost_usd" in req.url.params
            return httpx.Response(200, json=SALES)
        return httpx.Response(404)
    return h


def test_bullets_frame_each_fact_as_footage():
    calls = []
    out = asyncio.run(area.area(30.2496, -97.7494, _client(_handler(calls))))
    ids = [b["id"] for b in out["bullets"]]
    assert ids == ["traffic", "crime", "land_use", "transit", "sales"]
    text = {b["id"]: b["text"] for b in out["bullets"]}
    assert "12,437 vehicles" in text["traffic"] and "Austin transportation department" in text["traffic"]
    assert "2.0x the US rate (2025)" in text["crime"]  # partial 2026 year is skipped
    assert text["land_use"].startswith("Zoned commercial, 97 businesses")
    assert "Capital Metro" in text["transit"]
    assert "new owner since 2026-05-02" in text["sales"]
    assert all(b["source"] == "West Kite" for b in out["bullets"])
    assert abs(area.spent() - 0.023) < 1e-9


def test_second_call_is_served_from_disk_for_free():
    calls = []
    asyncio.run(area.area(30.24961, -97.74941, _client(_handler(calls))))
    n = len(calls)
    again = asyncio.run(area.area(30.24962, -97.74939, _client(_handler(calls))))
    assert len(calls) == n and len(again["bullets"]) == 5


def test_errors_and_gaps_show_nothing_not_broken_rows():
    calls = []
    out = asyncio.run(area.area(1.0, 2.0, _client(_handler(calls, lookup_status=500))))
    assert [b["id"] for b in out["bullets"]] == ["sales"]
    assert not list(area.CACHE_DIR.glob("area-1.0000*"))  # a failed answer is not cached
    raw = {"lookup": {"results": {"activity": {"traffic": {"status": "not_covered"},
                                               "transit": {"status": "ok", "stops": 0}},
                                  "crime": {"agency": {"years": []}}}}}
    assert area.bullets(raw) == []


def test_spend_cap_stops_live_calls(monkeypatch):
    monkeypatch.setattr(area, "SPEND_CAP_USD", 0.01)
    area._charge(0.0)
    calls = []
    asyncio.run(area.area(5.0, 6.0, _client(_handler(calls))))
    paid = [c for c in calls if not c.url.path.endswith("/search")]
    assert not paid


def test_old_cached_sales_age_out():
    raw = {"sales": {"items": [{"address": "OLD", "sale_date": "2020-01-01"}]}}
    assert area.bullets(raw) == []


def test_in_flight_calls_count_against_the_cap(monkeypatch):
    monkeypatch.setattr(area, "SPEND_CAP_USD", 0.15)
    calls = []

    sync = _handler(calls)

    async def slow(req):  # hold each response open so the two lookups overlap
        await asyncio.sleep(0.05)
        return sync(req)

    async def two():
        c = _client(slow)
        return await asyncio.gather(area.fetch_raw(7.0, 8.0, c), area.fetch_raw(9.0, 10.0, c))

    asyncio.run(two())
    assert len([c for c in calls if c.url.path.endswith("/lookup")]) == 1
