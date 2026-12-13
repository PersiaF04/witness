"""Offline tests for the Mapillary source: no network, httpx is mocked."""
import httpx

from backend import mapillary

LAT, LNG = 30.2496, -97.7494
NOW = 1_765_000_000.0  # seconds
RECENT = (NOW - 86400 * 30) * 1000  # ms, a month old


def img(id_, lat, lng, cam=None, pano=False, captured=RECENT, computed=True):
    d = {"id": id_, "thumb_2048_url": f"https://img/{id_}.jpg", "is_pano": pano,
         "geometry": {"type": "Point", "coordinates": [lng, lat]}, "captured_at": captured}
    if cam is not None:
        d["computed_compass_angle" if computed else "compass_angle"] = cam
    return d


SOUTH = LAT - 20 / 111_320  # 20 m due south: the premises is at bearing 0


def test_bbox_is_radius_each_way():
    w, s, e, n = mapillary.bbox(LAT, LNG, 40)
    assert w < LNG < e and s < LAT < n
    assert abs(mapillary.distance_m(s, LNG, n, LNG) - 80) < 0.5
    assert abs(mapillary.distance_m(LAT, w, LAT, e) - 80) < 0.5


def test_heading_filter_keeps_facing_and_panos():
    images = [
        img("facing", SOUTH, LNG, cam=10),
        img("wrap", SOUTH, LNG, cam=350),  # 10 deg the other way round north
        img("away", SOUTH, LNG, cam=180),
        img("edge", SOUTH, LNG, cam=40),  # 40 > 35
        img("legacy", SOUTH, LNG, cam=20, computed=False),  # falls back to compass_angle
        img("pano", SOUTH, LNG, pano=True),
        img("noheading", SOUTH, LNG),
    ]
    ids = {v["id"] for v in mapillary.pick_views(images, LAT, LNG, max_n=10, now=NOW)}
    assert ids == {"facing", "wrap", "legacy", "pano"}


def test_scoring_prefers_aimed_mid_distance_recent():
    far = LAT - 60 / 111_320
    close = LAT - 3 / 111_320
    images = [
        img("old", SOUTH, LNG, cam=0, captured=(NOW - 86400 * 365 * 8) * 1000),
        img("far", far, LNG, cam=0),
        img("close", close, LNG, cam=0),
        img("skew", SOUTH, LNG, cam=30),
        img("best", SOUTH, LNG, cam=2),
    ]
    views = mapillary.pick_views(images, LAT, LNG, max_n=3, now=NOW)
    assert [v["id"] for v in views][0] == "best"
    assert len(views) == 3
    v = views[0]
    assert v["url"] == "https://img/best.jpg" and v["heading"] == 2.0
    assert v["viewer"].startswith("https://www.mapillary.com/app/?lat=")
    assert v["viewer"].endswith("&z=17&pKey=best&focus=photo")
    assert abs(v["lat"] - SOUTH) < 1e-9 and v["lng"] == LNG


def test_no_token_returns_empty(monkeypatch):
    monkeypatch.setattr(mapillary, "load_token", lambda: None)
    called = []
    client = httpx.Client(transport=httpx.MockTransport(lambda r: called.append(r)))
    assert mapillary.find_views(LAT, LNG, client=client) == []
    assert called == []


def test_find_views_queries_bbox_and_parses(monkeypatch):
    monkeypatch.setattr(mapillary, "load_token", lambda: "tok")
    seen = {}

    def handler(request):
        seen.update(dict(request.url.params))
        return httpx.Response(200, json={"data": [img("a", SOUTH, LNG, cam=0, captured=None)]})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    views = mapillary.find_views(LAT, LNG, radius_m=40, client=client)
    assert [v["id"] for v in views] == ["a"]
    w, s, e, n = (float(x) for x in seen["bbox"].split(","))
    assert w < LNG < e and s < LAT < n
    assert seen["access_token"] == "tok" and "is_pano" in seen["fields"]


def test_find_views_failure_is_empty(monkeypatch):
    monkeypatch.setattr(mapillary, "load_token", lambda: "tok")
    client = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(500)))
    assert mapillary.find_views(LAT, LNG, client=client) == []
