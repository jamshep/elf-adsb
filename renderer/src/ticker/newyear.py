"""New Year's Eve: follow the new year around the world, then celebrate at home.

On December 31 (in the display's time zone), a card takes a turn in the
dashboard's big spot: "It's 2027 in Japan!", with fireworks and how long is left
until midnight here (from 7 PM: "Time to go to sleep!"). It starts when the new year reaches Kiribati and follows
midnight west (ticker.midnight). At midnight here, "Happy New Year!" holds the
spot for HOLD_MIN minutes, then takes turns until 1 AM.
"""

from __future__ import annotations

import datetime as dt
import math
import random
from dataclasses import dataclass
from functools import cache

from PIL import Image, ImageDraw

from ticker import midnight, region
from ticker.midnight import BEDTIME_HOUR, COUNTRIES, PACIFIC_ISLANDS, WESTERN_AMERICAS, Country, Stop
from ticker.render import BOLD, _fit, _font

EVERYWHERE = PACIFIC_ISLANDS + COUNTRIES + WESTERN_AMERICAS
HOLD_MIN = 10

SKY_TOP, SKY_BOTTOM = (8, 8, 30), (44, 26, 84)
INK = (245, 247, 250)
NIGHT = (11, 19, 32)
GOLD = (255, 205, 70)
CHIP = (126, 58, 200)
SPARKS = ((255, 205, 70), (255, 95, 109), (90, 200, 250), (120, 230, 140), (255, 130, 220), (190, 150, 255))


@dataclass(frozen=True, slots=True)
class NewYearView:
    year: int  # the new one
    country: Country | None  # None: it's midnight here
    minutes_left: int = 0  # until midnight here
    bedtime: bool = False


def itinerary(year: int, tz: dt.tzinfo) -> tuple[Stop, ...]:
    """The stops as `year` begins, ending at midnight in tz."""
    return midnight.itinerary(EVERYWHERE, dt.date(year, 1, 1), dt.datetime(year, 1, 1, tzinfo=tz).timestamp())


def newyear_view(now: dt.datetime) -> NewYearView | None:
    if now.tzinfo is None:
        now = now.astimezone()
    if (now.month, now.day, now.hour) == (1, 1, 0):
        return NewYearView(now.year, None)
    if (now.month, now.day) != (12, 31):
        return None
    year = now.year + 1
    here = midnight.country_at(itinerary(year, now.tzinfo), now)
    left = dt.datetime(year, 1, 1, tzinfo=now.tzinfo).timestamp() - now.timestamp()
    return NewYearView(year, here, math.ceil(left / 60), now.hour >= BEDTIME_HOUR) if here else None


def newyear_turn(now: dt.datetime) -> NewYearView | None:
    """newyear_view(), but only when the card has the spot."""
    v = newyear_view(now)
    just_struck = v is not None and v.country is None and now.minute < HOLD_MIN
    return v if just_struck or midnight.is_turn(now) else None


def newyear_card(img: Image.Image, v: NewYearView, box, s: float) -> None:
    x0, y0, x1, y1 = (round(b) for b in box)
    w, h = x1 - x0, y1 - y0
    pad = round(20 * s)
    # Each country gets its own fireworks; they hold still through a turn.
    img.paste(_fireworks(w, h, s, v.country.tz if v.country else "home"), (x0, y0))
    d = ImageDraw.Draw(img)

    if v.country is None:
        cx = (x0 + x1) / 2
        for i, line in enumerate(("Happy", "New Year!")):
            f, text = _fit(line, BOLD, round(78 * s), w - 2 * pad)
            d.text((cx, y0 + (150 + 80 * i) * s), text, font=f, fill=INK, anchor="mm",
                   stroke_width=round(4 * s), stroke_fill=NIGHT)
        home = region.current().home
        _banner(d, f"Welcome to {v.year}, {home.city}!" if home else f"Welcome to {v.year}!", (x0, y0, x1, y1), s)
        return

    f = _font(BOLD, round(15 * s))
    label = "NEW YEAR’S EVE"
    chip_w, cy = d.textlength(label, font=f) + 22 * s, y0 + 26 * s
    d.rounded_rectangle([x0 + pad, cy - 13 * s, x0 + pad + chip_w, cy + 13 * s], radius=13 * s, fill=CHIP)
    d.text((x0 + pad + chip_w / 2, cy), label, font=f, fill=INK, anchor="mm")
    midnight.draw_place(img, v.country, f"It’s {v.year} in", (x0 + pad, x1 - pad), y0 + 278 * s, s)
    _banner(d, "Time to go to sleep!" if v.bedtime else f"{_left(v.minutes_left)} until our New Year!", (x0, y0, x1, y1), s)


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
