"""Pillow layouts per display profile (see profiles.toml).

Render once per data change and serve the same bytes to every display.
render_png() is pure: rows + clock + profile in, PNG bytes out. It knows nothing
about feeds or enrichment; names.describe() builds the rows.

Sizes are derived from the profile's width/height/rows, so one layout serves
the 600x600 Inkplate and a 320x240 LCD. Rows taller than ~120 px get three
lines (name / model / route); shorter ones collapse to two.
"""

from __future__ import annotations

import datetime as dt
import io
import tomllib
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Literal

from PIL import Image, ImageDraw, ImageFont

from ticker.routes import Stop

RENDERER_DIR = Path(__file__).parents[2]
FONTS = RENDERER_DIR / "assets/fonts"
FLAGS = RENDERER_DIR / "assets/flags"  # {iso}.png from Noto Color Emoji (scripts/extract_flags.py)
REGULAR = FONTS / "AtkinsonHyperlegible-Regular.ttf"
BOLD = FONTS / "AtkinsonHyperlegible-Bold.ttf"

Icon = Literal["jet", "turboprop", "small", "heli"]


@dataclass(frozen=True, slots=True)
class TickerRow:
    title: str  # "Alaska 494", or a registration / callsign
    model: str  # "Boeing 737-900"
    stops: tuple[Stop, ...]  # origin, any stops in between, destination
    leg: int | None  # the plane is between stops[leg] and stops[leg + 1]; None = unknown
    note: str | None  # shown when there is no route: "local flight"
    alt_ft: int | None
    seen_ago_s: float
    icon: Icon = "jet"
    badge: str | None = None  # "MILITARY", "BIG JET"
    # For silhouettes, tail fins, and the dashboard's live numbers:
    type_code: str | None = None  # ICAO type, e.g., "B739"
    category: str | None = None  # ADS-B emitter category, e.g., "A3"
    airline_code: str | None = None  # ICAO airline, e.g., "ASA"
    military: bool = False
    track: float | None = None  # degrees clockwise from north
    speed_kt: float | None = None
    vert_fpm: int | None = None
    distance_km: float | None = None  # from the house
    bearing_deg: float | None = None  # from the house to the plane
    eta_s: float | None = None  # UP NEXT: seconds until it's expected overhead
    flag: str | None = None  # ISO code of the state of registration, when not the US
    reg: str | None = None  # registration (tail number), e.g., "N431SY"
    # Recent path for the dashboard's map: (east_nm, north_nm) from the house, oldest
    # first, ending where the row's numbers were measured. Empty: position only.
    trail: tuple[tuple[float, float], ...] = ()


@dataclass(frozen=True, slots=True)
class Profile:
    name: str
    width: int
    height: int
    color: Literal["grayscale", "rgb"]
    rows: int
    title: str
    gray_levels: int | None = None
    layout: Literal["list", "dashboard"] = "list"
    overhead_radius_km: float = 5
    overhead_ceiling_ft: int = 10000
    # Dashboard only. "all": the main card's map shows the side list's planes too,
    # color-coded to match it. "one": just the main card's plane, the original look.
    map_planes: Literal["all", "one"] = "all"


MAP_PLANES = ("all", "one")


def load_profiles(path: Path = RENDERER_DIR / "profiles.toml", map_planes: str | None = None) -> dict[str, Profile]:
    """map_planes, if given, overrides every profile's (DASHBOARD_MAP in .env)."""
    data = tomllib.loads(path.read_text())
    if map_planes:
        if map_planes not in MAP_PLANES:
            raise ValueError(f"map_planes must be one of {MAP_PLANES}, not {map_planes!r}")
        data = {name: {**cfg, "map_planes": map_planes} for name, cfg in data.items()}
    return {name: Profile(name=name, **cfg) for name, cfg in data.items()}


@dataclass(frozen=True, slots=True)
class Palette:
    bg: object
    ink: object
    muted: object
    rule: object
    header_bg: object
    header_ink: object
    icon: object
    badges: dict


GRAY = Palette(bg=255, ink=0, muted=80, rule=0, header_bg=0, header_ink=255, icon=0,
               badges={"MILITARY": (0, 255), "BIG JET": (0, 255)})
RGB = Palette(bg=(11, 19, 32), ink=(245, 247, 250), muted=(150, 170, 192), rule=(40, 56, 80),
              header_bg=(25, 118, 210), header_ink=(255, 255, 255), icon=(79, 195, 247),
              badges={"MILITARY": ((124, 179, 66), (11, 19, 32)),
                      "BIG JET": ((255, 179, 0), (11, 19, 32))})


def render_png(rows: list[TickerRow], now: dt.datetime, profile: Profile,
               footer: str | None = None, upcoming: list[TickerRow] = (), boeing=None,
               station: tuple[float, float] | None = None) -> bytes:
    img = render(rows, now, profile, footer, upcoming, boeing, station)
    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True)
    return buf.getvalue()


def render(rows: list[TickerRow], now: dt.datetime, profile: Profile,
           footer: str | None = None, upcoming: list[TickerRow] = (), boeing=None,
           station: tuple[float, float] | None = None) -> Image.Image:
    """upcoming (UP NEXT), boeing (a dashboard.BoeingView) and station (the map's
    center, as lat/lon) are dashboard-only, for now."""
    if profile.layout == "dashboard":
        from ticker.dashboard import render_dashboard

        return render_dashboard(rows, now, profile, footer, upcoming, boeing, station)
    W, H = profile.width, profile.height
    pal = GRAY if profile.color == "grayscale" else RGB
    img = Image.new("L" if profile.color == "grayscale" else "RGB", (W, H), pal.bg)
    d = ImageDraw.Draw(img)

    pad = max(6, round(W * 0.03))
    header_h = round(H * 0.11)
    footer_h = round(H * 0.07) if footer else 0
    _header(img, d, profile.title, now, (0, 0, W, header_h), pad, pal)

    top, bottom = header_h, H - footer_h
    row_h = (bottom - top) / profile.rows
    if rows:
        for i, row in enumerate(rows[: profile.rows]):
            y0 = round(top + i * row_h)
            y1 = round(top + (i + 1) * row_h)
            _row(img, d, row, (0, y0, W, y1), pad, pal)
            if i < profile.rows - 1:
                d.line([(pad, y1), (W - pad, y1)], fill=pal.rule, width=max(1, H // 300))
    else:
        _empty(img, d, (0, top, W, bottom), pal)

    if footer:
        d.line([(0, bottom), (W, bottom)], fill=pal.rule, width=max(1, H // 300))
        f, text = _fit(footer, REGULAR, round(footer_h * 0.5), W - 2 * pad)
        d.text((W / 2, bottom + footer_h / 2), text, font=f, fill=pal.muted, anchor="mm")

    if profile.color == "grayscale" and profile.gray_levels:
        n = profile.gray_levels - 1
        img = img.point(lambda v: round(round(v / 255 * n) * 255 / n))
    return img


def _header(img, d, title, now, box, pad, pal):
    x0, y0, x1, y1 = box
    h = y1 - y0
    d.rectangle(box, fill=pal.header_bg)
    icon = round(h * 0.6)
    _paste_icon(img, "jet", (x0 + pad, y0 + (h - icon) // 2), icon, pal.header_ink, angle=20)
    clock = f"{now.hour % 12 or 12}:{now.minute:02d}"
    cf = _font(BOLD, round(h * 0.5))
    cw = d.textlength(clock, font=cf)
    d.text((x1 - pad, y0 + h / 2), clock, font=cf, fill=pal.header_ink, anchor="rm")
    tx = x0 + pad + icon + pad // 2
    tf, text = _fit(title, BOLD, round(h * 0.5), x1 - pad - cw - pad - tx)
    d.text((tx, y0 + h / 2), text, font=tf, fill=pal.header_ink, anchor="lm")


def _row(img, d, row: TickerRow, box, pad, pal):
    x0, y0, x1, y1 = box
    h = y1 - y0
    three_lines = h >= 120
    icon = round(min(h * (0.5 if three_lines else 0.62), (x1 - x0) * 0.14))
    _paste_plane(img, row, (x0 + pad, y0 + round(h * 0.08)), icon, pal.icon)
    tx = x0 + pad + icon + pad
    right = x1 - pad
    avail = right - tx

    if three_lines:
        lines_y = [y0 + h * 0.25, y0 + h * 0.53, y0 + h * 0.79]
        title_size, body_size = round(h * 0.23), round(h * 0.16)
    else:
        lines_y = [y0 + h * 0.32, y0 + h * 0.72]
        title_size, body_size = round(h * 0.30), round(h * 0.24)

    # Line 1: name, with altitude on the right.
    alt = f"{row.alt_ft:,} ft" if row.alt_ft is not None else ""
    af = _font(BOLD, body_size)
    aw = d.textlength(alt, font=af)
    d.text((right, lines_y[0]), alt, font=af, fill=pal.ink, anchor="rm")
    title_w = avail - aw - pad
    if three_lines and row.badge:
        title_w -= _badge_width(d, row.badge, body_size) + pad // 2
    tf, title = _fit(row.title, BOLD, title_size, title_w)
    d.text((tx, lines_y[0]), title, font=tf, fill=pal.ink, anchor="lm")
    if three_lines and row.badge:
        bx = tx + d.textlength(title, font=tf) + pad // 2
        _badge(d, row.badge, (bx, lines_y[0]), body_size, pal)

    ago = _ago(row.seen_ago_s)
    if three_lines:
        # Line 2: model, with "2 min ago" on the right. Line 3: route.
        gf = _font(REGULAR, round(body_size * 0.85))
        gw = d.textlength(ago, font=gf)
        d.text((right, lines_y[1]), ago, font=gf, fill=pal.muted, anchor="rm")
        mf, model = _fit(row.model, REGULAR, body_size, avail - gw - pad)
        d.text((tx, lines_y[1]), model, font=mf, fill=pal.ink, anchor="lm")
        _route(img, d, row, (tx, lines_y[2]), avail, body_size, pal)
    else:
        # Line 2: model · route, compact.
        mf, model = _fit(row.model, REGULAR, body_size, avail * 0.45)
        d.text((tx, lines_y[1]), model, font=mf, fill=pal.muted, anchor="lm")
        mw = d.textlength(model, font=mf) + pad
        _route(img, d, row, (tx + mw, lines_y[1]), avail - mw, body_size, pal)


def _route(img, d, row: TickerRow, at, max_w, size, pal):
    """One line: "Las Vegas LAS → Seattle SEA", or "LAS → SEA → ANC" when space is short.

    Stops off the plane's current leg are dimmed. An unknown stop shows as "?".
    """
    x, y = at
    if not row.stops:
        f, text = _fit(row.note or "", REGULAR, size, max_w)
        d.text((x, y), text, font=f, fill=pal.muted, anchor="lm")
        return

    def on_leg(i):
        return row.leg is None or i in (row.leg, row.leg + 1)

    def pieces(st: Stop, with_city: bool):
        if st.code is None and st.city is None:
            return [("?", BOLD, 1.0)]
        if with_city and st.city:
            return [(st.city, BOLD, 1.0)] + ([(st.code, REGULAR, 0.8)] if st.code else [])
        return [(st.code or st.city, BOLD, 1.0)]

    def layout(with_city: bool, sz: int):
        gap, arrow_w = round(sz * 0.3), round(sz * 1.1)
        items, w = [], 0
        for i, st in enumerate(row.stops):
            if i:
                items.append((None, None, arrow_w))
                w += arrow_w + gap
            for k, (text, font, scale) in enumerate(pieces(st, with_city)):
                f = _font(font, round(sz * scale))
                tw = d.textlength(text, font=f)
                items.append((text, f, i))
                w += tw + (round(sz * 0.2) if k == 0 and len(pieces(st, with_city)) > 1 else gap)
        return items, w - gap, gap, arrow_w

    chosen = None
    for with_city in (True, False):
        # City names may shrink a little; past that, codes alone read better.
        for sz in range(size, round(size * (0.85 if with_city else 0.7)) - 1, -1):
            items, w, gap, arrow_w = layout(with_city, sz)
            if w <= max_w:
                chosen = (items, gap, arrow_w, sz)
                break
        if chosen:
            break
    if not chosen:  # even codes-only is too long: draw it and let it clip
        items, _, gap, arrow_w = layout(False, round(size * 0.7))
        chosen = (items, gap, arrow_w, round(size * 0.7))
    items, gap, arrow_w, sz = chosen

    prev_stop = None
    for text, f, i in items:
        if text is None:
            ink = pal.ink if row.leg is None or prev_stop == row.leg else pal.muted
            _paste_arrow(img, (x, round(y - sz * 0.3)), arrow_w, round(sz * 0.6), ink)
            x += arrow_w + gap
            continue
        same_stop = prev_stop == i
        if same_stop:  # the code after a city: tighter spacing, dimmer
            x -= gap - round(sz * 0.2)
        color = pal.ink if on_leg(i) and not same_stop else pal.muted
        d.text((x, y), text, font=f, fill=color, anchor="lm")
        x += d.textlength(text, font=f) + gap
        prev_stop = i


def _empty(img, d, box, pal):
    x0, y0, x1, y1 = box
    w, h = x1 - x0, y1 - y0
    icon = round(min(w, h) * 0.3)
    _paste_icon(img, "jet", (x0 + (w - icon) // 2, y0 + round(h * 0.18)), icon, pal.icon, angle=20)
    f, text = _fit("No planes yet!", BOLD, round(h * 0.11), w * 0.9)
    d.text((x0 + w / 2, y0 + h * 0.68), text, font=f, fill=pal.ink, anchor="mm")
    f, text = _fit("Keep looking up", REGULAR, round(h * 0.07), w * 0.9)
    d.text((x0 + w / 2, y0 + h * 0.82), text, font=f, fill=pal.muted, anchor="mm")


def _badge_width(d, text, size):
    return d.textlength(text, font=_font(BOLD, round(size * 0.7))) + size * 0.6


def _badge(d, text, at, size, pal):
    x, y = at
    bg, fg = pal.badges.get(text, (pal.ink, pal.bg))
    f = _font(BOLD, round(size * 0.7))
    w = _badge_width(d, text, size)
    hh = size * 0.55
    d.rounded_rectangle([x, y - hh, x + w, y + hh], radius=hh * 0.5, fill=bg)
    d.text((x + w / 2, y), text, font=f, fill=fg, anchor="mm")


def _ago(seconds: float) -> str:
    m = int(seconds // 60)
    if m < 1:
        return "just now"
    if m < 60:
        return f"{m} min ago"
    return f"{m // 60} hr ago"


@cache
def _flag(code: str, height: int) -> Image.Image | None:
    path = FLAGS / f"{code}.png"
    if not path.exists():
        return None
    img = Image.open(path).convert("RGBA")
    return img.resize((round(img.width * height / img.height), height), Image.LANCZOS)


def flag_width(code: str | None, height: int) -> int:
    f = _flag(code, height) if code else None
    return f.width if f else 0


def paste_flag(img, code: str | None, x: float, y_center: float, height: int) -> int:
    """Draw a flag with its left edge at x; returns its width (0 if none)."""
    f = _flag(code, height) if code else None
    if not f:
        return 0
    img.paste(f, (round(x), round(y_center - height / 2)), f)
    return f.width


@cache
def _font(path: Path, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(path), max(6, size))


def _fit(text: str, path: Path, size: int, max_w: float, min_scale: float = 0.7):
    """Shrink the font to fit max_w (down to min_scale), then ellipsize."""
    probe = ImageDraw.Draw(Image.new("L", (1, 1)))
    for s in range(size, round(size * min_scale) - 1, -1):
        f = _font(path, s)
        if probe.textlength(text, font=f) <= max_w:
            return f, text
    return f, _ellipsize(probe, text, f, max_w)


def _ellipsize(d, text, font, max_w):
    if d.textlength(text, font=font) <= max_w:
        return text
    while text and d.textlength(text + "…", font=font) > max_w:
        text = text[:-1]
    return text.rstrip() + "…"


# --- vector icons ------------------------------------------------------------
# Drawn on a 100x100 grid, nose pointing right, supersampled for smooth edges.

def _jet(d):
    d.polygon([(8, 46), (78, 45), (91, 47), (97, 50), (91, 53), (78, 55), (8, 54), (4, 50)], fill=255)
    d.polygon([(60, 46), (36, 8), (27, 8), (40, 46)], fill=255)
    d.polygon([(60, 54), (36, 92), (27, 92), (40, 54)], fill=255)
    d.polygon([(19, 46), (8, 27), (2, 27), (8, 46)], fill=255)
    d.polygon([(19, 54), (8, 73), (2, 73), (8, 54)], fill=255)


def _turboprop(d):
    d.polygon([(10, 46), (80, 45), (92, 47), (97, 50), (92, 53), (80, 55), (10, 54), (5, 50)], fill=255)
    d.polygon([(60, 46), (55, 6), (46, 6), (45, 46)], fill=255)
    d.polygon([(60, 54), (55, 94), (46, 94), (45, 54)], fill=255)
    for cy in (27, 73):
        d.rounded_rectangle([50, cy - 4, 66, cy + 4], radius=3, fill=255)
        d.rectangle([67, cy - 12, 70, cy + 12], fill=255)
    d.polygon([(17, 46), (12, 28), (5, 28), (7, 46)], fill=255)
    d.polygon([(17, 54), (12, 72), (5, 72), (7, 54)], fill=255)


def _small(d):
    d.polygon([(16, 47), (76, 45), (86, 48), (88, 50), (86, 52), (76, 55), (16, 53)], fill=255)
    d.rounded_rectangle([54, 6, 66, 94], radius=4, fill=255)
    d.rounded_rectangle([10, 34, 20, 66], radius=3, fill=255)
    d.rectangle([89, 36, 93, 64], fill=255)


def _heli(d):
    d.ellipse([46, 36, 80, 64], fill=255)
    d.rectangle([10, 47, 50, 53], fill=255)
    d.rectangle([6, 38, 10, 62], fill=255)
    d.line([(26, 18), (94, 82)], fill=255, width=7)
    d.line([(26, 82), (94, 18)], fill=255, width=7)


ICONS = {"jet": _jet, "turboprop": _turboprop, "small": _small, "heli": _heli}
SUPERSAMPLE = 4


@cache
def _icon_mask(kind: str, size: int, angle: float) -> Image.Image:
    mask = Image.new("L", (100 * SUPERSAMPLE, 100 * SUPERSAMPLE))
    ICONS[kind](_Scaled(ImageDraw.Draw(mask), SUPERSAMPLE))
    if angle:
        mask = mask.rotate(angle, resample=Image.BICUBIC)
    return mask.resize((size, size), Image.LANCZOS)


def _paste_plane(img, row: TickerRow, at, size, color, tail_size: float = 0.45):
    """Type silhouette, nose right, with the airline's tail fin in the corner (color only)."""
    from ticker.liveries import tail
    from ticker.silhouettes import mask

    x, y = round(at[0]), round(at[1])
    img.paste(color, (x, y, x + size, y + size), mask(row.type_code, row.category, size, heading=90))
    if img.mode == "RGB":
        t = round(size * tail_size)
        fin = tail(row.airline_code, t, row.military)
        img.paste(fin, (x + size - t * 3 // 4, y + size - t * 3 // 4), fin)


def _paste_icon(img, kind, at, size, color, angle: float = 0):
    if size < 4:
        return
    at = (round(at[0]), round(at[1]))
    img.paste(color, (*at, at[0] + size, at[1] + size), _icon_mask(kind, size, angle))


@cache
def _arrow_mask(w: int, h: int) -> Image.Image:
    big = Image.new("L", (w * SUPERSAMPLE, h * SUPERSAMPLE))
    d = ImageDraw.Draw(big)
    W, H = big.size
    t = H * 0.16
    d.rectangle([0, H / 2 - t, W * 0.62, H / 2 + t], fill=255)
    d.polygon([(W * 0.55, 0), (W, H / 2), (W * 0.55, H)], fill=255)
    return big.resize((w, h), Image.LANCZOS)


def _paste_arrow(img, at, w, h, color):
    at = (round(at[0]), round(at[1]))
    img.paste(color, (*at, at[0] + w, at[1] + h), _arrow_mask(w, h))


class _Scaled:
    """Wraps ImageDraw so icon functions can use 0-100 coordinates."""

    def __init__(self, d: ImageDraw.ImageDraw, k: float):
        self.d, self.k = d, k

    def _p(self, pts):
        return [(x * self.k, y * self.k) for x, y in pts]

    def _b(self, box):
        return [v * self.k for v in box]

    def polygon(self, pts, **kw):
        self.d.polygon(self._p(pts), **kw)

    def line(self, pts, width=1, **kw):
        self.d.line(self._p(pts), width=round(width * self.k), **kw)

    def rectangle(self, box, **kw):
        self.d.rectangle(self._b(box), **kw)

    def rounded_rectangle(self, box, radius=0, **kw):
        self.d.rounded_rectangle(self._b(box), radius=radius * self.k, **kw)

    def ellipse(self, box, **kw):
        self.d.ellipse(self._b(box), **kw)
