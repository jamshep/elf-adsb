import gzip
import io
import json
from pathlib import Path
from zoneinfo import ZoneInfo

from PIL import Image

from ticker.events import BoeingWatch, ChinookWatch, is_chinook
from ticker.feed import distance_nm
from ticker.live import Live
from ticker.names import describe
from ticker.render import load_profiles
from ticker.silhouettes import shape_for
from ticker.store import Store

FIXTURES = Path(__file__).parent / "fixtures"
PROFILES = load_profiles()
TZ = ZoneInfo("America/Los_Angeles")


def snaps(name="chinook_12-08883_20261202.jsonl.gz"):
    with gzip.open(FIXTURES / name, "rt") as f:
        return [json.loads(line) for line in f]


def closest_point(s):
    """Where the helicopter was lowest: stands in for the station, like test_boeing does."""
    a = min((x for snap in s for x in snap["aircraft"]), key=lambda a: a["alt_baro"])
    return a["lat"], a["lon"]


def test_fixture_is_the_army_chinook():
    a = snaps()[0]["aircraft"][0]
    assert (a["r"], a["t"], a["desc"]) == ("12-08883", "H47", "BOEING-VERTOL CH-47 Chinook")


def test_is_chinook():
    assert is_chinook({"t": "H47"})
    assert is_chinook({"t": "CH47"})
    assert is_chinook({"desc": "BOEING-VERTOL CH-47 Chinook"})
    assert not is_chinook({"t": "H60", "desc": "SIKORSKY UH-60 Black Hawk"})


def test_named_and_drawn_as_a_chinook():
    row = describe({"hex": "ae531c", "r": "12-08883", "t": "H47", "dbFlags": 1, "alt_baro": 1250})
    assert (row.model, row.icon, row.badge) == ("CH-47 Chinook", "heli", "MILITARY")
    assert shape_for("H47").rotors == 2


def test_near_and_overhead():
    s = snaps()
    w = ChinookWatch(*closest_point(s))
    near_seen = overhead_seen = False
    for snap in s:
        w.update(snap)
        near_seen |= bool(w.near())
        overhead_seen |= w.overhead() is not None
    assert near_seen and overhead_seen
    assert w.count_since(0) == 1
    # Boeing's watch ignores it.
    b = BoeingWatch(*closest_point(s))
    for snap in s:
        b.update(snap)
    assert b.near() == [] and b.count_since(0) == 0


def test_far_away_is_not_near():
    s = snaps()
    lat, lon = closest_point(s)
    w = ChinookWatch(lat + 0.3, lon)  # 18 nm north
    for snap in s:
        w.update(snap)
    assert all(distance_nm(lat + 0.3, lon, a["lat"], a["lon"]) > ChinookWatch.NEAR_NM
               for snap in s for a in snap["aircraft"])
    assert w.count_since(0) == 0


def test_live_shows_the_chinook_card_and_counts_it(tmp_path, monkeypatch):
    s = snaps()
    st = Store(tmp_path / "t.sqlite")
    live = Live(*closest_point(s), PROFILES, TZ, store=st)
    kinds, overhead_png = set(), None
    import ticker.live

    for snap in s:
        monkeypatch.setattr(ticker.live.time, "time", lambda t=snap["now"]: t)  # each frame drawn live
        scene = live.ingest(snap)
        if scene.special:
            kinds.add(scene.special.kind)
            if scene.special.overhead and overhead_png is None:
                overhead_png = live.image("lcd_7in").body
    assert kinds == {"chinook"}
    assert scene.footers[(5, 10000)].endswith("· 1 Chinook")
    assert Image.open(io.BytesIO(overhead_png)).size == (800, 480)
    # The count survives a restart.
    live.flush()
    t = s[-1]["now"] + 30
    monkeypatch.setattr(ticker.live.time, "time", lambda: t)
    again = Live(*closest_point(s), PROFILES, TZ, store=Store(tmp_path / "t.sqlite"))
    assert again.ingest({"now": t, "aircraft": []}).footers[(5, 10000)].endswith("· 1 Chinook")


def test_a_chinook_beats_a_boeing_test():
    chinook = snaps()
    boeing = snaps("boeing_boe003_20261118.jsonl.gz")
    lat, lon = closest_point(chinook)
    # Move the Boeing flight's track so it passes near the same spot, then merge the two.
    b0 = boeing[len(boeing) // 2]["aircraft"][0]
    dlat, dlon = lat - b0["lat"], lon - b0["lon"]
    live = Live(lat, lon, PROFILES, TZ)
    t0 = chinook[len(chinook) // 2]["now"]
    for i, snap in enumerate(boeing):
        moved = [dict(a, lat=a["lat"] + dlat, lon=a["lon"] + dlon) for a in snap["aircraft"]]
        c = chinook[len(chinook) // 2 + i - len(boeing) // 2] if 0 <= len(chinook) // 2 + i - len(boeing) // 2 < len(chinook) else {"aircraft": []}
        scene = live.ingest({"now": t0 + (i - len(boeing) // 2) * 15, "aircraft": moved + [
            dict(a, seen_pos=0) for a in c["aircraft"]]})
    assert {k: w.near() != [] for k, w in live.spots.items()} == {"chinook": True, "boeing": True}
    assert scene.special.kind == "chinook"
    assert "· 1 Boeing test · 1 Chinook" in scene.footers[(5, 10000)]
