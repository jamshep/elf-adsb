"""Dashboard layout for an always-on color LCD (designed at 800x480).

Left: a big card for the latest plane: a map 5 miles around the house with the
plane where it is, turned to its track, and its recent path; and live numbers.
Right: the planes before it, each with a silhouette and tail fin.

The display polls every few seconds, so the card says "RIGHT NOW" while the
plane is still in the overhead zone.
"""

from __future__ import annotations

import datetime as dt
import math
from dataclasses import dataclass

from PIL import Image, ImageDraw

from ticker.liveries import tail
from ticker.newyear import newyear_card, newyear_turn
from ticker.render import (BOLD, REGULAR, RGB, Profile, TickerRow, _ago, _badge, _ellipsize, _fit, _font,
                           _paste_arrow, _paste_icon, _paste_plane, _route, flag_width, paste_flag)
from ticker.santa import santa_card, santa_turn
from ticker.silhouettes import mask

BG = (11, 19, 32)
PANEL = (20, 33, 52)
INK = (245, 247, 250)
MUTED = (150, 170, 192)
ACCENT = (79, 195, 247)
LIVE = (76, 217, 100)
BUS = (255, 196, 0)
LIVE_S = 20
# A Boeing test flight nearby can circle for hours. While other planes are
# around, its card takes turns with the usual main card, BOEING_TURN_S each.
# Chinooks and the "LOOK UP!" cards keep the spot to themselves.
BOEING_TURN_S = 20
OTHER_TRAFFIC_S = 300  # the latest pass counts as "around" for this long
# Each plane keeps one color on the map and in the side list.
CURRENT_COLOR = LIVE
UP_NEXT_COLORS = ((79, 195, 247), (180, 140, 255), (255, 120, 190))  # cyan, violet, pink
JUST_NOW_COLORS = ((255, 165, 80), (255, 105, 97), (215, 185, 145))  # orange, coral, sand: newest first
MPH_PER_KT = 1.15078
MI_PER_KM = 0.621371
MAP_RADIUS_MI = 5  # the map box shows this far from the house in every direction
MAP_STEPS_MI = (MAP_RADIUS_MI, 8)  # the main card's map zooms out to fit UP NEXT
NM_PER_MI = 0.868976
COMPASS = ["north", "northeast", "east", "southeast", "south", "southwest", "west", "northwest"]


LOOK_UP = (255, 214, 0)  # the "LOOK UP!" yellow
BOEING_BLUE = (29, 95, 209)
BOEING_BG = (8, 38, 92)


@dataclass(frozen=True, slots=True)
class SpotStyle:
    """How each kind of special aircraft looks and talks (events.SpotWatch.KIND)."""

    chip: str  # the label over the card
    chip_bg: tuple
    bg: tuple  # "LOOK UP!" card background
    tile_bg: tuple
    tile_label: tuple
    sub_ink: tuple
    headline: str  # under "LOOK UP!"
    extra: str | None  # a fun line on the "LOOK UP!" card
    one: str  # "N <one/many> near us today"
    many: str
    short: str  # header count: "· 2 Boeing tests"
    shorts: str


SPOT_STYLES = {
    "boeing": SpotStyle("BOEING TEST FLIGHT", BOEING_BLUE, BOEING_BG, (16, 56, 128), (160, 185, 225),
                        (190, 205, 230), "A Boeing test plane is right above us!", None,
                        "Boeing test flight", "Boeing test flights", "Boeing test", "Boeing tests"),
    "chinook": SpotStyle("CHINOOK HELICOPTER", (86, 110, 46), (20, 32, 14), (44, 62, 28), (172, 192, 140),
                         (204, 214, 184), "A Chinook helicopter is flying near us!",
                         "Listen for its two big rotors: whup-whup-whup!",
                         "Chinook", "Chinooks", "Chinook", "Chinooks"),
}


@dataclass(frozen=True, slots=True)
class BoeingView:
    """A Boeing test flight for the dashboard's cards (see events.BoeingWatch)."""

    row: TickerRow  # describe() of the aircraft: model, height, speed, where, track
    callsign: str | None
    country: str | None  # state of registration, from the ICAO address
    trail: tuple[tuple[float, float], ...]  # (east_nm, north_nm) from the house, oldest first
    overhead: bool
    flying_s: float
    today: int  # Boeing test flights near us today
    station: tuple[float, float] | None = None  # (lat, lon) the map centers on; None: no basemap
    kind: str = "boeing"  # a key of SPOT_STYLES

    @property
    def style(self) -> SpotStyle:
        return SPOT_STYLES[self.kind]


def render_dashboard(rows: list[TickerRow], now: dt.datetime, profile: Profile,
                     footer: str | None = None, upcoming: list[TickerRow] = (),
                     boeing: BoeingView | None = None,
                     station: tuple[float, float] | None = None) -> Image.Image:
    W, H = profile.width, profile.height
    s = H / 480  # scale factor; everything below is laid out at 800x480
    if boeing and _boeing_steps_aside(boeing, now, rows, upcoming):
        boeing = None
    # Christmas Eve and New Year's Eve cards take turns, unless a Chinook or a
    # "LOOK UP!" card is up.
    holiday = None
    if not (boeing and (boeing.overhead or boeing.kind != "boeing")):
        if santa := santa_turn(now):
            holiday = santa_card, santa
        elif new_year := newyear_turn(now):
            holiday = newyear_card, new_year
    if holiday:
        boeing = None
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)

    # Header
    hh = round(56 * s)
    d.rectangle([0, 0, W, hh], fill=PANEL)
    _paste_icon(img, "jet", (round(16 * s), round(10 * s)), round(36 * s), ACCENT, angle=20)
    d.text((round(62 * s), hh / 2), profile.title, font=_fit(profile.title, BOLD, round(26 * s), W)[0],
           fill=INK, anchor="lm")
    clock = f"{now.hour % 12 or 12}:{now.minute:02d}"
    cf = _fit(clock, BOLD, round(28 * s), W)[0]
    d.text((W - 16 * s, hh / 2), clock, font=cf, fill=INK, anchor="rm")
    if footer:
        x_end = W - 16 * s - d.textlength(clock, font=cf) - 24 * s
        f, text = _fit(footer, REGULAR, round(19 * s), x_end - 330 * s)
        d.text((x_end, hh / 2), text, font=f, fill=MUTED, anchor="rm")

    split = round(W * 0.61)
    color_coded = profile.map_planes == "all"
    if not rows and not upcoming and not boeing and not holiday:
        _empty(img, d, (0, hh, W, H), s)
        return img
    side_rows = rows[1:]
    if holiday:
        holiday_card, view = holiday
        holiday_card(img, view, (0, hh, split, H), s)
        side_rows = list(rows)
    elif boeing:
        # The Boeing or Chinook card holds the big spot (the "LOOK UP!" one when
        # it's right by the house); the plane overhead right now (if any) moves
        # to the side list, marked "now", instead of flickering in.
        card = _look_up_card if boeing.overhead else _boeing_card
        card(img, d, boeing, (0, hh, split, H), s)
        side_rows = list(rows)
    elif rows:
        _hero(img, d, rows[0], (0, hh, split, H), s, station, color_coded,
              others=_others(list(upcoming), side_rows[:just_now_rows(len(upcoming))]) if color_coded else [])
    else:
        _empty(img, d, (0, hh, split, H), s)
    d.line([(split, hh + 12 * s), (split, H - 12 * s)], fill=PANEL, width=max(1, round(2 * s)))
    _side(img, d, list(upcoming), side_rows, (split, hh, W, H), s, color_coded)
    return img


def _boeing_steps_aside(b: BoeingView, now: dt.datetime, rows, upcoming) -> bool:
    """Whether this turn belongs to the other planes rather than a nearby Boeing test flight."""
    if b.kind != "boeing" or b.overhead:
        return False
    others = bool(upcoming) or bool(rows and rows[0].seen_ago_s < OTHER_TRAFFIC_S)
    return others and int(now.timestamp() // BOEING_TURN_S) % 2 == 1


def _others(upcoming: list[TickerRow], just_now: list[TickerRow]) -> list[MapPlane]:
    """The side list's planes, for the main card's map, bottom of the pile first.

    UP NEXT planes are live positions. A JUST NOW plane is drawn only while its
    path is fresh (rows without a trail are older than the path memory)."""
    planes = [MapPlane(r, at, r.trail, color, 0.65)
              for r, color in reversed(list(zip(just_now, JUST_NOW_COLORS)))
              if r.trail and (at := _position(r)) is not None]
    for r, color in reversed(list(zip(upcoming[:UP_NEXT_ROWS], UP_NEXT_COLORS))):
        if (at := _position(r)) is not None:
            planes.append(MapPlane(r, at, r.trail, color, 0.65))
    return planes


def _hero(img, d, row: TickerRow, box, s, station=None, color_coded=True, others: list[MapPlane] = ()):
    x0, y0, x1, y1 = box
    pad = round(20 * s)
    x = x0 + pad

    # Status chip
    live = row.seen_ago_s < LIVE_S
    label = "RIGHT NOW" if live else f"LAST PLANE · {_ago(row.seen_ago_s)}"
    f = _fit(label, BOLD, round(15 * s), 400 * s)[0]
    cy = y0 + 26 * s
    w = d.textlength(label, font=f) + 22 * s
    d.rounded_rectangle([x, cy - 13 * s, x + w, cy + 13 * s], radius=13 * s,
                        fill=LIVE if live else PANEL)
    d.text((x + w / 2, cy), label, font=f, fill=BG if live else MUTED, anchor="mm")
    if row.badge:
        badge_at = x + w + 10 * s
        _badge(d, row.badge, (badge_at, cy), round(22 * s), RGB)

    # Tail fin, name, model
    fin = tail(row.airline_code, round(64 * s), row.military)
    img.paste(fin, (x, round(y0 + 50 * s)), fin)
    tx = x + round(76 * s)
    fh = round(30 * s)
    fw = flag_width(row.flag, fh)
    f, title = _fit(row.title, BOLD, round(40 * s), x1 - pad - tx - (fw + 12 * s if fw else 0))
    d.text((tx, y0 + 72 * s), title, font=f, fill=INK, anchor="lm")
    paste_flag(img, row.flag, tx + d.textlength(title, font=f) + 12 * s, y0 + 72 * s, fh)
    f, model = _fit(row.model, REGULAR, round(23 * s), x1 - pad - tx)
    d.text((tx, y0 + 104 * s), model, font=f, fill=MUTED, anchor="lm")

    # Map: where the plane is, and the path it took
    side = round(204 * s)
    bx, by = x, round(y0 + 128 * s)
    planes = list(others)
    if (at := _position(row)) is not None:
        planes.append(MapPlane(row, at, row.trail, CURRENT_COLOR) if color_coded
                      else MapPlane(row, at, row.trail, INK, trail_color=ACCENT))
    _map_box(img, (bx, by, bx + side, by + side), s, station, planes,
             radius_mi=_zoom(planes) if color_coded else MAP_RADIUS_MI)

    # Number tiles, 2x2
    gx = bx + side + round(14 * s)
    tw = (x1 - pad - gx - 12 * s) / 2
    th = (side - 12 * s) / 2
    where, direction = _where(row)
    tiles = [("HOW HIGH", _feet(row.alt_ft), None), ("HOW FAST", _mph(row.speed_kt), None),
             ("WHERE", where, direction), ("DOING", _doing(row), None)]
    for i, (label, value, sub) in enumerate(tiles):
        tx0 = gx + (i % 2) * (tw + 12 * s)
        ty0 = by + (i // 2) * (th + 12 * s)
        d.rounded_rectangle([tx0, ty0, tx0 + tw, ty0 + th], radius=12 * s, fill=PANEL)
        lf = _fit(label, BOLD, round(13 * s), tw)[0]
        d.text((tx0 + 12 * s, ty0 + 20 * s), label, font=lf, fill=MUTED, anchor="lm")
        vf, v = _fit(value, BOLD, round(27 * s), tw - 20 * s, min_scale=0.6)
        d.text((tx0 + 12 * s, ty0 + th * (0.54 if sub else 0.62)), v, font=vf, fill=INK, anchor="lm")
        if sub:
            sf, sub = _fit(sub, REGULAR, round(15 * s), tw - 20 * s)
            d.text((tx0 + 12 * s, ty0 + th * 0.8), sub, font=sf, fill=MUTED, anchor="lm")

    # Route: one column per stop, code over city. The tail number sits to its right,
    # under the right-hand tiles, when the route fits beside it at full size.
    route_w = x1 - x0 - 2 * pad
    ry = by + side + 14 * s
    tag_x = gx + tw + 12 * s
    if (reg := tail_number(row)) and _route_width(d, row, route_w, s) <= tag_x - x - 16 * s:
        _tail_tag(d, reg, (tag_x, ry, x1 - pad), s)
    _stops(img, d, row, (x, ry), route_w, s)


def tail_number(row: TickerRow) -> str | None:
    """The registration, unless it's already the plane's name (no flight number)."""
    return row.reg if row.reg and row.reg not in row.title else None


def spot_tail_number(b: BoeingView) -> str | None:
    """The registration for a Boeing or Chinook card, whose name never is one."""
    reg = b.row.reg
    return reg if reg and reg != b.callsign else None


def _tail_tag(d, reg: str, at, s):
    """ "TAIL NUMBER" over the registration, from x to max_x, starting at y."""
    x, y, max_x = at
    lf = _fit("TAIL NUMBER", BOLD, round(13 * s), max_x - x)[0]
    d.text((x + 12 * s, y + 6 * s), "TAIL NUMBER", font=lf, fill=MUTED, anchor="lm")
    vf, v = _fit(reg, BOLD, round(27 * s), max_x - x - 12 * s, min_scale=0.6)
    d.text((x + 12 * s, y + 34 * s), v, font=vf, fill=INK, anchor="lm")


def _stops_layout(d, row: TickerRow, max_w, s):
    """Sizes for the route row: the largest code size whose columns fit in max_w."""
    n = len(row.stops)
    labels = [(st.code or ("?" if not st.city else ""), st.city or ("somewhere" if not st.code else ""))
              for st in row.stops]
    for code_size in range(round(34 * s), round(22 * s) - 1, -1):
        cf = _font(BOLD, code_size)
        city_size = max(round(13 * s), round(code_size * 0.45))
        tf = _font(REGULAR, city_size)
        arrow_w, gap = round(code_size * 0.9), round(code_size * 0.35)
        room = (max_w - (n - 1) * (arrow_w + 2 * gap)) / n
        widths = [max(d.textlength(c, font=cf), min(room, d.textlength(t, font=tf))) for c, t in labels]
        if sum(widths) + (n - 1) * (arrow_w + 2 * gap) <= max_w:
            break
    return labels, code_size, cf, tf, arrow_w, gap, room, widths


def _route_width(d, row: TickerRow, max_w, s) -> float:
    """How wide the route row draws at full size in max_w; inf if it has to shrink."""
    if not row.stops:
        f, text = _fit(row.note or "", REGULAR, round(26 * s), max_w)
        return d.textlength(text, font=f) if f.size == round(26 * s) else float("inf")
    _, code_size, _, _, arrow_w, gap, _, widths = _stops_layout(d, row, max_w, s)
    if code_size < round(34 * s):
        return float("inf")
    return sum(widths) + (len(widths) - 1) * (arrow_w + 2 * gap)


def _stops(img, d, row: TickerRow, at, max_w, s):
    x, top = at
    if not row.stops:
        f, text = _fit(row.note or "", REGULAR, round(26 * s), max_w)
        d.text((x, top + 22 * s), text, font=f, fill=MUTED, anchor="lm")
        return
    n = len(row.stops)
    labels, code_size, cf, tf, arrow_w, gap, room, widths = _stops_layout(d, row, max_w, s)

    code_y, city_y = top + 20 * s, top + 20 * s + code_size * 0.85
    for i, ((code, city), w) in enumerate(zip(labels, widths)):
        on = row.leg is None or i in (row.leg, row.leg + 1)
        d.text((x, code_y), code, font=cf, fill=INK if on else MUTED, anchor="lm")
        d.text((x, city_y), _ellipsize(d, city, tf, room), font=tf, fill=MUTED, anchor="lm")
        x += w + gap
        if i < n - 1:
            ink = INK if row.leg is None or row.leg == i else MUTED
            _paste_arrow(img, (round(x), round(code_y - code_size * 0.28)), arrow_w,
                         round(code_size * 0.56), ink)
            x += arrow_w + gap


UP_NEXT_ROWS = 3
SIDE_ROWS = 4  # row slots the side column is divided into
JUST_NOW_MAX = 3


def just_now_rows(n_upcoming: int) -> int:
    """JUST NOW gets the slots UP NEXT doesn't use: 3+1, 2+2, 1+3, and with
    nothing up next, the quiet-skies line and 3."""
    return min(JUST_NOW_MAX, SIDE_ROWS - max(1, min(n_upcoming, UP_NEXT_ROWS)))


def _side(img, d, upcoming: list[TickerRow], earlier: list[TickerRow], box, s, color_coded=True):
    """UP NEXT (soonest first, with an ETA) above JUST NOW (the newest passes not
    in the big card, or with a special card up, starting with the plane overhead).
    JUST NOW grows into the slots UP NEXT leaves empty (just_now_rows)."""
    x0, y0, x1, y1 = box
    pad = round(16 * s)
    head_h = round(30 * s)
    placeholder_h = round(34 * s)
    nxt = upcoming[:UP_NEXT_ROWS]
    rh = (y1 - y0 - 2 * head_h - 8 * s) / SIDE_ROWS
    y = y0 + 6 * s

    y = _section(d, "UP NEXT", x0 + pad, y, head_h, s)
    if nxt:
        for row, color in zip(nxt, UP_NEXT_COLORS):
            if not color_coded:  # the original look: white planes, the ETA green when it's close
                color = None
            _side_row(img, d, row, (x0 + pad, y, x1 - pad, y + rh), s, _eta(row.eta_s),
                      color or (LIVE if row.eta_s < 60 else ACCENT), color or INK)
            y += rh
    else:
        f, text = _fit("Quiet skies right now", REGULAR, round(16 * s), x1 - x0 - 2 * pad)
        d.text((x0 + pad, y + placeholder_h / 2), text, font=f, fill=MUTED, anchor="lm")
        y += placeholder_h

    y = _section(d, "JUST NOW", x0 + pad, y + 4 * s, head_h, s)
    for row, color in zip(earlier[:just_now_rows(len(nxt))], JUST_NOW_COLORS):
        live = row.seen_ago_s < LIVE_S
        _side_row(img, d, row, (x0 + pad, y, x1 - pad, y + rh), s,
                  "now" if live else _ago(row.seen_ago_s).replace(" ago", ""), LIVE if live else MUTED,
                  color if color_coded else INK)
        y += rh


def _section(d, label, x, y, h, s):
    f = _fit(label, BOLD, round(14 * s), 300)[0]
    d.text((x, y + h * 0.55), label, font=f, fill=MUTED, anchor="lm")
    return y + h


def _side_row(img, d, row: TickerRow, box, s, right_text: str, right_color, plane_color=INK):
    x0, ry, right, ry1 = box
    rh = ry1 - ry
    icon = round(min(rh * 0.8, 60 * s))
    _paste_plane(img, row, (x0, ry + (rh - icon) / 2), icon, plane_color, tail_size=0.5)
    tx = x0 + icon + round(14 * s)
    k = min(1.0, rh / (72 * s))  # rows shrink a little when UP NEXT takes space
    rf = _fit(right_text, BOLD if right_color is not MUTED else REGULAR, round(14 * s), 140 * s)[0]
    d.text((right, ry + rh * 0.24), right_text, font=rf, fill=right_color, anchor="rm")
    rw = d.textlength(right_text, font=rf) + 8 * s
    fh = round(16 * s * k)
    fw = flag_width(row.flag, fh)
    f, title = _fit(row.title, BOLD, round(19 * s * k), right - tx - rw - (fw + 8 * s if fw else 0))
    d.text((tx, ry + rh * 0.24), title, font=f, fill=INK, anchor="lm")
    paste_flag(img, row.flag, tx + d.textlength(title, font=f) + 8 * s, ry + rh * 0.24, fh)
    f, model = _fit(row.model, REGULAR, round(15 * s * k), right - tx)
    d.text((tx, ry + rh * 0.52), model, font=f, fill=MUTED, anchor="lm")
    _route(img, d, row, (tx, ry + rh * 0.79), right - tx, round(15 * s * k), RGB)
    d.line([(x0, ry1), (right, ry1)], fill=PANEL, width=max(1, round(s)))


def _eta(seconds: float | None) -> str:
    if seconds is None:
        return ""
    if seconds < 60:
        return "any second!"
    return f"in {round(seconds / 60)} min"


def _boeing_title(b: BoeingView) -> str:
    if b.kind == "chinook":
        return "Chinook helicopter!"
    if b.country and b.country != "United States":
        return f"Brand-new plane for {b.country}!"
    return "Boeing test flight!"


def _boeing_card(img, d, b: BoeingView, box, s):
    x0, y0, x1, y1 = box
    pad = round(20 * s)
    x = x0 + pad
    row = b.row

    label = b.style.chip
    f = _fit(label, BOLD, round(15 * s), 400 * s)[0]
    cy = y0 + 26 * s
    w = d.textlength(label, font=f) + 22 * s
    d.rounded_rectangle([x, cy - 13 * s, x + w, cy + 13 * s], radius=13 * s, fill=b.style.chip_bg)
    d.text((x + w / 2, cy), label, font=f, fill=INK, anchor="mm")

    fin = tail("BOE", round(64 * s)) if b.kind == "boeing" else tail(row.airline_code, round(64 * s), row.military)
    img.paste(fin, (x, round(y0 + 50 * s)), fin)
    tx = x + round(76 * s)
    fh = round(30 * s)
    fw = flag_width(b.row.flag, fh)
    f, title = _fit(_boeing_title(b), BOLD, round(34 * s), x1 - pad - tx - (fw + 12 * s if fw else 0),
                    min_scale=0.6)
    d.text((tx, y0 + 72 * s), title, font=f, fill=INK, anchor="lm")
    paste_flag(img, b.row.flag, tx + d.textlength(title, font=f) + 12 * s, y0 + 72 * s, fh)
    sub = " · ".join(p for p in (row.model if row.model != "Mystery plane" else None, b.callsign) if p)
    f, sub = _fit(sub, REGULAR, round(23 * s), x1 - pad - tx)
    d.text((tx, y0 + 104 * s), sub, font=f, fill=MUTED, anchor="lm")

    side = round(204 * s)
    bx, by = x, round(y0 + 128 * s)
    _map_box(img, (bx, by, bx + side, by + side), s, b.station, _boeing_planes(b))

    gx = bx + side + round(14 * s)
    tw = (x1 - pad - gx - 12 * s) / 2
    th = (side - 12 * s) / 2
    where, direction = _where(row)
    tiles = [("HOW HIGH", _feet(row.alt_ft), None), ("HOW FAST", _mph(row.speed_kt), None),
             ("WHERE", where, direction), ("FLYING FOR", _duration(b.flying_s), None)]
    for i, (label, value, sub) in enumerate(tiles):
        tx0 = gx + (i % 2) * (tw + 12 * s)
        ty0 = by + (i // 2) * (th + 12 * s)
        d.rounded_rectangle([tx0, ty0, tx0 + tw, ty0 + th], radius=12 * s, fill=PANEL)
        lf = _fit(label, BOLD, round(13 * s), tw)[0]
        d.text((tx0 + 12 * s, ty0 + 20 * s), label, font=lf, fill=MUTED, anchor="lm")
        vf, v = _fit(value, BOLD, round(27 * s), tw - 20 * s, min_scale=0.6)
        d.text((tx0 + 12 * s, ty0 + th * (0.54 if sub else 0.62)), v, font=vf, fill=INK, anchor="lm")
        if sub:
            sf, sub = _fit(sub, REGULAR, round(15 * s), tw - 20 * s)
            d.text((tx0 + 12 * s, ty0 + th * 0.8), sub, font=sf, fill=MUTED, anchor="lm")

    n = b.today
    line = f"{n} {b.style.one if n == 1 else b.style.many} near us today"
    line_w = x1 - x0 - 2 * pad
    if reg := spot_tail_number(b):
        tag_x = gx + tw + 12 * s
        _tail_tag(d, reg, (tag_x, by + side + 14 * s, x1 - pad), s)
        line_w = tag_x - x - 16 * s
    f, line = _fit(line, REGULAR, round(22 * s), line_w)
    d.text((x, by + side + 34 * s), line, font=f, fill=MUTED, anchor="lm")


def _position(row: TickerRow) -> tuple[float, float] | None:
    """Where the row's plane is, in nm east/north of the house."""
    if row.trail:
        return row.trail[-1]
    if row.distance_km is None or row.bearing_deg is None:
        return None
    nm = row.distance_km / 1.852
    b = math.radians(row.bearing_deg)
    return nm * math.sin(b), nm * math.cos(b)


@dataclass(frozen=True)
class MapPlane:
    row: TickerRow
    at: tuple[float, float]  # nm east/north of the house
    trail: tuple[tuple[float, float], ...]
    color: tuple[int, int, int]
    scale: float = 1.0  # size relative to the map's main plane
    trail_color: tuple[int, int, int] | None = None  # default: the plane's color


def _boeing_planes(b: BoeingView) -> list[MapPlane]:
    return [MapPlane(b.row, b.trail[-1] if b.trail else (0.0, 0.0), b.trail, INK, trail_color=ACCENT)]


def _zoom(planes: list[MapPlane]) -> float:
    """The smallest MAP_STEPS_MI radius that has every plane comfortably inside."""
    far_mi = max((max(abs(e), abs(n)) / NM_PER_MI for p in planes for e, n in [p.at]), default=0.0)
    return next((r for r in MAP_STEPS_MI if far_mi <= r * 0.85), MAP_STEPS_MI[-1])


def _heading(p: MapPlane) -> float:
    """Which way the plane points: its path's last step, else its reported track."""
    if len(p.trail) >= 2:
        (e0, n0), (e1, n1) = p.trail[-2], p.trail[-1]
        if math.hypot(e1 - e0, n1 - n0) > 0.05:
            return math.degrees(math.atan2(e1 - e0, n1 - n0)) % 360
    return p.row.track or 0


def _map_box(img, box, s, station, planes: list[MapPlane], plane_px=None, radius=14,
             radius_mi: float = MAP_RADIUS_MI):
    """North-up map, radius_mi around the house: each plane's path and where it is.

    Planes are drawn in order, so the last one ends up on top. station None, or a
    station the basemap doesn't cover, draws a plain panel with the same overlays. A plane beyond the edge is
    pinned to the edge in its real direction; the WHERE tile says how far it
    really is.
    """
    x0, y0, x1, y1 = box
    size = round(x1 - x0)
    radius_nm = radius_mi * NM_PER_MI
    from ticker.basemap import covers, render_map

    if station and covers(station):
        m = render_map(size, tuple(station), radius_nm, round(11 * s)).copy()
    else:
        m = Image.new("RGB", (size, size), PANEL)
    md = ImageDraw.Draw(m)
    k = size / 2 / radius_nm  # px per nm, house at the center
    c = size / 2

    def px(e, n):
        return (c + e * k, c - n * k)

    for p in planes:
        pts, ink = list(p.trail), p.trail_color or p.color
        for i in range(1, len(pts)):
            f = i / len(pts)  # older parts fade into the land
            color = tuple(round(b + (a - b) * (0.3 + 0.7 * f)) for b, a in zip(PANEL, ink))
            md.line([px(*pts[i - 1]), px(*pts[i])], fill=color, width=max(2, round(3 * s * p.scale)))

    r = 7 * s  # the house: a little yellow house shape
    md.polygon([(c - r, c), (c, c - r * 1.1), (c + r, c)], fill=BUS)
    md.rectangle([c - r * 0.75, c, c + r * 0.75, c + r], fill=BUS)

    for p in planes:
        ppx = round((plane_px or 34 * s) * p.scale)
        e, n = p.at
        reach = (size / 2 - ppx * 0.6) / k  # nm from the center that keeps the plane inside
        far = max(abs(e), abs(n))
        if far > reach:
            e, n = e * reach / far, n * reach / far
        ex, ny = px(e, n)
        plane = mask(p.row.type_code, p.row.category, ppx, heading=_heading(p))
        shadow = plane.point(lambda v: v * 0.6)
        m.paste((0, 0, 0), (round(ex - ppx / 2) + 2, round(ny - ppx / 2) + 2), shadow)
        m.paste(p.color, (round(ex - ppx / 2), round(ny - ppx / 2)), plane)

    nf = _fit("N", BOLD, round(14 * s), 40)[0]
    md.text((c, 10 * s), "N", font=nf, fill=INK, anchor="mm")
    mi_px = k * NM_PER_MI
    bar = next(mi for mi in (1, 2, 5, 10, 20, 50) if mi * mi_px >= size * 0.18)
    bx, byy = 12 * s, size - 14 * s
    md.line([(bx, byy), (bx + bar * mi_px, byy)], fill=INK, width=max(1, round(2 * s)))
    sf = _fit("0", REGULAR, round(12 * s), 99)[0]
    md.text((bx + bar * mi_px + 6 * s, byy), f"{bar} mi", font=sf, fill=INK, anchor="lm")

    rounded = Image.new("L", (size, size), 0)
    ImageDraw.Draw(rounded).rounded_rectangle([0, 0, size - 1, size - 1], radius=radius * s, fill=255)
    img.paste(m, (round(x0), round(y0)), rounded)


def _look_up_card(img, d, b: BoeingView, box, s):
    """The "LOOK UP!" card: a Boeing test flight or a Chinook right by the house.

    It takes the big spot in the style's colors; the side list stays, so the
    other planes are still on the screen."""
    x0, y0, x1, y1 = box
    st = b.style
    row = b.row
    d.rectangle([x0, y0, x1, y1], fill=st.bg)
    pad = round(20 * s)
    x, w = x0 + pad, x1 - x0 - 2 * pad

    # The map, with a big plane right where it is: within a few miles of the house.
    size = round(196 * s)
    px0, py0 = x1 - pad - size, round(y0 + 16 * s)
    _map_box(img, (px0, py0, px0 + size, py0 + size), s, b.station, _boeing_planes(b),
             plane_px=round(size * 0.42), radius=16)

    # LOOK / UP!, stacked beside the map
    f = _fit("LOOK", BOLD, round(88 * s), px0 - x - 16 * s, min_scale=0.5)[0]
    d.text((x, py0 + size * 0.26), "LOOK", font=f, fill=LOOK_UP, anchor="lm")
    d.text((x, py0 + size * 0.72), "UP!", font=f, fill=LOOK_UP, anchor="lm")

    ty = py0 + size + 24 * s
    f, text = _fit(st.headline, BOLD, round(24 * s), w, min_scale=0.6)
    d.text((x, ty), text, font=f, fill=INK, anchor="lm")
    line = " · ".join(p for p in (row.model if row.model != "Mystery plane" else None, b.callsign,
                                  spot_tail_number(b)) if p)
    f, text = _fit(line, REGULAR, round(20 * s), w)
    d.text((x, ty + 30 * s), text, font=f, fill=st.sub_ink, anchor="lm")
    if st.extra:
        f, text = _fit(st.extra, BOLD, round(20 * s), w, min_scale=0.6)
        d.text((x, ty + 60 * s), text, font=f, fill=LOOK_UP, anchor="lm")
    elif b.country and b.country != "United States":
        fh = round(28 * s)
        fw = flag_width(row.flag, fh)
        f, text = _fit(_boeing_title(b), BOLD, round(20 * s), w - (fw + 12 * s if fw else 0))
        d.text((x, ty + 60 * s), text, font=f, fill=LOOK_UP, anchor="lm")
        paste_flag(img, row.flag, x + d.textlength(text, font=f) + 12 * s, ty + 60 * s, fh)

    where, direction = _where(row)
    look = "straight up" if where == "overhead!" else (direction or where).replace("to the ", "")
    stats = [("HOW HIGH", _feet(row.alt_ft)), ("HOW FAST", _mph(row.speed_kt)), ("LOOK", look)]
    gap = 12 * s
    tw = (w - 2 * gap) / 3
    top = ty + 82 * s
    for i, (label, value) in enumerate(stats):
        tx = x + i * (tw + gap)
        d.rounded_rectangle([tx, top, tx + tw, y1 - pad], radius=12 * s, fill=st.tile_bg)
        lf = _fit(label, BOLD, round(13 * s), tw)[0]
        d.text((tx + 12 * s, top + 18 * s), label, font=lf, fill=st.tile_label, anchor="lm")
        vf, v = _fit(value, BOLD, round(26 * s), tw - 24 * s, min_scale=0.55)
        d.text((tx + 12 * s, top + (y1 - pad - top) * 0.64), v, font=vf, fill=INK, anchor="lm")


def boeing_view(flight, station: tuple[float, float], now: float, today: int,
                kind: str = "boeing") -> BoeingView:
    """Build the card's view from an events.BoeingFlight."""
    from ticker.countries import country
    from ticker.names import describe

    lat0, lon0 = station
    k = math.cos(math.radians(lat0)) * 60
    trail = tuple(((lon - lon0) * k, (lat - lat0) * 60) for _, lat, lon in flight.trail)
    row = describe(flight.aircraft, station=station)
    return BoeingView(row, flight.callsign, country(flight.hex), trail, now <= flight.overhead_until,
                      now - flight.first_seen, today, station, kind)


def _duration(seconds: float) -> str:
    m = int(seconds // 60)
    if m < 60:
        return f"{m} min"
    return f"{m // 60} hr {m % 60} min" if m % 60 else f"{m // 60} hr"


def _empty(img, d, box, s):
    x0, y0, x1, y1 = box
    w, h = x1 - x0, y1 - y0
    icon = round(h * 0.3)
    _paste_icon(img, "jet", (x0 + (w - icon) // 2, round(y0 + h * 0.16)), icon, ACCENT, angle=20)
    f, text = _fit("No planes yet!", BOLD, round(44 * s), w * 0.9)
    d.text((x0 + w / 2, y0 + h * 0.66), text, font=f, fill=INK, anchor="mm")
    f, text = _fit("Keep looking up", REGULAR, round(26 * s), w * 0.9)
    d.text((x0 + w / 2, y0 + h * 0.8), text, font=f, fill=MUTED, anchor="mm")


def _feet(alt):
    return f"{alt:,} ft" if alt is not None else "?"


def _mph(kt):
    return f"{round(kt * MPH_PER_KT)} mph" if kt is not None else "?"


def _where(row: TickerRow) -> tuple[str, str | None]:
    if row.distance_km is None:
        return "?", None
    mi = row.distance_km * MI_PER_KM
    if mi < 0.3:
        return "overhead!", "look straight up"
    return f"{mi:.1f} mi", f"to the {COMPASS[round((row.bearing_deg or 0) / 45) % 8]}"


def _doing(row: TickerRow) -> str:
    v = row.vert_fpm
    if v is None:
        return "flying"
    if v < -400:
        return "landing" if (row.alt_ft or 99999) < 8000 else "going down"
    if v > 400:
        return "climbing"
    return "cruising"
