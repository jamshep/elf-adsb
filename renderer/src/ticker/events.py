"""Notable events detected from position tracks: go-arounds, Boeing test flights, Chinooks.

A go-around here means any aborted landing: a low point near a runway that the
aircraft descended into and then climbed away from. Touch-and-goes and bounced
landings count too (deliberately not distinguished), so a brief "ground"
report at the low point is allowed. A normal landing never climbs back out
within the look-ahead, and a departure never descended into its low point.

Each approach is judged on its own low point, not the flight's overall
minimum: a plane that goes around and then lands has its lowest point at the
landing, and judging that missed 6 of 7 real go-arounds.

Thresholds were tuned on real SEA traffic from 2026-11-07, a windy night with
seven go-arounds between 20:44 and 21:05 PST
(tests/fixtures/sea_goarounds_20261107.jsonl.gz). Altitudes are barometric,
so they are only compared with each other. The one absolute check is
MAX_LOW_ABOVE_FIELD_FT, and that limit is loose on purpose.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field

from ticker.feed import Position, distance_nm, iter_positions


@dataclass(frozen=True, slots=True)
class Airport:
    code: str
    lat: float
    lon: float
    elev_ft: int


@dataclass(frozen=True, slots=True)
class GoAround:
    hex: str
    flight: str | None
    airport: str
    t: float  # time of the low point, unix seconds
    low_alt_ft: int  # barometric; field elevation if it touched down
    low_dist_nm: float


class GoAroundDetector:
    """Feed it positions as they arrive. Each go-around is reported exactly once."""

    NEAR_NM = 6.0  # low point must be this close to the airport
    MAX_LOW_ABOVE_FIELD_FT = 1600  # and no higher than this above the field
    LOCAL_MIN_S = 60  # lowest point within +/- this many seconds
    LOOKBACK_S = 240  # descended CLIMB_FT into the low point within this
    LOOKAHEAD_S = 240  # and climbed CLIMB_FT out of it within this
    CLIMB_FT = 600
    MIN_CLIMB_SAMPLES = 2  # a single bad altitude is not a climb
    DEBOUNCE_S = 600  # one event per aircraft per this window
    KEEP_S = 900  # track history kept per aircraft

    def __init__(self, airports: Iterable[Airport]):
        self.airports = tuple(airports)
        self._tracks: dict[str, dict[int, Position]] = defaultdict(dict)
        self._flight: dict[str, str] = {}
        self._reported: dict[str, float] = {}

    def update(self, positions: Iterable[Position]) -> list[GoAround]:
        touched: set[str] = set()
        latest = 0.0
        for p in positions:
            self._tracks[p.hex][round(p.t)] = p  # snapshots repeat stale positions
            if p.flight:
                self._flight[p.hex] = p.flight
            touched.add(p.hex)
            latest = max(latest, p.t)
        events = [e for h in touched for e in self._scan(h)]
        if latest:
            self._prune(latest)
        return sorted(events, key=lambda e: e.t)

    def _scan(self, hex_: str) -> list[GoAround]:
        samples = [p for _, p in sorted(self._tracks[hex_].items())]
        found = []
        for ap in self.airports:
            alts = [_effective_alt(p, ap) for p in samples]
            for i, (p, alt) in enumerate(zip(samples, alts)):
                if alt is None or alt - ap.elev_ft > self.MAX_LOW_ABOVE_FIELD_FT:
                    continue
                if abs(p.t - self._reported.get(hex_, -1e12)) < self.DEBOUNCE_S:
                    continue
                dist = distance_nm(p.lat, p.lon, ap.lat, ap.lon)
                if dist > self.NEAR_NM:
                    continue
                window = [a for q, a in zip(samples, alts) if abs(q.t - p.t) <= self.LOCAL_MIN_S and a is not None]
                if min(window) < alt:
                    continue
                before = [a for q, a in zip(samples, alts) if p.t - self.LOOKBACK_S <= q.t < p.t and a is not None]
                if not before or max(before) < alt + self.CLIMB_FT:
                    continue
                after = [a for q, a in zip(samples, alts) if p.t < q.t <= p.t + self.LOOKAHEAD_S and a is not None]
                if sum(a >= alt + self.CLIMB_FT for a in after) < self.MIN_CLIMB_SAMPLES:
                    continue
                self._reported[hex_] = p.t
                found.append(GoAround(hex_, p.flight or self._flight.get(hex_), ap.code, p.t, alt, round(dist, 1)))
        return found

    def _prune(self, now: float) -> None:
        for h in list(self._tracks):
            tr = self._tracks[h]
            for k in [k for k in tr if k < now - self.KEEP_S]:
                del tr[k]
            if not tr:
                del self._tracks[h]
                self._flight.pop(h, None)
        for h in [h for h, t in self._reported.items() if t < now - self.KEEP_S - self.DEBOUNCE_S]:
            del self._reported[h]


def _effective_alt(p: Position, ap: Airport) -> int | None:
    return ap.elev_ft if p.on_ground else p.alt_baro


def detect_go_arounds(snapshots: Iterable[dict], airports: Iterable[Airport]) -> list[GoAround]:
    """Replay recorded snapshots (oldest first) and return every go-around."""
    det = GoAroundDetector(airports)
    return [e for snap in snapshots for e in det.update(iter_positions(snap))]


# --- Boeing test flights --------------------------------------------------------
#
# Boeing tests from Renton, Boeing Field, and Paine Field, all near the station.
# In the station's first 10 days of history (Nov 8-21) there were 80 flights
# with BOE callsigns, ~8 on a weekday, but only 3 entered the 5 km / 10,000 ft
# overhead zone. So there are two triggers: NEAR (within 15 nm) for the
# standard card, and OVERHEAD (within the zone radius, up to 25,000 ft, since
# test flights often pass at 10-20k) for a special full-screen card.

BOEING_CALLSIGN = re.compile(r"^BOE[0-9A-Z]{1,5}$")
# The company itself ("BOEING CO", "The Boeing Company"), not every owner with
# Boeing in its name: the Boeing Employees Flying Association's Cessnas fly here daily.
BOEING_OWNER = re.compile(r"^(THE )?BOEING (CO|COMPANY)\b", re.IGNORECASE)


def is_boeing_test(aircraft: dict) -> bool:
    cs = (aircraft.get("flight") or "").strip()
    return bool(BOEING_CALLSIGN.match(cs)) or bool(BOEING_OWNER.match((aircraft.get("ownOp") or "").strip()))


# --- Chinook helicopters ---------------------------------------------------------
#
# Around Seattle the Army flies CH-47s out of Joint Base Lewis-McChord. In the
# station's first four weeks it heard five of them, a couple of them close and
# low: rare, low, slow, and loud.

CHINOOK_TYPES = {"H47", "CH47"}  # H47 is ICAO's code; CH47 turns up in older data


def is_chinook(aircraft: dict) -> bool:
    return aircraft.get("t") in CHINOOK_TYPES or "CHINOOK" in (aircraft.get("desc") or "").upper()


# --- Watching for special aircraft --------------------------------------------------

@dataclass(slots=True)
class SpotFlight:
    hex: str
    callsign: str | None
    first_seen: float
    last_seen: float  # last position anywhere
    last_near: float  # last position within NEAR_NM
    distance_nm: float
    aircraft: dict
    overhead_until: float = 0.0
    trail: list[tuple[float, float, float]] = field(default_factory=list)  # (t, lat, lon)


class SpotWatch:
    """Special aircraft near the house: NEAR for a card, OVERHEAD for the full-screen one.

    Subclasses say what counts (matches) and how close is near or overhead.
    """

    KIND = ""
    NEAR_NM = 15
    OVERHEAD_KM = 5
    OVERHEAD_CEILING_FT = 25000
    LINGER_S = 60  # keep the card up briefly after it leaves, so it doesn't flicker
    OVERHEAD_LINGER_S = 90
    TRAIL_S = 3 * 3600
    REVISIT_S = 3 * 3600  # back near after this long: a new visit, counted again

    def __init__(self, lat: float, lon: float):
        self.lat, self.lon = lat, lon
        self.flights: dict[str, SpotFlight] = {}
        self.now = 0.0
        self.near_today: dict[str, float] = {}  # hex -> start of its latest visit within NEAR_NM

    def update(self, snapshot: dict) -> None:
        now = snapshot["now"] / 1000 if snapshot["now"] > 1e11 else snapshot["now"]
        self.now = now
        for a in snapshot.get("aircraft") or snapshot.get("ac") or []:
            if "lat" not in a or "lon" not in a or not self.matches(a):
                continue
            t = now - float(a.get("seen_pos", 0))
            d = distance_nm(self.lat, self.lon, a["lat"], a["lon"])
            f = self.flights.get(a["hex"])
            if f is None:
                f = self.flights[a["hex"]] = SpotFlight(
                    a["hex"], (a.get("flight") or "").strip() or None, t, t, 0.0, d, a)
            f.last_seen, f.distance_nm, f.aircraft = t, d, a
            f.callsign = (a.get("flight") or "").strip() or f.callsign
            if not f.trail or f.trail[-1][1:] != (a["lat"], a["lon"]):
                f.trail.append((t, a["lat"], a["lon"]))
            f.trail = [p for p in f.trail if p[0] >= t - self.TRAIL_S]
            if d <= self.NEAR_NM:
                # A new visit (gone for REVISIT_S) counts again, e.g. the same test
                # airframe the next day; startup's reload keeps a visit in progress.
                first = self.near_today.get(a["hex"])
                if first is None or (t - f.last_near > self.REVISIT_S and t - first > self.REVISIT_S):
                    self.near_today[a["hex"]] = t
                f.last_near = t
            alt = a.get("alt_baro")
            if (d * 1.852 <= self.OVERHEAD_KM and isinstance(alt, (int, float))
                    and alt <= self.OVERHEAD_CEILING_FT):
                f.overhead_until = t + self.OVERHEAD_LINGER_S
        for h in [h for h, f in self.flights.items() if now - f.last_seen > self.TRAIL_S]:
            del self.flights[h]

    def near(self) -> list[SpotFlight]:
        """Flights within NEAR_NM now (or just now), nearest first."""
        live = [f for f in self.flights.values() if self.now - f.last_near <= self.LINGER_S]
        return sorted(live, key=lambda f: f.distance_nm)

    def overhead(self) -> SpotFlight | None:
        live = [f for f in self.flights.values() if self.now <= f.overhead_until]
        return min(live, key=lambda f: f.distance_nm) if live else None

    def count_since(self, t: float) -> int:
        """Distinct airframes whose latest visit within NEAR_NM began since t."""
        return sum(1 for first in self.near_today.values() if first >= t)

    def matches(self, aircraft: dict) -> bool:
        raise NotImplementedError


class BoeingWatch(SpotWatch):
    KIND = "boeing"

    def matches(self, aircraft: dict) -> bool:
        return is_boeing_test(aircraft)


class ChinookWatch(SpotWatch):
    """Helicopters are low and slow: near is closer, and overhead is low."""

    KIND = "chinook"
    NEAR_NM = 10
    OVERHEAD_KM = 4  # close enough to hear: "listen for the two rotors"
    OVERHEAD_CEILING_FT = 5000

    def matches(self, aircraft: dict) -> bool:
        return is_chinook(aircraft)


BoeingFlight = SpotFlight  # the old name
