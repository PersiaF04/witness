"""Spend guard: tunnelled live scans are capped, cached replays and local calls are not."""
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from backend import app as appmod, cache, guard


class Req:
    def __init__(self, ip=None, host="127.0.0.1"):
        self.headers = {"cf-connecting-ip": ip} if ip else {}
        self.client = type("C", (), {"host": host})()


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    monkeypatch.setenv("WITNESS_PUBLIC_SCAN_LIMIT", "6")
    monkeypatch.setenv("WITNESS_PUBLIC_SCAN_LIMIT_PER_IP", "2")
    guard.reset()
    yield
    guard.reset()


def test_local_and_cached_are_unlimited():
    for i in range(20):
        guard.check(Req(), 1.0 + i, 2.0, cached=False)  # loopback, no proxy header
        guard.check(Req("9.9.9.9"), 1.0 + i, 2.0, cached=True)


def test_per_ip_cap_is_two_an_hour():
    guard.check(Req("1.1.1.1"), 1.0, 2.0, False, now=0)
    guard.check(Req("1.1.1.1"), 1.1, 2.0, False, now=1)
    guard.check(Req("1.1.1.1"), 1.0, 2.0, False, now=2)  # same coordinate again: free
    with pytest.raises(HTTPException) as e:
        guard.check(Req("1.1.1.1"), 1.2, 2.0, False, now=3)
    assert e.value.status_code == 429 and "try a sample crash" in e.value.detail
    guard.check(Req("1.1.1.1"), 1.2, 2.0, False, now=3700)  # an hour later


def test_global_cap_is_six_an_hour():
    for i in range(6):
        guard.check(Req(f"2.2.2.{i // 2}"), 1.0 + i, 2.0, False, now=0)
    with pytest.raises(HTTPException):
        guard.check(Req("3.3.3.3"), 9.0, 2.0, False, now=1)


def test_unset_or_zero_means_unlimited(monkeypatch):
    monkeypatch.delenv("WITNESS_PUBLIC_SCAN_LIMIT")
    monkeypatch.setenv("WITNESS_PUBLIC_SCAN_LIMIT_PER_IP", "0")
    for i in range(20):
        guard.check(Req("1.1.1.1"), 1.0 + i, 2.0, False, now=0)


def test_forwarded_for_counts_as_tunnelled():
    r = Req()
    r.headers = {"x-forwarded-for": "4.4.4.4, 10.0.0.1"}
    assert guard.client_ip(r) == "4.4.4.4"


def test_scan_endpoint_returns_429_in_plain_words(monkeypatch):
    monkeypatch.setattr(cache, "get_scan", lambda lat, lng: None)
    for i in range(6):
        guard._admitted[f"k{i}"] = (__import__("time").time(), "x")
    c = TestClient(appmod.app)
    r = c.post("/api/scan", json={"lat": 5.0, "lng": 6.0}, headers={"Cf-Connecting-Ip": "5.5.5.5"})
    assert r.status_code == 429
    assert r.json()["detail"] == guard.MESSAGE
    assert c.get("/api/health").json() == {"ok": True}
    pre = c.options("/api/health", headers={"Origin": "https://witness-footage.vercel.app",
                                           "Access-Control-Request-Method": "GET"})
    assert pre.headers["access-control-allow-origin"] == "https://witness-footage.vercel.app"
