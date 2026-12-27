"""Rolling "last N seen" overhead list and daily stats.

The tracker keeps a recent window in memory; ticker.live flushes its passes to
SQLite (ticker.store) every few minutes and reloads them at startup.

A pass is one airframe under one callsign inside the overhead zone. Airframes
switch to their next flight number on the ground, so the key is hex + callsign.
A gap longer than PASS_GAP_S starts a new pass for the same key.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from ticker.feed import distance_nm, iter_positions

KM_PER_NM = 1.852


@dataclass(slots=True)
class Pass:
    hex: str
    flight: str | None
    first_t: float
    last_t: float
    closest_km: float
    alt_at_closest: int | None
    aircraft: dict = field(repr=False)  # latest raw aircraft.json entry


class OverheadTracker:
    PASS_GAP_S = 600

    def __init__(self, lat: float, lon: float, radius_km: float = 5, ceiling_ft: int = 10000):
        self.lat, self.lon = lat, lon
        self.radius_km, self.ceiling_ft = radius_km, ceiling_ft
        self.passes: list[Pass] = []
        self._open: dict[tuple[str, str | None], Pass] = {}

    def update(self, snapshot: dict) -> bool:
        """Feed one aircraft.json snapshot. Returns True if the list changed."""
        raw = {a["hex"]: a for a in snapshot.get("aircraft") or snapshot.get("ac") or []}
        changed = False
        for p in iter_positions(snapshot):
            if p.on_ground or p.alt_baro is None or p.alt_baro > self.ceiling_ft:
                continue
            km = distance_nm(self.lat, self.lon, p.lat, p.lon) * KM_PER_NM
            if km > self.radius_km:
                continue
            key = (p.hex, p.flight)
            cur = self._open.get(key)
            if cur is None or p.t - cur.last_t > self.PASS_GAP_S:
                cur = Pass(p.hex, p.flight, p.t, p.t, km, p.alt_baro, raw[p.hex])
                self._open[key] = cur
                self.passes.append(cur)
                changed = True
            cur.last_t = max(cur.last_t, p.t)
            cur.aircraft = raw[p.hex]
            if km < cur.closest_km:
                cur.closest_km, cur.alt_at_closest = km, p.alt_baro
        return changed

    def recent(self, n: int) -> list[Pass]:
        return sorted(self.passes, key=lambda p: p.last_t, reverse=True)[:n]

    def restore(self, passes: list[Pass]) -> None:
        """Reload saved passes (oldest first). The latest per hex + callsign stays open."""
        self.passes = list(passes)
        self._open = {(p.hex, p.flight): p for p in sorted(passes, key=lambda p: p.first_t)}

    def prune(self, before: float) -> None:
        """Forget passes last seen before t, so a long-running service stays small."""
        self.passes = [p for p in self.passes if p.last_t >= before]
        self._open = {k: p for k, p in self._open.items() if p.last_t >= before}

    def count_since(self, t: float) -> int:
        return sum(p.first_t >= t for p in self.passes)
