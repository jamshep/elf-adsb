import pytest

from ticker import basemap, region
from ticker.routes import UNKNOWN, Route, check

SEATTLE_ENV = {
    "HOME_AIRPORT": "SEA,Seattle,47.4502,-122.3088",
    "OTHER_AIRPORTS": "bfi, PAE",
    "AIRPORT_MAP_LABELS": "SEA=Sea-Tac,BFI=Boeing Field",
    "BASEMAP": "puget_sound",
}
# Descending on SEA's final over downtown, with no route.
FINAL = {"lat": 47.60, "lon": -122.32, "alt_baro": 3000, "baro_rate": -800}
DENVER = (39.74, -104.99)


def test_parses_a_full_region():
    r = region.from_env(SEATTLE_ENV)
    assert r.home == region.HomeAirport("SEA", "Seattle", 47.4502, -122.3088)
    assert r.by_code == {"BFI", "PAE"}
    assert dict(r.map_labels) == {"SEA": "Sea-Tac", "BFI": "Boeing Field"}
    assert r.basemap == "puget_sound"


def test_everything_is_optional():
    assert region.from_env({}) == region.Region()


@pytest.mark.parametrize("env", [{"HOME_AIRPORT": "SEA,47.45,-122.31"},
                                 {"HOME_AIRPORT": "SEA,Seattle,north,-122.31"},
                                 {"AIRPORT_MAP_LABELS": "SEA Sea-Tac"}])
def test_bad_settings_name_themselves(env):
    with pytest.raises(ValueError, match=next(iter(env))):
        region.from_env(env)


def test_map_labels_default_to_the_configured_codes():
    r = region.from_env({k: v for k, v in SEATTLE_ENV.items() if k != "AIRPORT_MAP_LABELS"})
    assert r.map_label(("SEA", "KSEA")) == "SEA" and r.map_label(("BFI", "KBFI")) == "BFI"
    assert r.map_label(("RNT", "KRNT")) is None
    labeled = region.from_env(SEATTLE_ENV)
    assert labeled.map_label((None, "KSEA")) is None and labeled.map_label(("SEA", "KSEA")) == "Sea-Tac"


def test_settings_reads_dotenv_under_the_environment(tmp_path, monkeypatch):
    dotenv = tmp_path / ".env"
    dotenv.write_text("# comment\nHOME_AIRPORT=SEA,Seattle,47.45,-122.31  # trailing\nBASEMAP='mine'\nFEEDER_TZ=x\n")
    monkeypatch.setenv("FEEDER_TZ", "America/Denver")
    env = region.settings(dotenv)
    assert env["HOME_AIRPORT"] == "SEA,Seattle,47.45,-122.31"
    assert env["BASEMAP"] == "mine" and env["FEEDER_TZ"] == "America/Denver"


def test_home_takes_its_city_and_others_lose_theirs(seattle):
    v = check(Route.of("Alaska", ("BFI", "Seattle", 47.53, -122.30), ("SEA", "SeaTac", 47.4502, -122.3088)),
              {**FINAL, "lat": 47.50})
    assert [(s.code, s.city) for s in v.stops] == [("BFI", None), ("SEA", "Seattle")]


def test_without_a_region_routes_pass_through_and_nothing_is_guessed():
    route = Route.of("Alaska", ("LAS", "Las Vegas", 36.08, -115.15), ("SEA", "SeaTac", 47.4502, -122.3088))
    assert [s.city for s in check(route, FINAL).stops] == ["Las Vegas", "SeaTac"]
    assert check(None, FINAL) is None


def test_with_a_home_airport_an_unrouted_arrival_is_landing_there(seattle):
    v = check(None, FINAL)
    assert v.stops[0] is UNKNOWN and (v.stops[1].code, v.stops[1].city) == ("SEA", "Seattle")


def test_basemap_covers_only_stations_inside_it(seattle):
    assert basemap.covers((47.60, -122.30))
    assert not basemap.covers(DENVER)
    assert not basemap.covers((48.09, -122.30))  # inside the bbox, but the map's edge would run off it


def test_a_missing_basemap_gives_a_plain_map():
    region.use(region.Region(basemap="nowhere"))
    assert not basemap.covers((47.60, -122.30))
