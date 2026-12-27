"""Live state behind the HTTP endpoints: snapshots in, rendered images out.

ingest() takes each aircraft.json snapshot and builds a Scene: the rows, footer,
UP NEXT list and Boeing card that every profile renders from. image() renders
a profile at most once per scene and hands every display the same bytes, with
an ETag.

Profiles can have their own overhead zone (radius, ceiling), so there is one
OverheadTracker per distinct zone. UP NEXT needs a trained predict.ArrivalModel
for the zone; until set_model() supplies one, that list stays empty.

With a ticker.store.Store, passes and Boeing sightings are flushed to SQLite
every FLUSH_S and reloaded at startup, so a restart keeps the list and today's
counts. The first flush after the store's BACKUP_HOUR also writes its daily
backup copy.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import io
import logging
import threading
import time
from collections import deque
from dataclasses import dataclass, replace
from typing import Literal, Protocol
from zoneinfo import ZoneInfo

from ticker.dashboard import SPOT_STYLES, UP_NEXT_ROWS, BoeingView, boeing_view
from ticker.events import BoeingWatch, ChinookWatch
from ticker.feed import iter_positions, snapshot_time
from ticker.names import describe
from ticker.predict import ArrivalModel, UpNext
from ticker.render import Profile, TickerRow, render
from ticker.routes import Route
from ticker.state import OverheadTracker
from ticker.store import Store, zone_key

log = logging.getLogger("ticker")

KEEP_PASSES_S = 36 * 3600  # enough for "today" plus the rows still on screen
JUST_PASSED_S = 300  # planes overhead this recently aren't "up next"
FLUSH_S = 300  # how often passes go to SQLite
FLUSH_OVERLAP_S = 60  # re-save passes touched just before the last flush
TRAIL_S = 300  # how much of each plane's recent path the map shows
STALE_S = 60  # a snapshot older than this (by the wall clock) means the feed has stalled

ImageFormat = Literal["png", "jpeg"]
Zone = tuple[float, int]  # (radius km, ceiling ft)


class RouteSource(Protocol):
    """enrich.RouteChain. Must answer fast: Live calls it for every row, every poll."""

    def route(self, callsign: str | None, aircraft: dict | None = None) -> Route | None: ...


@dataclass(frozen=True, slots=True)
class Scene:
    seq: int
    now: float  # unix seconds of the snapshot
    rows: dict[Zone, list[TickerRow]]  # newest first
    footers: dict[Zone, str]
    upcoming: dict[Zone, list[TickerRow]]  # soonest first, with eta_s
    special: BoeingView | None  # the Boeing test flight or Chinook card, if one's around


@dataclass(frozen=True, slots=True)
class Image:
    body: bytes
    etag: str
    media_type: str


class Live:
    def __init__(self, lat: float, lon: float, profiles: dict[str, Profile], tz: ZoneInfo,
                 routes: RouteSource | None = None, store: Store | None = None):
        self.station = (lat, lon)
        self.profiles = profiles
        self.tz = tz
        self.routes = routes
        self.trackers = {
            zone(p): OverheadTracker(lat, lon, p.overhead_radius_km, p.overhead_ceiling_ft)
            for p in profiles.values()
        }
        # Special aircraft, in priority order when two are around at once.
        self.spots = {w.KIND: w for w in (ChinookWatch(lat, lon), BoeingWatch(lat, lon))}
        self.up_next: dict[Zone, UpNext] = {}
        self.max_rows = max(p.rows for p in profiles.values())
        self.scene: Scene | None = None
        self._images: dict[tuple[str, ImageFormat], tuple[tuple[int, int], Image]] = {}
        self._render_lock = threading.Lock()
        self._paths: dict[str, deque[tuple[float, float, float]]] = {}  # hex -> (t, lat, lon)
        self.store = store
        self._flushed_at: float | None = None  # snapshot time of the last flush
        if store:
            since = time.time() - KEEP_PASSES_S
            for z, tracker in self.trackers.items():
                tracker.restore(store.load_passes(zone_key(*z), since))
            for kind, w in self.spots.items():
                w.near_today.update(store.load_spotted(kind, since))

    def flush(self) -> None:
        """Save passes and Boeing sightings touched since the last flush."""
        if not self.store or not self.scene:
            return
        now, since = self.scene.now, (self._flushed_at or 0) - FLUSH_OVERLAP_S
        for z, tracker in self.trackers.items():
            self.store.save_passes(zone_key(*z), [p for p in tracker.passes if p.last_t >= since])
        for kind, w in self.spots.items():
            near = w.near_today
            self.store.save_spotted(kind, {h: t for h, t in near.items() if t >= since})
            w.near_today = {h: t for h, t in near.items() if t >= now - KEEP_PASSES_S}
        self._flushed_at = now

    def backup_if_due(self) -> None:
        """Write the store's daily backup copy, if one is due. A failure is logged, never raised."""
        if not self.store:
            return
        try:
            if self.store.backup_due(time.time(), self.tz):
                log.info("history backed up to %s", self.store.backup())
        except Exception as e:  # e.g., a full card: keep the ticker running
            log.warning("history backup failed: %s", e)

    def prediction_zones(self) -> set[Zone]:
        """Zones whose profiles show UP NEXT (the dashboard layout)."""
        return {zone(p) for p in self.profiles.values() if p.layout == "dashboard"}

    def set_model(self, model: ArrivalModel) -> None:
        self.up_next[(model.radius_km, model.ceiling_ft)] = UpNext(model)

    def ingest(self, snapshot: dict) -> Scene:
        now = snapshot_time(snapshot)
        midnight = dt.datetime.fromtimestamp(now, self.tz).replace(
            hour=0, minute=0, second=0, microsecond=0).timestamp()

        self._track_paths(snapshot, now)
        today = {}
        for kind, w in self.spots.items():
            w.update(snapshot)
            today[kind] = w.count_since(midnight)
        # Anything overhead beats anything merely near; then the watches' order.
        pick = (next(((k, f) for k, w in self.spots.items() if (f := w.overhead())), None)
                or next(((k, w.near()[0]) for k, w in self.spots.items() if w.near()), None))
        special = boeing_view(pick[1], self.station, now, today[pick[0]], pick[0]) if pick else None
        counts = "".join(f" · {n} {SPOT_STYLES[k].short if n == 1 else SPOT_STYLES[k].shorts}"
                         for k, n in sorted(today.items(), key=lambda kv: kv[0] != "boeing") if n)

        rows, footers, upcoming = {}, {}, {}
        for z, tracker in self.trackers.items():
            tracker.update(snapshot)
            tracker.prune(now - KEEP_PASSES_S)
            rows[z] = [
                replace(describe(p.aircraft, self._route(p.flight, p.aircraft), alt_ft=p.alt_at_closest,
                                 seen_ago_s=max(0.0, now - p.last_t), station=self.station),
                        # The main card shows the plane as it passed; the side list
                        # (and the map) follow earlier planes to where they are now.
                        trail=self._trail(p.hex, p.last_t if i == 0 else now))
                for i, p in enumerate(tracker.recent(self.max_rows))
            ]
            count = tracker.count_since(midnight)
            footers[z] = f"{count} plane{'s' if count != 1 else ''} over our house today"
            footers[z] += counts
            if up := self.up_next.get(z):
                recent = {p.hex for p in tracker.passes if now - p.last_t < JUST_PASSED_S}
                upcoming[z] = [
                    replace(describe(u.aircraft, self._route(_callsign(u.aircraft), u.aircraft),
                                     station=self.station), eta_s=u.eta_s, trail=self._trail(u.hex, now))
                    for u in up.update(snapshot, exclude=recent)[:UP_NEXT_ROWS]
                ]

        seq = self.scene.seq + 1 if self.scene else 1
        self.scene = Scene(seq, now, rows, footers, upcoming, special)
        if self.store:
            if self._flushed_at is None:
                self._flushed_at = now - FLUSH_S + 60  # first flush a minute after startup
            elif now - self._flushed_at >= FLUSH_S:
                self.flush()
                self.backup_if_due()
        return self.scene

    def snapshot_age(self, at: float | None = None) -> float | None:
        """Seconds between the current scene's snapshot time and `at` (default: now)."""
        if self.scene is None:
            return None
        return (time.time() if at is None else at) - self.scene.now

    def image(self, profile_name: str, fmt: ImageFormat = "png") -> Image | None:
        """The profile's image for the current scene, or None before the first snapshot.

        When the feed has stalled (the scene is more than STALE_S old), the
        footer says so, the rows age with the wall clock, and UP NEXT and the
        Boeing/Chinook card are left out: they'd be guesses about planes long gone.
        It's redrawn once a minute while stale, so "12 min ago" keeps counting.
        """
        scene, profile = self.scene, self.profiles[profile_name]
        if scene is None:
            return None
        key = (profile_name, fmt)
        age = self.snapshot_age()
        stale = age > STALE_S
        version = (scene.seq, int(age // 60) if stale else -1)
        with self._render_lock:  # one render per profile per scene, however many displays ask
            cached = self._images.get(key)
            if cached and cached[0] == version:
                return cached[1]
            z = zone(profile)
            now = dt.datetime.fromtimestamp(scene.now, self.tz)
            rows, upcoming, special = scene.rows[z][: profile.rows], scene.upcoming.get(z, []), scene.special
            footer = scene.footers[z]
            if stale:
                footer = f"No new plane data since {now.hour % 12 or 12}:{now.minute:02d}"
                rows = [replace(r, seen_ago_s=r.seen_ago_s + age) for r in rows]
                upcoming, special = [], None
            img = render(rows, now, profile, footer, upcoming, special, self.station)
            buf = io.BytesIO()
            if fmt == "jpeg":
                img.convert("RGB").save(buf, format="JPEG", quality=90)
            else:
                img.save(buf, format="PNG", optimize=True)
            body = buf.getvalue()
            # Same bytes, same ETag: a display that sends If-None-Match gets a 304
            # while nothing visible has changed.
            out = Image(body, f'"{hashlib.sha1(body).hexdigest()[:16]}"', f"image/{fmt}")
            self._images[key] = (version, out)
            return out

    def overhead(self, profile_name: str) -> tuple[list[TickerRow], list[TickerRow]]:
        """(overhead rows, UP NEXT rows) for the profile's zone."""
        scene, profile = self.scene, self.profiles[profile_name]
        if scene is None:
            return [], []
        z = zone(profile)
        return scene.rows[z][: profile.rows], scene.upcoming.get(z, [])

    def _track_paths(self, snapshot: dict, now: float) -> None:
        for p in iter_positions(snapshot):
            path = self._paths.setdefault(p.hex, deque())
            if not path or p.t > path[-1][0]:
                path.append((p.t, p.lat, p.lon))
            while path and path[0][0] < now - 2 * TRAIL_S:
                path.popleft()
        for h in [h for h, path in self._paths.items() if not path or path[-1][0] < now - 2 * TRAIL_S]:
            del self._paths[h]

    def _trail(self, hex_: str, until: float) -> tuple[tuple[float, float], ...]:
        """The plane's path over the TRAIL_S before `until`, in nm east/north of the house."""
        from ticker.basemap import project

        return tuple(project(self.station, lat, lon) for t, lat, lon in self._paths.get(hex_, ())
                     if until - TRAIL_S <= t <= until + 1)

    def _route(self, callsign: str | None, aircraft: dict) -> Route | None:
        if not callsign or self.routes is None:
            return None
        return self.routes.route(callsign, aircraft)


def zone(p: Profile) -> Zone:
    return (p.overhead_radius_km, p.overhead_ceiling_ft)


def _callsign(aircraft: dict) -> str | None:
    return (aircraft.get("flight") or "").strip() or None
