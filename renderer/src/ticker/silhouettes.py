"""Top-down plane silhouettes, generated from real dimensions.

Each type is a Shape (length, wingspan, sweep, engine layout...), drawn as
polygons in meters with the nose pointing north. That means a silhouette can be
drawn to scale (a 747 next to a Cessna next to a school bus) or fitted to a box,
and rotated to the plane's actual track.

These are original drawings from published dimensions, not traced artwork.
Viewed from below, a plane looks the same as from above (mirror-symmetric).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace
from functools import cache

from PIL import Image, ImageDraw


@dataclass(frozen=True, slots=True)
class Shape:
    length: float  # meters
    span: float  # wingspan, or rotor diameter for helicopters
    kind: str = "jet"  # jet | prop | single | heli
    fuse_w: float = 0  # fuselage width; 0 = derive from length
    sweep: float = 27  # wing leading-edge sweep, degrees
    wing_at: float = 0.40  # wing root leading edge, fraction of length back from the nose
    chord: float = 0.17  # wing root chord / length
    taper: float = 0.28  # tip chord / root chord
    engines: int = 2
    rear_engines: bool = False  # engines on the rear fuselage (CRJ, bizjets)
    tail: float = 0.34  # tailplane span / wingspan
    engine_d: float = 0  # nacelle width; 0 = derive
    prop_d: float = 0  # propeller diameter
    blades: int = 2  # helicopter main rotor blades
    rotors: int = 1  # 2 = tandem, front and back (Chinook)


NARROW = Shape(39.5, 35.8)  # 737-800
WIDE = Shape(62.8, 60.1, fuse_w=5.8, sweep=32, wing_at=0.38, chord=0.2, taper=0.2)  # 787-9
QUAD = replace(WIDE, length=76.3, span=68.4, fuse_w=6.5, sweep=37, engines=4)  # 747-8
REGIONAL = Shape(31.7, 26.0, fuse_w=3.0, sweep=23, wing_at=0.39)  # E175
REAR = Shape(32.3, 23.2, fuse_w=2.7, sweep=26, wing_at=0.45, taper=0.3, rear_engines=True,
             tail=0.36)  # CRJ700
BIZJET = replace(REAR, length=30.4, span=30.4, sweep=33)  # Gulfstream G650
TURBOPROP = Shape(32.8, 28.4, kind="prop", fuse_w=2.7, sweep=3, wing_at=0.36, chord=0.09,
                  taper=0.55, tail=0.32, engine_d=1.3, prop_d=4.1)  # Q400
SINGLE = Shape(8.3, 11.0, kind="single", fuse_w=1.1, sweep=0, wing_at=0.30, chord=0.18,
               taper=0.75, engines=0, tail=0.33, prop_d=1.9)  # Cessna 172
HELI = Shape(10.2, 10.2, kind="heli", fuse_w=1.6, blades=4)  # Airbus H135

SHAPES: dict[str, Shape] = {
    # Narrowbodies
    "B737": replace(NARROW, length=33.6), "B738": NARROW, "B37M": replace(NARROW, length=35.6), "B739": replace(NARROW, length=42.1),
    "B38M": replace(NARROW, span=35.9), "B39M": replace(NARROW, length=42.2, span=35.9),
    "B3XM": replace(NARROW, length=43.8, span=35.9), "B712": replace(REAR, length=37.8, span=28.4, fuse_w=3.3),
    "A319": replace(NARROW, length=33.8, span=35.8, sweep=25),
    "A320": replace(NARROW, length=37.6, sweep=25), "A20N": replace(NARROW, length=37.6, sweep=25),
    "A321": replace(NARROW, length=44.5, sweep=25), "A21N": replace(NARROW, length=44.5, sweep=25),
    "BCS1": replace(NARROW, length=35.0, span=35.1, fuse_w=3.5),
    "BCS3": replace(NARROW, length=38.7, span=35.1, fuse_w=3.5),
    "B752": replace(NARROW, length=47.3, span=38.0, sweep=25),
    "B753": replace(NARROW, length=54.4, span=38.0, sweep=25),
    "P8": replace(NARROW, length=39.5, span=37.6),
    # Widebodies
    "B762": replace(WIDE, length=48.5, span=47.6, fuse_w=5.0),
    "B763": replace(WIDE, length=54.9, span=47.6, fuse_w=5.0),
    "B764": replace(WIDE, length=61.4, span=51.9, fuse_w=5.0),
    "B788": replace(WIDE, length=56.7), "B789": WIDE, "B78X": replace(WIDE, length=68.3),
    "B772": replace(WIDE, length=63.7, span=60.9, fuse_w=6.2),
    "B77L": replace(WIDE, length=63.7, span=64.8, fuse_w=6.2),
    "B77W": replace(WIDE, length=73.9, span=64.8, fuse_w=6.2),
    "B778": replace(WIDE, length=70.9, span=71.8, fuse_w=6.2),
    "B779": replace(WIDE, length=76.7, span=71.8, fuse_w=6.2),
    "A332": replace(WIDE, length=58.8, span=60.3, sweep=30),
    "A333": replace(WIDE, length=63.7, span=60.3, sweep=30),
    "A339": replace(WIDE, length=63.7, span=64.0, sweep=30),
    "A359": replace(WIDE, length=66.8, span=64.8), "A35K": replace(WIDE, length=73.8, span=64.8),
    "B744": replace(QUAD, length=70.7, span=64.4), "B748": QUAD,
    "A388": replace(QUAD, length=72.7, span=79.8, fuse_w=7.1, sweep=33, chord=0.25),
    "K35R": replace(NARROW, length=41.5, span=39.9, engines=4, sweep=35),
    "C17": replace(QUAD, length=53.0, span=51.8, fuse_w=6.9, sweep=25, wing_at=0.36, chord=0.2,
                   tail=0.38),
    # Regional jets
    "E170": replace(REGIONAL, length=29.9), "E75L": REGIONAL, "E75S": REGIONAL,
    "E190": replace(REGIONAL, length=36.2, span=28.7), "E195": replace(REGIONAL, length=38.7, span=28.7),
    "E290": replace(REGIONAL, length=36.2, span=33.7), "E295": replace(REGIONAL, length=41.5, span=35.1),
    "CRJ2": replace(REAR, length=26.8, span=21.2), "CRJ7": REAR,
    "CRJ9": replace(REAR, length=36.2, span=24.9),
    "E145": replace(REAR, length=29.9, span=20.0, sweep=23),
    # Business jets
    "GLF4": replace(BIZJET, length=26.9, span=23.7), "GLF5": replace(BIZJET, length=29.4, span=28.5),
    "GLF6": BIZJET, "GLEX": replace(BIZJET, length=30.3, span=28.7), "GL5T": replace(BIZJET, length=29.5, span=28.7),
    "CL35": replace(BIZJET, length=20.9, span=21.0, fuse_w=2.2),
    "C68A": replace(BIZJET, length=18.9, span=22.0, fuse_w=2.0, sweep=16),
    "C56X": replace(BIZJET, length=15.8, span=17.2, fuse_w=1.9, sweep=12),
    "C25C": replace(BIZJET, length=16.3, span=15.5, fuse_w=1.7, sweep=12),
    "LJ45": replace(BIZJET, length=17.7, span=14.6, fuse_w=1.8, sweep=13),
    "H25B": replace(BIZJET, length=15.6, span=15.7, fuse_w=1.9, sweep=20),
    "FA20": replace(BIZJET, length=17.2, span=16.3, fuse_w=1.9, sweep=30),
    # Turboprops
    "DH8D": TURBOPROP, "DH8A": replace(TURBOPROP, length=22.3, span=25.9, prop_d=3.4),
    "DH8B": replace(TURBOPROP, length=22.3, span=25.9, prop_d=3.4),
    "DH8C": replace(TURBOPROP, length=25.7, span=27.4, prop_d=3.6),
    "AT72": replace(TURBOPROP, length=27.2, span=27.1, prop_d=3.9),
    "AT76": replace(TURBOPROP, length=27.2, span=27.1, prop_d=3.9),
    "C130": replace(TURBOPROP, length=29.8, span=40.4, fuse_w=4.3, engines=4, chord=0.14),
    "C30J": replace(TURBOPROP, length=29.8, span=40.4, fuse_w=4.3, engines=4, chord=0.14),
    "B350": replace(TURBOPROP, length=14.2, span=17.7, fuse_w=1.6, prop_d=2.5, chord=0.15),
    "BE20": replace(TURBOPROP, length=13.3, span=16.6, fuse_w=1.6, prop_d=2.5, chord=0.15),
    "DHC6": replace(TURBOPROP, length=15.8, span=19.8, fuse_w=1.6, prop_d=2.6, chord=0.12),
    # Single-engine props
    "C152": replace(SINGLE, length=7.3, span=10.1), "C172": SINGLE,
    "C182": replace(SINGLE, length=8.8, span=11.0), "C206": replace(SINGLE, length=8.6, span=11.0),
    "C210": replace(SINGLE, length=8.6, span=11.2), "C208": replace(SINGLE, length=11.5, span=15.9, fuse_w=1.6, prop_d=2.6),
    "PC12": replace(SINGLE, length=14.4, span=16.3, fuse_w=1.6, prop_d=2.7, chord=0.13),
    "PA28": replace(SINGLE, length=7.3, span=10.7), "PA32": replace(SINGLE, length=8.4, span=11.0),
    "SR20": replace(SINGLE, length=7.9, span=11.7), "SR22": replace(SINGLE, length=7.9, span=11.7),
    "BE36": replace(SINGLE, length=8.4, span=10.2),
    "DHC2": replace(SINGLE, length=9.2, span=14.6, fuse_w=1.3, prop_d=2.6),
    "DHC3": replace(SINGLE, length=12.8, span=17.7, fuse_w=1.5, prop_d=2.9),
    # Helicopters (span = main rotor diameter)
    "EC35": HELI, "EC45": replace(HELI, length=13.0, span=11.0),
    "AS50": replace(HELI, length=10.9, span=10.7, blades=3),
    "B06": replace(HELI, length=9.5, span=10.2, blades=2, fuse_w=1.3),
    "B407": replace(HELI, length=10.6, span=10.7, blades=4, fuse_w=1.4),
    "R22": replace(HELI, length=6.3, span=7.7, blades=2, fuse_w=1.1),
    "R44": replace(HELI, length=8.9, span=10.1, blades=2, fuse_w=1.3),
    "R66": replace(HELI, length=9.0, span=10.1, blades=2, fuse_w=1.3),
    "S76": replace(HELI, length=16.0, span=13.4, fuse_w=2.1),
    "H60": replace(HELI, length=19.8, span=16.4, fuse_w=2.4),
    # Chinook: 30.1 m long with the rotors turning, a 15.9 m body, two 18.3 m rotors.
    "H47": replace(HELI, length=30.1, span=18.3, fuse_w=3.8, blades=3, rotors=2),
}
SHAPES["CH47"] = SHAPES["H47"]  # the code ICAO doesn't use, kept for old data

BY_CATEGORY = {"A1": SINGLE, "A2": BIZJET, "A3": NARROW, "A4": SHAPES["B752"], "A5": WIDE, "A7": HELI,
               "TP": TURBOPROP}  # "TP" comes from names.classify, not ADS-B

# A school bus, for scale: 12.2 m x 2.5 m.
BUS_LENGTH, BUS_WIDTH = 12.2, 2.5


def shape_for(type_code: str | None, category: str | None = None) -> Shape:
    return SHAPES.get(type_code or "") or BY_CATEGORY.get(category or "") or NARROW


# --- geometry (meters, nose = +y) --------------------------------------------

def _geometry(s: Shape) -> list[tuple]:
    """Primitives: ("poly", pts, alpha), ("disc", cx, cy, r, alpha), ("line", p0, p1, w, alpha)."""
    if s.kind == "heli":
        return _heli(s)
    L, half = s.length, s.span / 2
    w = s.fuse_w or (1.3 if L < 15 else 2.9 if L < 35 else 3.8 if L < 50 else 6.0)
    out: list[tuple] = []
    tan = math.tan(math.radians(s.sweep))

    # Wings
    y_le = L / 2 - s.wing_at * L
    cr, ct = s.chord * L, s.chord * L * s.taper
    root = w * 0.45
    dy = (half - root) * tan
    for k in (1, -1):
        out.append(("poly", [(k * root, y_le), (k * half, y_le - dy), (k * half, y_le - dy - ct),
                             (k * root, y_le - cr)], 255))

    # Tailplane
    t_half = s.tail * half
    t_cr = (0.11 if s.kind != "jet" else 0.09) * L
    t_le = -L / 2 + (0.14 if s.rear_engines else 0.2) * L
    t_dy = t_half * math.tan(math.radians(s.sweep + 6 if s.kind == "jet" else s.sweep))
    for k in (1, -1):
        out.append(("poly", [(0, t_le), (k * t_half, t_le - t_dy), (k * t_half, t_le - t_dy - t_cr * 0.45),
                             (0, t_le - t_cr)], 255))

    # Fuselage
    out.append(("poly", _fuselage(L, w), 255))

    # Engines
    def le_at(x):  # wing leading edge y at spanwise x
        return y_le - (abs(x) - root) * tan

    if s.kind == "jet" and not s.rear_engines:
        d = s.engine_d or (1.7 if L < 35 else 2.2 if L < 50 else 3.4)
        nl = min(7.0, max(2.5, 0.11 * L))
        stations = [0.31] if s.engines == 2 else [0.38, 0.64]
        for f in stations:
            for k in (1, -1):
                x = k * half * f
                out.append(("poly", _nacelle(x, le_at(x) + 0.6 * nl, nl, d), 255))
    elif s.kind == "jet":
        d = s.engine_d or (1.6 if L < 25 else 2.0)
        nl = 0.14 * L
        yc = -L / 2 + 0.3 * L
        for k in (1, -1):
            out.append(("poly", _nacelle(k * (w / 2 + d / 2 + 0.2), yc + nl / 2, nl, d), 255))
    elif s.kind == "prop":
        nl = 0.17 * L if L > 20 else 0.3 * L
        stations = [0.31] if s.engines == 2 else [0.3, 0.6]
        for f in stations:
            for k in (1, -1):
                x = k * half * f
                front = le_at(x) + 0.45 * nl
                out.append(("poly", _nacelle(x, front, nl, s.engine_d or 1.3), 255))
                out.append(("line", (x - s.prop_d / 2, front + 0.15), (x + s.prop_d / 2, front + 0.15),
                            0.35, 200))
    elif s.kind == "single":
        out.append(("line", (-s.prop_d / 2, L / 2 + 0.12), (s.prop_d / 2, L / 2 + 0.12), 0.22, 220))
    return out


def _fuselage(L: float, w: float) -> list[tuple[float, float]]:
    nose_len = min(1.6 * w, 0.2 * L)
    right = [(w / 2 * (i / 6) ** 0.55, L / 2 - nose_len * (i / 6)) for i in range(7)]
    right += [(w / 2, -L / 2 + 0.24 * L), (w * 0.12, -L / 2)]
    return right + [(-x, y) for x, y in reversed(right)]


def _nacelle(x: float, front: float, length: float, d: float) -> list[tuple[float, float]]:
    r = d / 2
    return [(x - r, front - length), (x - r, front - r * 0.4), (x - r * 0.6, front),
            (x + r * 0.6, front), (x + r, front - r * 0.4), (x + r, front - length)]


def _ellipse(cx, cy, rx, ry, n=28):
    return [(cx + rx * math.cos(2 * math.pi * i / n), cy + ry * math.sin(2 * math.pi * i / n))
            for i in range(n)]


def _tandem(s: Shape) -> list[tuple]:
    """A Chinook from above: a long boxy body, a rotor over each end, no tail rotor."""
    L, w, r = s.length, s.fuse_w, s.span / 2
    hubs = (L / 2 - r, -L / 2 + r)  # front and back rotor centers
    body = 15.9 / 30.1 * L
    out: list[tuple] = [("disc", 0, y, r, 55) for y in hubs]
    nose, tail = body / 2, -body / 2
    out.append(("poly", [(-w * 0.32, nose), (w * 0.32, nose), (w / 2, nose - 1.6), (w / 2, tail + 0.8),
                         (w * 0.3, tail), (-w * 0.3, tail), (-w / 2, tail + 0.8), (-w / 2, nose - 1.6)], 255))
    out.append(("poly", [(-0.6, tail + 0.4), (0.6, tail + 0.4), (0.5, hubs[1]), (-0.5, hubs[1])], 255))  # rear pylon
    for k, y in enumerate(hubs):
        for i in range(s.blades):  # the rotors turn opposite ways: offset the back one's blades
            a = math.pi / 2 + (k * math.pi / s.blades) + i * 2 * math.pi / s.blades
            out.append(("line", (0, y), (r * math.cos(a), y + r * math.sin(a)), max(0.3, r * 0.05), 255))
    return out


def _heli(s: Shape) -> list[tuple]:
    if s.rotors == 2:
        return _tandem(s)
    L, w = s.length, s.fuse_w
    cab_y, cab_ry = L / 2 - 0.22 * L, 0.22 * L
    hub_y = cab_y - 0.05 * L
    r = s.span / 2
    out: list[tuple] = [("disc", 0, hub_y, r, 55)]
    out.append(("poly", _ellipse(0, cab_y, w / 2, cab_ry), 255))
    out.append(("poly", [(-0.22, cab_y - cab_ry * 0.6), (0.22, cab_y - cab_ry * 0.6),
                         (0.15, -L / 2), (-0.15, -L / 2)], 255))
    sy = -L / 2 + 0.14 * L
    out.append(("poly", [(-1.1, sy), (1.1, sy), (1.1, sy - 0.45), (-1.1, sy - 0.45)], 255))
    out.append(("line", (0.35, -L / 2 + 0.9), (0.35, -L / 2 - 0.5), 0.18, 255))
    for i in range(s.blades):  # one spoke per blade, hub to tip
        a = math.pi / 4 + i * 2 * math.pi / s.blades
        out.append(("line", (0, hub_y), (r * math.cos(a), hub_y + r * math.sin(a)),
                    max(0.3, r * 0.06), 255))
    return out


# --- rasterizing ---------------------------------------------------------------

SS = 4  # supersampling


def _points(prims) -> list[tuple[float, float]]:
    pts = []
    for p in prims:
        if p[0] == "poly":
            pts += p[1]
        elif p[0] == "line":
            pts += [p[1], p[2]]
        else:
            _, cx, cy, r, _a = p
            pts += [(cx - r, cy - r), (cx + r, cy + r)]
    return pts


@cache
def mask(type_code: str | None, category: str | None, size: int,
         px_per_m: float | None = None, heading: float = 0) -> Image.Image:
    """An L-mode size x size mask. Fitted to the box unless px_per_m is given.

    heading is degrees clockwise from north (the plane's track); 90 = nose right.
    """
    prims = _geometry(shape_for(type_code, category))
    h = math.radians(heading)
    c, sn = math.cos(h), math.sin(h)

    def rot(p):
        x, y = p
        return (x * c + y * sn, -x * sn + y * c)

    pts = [rot(p) for p in _points(prims)]
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    bx, by = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
    big = size * SS
    if px_per_m is None:
        k = 0.92 * big / max(max(xs) - min(xs), max(ys) - min(ys))
    else:
        k = px_per_m * SS

    def px(p):
        x, y = rot(p)
        return (big / 2 + (x - bx) * k, big / 2 - (y - by) * k)

    img = Image.new("L", (big, big))
    d = ImageDraw.Draw(img)
    for p in prims:
        if p[0] == "poly":
            d.polygon([px(q) for q in p[1]], fill=p[2])
        elif p[0] == "line":
            d.line([px(p[1]), px(p[2])], fill=p[4], width=max(1, round(p[3] * k)))
        else:
            _, cx, cy, r, a = p
            x, y = px((cx, cy))
            d.ellipse([x - r * k, y - r * k, x + r * k, y + r * k], fill=a)
    return img.resize((size, size), Image.LANCZOS)


def bus_mask(px_per_m: float, heading: float = 90) -> Image.Image:
    """A school bus at the same scale, for "how big is it?"."""
    w, h = round(BUS_LENGTH * px_per_m * SS), round(BUS_WIDTH * px_per_m * SS)
    img = Image.new("L", (max(w, 1), max(h, 1)))
    ImageDraw.Draw(img).rounded_rectangle([0, 0, w - 1, h - 1], radius=h * 0.25, fill=255)
    img = img.resize((max(1, w // SS), max(1, h // SS)), Image.LANCZOS)
    return img.rotate(90 - heading, expand=True) if heading != 90 else img
