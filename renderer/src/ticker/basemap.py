"""A north-up map around the house: water, highways, and runways.

The basemap is a regional file in assets/map/ (BASEMAP in .env, default
puget_sound; scripts/build_basemap.py makes one for any US area from
public-domain TIGER and OurAirports data). It's centered on the station only
here, at render time, so the file never points at a house. A station outside
the basemap gets a plain map panel instead (covers()). Coordinates are
projected like the dashboard's trails: nautical miles east and north of the
center, with longitude scaled by cos(latitude).

render_map() is cached per size, center, radius, and region, so the dashboard
pays for it once and pastes it after that.
"""

from __future__ import annotations

import json
import logging
import math
from functools import cache

from PIL import Image, ImageDraw

from ticker import region
from ticker.render import RENDERER_DIR, REGULAR, _font

log = logging.getLogger(__name__)

MAP_DIR = RENDERER_DIR / "assets/map"
EDGE_MARGIN_NM = 8  # the dashboard's widest map reaches ~8 miles from the station
NM_PER_MI = 0.868976
SUPERSAMPLE = 3

LAND = (22, 36, 56)
WATER = (24, 70, 120)
ROAD_MAJOR = (78, 96, 122)
ROAD_MINOR = (46, 62, 86)
RUNWAY = (160, 174, 194)
LABEL = (120, 165, 205)
AIRPORT_LABEL = (175, 188, 206)

# TIGER abbreviates feature names; kids get the long form.
WORDS = {"Lk": "Lake", "Psge": "Passage", "Hbr": "Harbor", "Cnl": "Canal", "Inlt": "Inlet",
         "Bay": "Bay", "Riv": "River", "Slough": "Slough", "Rsvr": "Reservoir", "Pt": "Point"}


@cache
def _load(name: str) -> dict | None:
    path = MAP_DIR / f"{name}.json"
    if not path.exists():
        log.warning("no basemap %s (BASEMAP); maps will be plain. Make one with scripts/build_basemap.py", path)
        return None
    return json.loads(path.read_text())


@cache
def _covers(name: str, center: tuple[float, float]) -> bool:
    data = _load(name)
    if data is None:
        return False
    w, s, e, n = data["bbox"]
    lat, lon = center
    margin_lat = EDGE_MARGIN_NM / 60
    margin_lon = margin_lat / max(0.1, math.cos(math.radians(lat)))
    if w + margin_lon <= lon <= e - margin_lon and s + margin_lat <= lat <= n - margin_lat:
        return True
    log.warning("basemap %s (%s) doesn't cover the station; maps will be plain. "
                "Make one with scripts/build_basemap.py", name, data["bbox"])
    return False


def covers(center: tuple[float, float]) -> bool:
    """Whether the basemap reaches the map's edges around this center."""
    return _covers(region.current().basemap, tuple(center))


def project(center: tuple[float, float], lat: float, lon: float) -> tuple[float, float]:
    lat0, lon0 = center
    return (lon - lon0) * math.cos(math.radians(lat0)) * 60, (lat - lat0) * 60


# What people here call them.
NAMES = {"Salish Sea": "Puget Sound"}


def label_name(name: str | None) -> str | None:
    if not name:
        return None
    name = NAMES.get(name, name)
    return " ".join(WORDS.get(w, w) for w in name.split())


def render_map(size: int, center: tuple[float, float], radius_nm: float, label_px: int) -> Image.Image:
    """size x size RGB map, the center in the middle, radius_nm to each edge."""
    return _render_map(size, tuple(center), radius_nm, label_px, region.current())


@cache
def _render_map(size: int, center: tuple[float, float], radius_nm: float, label_px: int,
                reg: region.Region) -> Image.Image:
    big = size * SUPERSAMPLE
    k = big / 2 / radius_nm  # px per nm
    img = Image.new("RGB", (big, big), LAND)
    d = ImageDraw.Draw(img)

    def px(lon: float, lat: float) -> tuple[float, float]:
        e, n = project(center, lat, lon)
        return big / 2 + e * k, big / 2 - n * k

    def visible(points) -> bool:
        xs, ys = [p[0] for p in points], [p[1] for p in points]
        return max(xs) >= 0 and min(xs) <= big and max(ys) >= 0 and min(ys) <= big

    data = _load(reg.basemap) or {"water": [], "roads": [], "runways": []}
    labels = []
    for w in data["water"]:  # biggest first, so lakes land on top of the Sound
        outer, *holes = ([px(*c) for c in ring] for ring in w["rings"])
        if not visible(outer):
            continue
        d.polygon(outer, fill=WATER)
        for hole in holes:  # islands: Mercer, Bainbridge, Vashon
            d.polygon(hole, fill=LAND)
        # The roomiest label spot in view (spots are sorted roomiest first).
        for lon, lat, clearance in w["labels"]:
            x, y = px(lon, lat)
            if 0 <= x <= big and 0 <= y <= big:
                labels.append((clearance * 60 * k, label_name(w["name"]), (x, y)))
                break

    for road in sorted(data["roads"], key=lambda r: r["class"] == "major"):
        line = [px(*c) for c in road["line"]]
        if not visible(line):
            continue
        major = road["class"] == "major"
        d.line(line, fill=ROAD_MAJOR if major else ROAD_MINOR,
               width=round((2.2 if major else 1.2) * SUPERSAMPLE * label_px / 12), joint="curve")

    airports = {}
    for rw in data["runways"]:
        line = [px(*c) for c in rw["line"]]
        if not visible(line):
            continue
        width_px = max(2.5 * SUPERSAMPLE * label_px / 12, rw["width_ft"] * 0.3048 / 1852 * k)
        d.line(line, fill=RUNWAY, width=round(width_px))
        if label := reg.map_label((rw.get("iata"), rw["airport"])):
            airports.setdefault(label, []).extend(line)

    # Labels: the biggest water bodies on screen, then the big airports.
    f = _font(REGULAR, label_px * SUPERSAMPLE)
    placed: list[tuple[float, float, float, float]] = []

    def place(text, x, y, fill) -> bool:
        w, h = d.textlength(text, font=f), label_px * SUPERSAMPLE
        margin = label_px * SUPERSAMPLE * 0.5
        if w > big - 2 * margin or not margin + h / 2 <= y <= big - margin - h / 2:
            return False
        x = min(max(x, margin + w / 2), big - margin - w / 2)  # slide inward rather than drop
        rect = (x - w / 2, y - h / 2, x + w / 2, y + h / 2)
        if any(not (rect[2] < r[0] or rect[0] > r[2] or rect[3] < r[1] or rect[1] > r[3]) for r in placed):
            return False
        placed.append(rect)
        d.text((x, y), text, font=f, fill=fill, anchor="mm")
        return True

    # Some water comes in several polygons under one name (the Sound around its
    # islands): label each name once, at its roomiest spot that fits.
    named = set()
    for clearance_px, text, (x, y) in sorted(labels, key=lambda lb: lb[0], reverse=True):
        if not text or text in named:
            continue
        if clearance_px >= label_px * SUPERSAMPLE * 0.6 and place(text, x, y, LABEL):  # ~ the text's height of water
            named.add(text)
    for label, pts in airports.items():
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        place(label, sum(xs) / len(xs), max(ys) + label_px * SUPERSAMPLE, AIRPORT_LABEL)

    return img.resize((size, size), Image.LANCZOS)
