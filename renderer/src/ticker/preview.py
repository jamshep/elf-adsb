"""Render ticker PNGs from a recording, for layout work without the Pi.

    uv run python -m ticker.preview ../recordings/adsblol_20261107_20.jsonl.gz --at 20:30
    uv run python -m ticker.preview --synthetic        # edge cases: long names, military, heli

Replays the recording up to --at (local time), keeps the overhead passes, looks
routes up in adsbdb (cached in .cache/adsbdb.sqlite) and writes one PNG per
profile to preview/. The station position (FEEDER_LAT / FEEDER_LONG) and the
region (HOME_AIRPORT and friends, ticker.region) come from the environment or
the repo's .env. --synthetic uses a made-up station downtown and EXAMPLE_REGION.
"""

from __future__ import annotations

import argparse
import datetime as dt
import gzip
import hashlib
import json
import math
import os
from dataclasses import replace
from pathlib import Path
from zoneinfo import ZoneInfo

from ticker import region
from ticker.dashboard import BOEING_TURN_S, UP_NEXT_ROWS, BoeingView, boeing_view
from ticker.events import BoeingWatch
from ticker.feed import iter_positions
from ticker.live import TRAIL_S
from ticker.heatmap import day_files, load_db
from ticker.heatmap import snapshots as heatmap_snapshots
from ticker.names import describe, load_type_table
from ticker.predict import ArrivalModel, UpNext
from ticker.routes import Route
from ticker.render import MAP_PLANES, RENDERER_DIR, TickerRow, load_profiles, render_png
from ticker.state import OverheadTracker

TZ = ZoneInfo(os.environ.get("FEEDER_TZ", "America/Los_Angeles"))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("recordings", nargs="*", type=Path)
    ap.add_argument("--heatmap", metavar="YYYY-MM-DD",
                    help="replay the station's own history (recordings/globe_history) for this local day")
    ap.add_argument("--at", help="local HH:MM to stop the replay at (default: end)")
    ap.add_argument("--profile", action="append", help="default: every profile")
    ap.add_argument("--out", type=Path, default=RENDERER_DIR / "preview")
    ap.add_argument("--no-routes", action="store_true", help="skip adsbdb lookups")
    ap.add_argument("--synthetic", action="store_true", help="render the edge-case scenes")
    ap.add_argument("--map", choices=MAP_PLANES, help="dashboard map: all planes or one (default: the profile's)")
    args = ap.parse_args()

    region.use(EXAMPLE_REGION if args.synthetic else region.from_env(settings()))
    profiles = load_profiles(map_planes=args.map)
    names = args.profile or list(profiles)
    types = RENDERER_DIR.parent / "recordings/tar1090/icao_aircraft_types2.js"
    if types.exists():
        load_type_table(types)
    args.out.mkdir(parents=True, exist_ok=True)
    n = max(p.rows for p in profiles.values())

    if args.synthetic:
        now = dt.datetime.now(TZ).replace(hour=9, minute=42, second=0, microsecond=0)
        if int(now.timestamp() // BOEING_TURN_S) % 2:  # keep the Boeing scenes on the Boeing's turn
            now += dt.timedelta(seconds=BOEING_TURN_S)
        scenes = {"synthetic": (synthetic_rows(), "7 planes over our house today", synthetic_upcoming(), None)}
        scenes["empty"] = ([], None, [], None)
        scenes["one_up_next"] = (synthetic_rows(), "7 planes over our house today", synthetic_upcoming()[:1], None)
        scenes["quiet_up_next"] = (synthetic_rows(), "7 planes over our house today", [], None)
        scenes["boeing"] = (synthetic_rows()[1:], "7 planes over our house today · 2 Boeing tests",
                            synthetic_upcoming(), synthetic_boeing(overhead=False))
        scenes["boeing_overhead"] = (synthetic_rows()[1:], "7 planes over our house today · 2 Boeing tests",
                                    synthetic_upcoming()[:1], synthetic_boeing(overhead=True))
        scenes["chinook"] = (synthetic_rows()[1:], "7 planes over our house today · 1 Chinook",
                             synthetic_upcoming(), synthetic_chinook(overhead=False))
        scenes["chinook_overhead"] = (synthetic_rows()[1:], "7 planes over our house today · 1 Chinook",
                                    synthetic_upcoming()[:1], synthetic_chinook(overhead=True))
    elif args.heatmap:
        day = dt.date.fromisoformat(args.heatmap)
        stop = _stop_at(day, args.at)
        root = RENDERER_DIR.parent / "recordings/globe_history"
        files = day_files(root, str(day)) + day_files(root, str(day + dt.timedelta(days=1)))
        db_path = RENDERER_DIR.parent / "recordings/tar1090/aircraft.csv.gz"
        db = load_db(db_path) if db_path.exists() else None
        now, rows, footer, upcoming, boeing = replay(heatmap_snapshots(files, db=db), stop,
                                                     not args.no_routes, n, [])
        scenes = {now.strftime("%Y%m%d_%H%M"): (rows, footer, upcoming, boeing)}
    else:
        if not args.recordings:
            ap.error("give a recording, --heatmap DAY, or --synthetic")
        first = next(_jsonl([sorted(args.recordings)[0]]))
        t0 = first["now"] / 1000 if first["now"] > 1e11 else first["now"]
        stop = _stop_at(dt.datetime.fromtimestamp(t0, TZ).date(), args.at) if args.at else None
        now, rows, footer, upcoming, boeing = replay(_jsonl(sorted(args.recordings)), stop,
                                                     not args.no_routes, n, args.recordings)
        scenes = {now.strftime("%Y%m%d_%H%M"): (rows, footer, upcoming, boeing)}

    map_at = SYNTHETIC_STATION if args.synthetic else station()
    for scene, (rows, footer, upcoming, boeing) in scenes.items():
        for name in names:
            path = args.out / f"{scene}_{name}.png"
            path.write_bytes(render_png(rows, now, profiles[name], footer, upcoming, boeing, map_at))
            print(path)


def _stop_at(day: dt.date, at: str | None) -> float | None:
    if not at:
        return None
    hh, mm = map(int, at.split(":"))
    return dt.datetime.combine(day, dt.time(hh, mm), TZ).timestamp()


def _jsonl(paths):
    for path in paths:
        with gzip.open(path, "rt") as f:
            yield from (json.loads(line) for line in f)


def replay(snaps, stop: float | None, routes: bool, n: int, exclude_from_training: list[Path]):
    lat, lon = station()
    tracker = OverheadTracker(lat, lon)
    up_next = UpNext(arrival_model(exclude_from_training, lat, lon))
    watch = BoeingWatch(lat, lon)
    ups = []
    now_t = None
    paths: dict[str, list[tuple[float, float, float]]] = {}  # hex -> (t, lat, lon), as live.py keeps
    for snap in snaps:
        t = snap["now"] / 1000 if snap["now"] > 1e11 else snap["now"]
        if stop is not None and t > stop:
            break
        for pos in iter_positions(snap):
            path = paths.setdefault(pos.hex, [])
            if not path or pos.t > path[-1][0]:
                path.append((pos.t, pos.lat, pos.lon))
            while path[0][0] < t - 2 * TRAIL_S:
                path.pop(0)
        tracker.update(snap)
        watch.update(snap)
        ups = up_next.update(snap, exclude={p.hex for p in tracker.passes if t - p.last_t < 300})
        now_t = t
    now = dt.datetime.fromtimestamp(now_t, TZ)

    def trail(hex_: str, until: float) -> tuple[tuple[float, float], ...]:
        from ticker.basemap import project

        return tuple(project((lat, lon), la, lo) for pt, la, lo in paths.get(hex_, ())
                     if until - TRAIL_S <= pt <= until + 1)

    db = None
    if routes:
        from ticker.enrich import Adsbdb

        (RENDERER_DIR / ".cache").mkdir(exist_ok=True)
        db = Adsbdb(RENDERER_DIR / ".cache/adsbdb.sqlite")

    rows = []
    for i, p in enumerate(tracker.recent(n)):
        route = db.route(p.flight) if db else None
        rows.append(replace(describe(p.aircraft, route, alt_ft=p.alt_at_closest,
                                     seen_ago_s=now_t - p.last_t, station=(lat, lon)),
                            trail=trail(p.hex, p.last_t if i == 0 else now_t)))
        if db:
            print(f"  {p.flight}: {route}")
    upcoming = []
    for u in ups[:UP_NEXT_ROWS]:
        flight = (u.aircraft.get("flight") or "").strip() or None
        route = db.route(flight) if db else None
        upcoming.append(replace(describe(u.aircraft, route, station=(lat, lon)), eta_s=u.eta_s,
                                trail=trail(u.hex, now_t)))
        print(f"  up next: {flight} in {u.eta_s:.0f}s ({u.how})")
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    count = tracker.count_since(midnight)
    footer = f"{count} plane{'s' if count != 1 else ''} over our house today"
    boeing_today = watch.count_since(midnight)
    if boeing_today:
        footer += f" · {boeing_today} Boeing test{'s' if boeing_today != 1 else ''}"
    flight = watch.overhead() or next(iter(watch.near()), None)
    boeing = boeing_view(flight, (lat, lon), now_t, boeing_today) if flight else None
    if boeing:
        print(f"  boeing: {flight.callsign} {'OVERHEAD' if boeing.overhead else 'near'}, "
              f"{flight.distance_nm:.1f} nm, {boeing.country}")
    return now, rows, footer, upcoming, boeing


def arrival_model(replayed: list[Path], lat: float, lon: float) -> ArrivalModel:
    """Train on every recording except the replayed ones (so the preview can't peek)."""
    train = sorted(p for p in (RENDERER_DIR.parent / "recordings").glob("*.jsonl.gz")
                   if p.resolve() not in {r.resolve() for r in replayed})
    digest = hashlib.sha1(" ".join(p.name for p in train).encode()).hexdigest()[:12]
    cache = RENDERER_DIR / ".cache" / f"arrival_model_{digest}.json"
    if cache.exists():
        return ArrivalModel.load(cache)

    def snaps():
        for p in train:
            with gzip.open(p, "rt") as f:
                yield from (json.loads(line) for line in f)

    model = ArrivalModel(lat, lon).train(snaps())
    cache.parent.mkdir(exist_ok=True)
    model.save(cache)
    return model


def settings() -> dict[str, str]:
    """The environment, plus the repo's .env for anything it doesn't set."""
    return region.settings(RENDERER_DIR.parent / ".env")


def station() -> tuple[float, float]:
    env = settings()
    return float(env["FEEDER_LAT"]), float(env["FEEDER_LONG"])


SYNTHETIC_STATION = (47.60, -122.30)  # public downtown coordinates, not the station
# What a Seattle .env would say; the synthetic scenes and their screenshots use it.
EXAMPLE_REGION = region.Region(
    home=region.HomeAirport("SEA", "Seattle", 47.4502, -122.3088),
    by_code=frozenset({"BFI", "PAE"}),
    map_labels=(("SEA", "Sea-Tac"), ("BFI", "Boeing Field"), ("PAE", "Paine Field"), ("RNT", "Renton")),
)


def synthetic_rows() -> list[TickerRow]:
    def a(ac, route=None, seen=0):
        return describe(ac, route, seen_ago_s=seen, station=SYNTHETIC_STATION)

    rows = [
        a({"hex": "ae1460", "r": "04-4128", "t": "C17", "category": "A5", "dbFlags": 1,
           "alt_baro": 8900, "gs": 240, "track": 165, "baro_rate": -900,
           "lat": 47.612, "lon": -122.318}, seen=5),
        a({"hex": "780a3c", "flight": "CPA873", "r": "B-KQJ", "t": "B77W", "category": "A5", "alt_baro": 9875,
           "gs": 280, "track": 160, "baro_rate": -1200, "lat": 47.63, "lon": -122.31},
          Route.of("Cathay Pacific", ("HKG", "Hong Kong"), ("YVR", "Vancouver"), ("LAX", "Los Angeles")), seen=95),
        a({"hex": "a4f2e1", "flight": "N401LF", "r": "N401LF", "t": "EC35", "category": "A7",
           "alt_baro": 1200, "gs": 120, "track": 40}, seen=240),
        a({"hex": "a0f1bb", "flight": "ASA1234", "t": "DH8D", "category": "A2", "alt_baro": 4100},
          Route.of("Alaska Airlines", ("DCA", "Washington, D.C."), ("FLL", "Fort Lauderdale")), seen=400),
        a({"hex": "a12345", "flight": "N123AB", "r": "N123AB", "t": "C172", "category": "A1",
           "alt_baro": 2100}, seen=1300),
        a({"hex": "a2c635", "flight": "SWA4220", "t": "B38M", "category": "A3", "alt_baro": 4200,
           "baro_rate": -800, "lat": 47.75, "lon": -122.31},
          Route.of("Southwest Airlines", ("OAK", "Oakland", 37.7213, -122.2208),
                   ("SEA", "Seattle", 47.4502, -122.3088), ("ANC", "Anchorage", 61.1743, -149.9963)),
          seen=2000),
    ]
    # The C-17's last few miles, and the Cathay flight carrying on south past the house.
    rows[0] = replace(rows[0], trail=_line_to(-0.67, 0.72, 165, 3.0))
    rows[1] = replace(rows[1], trail=_line_to(-0.3, -1.8, 165, 4.5))
    return rows


def synthetic_upcoming() -> list[TickerRow]:
    rows = [
        describe({"hex": "a8d465", "flight": "UAL1128", "t": "B39M", "category": "A3", "alt_baro": 6000,
                  "baro_rate": -700}, Route.of("United Airlines", ("DEN", "Denver"), ("SEA", "Seattle"))),
        describe({"hex": "c012aa", "flight": "ACA543", "t": "A21N", "category": "A3", "alt_baro": 7200,
                  "baro_rate": -900}, Route.of("Air Canada", ("YYZ", "Toronto"), ("SEA", "Seattle"))),
        describe({"hex": "a1b2c3", "flight": "ASA97", "t": "B738", "category": "A3", "alt_baro": 9800,
                  "baro_rate": -1100}, Route.of("Alaska Airlines", ("ANC", "Anchorage"), ("SEA", "Seattle"))),
    ]
    # Where each one is now (nm east/north of the house) and the way it's heading.
    spots = ((0.3, 2.2, 185), (4.0, 5.0, 235), (6.5, 6.0, 215))
    return [replace(r, eta_s=eta, trail=_line_to(e, n, track, 3.0))
            for r, eta, (e, n, track) in zip(rows, (40, 170, 290), spots)]


def _line_to(e: float, n: float, track: float, nm: float, steps: int = 8) -> tuple[tuple[float, float], ...]:
    """A straight path of `nm` ending at (e, n), flown on `track`."""
    de, dn = math.sin(math.radians(track)), math.cos(math.radians(track))
    return tuple((e - de * nm * (1 - i / steps), n - dn * nm * (1 - i / steps)) for i in range(steps + 1))


def synthetic_boeing(overhead: bool) -> BoeingView:
    row = describe({"hex": "71c756", "flight": "BOE586", "r": "HL8536", "t": "B789", "category": "A5", "alt_baro": 12600,
                    "gs": 300, "track": 330, "baro_rate": 1800, "lat": 47.63, "lon": -122.33},
                   station=SYNTHETIC_STATION)
    # A made-up test loop: out north, a wide circle, and back.
    trail = [(0.0, -20.0), (2.0, -8.0), (4.0, 6.0), (8.0, 22.0), (20.0, 34.0), (34.0, 30.0),
             (40.0, 16.0), (30.0, 4.0), (14.0, 2.0), (4.0, 3.0), (-1.0, 2.0)]
    return BoeingView(row, "BOE586", "South Korea", tuple(trail), overhead, 5400, 2, SYNTHETIC_STATION)


def synthetic_chinook(overhead: bool) -> BoeingView:
    row = describe({"hex": "ae531c", "flight": "R08883", "r": "12-08883", "t": "H47", "dbFlags": 1,
                    "category": "A7", "alt_baro": 900, "gs": 110, "track": 20, "baro_rate": 0,
                    "lat": 47.585 if overhead else 47.53, "lon": -122.31}, station=SYNTHETIC_STATION)
    # Up from the south (where the Army flies from), along the water.
    trail = [(-1.5, -14.0), (-1.0, -11.0), (-0.6, -8.0), (-0.4, -5.0)]
    if overhead:
        trail += [(-0.3, -3.0), (-0.3, -1.6), (-0.4, -0.9)]
    return BoeingView(row, "R08883", None, tuple(trail), overhead, 600, 1, SYNTHETIC_STATION, "chinook")


if __name__ == "__main__":
    main()
