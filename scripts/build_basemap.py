# /// script
# requires-python = ">=3.12"
# dependencies = ["pyshp>=2.3", "shapely>=2.0"]
# ///
"""Build a basemap for the dashboard's map box: renderer/assets/map/<name>.json.

    uv run scripts/build_basemap.py                     # around FEEDER_LAT/LONG in .env -> local.json
    uv run scripts/build_basemap.py --around=39.74,-104.99 --name denver
    uv run scripts/build_basemap.py --bbox=-122.75,47.25,-121.90,48.10 --name puget_sound

Then set BASEMAP=<name> in .env (local.json is gitignored; puget_sound.json,
Tacoma to Everett, ships with the repo). Regional on purpose: --around snaps
outward to a 0.1-degree grid, at least --radius-mi from the point, and the
renderer centers the map on the station only at render time, so a basemap
doesn't point at a house.

Sources, all public domain:
  - US Census TIGER/Line 2024: the county outlines (to find which counties
    the area covers), AREAWATER (lakes, bays, the Sound) for each of them, and
    PRISECROADS (interstates, state routes) for each of their states
  - OurAirports runways.csv (runway ends) and airports.csv (IATA codes)
TIGER covers the US only; elsewhere the map gets runways but no water or roads.
Downloads (about 100 MB, plus a few MB per county) are cached in
recordings/basemap-src/ (gitignored).
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import math
import urllib.request
import zipfile
from pathlib import Path

import shapefile
from shapely.geometry import LineString, MultiPolygon, Point, Polygon, box, shape
from shapely.ops import unary_union

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "recordings/basemap-src"
MAP_DIR = ROOT / "renderer/assets/map"
USER_AGENT = "plane-ticker-basemap-build/1"

TIGER = "https://www2.census.gov/geo/tiger/TIGER2024"
OURAIRPORTS = "https://davidmegginson.github.io/ourairports-data"
SNAP_DEG = 0.1  # --around rounds the box outward to this grid

WATER_TOLERANCE = 0.00025  # degrees, ~20 m: finer than a pixel at a 5-mile radius
MIN_WATER_KM2 = 0.15  # drops ponds; keeps Green Lake (~1 km2)
ROAD_TOLERANCE = 0.0002
ROAD_CLASSES = {"S1100": "major", "S1200": "minor"}  # primary, secondary
DECIMALS = 5  # ~1 m
LABEL_GRID = (0.015, 0.01)  # lon, lat degrees between label candidates (~1.1 km)
MIN_CLEARANCE = 0.0015  # degrees from shore (~150 m)


def fetch(url: str) -> bytes:
    SRC.mkdir(parents=True, exist_ok=True)
    path = SRC / url.rsplit("/", 1)[1]
    if not path.exists():
        print(f"downloading {url}")
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=120) as r:
            path.write_bytes(r.read())
    return path.read_bytes()


def shapes(zip_bytes: bytes, keep=None):
    """(geometry, record) for each shape; keep(bbox) can skip shapes before parsing them."""
    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as z:
        stem = next(n[:-4] for n in z.namelist() if n.endswith(".shp"))
        r = shapefile.Reader(shp=io.BytesIO(z.read(stem + ".shp")), dbf=io.BytesIO(z.read(stem + ".dbf")),
                             shx=io.BytesIO(z.read(stem + ".shx")))
        fields = [f[0] for f in r.fields[1:]]
        for sr in r.iterShapeRecords():
            if keep and not keep(sr.shape.bbox):
                continue
            yield shape(sr.shape.__geo_interface__), dict(zip(fields, sr.record))


KM_PER_DEG_LON = 75.0  # set from the box's latitude in main()


def km2(geom) -> float:
    # Rough area: 1 deg lat = 111 km, 1 deg lon = 111 km x cos(latitude).
    return geom.area * 111 * KM_PER_DEG_LON


def bbox_around(lat: float, lon: float, radius_mi: float) -> tuple[float, float, float, float]:
    """At least radius_mi each way from the point, snapped outward to the SNAP_DEG grid."""
    dlat = radius_mi * 1.609 / 111
    dlon = dlat / math.cos(math.radians(lat))

    def snap(x, up):
        return round((math.ceil if up else math.floor)(x / SNAP_DEG) * SNAP_DEG, 4)

    return snap(lon - dlon, False), snap(lat - dlat, False), snap(lon + dlon, True), snap(lat + dlat, True)


def counties(clip) -> list[tuple[str, str]]:
    """(state FIPS, county FIPS) of every US county touching the box."""
    w, s, e, n = clip.bounds
    out = []
    for geom, rec in shapes(fetch(f"{TIGER}/COUNTY/tl_2024_us_county.zip"),
                            keep=lambda b: b[0] <= e and b[2] >= w and b[1] <= n and b[3] >= s):
        if geom.intersects(clip):
            out.append((rec["STATEFP"], rec["COUNTYFP"]))
    return sorted(out)


def coords(seq) -> list:
    return [[round(x, DECIMALS), round(y, DECIMALS)] for x, y in seq]


def water(clip, fips: list[tuple[str, str]]) -> list[dict]:
    by_name: dict[str, list] = {}
    for state, county in fips:
        for geom, rec in shapes(fetch(f"{TIGER}/AREAWATER/tl_2024_{state}{county}_areawater.zip")):
            if not geom.intersects(clip):
                continue
            by_name.setdefault(rec.get("FULLNAME") or "", []).append(geom.intersection(clip))
    out = []
    for name, geoms in by_name.items():
        merged = unary_union(geoms).simplify(WATER_TOLERANCE, preserve_topology=True)
        polys = merged.geoms if isinstance(merged, MultiPolygon) else [merged]
        for poly in polys:
            if not isinstance(poly, Polygon) or km2(poly) < MIN_WATER_KM2:
                continue
            out.append({"name": name or None, "km2": round(km2(poly), 2),
                        "labels": label_spots(poly) if name else [],
                        "rings": [coords(poly.exterior.coords)] + [coords(i.coords) for i in poly.interiors]})
    out.sort(key=lambda w: -w["km2"])  # big first, so lakes draw over the Sound's fill
    return out


def label_spots(poly: Polygon) -> list[list[float]]:
    """[lon, lat, clearance_deg] spots inside the water, roomiest first.

    The renderer shows only part of a big body of water, so it gets a grid of
    candidates and labels the roomiest one in view.
    """
    w, s, e, n = poly.bounds
    gx, gy = LABEL_GRID
    spots = []
    y = s + gy / 2
    while y < n:
        x = w + gx / 2
        while x < e:
            pt = Point(x, y)
            if poly.contains(pt):
                c = poly.boundary.distance(pt)
                if c >= MIN_CLEARANCE:
                    spots.append([round(x, 4), round(y, 4), round(c, 4)])
            x += gx
        y += gy
    rp = poly.representative_point()
    spots.append([round(rp.x, 4), round(rp.y, 4), round(poly.boundary.distance(rp), 4)])
    return sorted(spots, key=lambda p: -p[2])


def roads(clip, fips: list[tuple[str, str]]) -> list[dict]:
    out = []
    for state in sorted({st for st, _ in fips}):
        for geom, rec in shapes(fetch(f"{TIGER}/PRISECROADS/tl_2024_{state}_prisecroads.zip")):
            cls = ROAD_CLASSES.get(rec.get("MTFCC"))
            if not cls or not geom.intersects(clip):
                continue
            part = geom.intersection(clip).simplify(ROAD_TOLERANCE)
            lines = getattr(part, "geoms", [part])
            out.extend({"class": cls, "name": rec.get("FULLNAME") or None, "line": coords(ln.coords)}
                       for ln in lines if isinstance(ln, LineString) and len(ln.coords) > 1)
    return out


def runways(bbox) -> list[dict]:
    w, s, e, n = bbox
    iata = {a["ident"]: a["iata_code"] for a in csv.DictReader(io.StringIO(fetch(f"{OURAIRPORTS}/airports.csv").decode()))
            if a["iata_code"]}
    out = []
    for r in csv.DictReader(io.StringIO(fetch(f"{OURAIRPORTS}/runways.csv").decode())):
        try:
            pts = [(float(r["le_longitude_deg"]), float(r["le_latitude_deg"])),
                   (float(r["he_longitude_deg"]), float(r["he_latitude_deg"]))]
        except ValueError:
            continue  # no runway-end coordinates (most small strips, seaplane bases)
        if r["closed"] == "1" or not all(w <= x <= e and s <= y <= n for x, y in pts):
            continue
        if "WAT" in r["surface"].upper():  # seaplane lanes would look like paved runways on a lake
            continue
        out.append({"airport": r["airport_ident"], "iata": iata.get(r["airport_ident"]),
                    "width_ft": int(float(r["width_ft"] or 0) or 100), "line": coords(pts)})
    return out


def dotenv_station() -> tuple[float, float] | None:
    env = {}
    path = ROOT / ".env"
    if path.exists():
        for line in path.read_text().splitlines():
            k, _, v = line.partition("=")
            env[k.strip()] = v.split(" #", 1)[0].strip().strip("'\"")
    try:
        return float(env["FEEDER_LAT"]), float(env["FEEDER_LONG"])
    except (KeyError, ValueError):
        return None


def main() -> None:
    global KM_PER_DEG_LON
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    where = ap.add_mutually_exclusive_group()
    where.add_argument("--around", metavar="LAT,LON", help="default: FEEDER_LAT,FEEDER_LONG from .env")
    where.add_argument("--bbox", metavar="W,S,E,N", help="lon/lat degrees: west, south, east, north")
    ap.add_argument("--radius-mi", type=float, default=15,
                    help="with --around: at least this far each way (default 15; the map shows up to ~11)")
    ap.add_argument("--name", default="local", help="output renderer/assets/map/NAME.json (default local)")
    args = ap.parse_args()

    if args.bbox:
        bbox = tuple(float(x) for x in args.bbox.split(","))
    else:
        point = tuple(float(x) for x in args.around.split(",")) if args.around else dotenv_station()
        if point is None:
            ap.error("give --around LAT,LON or --bbox W,S,E,N, or set FEEDER_LAT/FEEDER_LONG in .env")
        bbox = bbox_around(*point, args.radius_mi)
    w, s, e, n = bbox
    if not (w < e and s < n):
        ap.error(f"empty box {bbox}")
    KM_PER_DEG_LON = 111 * math.cos(math.radians((s + n) / 2))

    clip = box(*bbox)
    fips = counties(clip)
    if not fips:
        print("no US counties in this box: the map gets runways only (TIGER covers the US)")
    data = {
        "bbox": list(bbox),
        "sources": "US Census TIGER/Line 2024 (AREAWATER, PRISECROADS); OurAirports runways and airports. "
                   "Public domain.",
        "water": water(clip, fips),
        "roads": roads(clip, fips),
        "runways": runways(bbox),
    }
    out = MAP_DIR / f"{args.name}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(data, separators=(",", ":")))
    print(f"{out.relative_to(ROOT)}: {out.stat().st_size / 1e6:.2f} MB, bbox {list(bbox)}, {len(fips)} counties, "
          f"{len(data['water'])} water polygons, {len(data['roads'])} road lines, {len(data['runways'])} runways")
    print(f"Set BASEMAP={args.name} in .env to use it.")


if __name__ == "__main__":
    main()
