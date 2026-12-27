"""Your region: the main airport, the airports shown by code, map labels, and the basemap.

Everything here comes from .env (or the environment), so the renderer works
anywhere; nothing in the code assumes Seattle.

  HOME_AIRPORT        CODE,City,lat,lon       e.g. SEA,Seattle,47.4502,-122.3088
                      The main airline airport. Routes show it by its city
                      ("Denver -> Seattle"), and a low airliner descending near
                      it with no believable route is shown as landing there.
  OTHER_AIRPORTS      CODE,CODE,...           e.g. BFI,PAE
                      Other airports nearby, shown by code only, so Boeing
                      Field doesn't read as a second "Seattle".
  AIRPORT_MAP_LABELS  CODE=Label,...          e.g. SEA=Sea-Tac,BFI=Boeing Field
                      Names drawn by runways on the map. Unset: the home and
                      other airports are labeled with their codes.
  BASEMAP             a file in renderer/assets/map/, without .json
                      (default puget_sound). scripts/build_basemap.py makes one.

Codes are IATA (or ICAO, if that's what your route source returns for an
airport). All of these are optional: unset, routes show whatever the route
database says, and no plane is guessed to be landing anywhere.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

DEFAULT_BASEMAP = "puget_sound"
DOTENV = Path(__file__).parents[3] / ".env"  # the repo's .env, for runs outside compose


@dataclass(frozen=True, slots=True)
class HomeAirport:
    code: str
    city: str
    lat: float
    lon: float


@dataclass(frozen=True, slots=True)
class Region:
    home: HomeAirport | None = None
    by_code: frozenset[str] = frozenset()  # shown by code, without a city
    map_labels: tuple[tuple[str, str], ...] = ()  # (code, label): a tuple, so a Region can be a cache key
    basemap: str = DEFAULT_BASEMAP

    def map_label(self, codes: tuple[str | None, ...]) -> str | None:
        """The label for an airport known by any of these codes (IATA, ICAO), or None."""
        if self.map_labels:
            labels = dict(self.map_labels)
            return next((labels[c] for c in codes if c in labels), None)
        shown = ({self.home.code} if self.home else set()) | self.by_code
        return next((c for c in codes if c in shown), None)


def from_env(env: dict[str, str]) -> Region:
    """Parse the region settings; raises ValueError naming the bad setting."""
    home = None
    if raw := env.get("HOME_AIRPORT", "").strip():
        parts = [p.strip() for p in raw.split(",")]
        try:
            code, city, lat, lon = parts
            home = HomeAirport(code.upper(), city, float(lat), float(lon))
        except ValueError:
            raise ValueError(f"HOME_AIRPORT should be CODE,City,lat,lon (e.g. SEA,Seattle,47.4502,-122.3088), "
                             f"not {raw!r}") from None
    others = frozenset(c.strip().upper() for c in env.get("OTHER_AIRPORTS", "").split(",") if c.strip())
    labels = {}
    for item in env.get("AIRPORT_MAP_LABELS", "").split(","):
        if not item.strip():
            continue
        code, sep, label = item.partition("=")
        if not sep or not code.strip() or not label.strip():
            raise ValueError(f"AIRPORT_MAP_LABELS should be CODE=Label,CODE=Label, not {item!r}")
        labels[code.strip().upper()] = label.strip()
    return Region(home, others, tuple(labels.items()), env.get("BASEMAP", "").strip() or DEFAULT_BASEMAP)


def settings(dotenv: Path = DOTENV) -> dict[str, str]:
    """The environment, plus anything in .env it doesn't set (the environment wins)."""
    env = dict(os.environ)
    if dotenv.exists():
        for line in dotenv.read_text().splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, _, v = line.partition("=")
            v = v.split(" #", 1)[0].strip()  # trailing comments
            env.setdefault(k.strip(), v.strip("'\""))
    return env


def station(env: dict[str, str]) -> tuple[float, float]:
    """The receiver's (lat, lon), from FEEDER_LAT and FEEDER_LONG."""
    return float(env["FEEDER_LAT"]), float(env["FEEDER_LONG"])


_current = Region()


def current() -> Region:
    return _current


def use(region: Region) -> None:
    """Set the region for routes and the map. The app does this once at startup."""
    global _current
    _current = region
