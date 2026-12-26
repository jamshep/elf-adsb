"""Predict which planes will pass overhead soon ("UP NEXT"), with an ETA.

Arrivals don't fly straight at the house: they fly a downwind leg away from
the runway, turn, and come back along the final approach. Five minutes out, a
plane that will pass overhead can be pointing away from us. So straight-line
extrapolation can't see them coming, but history can.

ArrivalModel learns, for each ~1 km grid cell, heading sector, and altitude band
near the station: how often planes there went on to enter the overhead zone,
and how long it took. A plane in a cell that usually leads overhead gets that
cell's median ETA. In north flow nothing comes overhead, so the same cells
stop predicting once the model has seen it (train on both flows).

For traffic the model hasn't seen (a helicopter heading straight for us), a
straight-line closest-approach check fills in.

In production the renderer can retrain from its own history every night; the
prototype trains on recordings.
"""

from __future__ import annotations

import json
import math
import statistics
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from ticker.feed import distance_nm

KM_PER_NM = 1.852
CELL_LAT, CELL_LON = 0.01, 0.015  # ~1.1 km each way near 47 N (a bit narrower east-west farther north)
SECTORS = 8
MAX_ALT_FT = 12000
HORIZON_S = 600
MIN_SAMPLES = 4
MIN_HIT_RATE = 0.5
PASS_GAP_S = 600


@dataclass(frozen=True, slots=True)
class Upcoming:
    hex: str
    eta_s: float
    aircraft: dict
    how: str  # "pattern" or "straight"


def _key(lat: float, lon: float, track: float, alt: float, di: int = 0, dj: int = 0) -> str:
    sector = round(track / (360 / SECTORS)) % SECTORS
    band = 0 if alt < 6000 else 1
    return f"{math.floor(lat / CELL_LAT) + di},{math.floor(lon / CELL_LON) + dj},{sector},{band}"


def _airborne(a: dict) -> bool:
    alt = a.get("alt_baro")
    return isinstance(alt, (int, float)) and "lat" in a and "lon" in a


class ArrivalModel:
    def __init__(self, lat: float, lon: float, radius_km: float = 5, ceiling_ft: int = 10000):
        self.lat, self.lon, self.radius_km, self.ceiling_ft = lat, lon, radius_km, ceiling_ft
        self.cells: dict[str, tuple[int, int, float]] = {}  # key -> (samples, hits, median ETA)

    def in_zone(self, a: dict) -> bool:
        return (_airborne(a) and a["alt_baro"] <= self.ceiling_ft
                and distance_nm(self.lat, self.lon, a["lat"], a["lon"]) * KM_PER_NM <= self.radius_km)

    def train(self, snapshots: Iterable[dict]) -> ArrivalModel:
        # Snapshots repeat a position until a newer one arrives (heatmap replay
        # carries it for up to a minute), so key each track by the position's
        # own time: every observation counts once.
        tracks: dict[str, dict[float, dict]] = defaultdict(dict)
        end = None
        for snap in snapshots:
            now = snap["now"] / 1000 if snap["now"] > 1e11 else snap["now"]
            end = now
            for a in snap.get("aircraft") or snap.get("ac") or []:
                if _airborne(a):
                    tracks[a["hex"]].setdefault(round(now - a.get("seen_pos", 0), 1), a)
        stats: dict[str, list] = defaultdict(lambda: [0, []])
        for by_time in tracks.values():
            points = sorted(by_time.items(), key=lambda p: p[0])
            entries, last_in = [], -1e12
            for t, a in points:
                if self.in_zone(a):
                    if t - last_in > PASS_GAP_S:
                        entries.append(t)
                    last_in = t
            for t, a in points:
                if self.in_zone(a) or a["alt_baro"] > MAX_ALT_FT or a.get("track") is None:
                    continue
                nxt = next((e for e in entries if e > t), None)
                hit = nxt is not None and nxt - t <= HORIZON_S
                if not hit and end is not None and end - t < HORIZON_S:
                    continue  # the data ends before we'd know whether it came overhead
                s = stats[_key(a["lat"], a["lon"], a["track"], a["alt_baro"])]
                s[0] += 1
                if hit:
                    s[1].append(nxt - t)
        self.cells = {k: (n, len(etas), statistics.median(etas) if etas else 0.0)
                      for k, (n, etas) in stats.items()}
        return self

    def _pooled(self, a: dict) -> tuple[float, float, float]:
        """(samples, hits, ETA) over the cell and its 8 neighbors; the cell counts double."""
        n = hits = eta_w = 0.0
        for di in (-1, 0, 1):
            for dj in (-1, 0, 1):
                cell = self.cells.get(_key(a["lat"], a["lon"], a["track"], a["alt_baro"], di, dj))
                if not cell:
                    continue
                w = 2 if di == dj == 0 else 1
                n += w * cell[0]
                hits += w * cell[1]
                eta_w += w * cell[1] * cell[2]
        return n, hits, (eta_w / hits if hits else 0.0)

    def eta(self, a: dict) -> float | None:
        n, hits, eta = self._pooled(a)
        if n < MIN_SAMPLES or hits / n < MIN_HIT_RATE:
            return None
        return eta

    def known(self, a: dict) -> bool:
        return self._pooled(a)[0] >= MIN_SAMPLES

    def upcoming(self, snapshot: dict, exclude: set[str] = frozenset()) -> list[Upcoming]:
        """Planes not yet overhead that are expected within HORIZON_S, soonest first."""
        out = []
        for a in snapshot.get("aircraft") or snapshot.get("ac") or []:
            if (not _airborne(a) or a["hex"] in exclude or self.in_zone(a)
                    or a["alt_baro"] > MAX_ALT_FT or a.get("track") is None):
                continue
            eta = self.eta(a)
            how = "pattern"
            if eta is None and not self.known(a):
                eta, how = self._straight_line(a), "straight"
            if eta is not None:
                out.append(Upcoming(a["hex"], eta, a, how))
        return sorted(out, key=lambda u: u.eta_s)

    def _straight_line(self, a: dict) -> float | None:
        """Time until a straight-line path enters the zone, within 5 minutes."""
        gs = a.get("gs")
        if not gs:
            return None
        k = math.cos(math.radians(self.lat))
        x = (a["lon"] - self.lon) * 60 * k  # nm east of the station
        y = (a["lat"] - self.lat) * 60  # nm north
        tr = math.radians(a["track"])
        vx, vy = gs * math.sin(tr) / 3600, gs * math.cos(tr) / 3600  # nm/s
        r = self.radius_km / KM_PER_NM
        b, c = x * vx + y * vy, x * x + y * y - r * r
        vv = vx * vx + vy * vy
        disc = b * b - vv * c
        if disc < 0:
            return None
        t = (-b - math.sqrt(disc)) / vv
        if not 0 < t <= 300:
            return None
        alt = a["alt_baro"] + (a.get("baro_rate") or 0) * t / 60
        return t if alt <= self.ceiling_ft else None

    def save(self, path: Path) -> None:
        path.write_text(json.dumps({"station": [self.lat, self.lon], "radius_km": self.radius_km,
                                    "ceiling_ft": self.ceiling_ft, "cells": self.cells}))

    @classmethod
    def load(cls, path: Path) -> ArrivalModel:
        d = json.loads(path.read_text())
        m = cls(*d["station"], d["radius_km"], d["ceiling_ft"])
        m.cells = {k: tuple(v) for k, v in d["cells"].items()}
        return m


class UpNext:
    """Keeps UP NEXT steady between snapshots.

    A plane stays listed until MISSES_TO_DROP snapshots in a row stop predicting
    it, or it's overdue. Its expected arrival time is smoothed, so the ETA counts
    down instead of jumping around.
    """

    MISSES_TO_DROP = 4
    HITS_TO_SHOW = 2  # one-snapshot blips never reach the screen
    OVERDUE_S = 45
    SMOOTHING = 0.35  # weight of each new estimate

    def __init__(self, model: ArrivalModel):
        self.model = model
        self._arrive: dict[str, float] = {}
        self._misses: dict[str, int] = {}
        self._latest: dict[str, Upcoming] = {}
        self._hits: dict[str, int] = {}

    def update(self, snapshot: dict, exclude: set[str] = frozenset()) -> list[Upcoming]:
        now = snapshot["now"] / 1000 if snapshot["now"] > 1e11 else snapshot["now"]
        seen = {a["hex"]: a for a in snapshot.get("aircraft") or snapshot.get("ac") or []}
        fresh = {u.hex: u for u in self.model.upcoming(snapshot, exclude)}
        for h, u in fresh.items():
            arrive = now + u.eta_s
            old = self._arrive.get(h)
            self._arrive[h] = arrive if old is None else old + self.SMOOTHING * (arrive - old)
            self._misses[h] = 0
            self._hits[h] = self._hits.get(h, 0) + 1
            self._latest[h] = u
        for h in list(self._arrive):
            if h in fresh:
                continue
            self._misses[h] += 1
            gone = h in exclude or (h in seen and self.model.in_zone(seen[h]))
            if gone or self._misses[h] >= self.MISSES_TO_DROP or now - self._arrive[h] > self.OVERDUE_S:
                for d in (self._arrive, self._misses, self._latest, self._hits):
                    d.pop(h, None)
            elif h in seen:
                self._latest[h] = Upcoming(h, 0, seen[h], self._latest[h].how)
        out = [Upcoming(h, max(0.0, self._arrive[h] - now), self._latest[h].aircraft, self._latest[h].how)
               for h in self._arrive if self._hits[h] >= self.HITS_TO_SHOW]
        return sorted(out, key=lambda u: u.eta_s)
