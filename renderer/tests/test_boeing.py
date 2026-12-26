import datetime as dt
import gzip
import io
import json
import struct
from pathlib import Path

from PIL import Image

from ticker import heatmap, names
from ticker.countries import country
from ticker.dashboard import BoeingView
from ticker.events import BoeingWatch, is_boeing_test
from ticker.names import describe
from ticker.render import load_profiles, render_png

FIXTURE = Path(__file__).parent / "fixtures/boeing_boe003_20261118.jsonl.gz"


def snaps():
    with gzip.open(FIXTURE, "rt") as f:
        return [json.loads(line) for line in f]


def test_fixture_is_the_777_9():
    a = snaps()[0]["aircraft"][0]
    assert (a["flight"], a["r"], a["t"]) == ("BOE003", "N779XY", "B779")


def test_is_boeing_test():
    assert is_boeing_test({"flight": "BOE003 "})
    assert is_boeing_test({"flight": "BOE1AU"})
    assert is_boeing_test({"flight": "N123", "ownOp": "The Boeing Company"})
    assert not is_boeing_test({"flight": "ASA123"})
    assert is_boeing_test({"flight": "N779XX", "ownOp": "BOEING CO"})
    # A flying club, not a test flight (N435SP, a C172, 2026-12-05).
    assert not is_boeing_test({"flight": "N435SP", "ownOp": "BOEING EMPLOYEES FLYING ASSOCIATION"})


def test_overhead_and_near_triggers():
    s = snaps()
    mid = s[len(s) // 2]["aircraft"][0]
    w = BoeingWatch(mid["lat"], mid["lon"])  # pretend the station is under the flight's midpoint
    first_near = first_overhead = None
    for i, snap in enumerate(s):
        w.update(snap)
        if w.near() and first_near is None:
            first_near = i
        if w.overhead() and first_overhead is None:
            first_overhead = i
    # Coming in fast from more than 15 nm out: the near card first, then overhead.
    assert first_near is not None and first_overhead is not None
    assert 0 < first_near < first_overhead <= len(s) // 2
    assert w.count_since(0) == 1


def test_cards_expire_after_the_flight_leaves():
    s = snaps()
    mid = s[len(s) // 2]["aircraft"][0]
    w = BoeingWatch(mid["lat"], mid["lon"])
    for snap in s:
        w.update(snap)
    later = s[-1]["now"] + BoeingWatch.OVERHEAD_LINGER_S + 1
    w.update({"now": later, "aircraft": []})
    assert w.overhead() is None and w.near() == []


def test_ordinary_traffic_is_ignored():
    w = BoeingWatch(47.0, -122.0)
    w.update({"now": 0, "aircraft": [{"hex": "a1", "flight": "ASA1", "lat": 47.0, "lon": -122.0,
                                      "alt_baro": 3000, "seen_pos": 0}]})
    assert w.near() == [] and w.overhead() is None


def test_country_from_icao_address():
    assert country("71c756") == "South Korea"
    assert country("789000") == "Hong Kong"  # nested inside China's block: smallest wins
    assert country("7824c8") == "China"
    assert country("aa8c9a") == "United States"
    assert country("zzzzzz") is None


def test_heatmap_records(tmp_path):
    def rec(*v):
        return struct.pack("<iiihh", *v)

    t_ms = 1_795_000_000_123
    body = rec(0, 0, 0, 0, 0) * heatmap.INDEX_RECORDS
    lo = t_ms & 0xFFFFFFFF
    body += rec(heatmap.TIMESTAMP, t_ms >> 32, lo - (1 << 32) if lo >= 1 << 31 else lo, 0, 0)
    body += struct.pack("<ii", 0xABCDEF, 1 << 30) + b"BOE003\0\0"
    body += rec(0xABCDEF, 47_500_000, -122_300_000, 400, 2500)  # 10,000 ft, 250 kt
    body += rec(0xABCDEF, 47_500_000, -122_300_000, heatmap.ALT_GROUND, 0)
    path = tmp_path / "00.bin.ttf"
    path.write_bytes(gzip.compress(body))
    out = list(heatmap.records(path))
    assert out[0] == ("callsign", t_ms / 1000, "abcdef", "BOE003")
    assert out[1] == ("pos", t_ms / 1000, "abcdef", 47.5, -122.3, 10000, 250.0)
    assert out[2][5] == "ground"


def test_classify_with_the_icao_type_table(monkeypatch):
    monkeypatch.setitem(names.TYPE_TABLE, "C340", ["CESSNA 340 Super", "L2P", "L"])
    monkeypatch.setitem(names.TYPE_TABLE, "ZZZZ", ["MADE-UP HELICOPTER", "H1T", "L"])
    assert names.classify("C340", None)[0] == "small"
    assert names.classify("ZZZZ", None)[0] == "heli"
    r = describe({"hex": "ac338d", "t": "C340", "alt_baro": 3000})
    assert r.model == "Cessna 340 Super" and r.icon == "small"


def test_boeing_cards_render():
    p = load_profiles()["lcd_wide"]
    row = describe({"hex": "71c756", "flight": "BOE586", "t": "B789", "alt_baro": 12600, "gs": 300,
                    "track": 330})
    for overhead in (False, True):
        view = BoeingView(row, "BOE586", "South Korea", ((0.0, -10.0), (2.0, 1.0)), overhead, 600, 1)
        img = Image.open(io.BytesIO(render_png([], dt.datetime(2026, 11, 18, 11, 38), p, boeing=view)))
        assert img.size == (p.width, p.height)


def test_every_country_in_the_table_has_a_flag():
    from ticker.countries import BLOCKS
    from ticker.render import FLAGS

    codes = {b[3] for b in BLOCKS if b[3]}
    assert codes and all((FLAGS / f"{c}.png").exists() for c in codes)


def test_flag_only_for_planes_registered_abroad():
    assert describe({"hex": "c04547"}).flag == "ca"
    assert describe({"hex": "789000"}).flag == "hk"
    assert describe({"hex": "aa8c9a"}).flag is None  # US
    assert describe({"hex": "f00000"}).flag is None  # ICAO temporary block


def _heatmap_file(path, slices):
    """slices: [(t_ms, [(hex, lat, lon, alt_25ft, gs_10kt), ...]), ...]"""
    def rec(*v):
        return struct.pack("<iiihh", *v)

    body = rec(0, 0, 0, 0, 0) * heatmap.INDEX_RECORDS
    for t_ms, positions in slices:
        lo = t_ms & 0xFFFFFFFF
        body += rec(heatmap.TIMESTAMP, t_ms >> 32, lo - (1 << 32) if lo >= 1 << 31 else lo, 0, 0)
        for p in positions:
            body += rec(*p)
    path.write_bytes(gzip.compress(body))
    return path


def test_heatmap_snapshots_drop_old_heading_after_a_gap_and_keep_the_last_slice(tmp_path):
    t0 = 1_795_000_000_000
    path = _heatmap_file(tmp_path / "00.bin.ttf", [
        (t0, [(0xABCDEF, 47_500_000, -122_300_000, 160, 2000)]),
        (t0 + 15_000, [(0xABCDEF, 47_510_000, -122_300_000, 160, 2000)]),  # heading north
        (t0 + 600_000, [(0xABCDEF, 47_400_000, -122_300_000, 160, 2000)]),  # back 10 min later
        (t0 + 615_000, [(0x123456, 47_000_000, -122_000_000, 160, 2000)]),  # the final slice
    ])
    snaps = list(heatmap.snapshots([path]))
    back = next(a for s in snaps for a in s["aircraft"] if a["hex"] == "abcdef" and a["lat"] == 47.4)
    assert "track" not in back  # not the heading from 10 minutes ago
    assert any(a["hex"] == "123456" for a in snaps[-1]["aircraft"])


def test_same_airframe_next_day_counts_again():
    w = BoeingWatch(47.5, -122.3)
    day = 86400
    boe = {"hex": "abcdef", "flight": "BOE003", "lat": 47.5, "lon": -122.3, "alt_baro": 9000, "seen_pos": 0}
    for t in (0, 5, 10):
        w.update({"now": t, "aircraft": [boe]})
    for t in (day, day + 5):
        w.update({"now": t, "aircraft": [boe]})
    assert w.count_since(0) == 1 and w.count_since(day - 1) == 1  # one airframe, seen today too
    w.update({"now": day + 600, "aircraft": [boe]})
    assert w.near_today["abcdef"] == day  # still the same visit
