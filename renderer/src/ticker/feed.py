"""Poll and parse aircraft.json from ultrafeeder (and adsb.lol snapshots).

Inside the compose network the URL is http://ultrafeeder/data/aircraft.json.
Top-level keys: now, messages, aircraft[]. With TAR1090_ENABLE_AC_DB=true each
aircraft also carries r (registration) and t (ICAO type), which can spare some
adsbdb lookups. alt_baro is feet, or the string "ground".

adsb.lol's /v2 API returns the same per-aircraft fields (readsb format) with
two differences: the list is under "ac", and "now" is in milliseconds.
iter_positions() accepts either.
"""

from __future__ import annotations

import math
from collections.abc import Iterator
from dataclasses import dataclass

EARTH_RADIUS_NM = 3440.065


@dataclass(frozen=True, slots=True)
class Position:
    hex: str
    flight: str | None  # callsign with padding stripped; None if not broadcast
    t: float  # unix seconds when this position was measured (now - seen_pos)
    lat: float
    lon: float
    alt_baro: int | None  # pressure altitude, feet; None if unknown or on ground
    on_ground: bool


def snapshot_time(snapshot: dict) -> float:
    """The snapshot's "now" in unix seconds (adsb.lol sends milliseconds)."""
    now = float(snapshot["now"])
    return now / 1000 if now > 1e11 else now


def iter_positions(snapshot: dict) -> Iterator[Position]:
    """Yield one Position per aircraft that has a lat/lon."""
    now = snapshot_time(snapshot)
    for a in snapshot.get("aircraft") or snapshot.get("ac") or []:
        if "lat" not in a or "lon" not in a:
            continue
        alt = a.get("alt_baro")
        yield Position(
            hex=a["hex"],
            flight=(a.get("flight") or "").strip() or None,
            t=now - float(a.get("seen_pos", 0)),
            lat=a["lat"],
            lon=a["lon"],
            alt_baro=int(alt) if isinstance(alt, (int, float)) else None,
            on_ground=alt == "ground",
        )


def distance_nm(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance in nautical miles."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * EARTH_RADIUS_NM * math.asin(math.sqrt(h))


def project(center: tuple[float, float], lat: float, lon: float) -> tuple[float, float]:
    """(nm east, nm north) of center: flat, which is close enough within a map's few miles."""
    lat0, lon0 = center
    return (lon - lon0) * math.cos(math.radians(lat0)) * 60, (lat - lat0) * 60


def bearing_deg(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Initial great-circle bearing from point 1 to point 2, degrees clockwise from north."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dl = math.radians(lon2 - lon1)
    y = math.sin(dl) * math.cos(p2)
    x = math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dl)
    return math.degrees(math.atan2(y, x)) % 360
