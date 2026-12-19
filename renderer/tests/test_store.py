import gzip
import json
from pathlib import Path
from zoneinfo import ZoneInfo

from fastapi.testclient import TestClient

from ticker.app import create_app
from ticker.live import FLUSH_S, Live
from ticker.render import load_profiles
from ticker.state import Pass
from ticker.store import Store, zone_key

FIXTURES = Path(__file__).parent / "fixtures"
STATION = (47.615, -122.335)  # near the synthetic fixture's planes
PROFILES = load_profiles()
TZ = ZoneInfo("America/Los_Angeles")


def snapshot(now):
    snap = json.loads((FIXTURES / "aircraft_synthetic.json").read_text())
    snap["now"] = now
    return snap


def test_round_trip(tmp_path):
    st = Store(tmp_path / "t.sqlite")
    p = Pass("a12345", None, 100.0, 160.0, 1.2, 2100, {"hex": "a12345", "t": "C172"})
    st.save_passes("5km/10000ft", [p])
    st.save_passes("5km/10000ft", [Pass("a12345", None, 100.0, 220.0, 0.9, 2000, p.aircraft)])  # update
    [q] = st.load_passes("5km/10000ft", since=0)
    assert (q.hex, q.flight, q.last_t, q.closest_km, q.aircraft["t"]) == ("a12345", None, 220.0, 0.9, "C172")
    assert st.load_passes("5km/10000ft", since=300) == []
    assert st.load_passes("other", since=0) == []


def test_restart_keeps_the_list_and_todays_count(tmp_path, monkeypatch):
    import ticker.live

    now = 1793500000.0  # the fixture's time
    monkeypatch.setattr(ticker.live.time, "time", lambda: now + 60)
    st = Store(tmp_path / "t.sqlite")
    live = Live(*STATION, PROFILES, TZ, store=st)
    scene = live.ingest(snapshot(now))
    before = (scene.rows, scene.footers)
    live.flush()

    again = Live(*STATION, PROFILES, TZ, store=Store(tmp_path / "t.sqlite"))
    scene2 = again.ingest({"now": now + 30, "aircraft": []})
    assert [r.title for r in scene2.rows[(5, 10000)]] == [r.title for r in before[0][(5, 10000)]]
    assert scene2.footers == before[1]
    # The same airframe coming back within the gap continues its pass, not a new one.
    again.ingest(snapshot(now + 60))
    assert len(again.trackers[(5, 10000)].passes) == 1


def test_flushes_every_few_minutes(tmp_path):
    st = Store(tmp_path / "t.sqlite")
    live = Live(*STATION, PROFILES, TZ, store=st)
    t0 = 1793500000.0
    live.ingest(snapshot(t0))
    assert st.load_passes(zone_key(5, 10000), 0) == []  # not on the first snapshot
    live.ingest(snapshot(t0 + 70))  # first flush a minute after startup
    assert len(st.load_passes(zone_key(5, 10000), 0)) == 1
    live.ingest(snapshot(t0 + 70 + FLUSH_S / 2))
    [p] = st.load_passes(zone_key(5, 10000), 0)
    assert p.last_t < t0 + 70 + FLUSH_S / 2  # not yet re-flushed
    live.ingest(snapshot(t0 + 80 + FLUSH_S))
    [p] = st.load_passes(zone_key(5, 10000), 0)
    assert p.last_t > t0 + 70 + FLUSH_S / 2


def test_shutdown_flushes(tmp_path):
    st = Store(tmp_path / "t.sqlite")
    live = Live(*STATION, PROFILES, TZ, store=st)
    with TestClient(create_app(live, poll=False)):
        live.ingest(snapshot(1793500000.0))
    assert len(st.load_passes(zone_key(5, 10000), 0)) == 1


def test_boeing_sightings_survive_a_restart(tmp_path, monkeypatch):
    import ticker.live

    with gzip.open(FIXTURES / "boeing_boe003_20261118.jsonl.gz", "rt") as f:
        snaps = [json.loads(line) for line in f]
    mid = snaps[len(snaps) // 2]["aircraft"][0]
    t_end = snaps[len(snaps) // 2]["now"]
    t_end = t_end / 1000 if t_end > 1e11 else t_end
    monkeypatch.setattr(ticker.live.time, "time", lambda: t_end + 60)
    live = Live(mid["lat"], mid["lon"], PROFILES, TZ, store=Store(tmp_path / "t.sqlite"))
    for s in snaps[: len(snaps) // 2 + 1]:
        live.ingest(s)
    live.flush()
    again = Live(mid["lat"], mid["lon"], PROFILES, TZ, store=Store(tmp_path / "t.sqlite"))
    scene = again.ingest({"now": t_end + 30, "aircraft": []})
    assert scene.footers[(5, 10000)].endswith("· 1 Boeing test")


def _local(y, m, d, hh, mm=0):
    import datetime as dt

    return dt.datetime(y, m, d, hh, mm, tzinfo=TZ).timestamp()


def test_backup_is_due_once_a_day_after_3am(tmp_path):
    import os

    st = Store(tmp_path / "t.sqlite", backup_dir=tmp_path / "backup")
    assert st.backup_due(_local(2026, 12, 10, 14), TZ)  # no copy yet: due at once
    st.backup()
    copy = st.backup_path
    os.utime(copy, (_local(2026, 12, 10, 3, 5),) * 2)  # taken at 03:05
    assert not st.backup_due(_local(2026, 12, 10, 23, 59), TZ)
    assert not st.backup_due(_local(2026, 12, 11, 2, 59), TZ)  # before the next 03:00
    assert st.backup_due(_local(2026, 12, 11, 3, 0), TZ)
    os.utime(copy, (_local(2026, 12, 10, 2, 0),) * 2)  # taken before that day's 03:00
    assert st.backup_due(_local(2026, 12, 10, 3, 1), TZ)
    assert not Store(tmp_path / "u.sqlite").backup_due(_local(2026, 12, 10, 14), TZ)  # no backup_dir


def test_backup_is_a_complete_readable_copy(tmp_path):
    st = Store(tmp_path / "t.sqlite", backup_dir=tmp_path / "backup")
    p = Pass("a12345", "ASA391", 100.0, 160.0, 1.2, 2100, {"hex": "a12345", "t": "B739"})
    st.save_passes("5km/10000ft", [p])
    st.save_spotted("chinook", {"ae1234": 150.0})
    path = st.backup()
    assert path == tmp_path / "backup" / "t.sqlite"
    assert [f.name for f in path.parent.iterdir()] == ["t.sqlite"]  # no .tmp left behind
    copy = Store(path)
    [q] = copy.load_passes("5km/10000ft", since=0)
    assert (q.hex, q.flight, q.aircraft["t"]) == ("a12345", "ASA391", "B739")
    assert copy.load_spotted("chinook", since=0) == {"ae1234": 150.0}
    st.save_passes("5km/10000ft", [Pass("b2", None, 200.0, 260.0, 2.0, 3000, {"hex": "b2"})])
    st.backup()  # replaces the old copy
    assert len(Store(path).load_passes("5km/10000ft", since=0)) == 2


def test_live_backs_up_after_a_flush_and_survives_a_failed_backup(tmp_path, caplog):
    t0 = 1793500000.0
    st = Store(tmp_path / "t.sqlite", backup_dir=tmp_path / "backup")
    live = Live(*STATION, PROFILES, TZ, store=st)
    live.ingest(snapshot(t0))
    assert not st.backup_path.exists()  # nothing flushed yet
    live.ingest(snapshot(t0 + 70))  # first flush, and no copy exists: back up
    assert len(Store(st.backup_path).load_passes(zone_key(5, 10000), 0)) == 1

    (tmp_path / "blocked").write_text("a file where the backup folder should be")
    bad = Store(tmp_path / "b.sqlite", backup_dir=tmp_path / "blocked")
    live = Live(*STATION, PROFILES, TZ, store=bad)
    live.ingest(snapshot(t0))
    scene = live.ingest(snapshot(t0 + 70))  # must not raise
    assert scene.rows[(5, 10000)]
    assert len(bad.load_passes(zone_key(5, 10000), 0)) == 1  # the flush itself still happened
    assert "history backup failed" in caplog.text
