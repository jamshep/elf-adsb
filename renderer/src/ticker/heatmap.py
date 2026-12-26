"""Read readsb heatmaps (globe_history/YYYY/MM/DD/heatmap/NN.bin.ttf) as snapshots.

The station keeps these for every day it runs, so they are its own history:
fixtures for event detectors, and training data for predict.ArrivalModel.

Format (readsb, worked out from the files): each NN.bin.ttf is a gzip of
16-byte little-endian records <iiihh>, covering half an hour of UTC (NN = 00..47).
- The first 120 records are an index (one per 15 s slice); skip them.
- hex == 0xe7f7c9d marks the start of a slice: the time in ms is (lat << 32) | lon.
- lat >= 1 << 30 marks a callsign record: the last 8 bytes are the callsign.
- Otherwise: hex (low 24 bits), lat * 1e6, lon * 1e6, alt / 25 ft, gs * 10 kt.
  alt -123 is on the ground and -124 is unknown. The upper bits of hex flag
  the position's source, not a different aircraft: in the station's files they
  are always 0x28 << 24, on airframes (mostly US military) that are otherwise
  heard by MLAT, so they're masked off and the positions join the same track.
Each aircraft gets at most one position per 15 s slice. There's no track or
vertical rate, so snapshots() derives both from consecutive positions.
"""

from __future__ import annotations

import csv
import gzip
import math
import struct
from collections.abc import Iterable, Iterator
from pathlib import Path

TIMESTAMP = 0xE7F7C9D
INDEX_RECORDS = 120
ALT_GROUND, ALT_UNKNOWN = -123, -124
CALLSIGN_FLAG = 1 << 30


def records(path: Path) -> Iterator[tuple]:
    """("pos", t, hex, lat, lon, alt_ft | "ground" | None, gs) and ("callsign", t, hex, callsign)."""
    raw = gzip.open(path).read()
    t = None
    for i in range(INDEX_RECORDS * 16, len(raw) - 15, 16):
        h, lat, lon, alt, gs = struct.unpack_from("<iiihh", raw, i)
        if h == TIMESTAMP:
            t = ((lat & 0xFFFFFFFF) << 32 | (lon & 0xFFFFFFFF)) / 1000
            continue
        if t is None:
            continue
        hex_ = f"{h & 0xFFFFFF:06x}"
        if lat >= CALLSIGN_FLAG:
            cs = raw[i + 8:i + 16].decode("ascii", "replace").strip("\x00 ")
            if cs:
                yield ("callsign", t, hex_, cs)
            continue
        a = "ground" if alt == ALT_GROUND else None if alt == ALT_UNKNOWN else alt * 25
        yield ("pos", t, hex_, lat / 1e6, lon / 1e6, a, gs / 10)


def day_files(globe_history: Path, day: str) -> list[Path]:
    """Heatmap files for a UTC day "YYYY-MM-DD", in time order."""
    y, m, d = day.split("-")
    return sorted((globe_history / y / m / d / "heatmap").glob("*.bin.ttf"))


def load_db(path: Path) -> dict[str, dict]:
    """tar1090's aircraft.csv.gz: hex;registration;type;flags;description;year;owner;"""
    db = {}
    with gzip.open(path, "rt") as f:
        for row in csv.reader(f, delimiter=";"):
            if len(row) >= 4:
                db[row[0].lower()] = {"r": row[1] or None, "t": row[2] or None,
                                      "dbFlags": 1 if row[3][:1] == "1" else 0,
                                      "desc": (row[4] if len(row) > 4 else "") or None}
    return db


def snapshots(paths: Iterable[Path], step_s: float = 15, max_age_s: float = 60,
              db: dict[str, dict] | None = None) -> Iterator[dict]:
    """aircraft.json-shaped snapshots, one per step_s, built from heatmap records."""
    callsign: dict[str, str] = {}
    last: dict[str, tuple] = {}  # hex -> (t, lat, lon, alt, gs)
    derived: dict[str, tuple[float | None, float | None]] = {}  # hex -> (track, rate)
    next_emit = None
    for path in paths:
        for rec in records(path):
            t = rec[1]
            if next_emit is None:
                next_emit = t - t % step_s + step_s
            while t >= next_emit:
                yield _snapshot(next_emit, last, derived, callsign, max_age_s, db)
                next_emit += step_s
            if rec[0] == "callsign":
                callsign[rec[2]] = rec[3]
                continue
            _, t, h, lat, lon, alt, gs = rec
            prev = last.get(h)
            if prev and 0 < t - prev[0] <= 120:
                track = _bearing(prev[1], prev[2], lat, lon) if (lat, lon) != prev[1:3] else None
                rate = ((alt - prev[3]) / (t - prev[0]) * 60
                        if isinstance(alt, int) and isinstance(prev[3], int) else None)
                old_track = derived.get(h, (None, None))[0]
                derived[h] = (track if track is not None else old_track, rate)
            elif prev and t - prev[0] > 120:
                derived.pop(h, None)  # back after a gap: its old heading says nothing now
            last[h] = (t, lat, lon, alt, gs)
    if next_emit is not None:  # the positions after the last slice boundary
        yield _snapshot(next_emit, last, derived, callsign, max_age_s, db)


def _snapshot(now, last, derived, callsign, max_age_s, db) -> dict:
    aircraft = []
    for h, (t, lat, lon, alt, gs) in last.items():
        if now - t > max_age_s:
            continue
        track, rate = derived.get(h, (None, None))
        a = {"hex": h, "lat": lat, "lon": lon, "alt_baro": alt, "gs": gs,
             "seen_pos": round(now - t, 1), "seen": round(now - t, 1)}
        if h in callsign:
            a["flight"] = callsign[h]
        if track is not None:
            a["track"] = round(track, 1)
        if rate is not None:
            a["baro_rate"] = round(rate)
        if db and h in db:
            a.update({k: v for k, v in db[h].items() if v is not None})
        aircraft.append(a)
    return {"now": now, "aircraft": aircraft}


def _bearing(lat1, lon1, lat2, lon2) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dl = math.radians(lon2 - lon1)
    y = math.sin(dl) * math.cos(p2)
    x = math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dl)
    return math.degrees(math.atan2(y, x)) % 360
