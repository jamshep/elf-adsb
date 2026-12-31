"""New Year's Eve: follow the new year around the world, then celebrate at home.

On December 31 (in the display's time zone), a card takes a turn in the
dashboard's big spot: "It's 2027 in Japan!", with fireworks and how long is left
until midnight here (from 7 PM: "Time to go to sleep!"). It starts when the new year reaches Kiribati and follows
midnight west (ticker.midnight).

"Happy New Year!" parties hold the spot the whole time: from midnight in London
(with Big Ben), early at home around the kids' bedtime (EARLY_PARTY), and for
MIDNIGHT_MIN minutes at the real midnight here, which then takes turns until 1 AM.
"""

from __future__ import annotations

import datetime as dt
import math
import random
from dataclasses import dataclass
from functools import cache
from typing import Literal
from zoneinfo import ZoneInfo

from PIL import Image, ImageDraw

from ticker import midnight, region
from ticker.midnight import BEDTIME_HOUR, COUNTRIES, PACIFIC_ISLANDS, WESTERN_AMERICAS, Country, Stop
from ticker.render import BOLD, _fit, _font, flag_width, paste_flag

EVERYWHERE = PACIFIC_ISLANDS + COUNTRIES + WESTERN_AMERICAS
LONDON_MIN = 45
EARLY_PARTY, EARLY_MIN = (18, 45), 60  # (hour, minute) here, and how long
MIDNIGHT_MIN = 10
LONDON = ZoneInfo("Europe/London")

SKY_TOP, SKY_BOTTOM = (8, 8, 30), (44, 26, 84)
INK = (245, 247, 250)
NIGHT = (11, 19, 32)
GOLD = (255, 205, 70)
CHIP = (126, 58, 200)
SPARKS = ((255, 205, 70), (255, 95, 109), (90, 200, 250), (120, 230, 140), (255, 130, 220), (190, 150, 255))


@dataclass(frozen=True, slots=True)
class NewYearView:
    year: int  # the new one
    country: Country | None  # None: a party
    minutes_left: int = 0  # until midnight here
    bedtime: bool = False
    party: Literal["london", "early", "home"] | None = None


def itinerary(year: int, tz: dt.tzinfo) -> tuple[Stop, ...]:
    """The stops as `year` begins, ending at midnight in tz."""
    return midnight.itinerary(EVERYWHERE, dt.date(year, 1, 1), dt.datetime(year, 1, 1, tzinfo=tz).timestamp())


def newyear_view(now: dt.datetime) -> NewYearView | None:
    if now.tzinfo is None:
        now = now.astimezone()
    if (now.month, now.day, now.hour) == (1, 1, 0):
        return NewYearView(now.year, None, party="home")
    if (now.month, now.day) != (12, 31):
        return None
    year = now.year + 1
    london = now.timestamp() - dt.datetime(year, 1, 1, tzinfo=LONDON).timestamp()
    if 0 <= london < LONDON_MIN * 60:
        return NewYearView(year, None, party="london")
    early = now.hour * 60 + now.minute - (EARLY_PARTY[0] * 60 + EARLY_PARTY[1])
    if 0 <= early < EARLY_MIN:
        return NewYearView(year, None, bedtime=now.hour >= BEDTIME_HOUR, party="early")
    here = midnight.country_at(itinerary(year, now.tzinfo), now)
    left = dt.datetime(year, 1, 1, tzinfo=now.tzinfo).timestamp() - now.timestamp()
    return NewYearView(year, here, math.ceil(left / 60), now.hour >= BEDTIME_HOUR) if here else None


def newyear_turn(now: dt.datetime) -> NewYearView | None:
    """newyear_view(), but only when the card has the spot."""
    v = newyear_view(now)
    holds = v is not None and (v.party in ("london", "early") or v.party == "home" and now.minute < MIDNIGHT_MIN)
    return v if holds or midnight.is_turn(now) else None


def newyear_card(img: Image.Image, v: NewYearView, box, s: float) -> None:
    x0, y0, x1, y1 = (round(b) for b in box)
    w, h = x1 - x0, y1 - y0
    pad = round(20 * s)
    # Each country gets its own fireworks; they hold still through a turn.
    img.paste(_fireworks(w, h, s, v.country.tz if v.country else v.party), (x0, y0))
    d = ImageDraw.Draw(img)

    if v.party == "london":
        _big_ben(img, (x0 + 404 * w / 488, y1 - 78 * s), s)
        d = ImageDraw.Draw(img)
        for i, line in enumerate(("Happy", "New Year!")):
            f, text = _fit(line, BOLD, round(62 * s), 310 * w / 488)
            d.text((x0 + pad, y0 + (118 + 66 * i) * s), text, font=f, fill=INK, anchor="lm",
                   stroke_width=round(4 * s), stroke_fill=NIGHT)
        fh = round(76 * s)
        paste_flag(img, "gb", x0 + pad, y0 + 276 * s, fh)
        d.text((x0 + pad + flag_width("gb", fh) + 16 * s, y0 + 276 * s), f"It’s {v.year}!",
               font=_font(BOLD, round(36 * s)), fill=INK, anchor="lm", stroke_width=round(3 * s), stroke_fill=NIGHT)
        _banner(d, "It’s midnight in London!", (x0, y0, x1, y1), s)
        return
    if v.party:
        cx = (x0 + x1) / 2
        for i, line in enumerate(("Happy", "New Year!")):
            f, text = _fit(line, BOLD, round(78 * s), w - 2 * pad)
            d.text((cx, y0 + (150 + 80 * i) * s), text, font=f, fill=INK, anchor="mm",
                   stroke_width=round(4 * s), stroke_fill=NIGHT)
        home = region.current().home
        place = f", {home.city}" if home else ""
        text = f"Welcome to {v.year}{place}!"
        if v.party == "early":
            text = "Time to go to sleep!" if v.bedtime else f"Hello, {v.year}! Then off to bed!"
        _banner(d, text, (x0, y0, x1, y1), s)
        return

    f = _font(BOLD, round(15 * s))
    label = "NEW YEAR’S EVE"
    chip_w, cy = d.textlength(label, font=f) + 22 * s, y0 + 26 * s
    d.rounded_rectangle([x0 + pad, cy - 13 * s, x0 + pad + chip_w, cy + 13 * s], radius=13 * s, fill=CHIP)
    d.text((x0 + pad + chip_w / 2, cy), label, font=f, fill=INK, anchor="mm")
    midnight.draw_place(img, v.country, f"It’s {v.year} in", (x0 + pad, x1 - pad), y0 + 278 * s, s)
    _banner(d, "Time to go to sleep!" if v.bedtime else f"{_left(v.minutes_left)} until our New Year!", (x0, y0, x1, y1), s)


def _big_ben(img, base: tuple[float, float], s: float) -> None:
    """The clock tower, lit up at midnight, with base at the middle of its foot."""
    k = 4  # supersample
    w, h = 90, 300
    art = Image.new("RGBA", (w * k, h * k))
    d = ImageDraw.Draw(art)

    def box(x0, y0, x1, y1, color):
        d.rectangle([x0 * k, y0 * k, x1 * k, y1 * k], fill=color)

    def poly(color, *pts):
        d.polygon([(x * k, y * k) for x, y in pts], fill=color)

    stone, shade, roof = (214, 178, 112), (166, 130, 76), (58, 74, 92)
    box(16, 150, 74, 300, stone)  # shaft, with long window lines
    for x in (23, 33, 43, 53, 63):
        box(x, 158, x + 4, 300, shade)
    for y in (196, 246):
        box(14, y, 76, y + 5, stone)
    box(8, 84, 82, 150, stone)  # clock stage
    box(5, 80, 85, 86, shade)
    box(5, 148, 85, 154, shade)
    poly(roof, (8, 80), (82, 80), (64, 56), (26, 56))
    box(28, 40, 62, 56, stone)  # belfry
    for x in (33, 42, 51):
        box(x, 43, x + 5, 56, (255, 220, 130))
    poly(roof, (25, 40), (65, 40), (45, 6))
    box(44, 0, 46, 10, GOLD)
    d.ellipse([17 * k, 89 * k, 73 * k, 145 * k], fill=roof)
    d.ellipse([20 * k, 92 * k, 70 * k, 142 * k], fill=(255, 250, 225))
    for i in range(12):
        a = i * math.tau / 12
        d.line([((45 + math.sin(a) * r) * k, (117 - math.cos(a) * r) * k) for r in (20, 23)], fill=NIGHT, width=2 * k)
    d.line([(45 * k, 119 * k), (45 * k, 96 * k)], fill=NIGHT, width=3 * k)  # both hands on 12
    d.line([(45 * k, 119 * k), (45 * k, 104 * k)], fill=NIGHT, width=6 * k)
    size = (round(w * s), round(h * s))
    art = art.resize(size, Image.LANCZOS)
    img.paste(art, (round(base[0] - size[0] / 2), round(base[1] - size[1])), art)


def _left(minutes: int) -> str:
    h, m = divmod(minutes, 60)
    return " ".join(p for p in (f"{h} hr" if h else "", f"{m} min" if m else "") if p)


def _banner(d, text: str, box, s: float) -> None:
    x0, _, x1, y1 = box
    pad = 20 * s
    top, bottom = y1 - 78 * s, y1 - 16 * s
    d.rounded_rectangle([x0 + pad, top, x1 - pad, bottom], radius=16 * s, fill=GOLD)
    f, text = _fit(text, BOLD, round(32 * s), x1 - x0 - 2 * pad - 24 * s)
    d.text(((x0 + x1) / 2, (top + bottom) / 2), text, font=f, fill=NIGHT, anchor="mm")


@cache
def _sky(w: int, h: int) -> Image.Image:
    sky = Image.new("RGB", (w, h))
    d = ImageDraw.Draw(sky)
    for y in range(h):
        d.line([(0, y), (w, y)], fill=tuple(round(a + (b - a) * y / h) for a, b in zip(SKY_TOP, SKY_BOTTOM)))
    return sky


def _fireworks(w: int, h: int, s: float, seed: str) -> Image.Image:
    k = 2  # supersample
    img = _sky(w * k, h * k).copy()
    d = ImageDraw.Draw(img)
    rng = random.Random(seed)
    colors = rng.sample(SPARKS, 4)
    # One burst per spot, jittered, so they never pile up: (x, y, radius) at 488x424
    for (cx, cy, r), color in zip(((95, 135, 62), (222, 88, 58), (330, 158, 56), (415, 84, 64)), colors):
        cx, cy = cx + rng.uniform(-14, 14), cy + rng.uniform(-10, 10)
        cx, cy, r = cx * w / 488 * k, cy * s * k, r * rng.uniform(0.9, 1.1) * s * k
        n = rng.choice((16, 18, 20))
        turn = rng.uniform(0, math.tau)
        for ring, reach in ((0, 1.0), (1, 0.6)):
            for i in range(n):
                a = turn + (i + ring / 2) * math.tau / n
                pts = []
                for t in (0.25, 0.45, 0.65, 0.85, 1.0):  # sparks droop a little
                    q = t * reach
                    pts.append((cx + math.cos(a) * r * q, cy + math.sin(a) * r * q + 0.14 * r * q * q))
                for j in range(1, len(pts)):
                    f = 0.3 + 0.7 * j / (len(pts) - 1)
                    ink = tuple(round(b + (c - b) * f) for b, c in zip(SKY_BOTTOM, color))
                    d.line([pts[j - 1], pts[j]], fill=ink, width=round(2.2 * s * k))
                ex, ey = pts[-1]
                e = 2.6 * s * k
                d.ellipse([ex - e, ey - e, ex + e, ey + e], fill=tuple((c + 255) // 2 for c in color))
    return img.resize((w, h), Image.LANCZOS)
