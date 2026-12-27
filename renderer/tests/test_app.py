import io
import json
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from ticker.app import create_app
from ticker.live import Live
from ticker.render import load_profiles
from ticker.routes import Route

FIXTURE = Path(__file__).parent / "fixtures/aircraft_synthetic.json"
# Near the fixture's planes (downtown Seattle), not the station.
STATION = (47.615, -122.335)
PROFILES = load_profiles()


class FakeRoutes:
    def __init__(self):
        self.calls = []

    def route(self, callsign, aircraft=None):
        self.calls.append(callsign)
        if callsign == "ASA1234":
            return Route.of("Alaska Airlines", ("ANC", "Anchorage"), ("SEA", "Seattle"))
        return None


@pytest.fixture
def live():
    return Live(*STATION, PROFILES, ZoneInfo("America/Los_Angeles"), FakeRoutes())


@pytest.fixture
def client(live):
    with TestClient(create_app(live, poll=False)) as c:
        yield c


def snapshot():
    """The fixture as if just polled: a snapshot from the past would draw as stale."""
    import time

    return dict(json.loads(FIXTURE.read_text()), now=time.time())


def test_no_data_yet(client):
    assert client.get("/ticker.png").status_code == 503
    assert client.get("/healthz").status_code == 503


@pytest.mark.parametrize("name", PROFILES)
def test_ticker_png_at_profile_size(client, live, name):
    live.ingest(snapshot())
    r = client.get("/ticker.png", params={"profile": name})
    assert r.status_code == 200 and r.headers["content-type"] == "image/png"
    p = PROFILES[name]
    assert Image.open(io.BytesIO(r.content)).size == (p.width, p.height)


def test_jpeg(client, live):
    live.ingest(snapshot())
    r = client.get("/ticker.jpg")
    assert r.headers["content-type"] == "image/jpeg"
    assert Image.open(io.BytesIO(r.content)).size == (800, 480)


def test_same_scene_same_bytes_and_304(client, live):
    live.ingest(snapshot())
    a, b = client.get("/ticker.png"), client.get("/ticker.png")
    assert a.content == b.content and a.headers["etag"] == b.headers["etag"]
    r = client.get("/ticker.png", headers={"If-None-Match": a.headers["etag"]})
    assert r.status_code == 304 and not r.content


def test_renders_once_per_scene(client, live, monkeypatch):
    import ticker.live

    calls = []
    real = ticker.live.render
    monkeypatch.setattr(ticker.live, "render", lambda *a: calls.append(1) or real(*a))
    live.ingest(snapshot())
    for _ in range(3):
        client.get("/ticker.png")
    assert len(calls) == 1
    live.ingest(snapshot())
    client.get("/ticker.png")
    assert len(calls) == 2


def test_unknown_profile(client, live):
    live.ingest(snapshot())
    assert client.get("/ticker.png", params={"profile": "nope"}).status_code == 404


def test_overhead_uses_each_profiles_zone(client, live):
    live.ingest(snapshot())
    # lcd_wide's ceiling is 10,000 ft: the 12,400 ft Alaska flight isn't overhead.
    wide = client.get("/overhead.json", params={"profile": "lcd_wide"}).json()["aircraft"]
    assert [a["title"] for a in wide] == ["N123AB"]
    # lcd's is 15,000 ft, so it is, with its route.
    lcd = client.get("/overhead.json", params={"profile": "lcd"}).json()["aircraft"]
    assert {a["title"] for a in lcd} == {"N123AB", "Alaska 1234"}
    alaska = next(a for a in lcd if a["title"] == "Alaska 1234")
    assert alaska["stops"][-1]["city"] == "Seattle"


def test_routes_get_the_aircraft(live):
    seen = []
    live.routes.route = lambda cs, aircraft=None: seen.append((cs, aircraft and aircraft.get("lat")))
    live.ingest(snapshot())
    assert ("ASA1234", 47.6101) in seen  # adsb.im checks the route against the position


def test_healthz_ok_after_ingest(client, live):
    import time

    snap = snapshot()
    snap["now"] = time.time()
    live.ingest(snap)
    r = client.get("/healthz")
    assert r.status_code == 200 and r.json()["ok"]


def test_old_snapshot_is_unhealthy_and_says_so(client, live):
    import time

    snap = snapshot()
    snap["now"] = time.time() - 86400  # readsb stopped; its last aircraft.json is still served
    live.ingest(snap)
    r = client.get("/healthz")
    assert r.status_code == 503 and r.json()["last_snapshot_age_s"] > 86000
    stale = live.image("lcd_7in").body
    snap["now"] = time.time()
    live.ingest(snap)
    assert live.image("lcd_7in").body != stale  # the stale footer is gone


def test_stale_frame_drops_live_claims_and_keeps_counting(live, monkeypatch):
    import ticker.live
    from ticker.predict import ArrivalModel

    live.set_model(ArrivalModel(*STATION))
    inbound = {"hex": "c0ffee", "flight": "ASA9 ", "lat": STATION[0] + 0.09, "lon": STATION[1],
               "track": 180, "gs": 180, "alt_baro": 4000, "baro_rate": 0, "seen_pos": 0}
    t0 = 1793500000.0
    for t in (0, 5):
        scene = live.ingest(dict(snapshot(), now=t0 + t, aircraft=snapshot()["aircraft"] + [inbound]))
    assert scene.upcoming[(5, 10000)] and scene.rows[(5, 10000)][0].seen_ago_s < 20
    drawn = []
    monkeypatch.setattr(ticker.live, "render", lambda *a: drawn.append(a) or Image.new("RGB", (8, 8)))
    clock = [t0 + 5]
    monkeypatch.setattr(ticker.live.time, "time", lambda: clock[0])

    live.image("lcd_7in")  # fresh: everything as ingested
    rows, _, _, footer, upcoming, *_ = drawn[-1]
    assert upcoming and rows[0].seen_ago_s < 20 and "today" in footer

    clock[0] = t0 + 5 + 12 * 60  # the feed stopped 12 minutes ago
    live.image("lcd_7in")
    rows, _, _, footer, upcoming, special, _ = drawn[-1]
    assert footer.startswith("No new plane data since")
    assert upcoming == [] and special is None  # no ETAs or LOOK UP! for planes long gone
    assert rows[0].seen_ago_s >= 12 * 60  # "12 min ago", not RIGHT NOW

    live.image("lcd_7in")  # same minute: cached
    assert len(drawn) == 2
    clock[0] += 60
    live.image("lcd_7in")  # a minute later: redrawn, so the "ago" keeps counting
    assert len(drawn) == 3 and drawn[-1][0][0].seen_ago_s >= 13 * 60


def test_poller_skips_unchanged_and_malformed_snapshots(live, monkeypatch):
    import threading

    import httpx

    from ticker import app as app_mod

    base = snapshot()
    replies = [base, base, {"now": base["now"] + 5}, [], dict(base, now=base["now"] - 5),
               dict(base, now=base["now"] + 10)]
    ingested = []
    monkeypatch.setattr(live, "ingest", lambda s: (ingested.append(s["now"]),
                                                    setattr(live, "scene", type("S", (), {"now": s["now"]}))))
    stop = threading.Event()

    def handler(request):
        if not replies:
            stop.set()
            return httpx.Response(200, json=base)
        return httpx.Response(200, json=replies.pop(0))

    real_client = httpx.Client
    monkeypatch.setattr(app_mod.httpx, "Client",
                        lambda **kw: real_client(transport=httpx.MockTransport(handler), **kw))
    monkeypatch.setattr(stop, "wait", lambda timeout=None: None)
    app_mod._poll(live, "http://feed/aircraft.json", 5, stop)
    assert ingested == [base["now"], base["now"] + 10]


def test_old_passes_pruned(live):
    snap = snapshot()
    live.ingest(snap)
    snap["now"] += 2 * 86400
    snap["aircraft"] = []
    live.ingest(snap)
    assert all(not t.passes for t in live.trackers.values())


def test_up_next_once_a_model_is_set(live):
    from ticker.predict import ArrivalModel

    assert live.prediction_zones() == {(5, 10000)}  # the dashboards
    live.set_model(ArrivalModel(*STATION))  # untrained: straight-line fallback
    # ~5.5 nm north at 4,000 ft, heading straight for the station at 180 kt.
    inbound = {"hex": "c0ffee", "flight": "ASA9 ", "lat": STATION[0] + 0.09, "lon": STATION[1],
               "track": 180, "gs": 180, "alt_baro": 4000, "baro_rate": 0, "seen_pos": 0}
    for t in (0, 5):  # UpNext shows a plane from its second sighting
        scene = live.ingest({"now": 1793500000.0 + t, "aircraft": [inbound]})
    [up] = scene.upcoming[(5, 10000)]
    assert up.title == "Alaska 9" and 0 < up.eta_s < 120
    assert (5, 15000) not in scene.upcoming


def test_boeing_card_and_footer():
    import gzip

    with gzip.open(FIXTURE.parent / "boeing_boe003_20261118.jsonl.gz", "rt") as f:
        snaps = [json.loads(line) for line in f]
    mid = snaps[len(snaps) // 2]["aircraft"][0]
    live = Live(mid["lat"], mid["lon"], PROFILES, ZoneInfo("America/Los_Angeles"))
    for s in snaps[: len(snaps) // 2 + 1]:
        scene = live.ingest(s)
    assert scene.special is not None and scene.special.callsign == "BOE003"
    assert scene.special.kind == "boeing"
    assert scene.footers[(5, 10000)].endswith("· 1 Boeing test")
    assert live.image("lcd_wide") is not None


class _Loops:
    """A stop event for _train that lets it run n loops."""

    def __init__(self, n=1):
        self.n = n

    def is_set(self):
        return self.n <= 0

    def wait(self, timeout=None):
        self.n -= 1


def _saved_model(path, station=STATION):
    from ticker.predict import ArrivalModel

    m = ArrivalModel(*station)
    m.cells = {"1,2,3,0": (10, 8, 120.0)}
    m.save(path)
    return path


def test_train_without_heatmaps_uses_straight_line_only(tmp_path, live):
    from ticker.app import _train

    _train(live, tmp_path / "globe_history", 3, tmp_path, _Loops())
    assert not (tmp_path / "arrival_model_5km_10000ft.json").exists()  # nothing to save
    assert live.up_next[(5, 10000)].model.cells == {}


def test_train_keeps_a_good_model_when_heatmaps_are_missing(tmp_path, live):
    import os

    from ticker.app import _train

    path = _saved_model(tmp_path / "arrival_model_5km_10000ft.json")
    os.utime(path, (0, 0))  # old: due for retraining
    _train(live, tmp_path / "globe_history", 3, tmp_path, _Loops())
    assert live.up_next[(5, 10000)].model.cells  # still the trained one
    assert path.read_text() and "1,2,3,0" in path.read_text()


def test_train_recovers_from_a_corrupt_model_file(tmp_path, live):
    from ticker.app import _train

    (tmp_path / "arrival_model_5km_10000ft.json").write_text("{not json")
    _train(live, tmp_path / "globe_history", 3, tmp_path, _Loops())
    assert (5, 10000) in live.up_next  # didn't stall on the bad file


def test_train_ignores_another_stations_model(tmp_path, live):
    from ticker.app import _train

    _saved_model(tmp_path / "arrival_model_5km_10000ft.json", station=(40.0, -100.0))
    _train(live, tmp_path / "globe_history", 3, tmp_path, _Loops())
    assert live.up_next[(5, 10000)].model.lat == STATION[0]


def test_train_doesnt_reset_up_next_for_an_unchanged_file(tmp_path, live):
    from ticker.app import _train

    _saved_model(tmp_path / "arrival_model_5km_10000ft.json")
    loads = []
    orig = live.set_model
    live.set_model = lambda m: (loads.append(m), orig(m))
    _train(live, tmp_path / "globe_history", 3, tmp_path, _Loops(3))  # three hourly loops
    # Loaded once: a new UpNext every hour would drop the planes on screen.
    assert len(loads) == 1 and live.up_next[(5, 10000)].model.cells


def test_rows_carry_their_recent_path(live):
    # The C172 from the fixture, moving east through the zone over three snapshots.
    snaps = []
    for i in range(3):
        s = snapshot()
        s["now"] += 5 * i
        for a in s["aircraft"]:
            if a["hex"] == "a12345":
                a["lon"] += 0.002 * i
        snaps.append(s)
    for s in snaps:
        scene = live.ingest(s)
    [row] = scene.rows[(5, 10000)]
    assert len(row.trail) == 3
    (e0, n0), (e2, n2) = row.trail[0], row.trail[-1]
    assert e2 > e0 and abs(n2 - n0) < 1e-6  # heading east
    # The trail ends where the row's distance/bearing say the plane is.
    assert abs((e2 ** 2 + n2 ** 2) ** 0.5 * 1.852 - row.distance_km) < 0.05
