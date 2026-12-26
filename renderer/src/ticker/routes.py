"""Routes as a list of stops, with a sanity check against where the plane is.

Route databases look routes up by callsign and are often stale (CLAUDE.md,
Open Questions). Each stop carries its airport position, so check() can ask:
is the plane anywhere near one of this route's legs? A plane over Seattle on
"San Francisco -> Los Angeles" isn't. When it's also descending near the home
airport (HOME_AIRPORT, ticker.region) it is landing there, whatever the
database says, so the route becomes "? -> Seattle".

Every route shown is also localized: the home airport takes its city name from
HOME_AIRPORT, and OTHER_AIRPORTS lose theirs, so "Boeing Field BFI" (whose
database city is also Seattle) reads as just "BFI".
"""

from __future__ import annotations

from dataclasses import dataclass

from ticker import region
from ticker.feed import distance_nm


@dataclass(frozen=True, slots=True)
class Stop:
    code: str | None  # IATA, e.g., "SEA"; None for an unknown stop
    city: str | None
    lat: float | None = None
    lon: float | None = None


UNKNOWN = Stop(None, None)


@dataclass(frozen=True, slots=True)
class Route:
    airline: str | None
    stops: tuple[Stop, ...]

    @classmethod
    def of(cls, airline: str | None, *stops: tuple) -> Route:
        """Route.of("Alaska Airlines", ("LAS", "Las Vegas"), ("SEA", "Seattle", 47.45, -122.31))"""
        return cls(airline, tuple(Stop(*st) for st in stops))


@dataclass(frozen=True, slots=True)
class RouteView:
    stops: tuple[Stop, ...]
    leg: int | None  # the plane is between stops[leg] and stops[leg + 1]
    note: str | None = None  # instead of stops: "route unknown"


NEAR_HOME_NM = 30
LOW_FT = 8000
VERT_FPM = 400
DETOUR_NM, DETOUR_FRACTION = 60, 0.15


def check(route: Route | None, aircraft: dict, light: bool = False) -> RouteView | None:
    """Pick the leg the plane is on, or replace an implausible route.

    Returns None when there's nothing to show (the caller picks a note).
    light (small planes, helicopters): never guess "landing at home" for these;
    they cruise low near the airport all the time.
    """
    view = _check(route, aircraft, light)
    return RouteView(_localize(view.stops), view.leg, view.note) if view else None


def _localize(stops: tuple[Stop, ...]) -> tuple[Stop, ...]:
    reg = region.current()
    home = reg.home.code if reg.home else None
    return tuple(Stop(st.code, reg.home.city, st.lat, st.lon) if st.code and st.code == home
                 else Stop(st.code, None, st.lat, st.lon) if st.code in reg.by_code
                 else st for st in stops)


def _check(route: Route | None, aircraft: dict, light: bool) -> RouteView | None:
    lat, lon = aircraft.get("lat"), aircraft.get("lon")
    stops = route.stops if route else ()
    if (stops and lat is not None and lon is not None
            and all(s.lat is not None and s.lon is not None for s in stops)):
        alt, vert = aircraft.get("alt_baro"), aircraft.get("baro_rate", aircraft.get("geom_rate"))
        low = isinstance(alt, (int, float)) and alt <= LOW_FT and vert is not None
        best = None
        for i in range(len(stops) - 1):
            a, b = stops[i], stops[i + 1]
            leg = distance_nm(a.lat, a.lon, b.lat, b.lon)
            to_a, to_b = distance_nm(a.lat, a.lon, lat, lon), distance_nm(lat, lon, b.lat, b.lon)
            detour = to_a + to_b - leg
            if detour > DETOUR_NM + DETOUR_FRACTION * leg:
                continue
            # Next to a stop, a straight line fits both legs through it. Low and
            # descending means arriving there; low and climbing means leaving.
            score = detour
            if low and vert < -VERT_FPM and to_b <= NEAR_HOME_NM:
                score -= 1000
            if low and vert > VERT_FPM and to_a <= NEAR_HOME_NM:
                score -= 1000
            if best is None or score < best[1]:
                best = (i, score)
        if best:
            arriving_home = None if light else _near_home(aircraft)
            end = stops[best[0] + 1]
            if (arriving_home and arriving_home.stops[1] is not UNKNOWN
                    and distance_nm(end.lat, end.lon, lat, lon) > NEAR_HOME_NM):
                # Descending in the home airport's arrival stream on a leg that
                # ends somewhere else (e.g., Everett -> Las Vegas, which passes
                # "close enough" to SEA): the database is stale, the plane is
                # landing at home.
                return arriving_home
            return RouteView(stops, best[0])
        # implausible: fall through to what the plane is doing
    elif stops:
        return RouteView(stops, None)  # can't check without positions

    near_home = None if light else _near_home(aircraft)
    if near_home:
        return near_home
    return None


LEVEL_ARRIVAL_FT = 7000  # SEA arrivals run ~4,000-6,000 ft on downwind and base


def _near_home(aircraft: dict) -> RouteView | None:
    """A plane low and descending near the home airport is landing there; climbing, it just left.

    Level and low (<= 7,000 ft) counts as landing too: that's the downwind and
    base legs of the arrival pattern. Light planes and helicopters are left out,
    since they fly level at those heights all the time.
    """
    alt, vert = aircraft.get("alt_baro"), aircraft.get("baro_rate", aircraft.get("geom_rate"))
    lat, lon = aircraft.get("lat"), aircraft.get("lon")
    if not isinstance(alt, (int, float)) or vert is None or lat is None or lon is None or alt > LOW_FT:
        return None
    ap = region.current().home
    if ap is None or distance_nm(ap.lat, ap.lon, lat, lon) > NEAR_HOME_NM:
        return None
    home = Stop(ap.code, ap.city, ap.lat, ap.lon)
    if vert < -VERT_FPM:
        return RouteView((UNKNOWN, home), 0)
    if vert > VERT_FPM:
        return RouteView((home, UNKNOWN), 0)
    if alt <= LEVEL_ARRIVAL_FT and aircraft.get("category") not in ("A1", "A7"):
        return RouteView((UNKNOWN, home), 0)
    return None
