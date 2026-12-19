import datetime as dt
import gzip
import json
from pathlib import Path
from zoneinfo import ZoneInfo

from ticker.events import Airport, detect_go_arounds
from ticker.feed import iter_positions

FIXTURES = Path(__file__).parent / "fixtures"
PACIFIC = ZoneInfo("America/Los_Angeles")
SEA = Airport("SEA", 47.4502, -122.3088, 433)  # the fixture's airport

# Hand-checked from the tracks: each descended on the SEA 16 final, turned
# back up before the runway, and (where it stayed in range) came round again.
# Callsigns are the ones broadcast at the go-around. Several of these
# airframes later switched to their next departure's flight number on the
# ground, so key on hex too.
EXPECTED_2026_11_07 = {
    ("a7fdab", "ASA82", "20:44"),
    ("a2c087", "ASA322", "20:47"),
    ("a1427f", "AAL1211", "20:49"),
    ("a2e9a3", "SKW4618", "20:52"),
    ("ac7a5b", "ASA569", "20:56"),
    ("a59197", "UAL762", "20:58"),
    ("ac7d90", "SWA225", "21:05"),
}


def load_snapshots(name):
    with gzip.open(FIXTURES / name, "rt") as f:
        return [json.loads(line) for line in f]


def test_windy_night_finds_all_seven_go_arounds():
    events = detect_go_arounds(load_snapshots("sea_goarounds_20261107.jsonl.gz"), [SEA])
    got = {(e.hex, e.flight, dt.datetime.fromtimestamp(e.t, PACIFIC).strftime("%H:%M")) for e in events}
    assert got == EXPECTED_2026_11_07
    assert all(e.airport == "SEA" and e.low_dist_nm < 5 for e in events)


# --- synthetic tracks: one sample per 10 s, approaching SEA from the north ---

def snapshots_for(alts, start_nm=8.0, nm_per_sample=0.4):
    """One-aircraft snapshots. Each alt is feet or "ground"."""
    snaps = []
    for i, alt in enumerate(alts):
        lat = SEA.lat + (start_nm - i * nm_per_sample) / 60
        snaps.append({"now": 1_800_000_000 + 10 * i, "aircraft": [
            {"hex": "abc123", "flight": "TST1  ", "lat": lat, "lon": SEA.lon, "alt_baro": alt, "seen_pos": 0}
        ]})
    return snaps


DESCENT = [3000 - 120 * i for i in range(18)]  # 3000 -> 960 ft over 3 min


def test_normal_landing_is_not_a_go_around():
    assert detect_go_arounds(snapshots_for(DESCENT + ["ground"] * 20), [SEA]) == []


def test_departure_is_not_a_go_around():
    climb = ["ground"] * 5 + [600 + 250 * i for i in range(15)]
    assert detect_go_arounds(snapshots_for(climb, start_nm=0, nm_per_sample=-0.4), [SEA]) == []


def test_go_around_is_reported_once():
    events = detect_go_arounds(snapshots_for(DESCENT + [1100, 1400, 1800, 2300, 2900, 3500]), [SEA])
    assert [(e.flight, e.low_alt_ft) for e in events] == [("TST1", 960)]


def test_touch_and_go_counts_as_go_around():
    events = detect_go_arounds(snapshots_for(DESCENT + ["ground", "ground", 900, 1300, 1800, 2400]), [SEA])
    assert len(events) == 1 and events[0].low_alt_ft == SEA.elev_ft


def test_parses_local_and_adsblol_formats_alike():
    local = json.loads((FIXTURES / "aircraft_synthetic.json").read_text())
    lol = {"now": local["now"] * 1000, "ac": local["aircraft"]}
    assert list(iter_positions(local)) == list(iter_positions(lol))
