import pytest
from ticker.routes import UNKNOWN, Route, check

pytestmark = pytest.mark.usefixtures("seattle")  # HOME_AIRPORT=SEA,Seattle,...

SEA = ("SEA", "Seattle", 47.4502, -122.3088)
LAS = ("LAS", "Las Vegas", 36.0801, -115.152)
SFO = ("SFO", "San Francisco", 37.619, -122.375)
LAX = ("LAX", "Los Angeles", 33.9425, -118.408)
OAK = ("OAK", "Oakland", 37.7213, -122.2208)
ANC = ("ANC", "Anchorage", 61.1743, -149.9963)
PAE = ("PAE", "Everett", 47.9063, -122.282)

# On SEA's south-flow final over downtown Seattle, descending.
FINAL = {"lat": 47.60, "lon": -122.32, "alt_baro": 3000, "baro_rate": -800}


def test_plausible_route_kept():
    v = check(Route.of("Alaska", LAS, SEA), FINAL)
    assert [s.code for s in v.stops] == ["LAS", "SEA"] and v.leg == 0


def test_stale_route_on_final_becomes_landing_at_sea():
    v = check(Route.of("SkyWest", SFO, LAX), FINAL)
    assert v.stops[0] is UNKNOWN and v.stops[1].code == "SEA" and v.leg == 0


def test_nearby_but_wrong_route_on_final_becomes_landing_at_sea():
    v = check(Route.of("Horizon", PAE, LAS), FINAL)
    assert v.stops[1].code == "SEA"


def test_multi_hop_picks_the_arriving_leg():
    v = check(Route.of("Southwest", OAK, SEA, ANC), FINAL)
    assert [s.code for s in v.stops] == ["OAK", "SEA", "ANC"] and v.leg == 0


def test_multi_hop_climbing_out_picks_the_departing_leg():
    v = check(Route.of("Southwest", OAK, SEA, ANC), {**FINAL, "baro_rate": 1500})
    assert v.leg == 1


def test_stale_route_at_cruise_is_dropped():
    assert check(Route.of("Delta", SFO, LAX), {**FINAL, "alt_baro": 35000, "baro_rate": 0}) is None


def test_route_without_positions_is_shown_unchecked():
    v = check(Route.of("Cathay", ("HKG", "Hong Kong"), ("LAX", "Los Angeles")), FINAL)
    assert v.leg is None and len(v.stops) == 2


def test_level_jet_in_the_pattern_is_landing_at_sea():
    v = check(Route.of("Horizon", SFO, LAX), {**FINAL, "baro_rate": 0, "category": "A3"})
    assert v.stops[1].code == "SEA"


def test_level_light_plane_is_not_assumed_to_land():
    assert check(None, {**FINAL, "baro_rate": 0, "category": "A1"}) is None
