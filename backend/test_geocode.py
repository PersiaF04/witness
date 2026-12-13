import asyncio

import pytest

from backend.coords import CoordError, parse_coords
from backend.places import geocode

AUSTIN = (30.2496, -97.7494)


@pytest.mark.parametrize("q", [
    "30.2496, -97.7494",
    "30.2496 -97.7494",
    "  30.2496,-97.7494 ",
    "30.2496° N, 97.7494° W",
    "30.2496N 97.7494W",
    "97.7494° W, 30.2496° N",
    "https://www.google.com/maps/@30.2496,-97.7494,17z",
    "https://www.google.com/maps?q=30.2496,-97.7494",
    "https://maps.google.com/?q=30.2496%2C-97.7494",
    "https://www.google.com/maps/place/X/@30.1,-97.1,17z/data=!3m1!4b1!4m6!3m5!1s0x0:0x0!8m2!3d30.2496!4d-97.7494",
])
def test_forms(q):
    lat, lng = parse_coords(q)
    assert (round(lat, 4), round(lng, 4)) == AUSTIN


def test_dms():
    lat, lng = parse_coords("30°14'58.6\"N 97°44'57.8\"W")
    assert abs(lat - 30.24961) < 1e-4 and abs(lng + 97.74939) < 1e-4


def test_southern_hemisphere():
    assert parse_coords("33.8688° S, 151.2093° E") == (-33.8688, 151.2093)


@pytest.mark.parametrize("q", ["95.1, -97.7", "30.2, -197.7", "91° N, 97° W"])
def test_out_of_range(q):
    with pytest.raises(CoordError, match="out of range"):
        parse_coords(q)


@pytest.mark.parametrize("q", ["1600 Main St, Houston, TX", "Austin", "", "100 S 1st St"])
def test_addresses_pass_through(q):
    assert parse_coords(q) is None


def test_geocode_uses_parser_without_network():
    out = asyncio.run(geocode("30°14'58.6\"N 97°44'57.8\"W"))
    assert round(out["lat"], 3) == 30.250 and round(out["lng"], 3) == -97.749
