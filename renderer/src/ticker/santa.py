"""Santa tracker: a Christmas Eve card that takes a turn in the dashboard's big spot.

From 8 AM to 10 PM Pacific on December 24, midnight sweeps west from China to
the Americas, and Santa goes with it: each stop is a country where December 25
has just begun. From 7 PM the card also says it's time to go to sleep.

Stops are grouped by when midnight reaches them (from the time zone database,
so India gets its half hour). A group lasts until midnight reaches the next one,
and its countries split that time evenly, east to west. Russia is left out: it
has 11 time zones. Big countries that are only partly at midnight say which part.
"""

from __future__ import annotations

import datetime as dt
import math
import random
from dataclasses import dataclass
from functools import cache
from zoneinfo import ZoneInfo

from PIL import Image, ImageDraw

from ticker.render import BOLD, REGULAR, RENDERER_DIR, _fit, _font, flag_width, paste_flag

PACIFIC = ZoneInfo("America/Los_Angeles")
START_HOUR, BEDTIME_HOUR, END_HOUR = 8, 19, 22
TURN_S = 20  # the same length as the Boeing card's turns
EVERY = 4  # Santa gets one turn in this many

ART = RENDERER_DIR / "assets/santa"  # Noto Color Emoji
SKY_TOP, SKY_BOTTOM = (9, 14, 44), (38, 52, 110)
INK = (245, 247, 250)
SOFT = (190, 205, 235)
RED, DARK_RED = (206, 32, 41), (150, 18, 28)
GOLD = (255, 205, 70)
SNOW = (232, 240, 250)
NIGHT = (11, 19, 32)


@dataclass(frozen=True, slots=True)
class Country:
    name: str  # as it reads after "It's midnight in"
    flag: str  # ISO 3166 alpha-2, lower case
    tz: str


# Listed east to west within each time zone.
COUNTRIES = tuple(Country(*c) for c in (
    ("the Philippines", "ph", "Asia/Manila"),
    ("China", "cn", "Asia/Shanghai"),
    ("western Australia", "au", "Australia/Perth"),
    ("Mongolia", "mn", "Asia/Ulaanbaatar"),
    ("Singapore", "sg", "Asia/Singapore"),
    ("Malaysia", "my", "Asia/Kuala_Lumpur"),
    ("Indonesia", "id", "Asia/Jakarta"),
    ("Vietnam", "vn", "Asia/Ho_Chi_Minh"),
    ("Cambodia", "kh", "Asia/Phnom_Penh"),
    ("Laos", "la", "Asia/Vientiane"),
    ("Thailand", "th", "Asia/Bangkok"),
    ("Myanmar", "mm", "Asia/Yangon"),
    ("Bangladesh", "bd", "Asia/Dhaka"),
    ("Bhutan", "bt", "Asia/Thimphu"),
    ("Nepal", "np", "Asia/Kathmandu"),
    ("Sri Lanka", "lk", "Asia/Colombo"),
    ("India", "in", "Asia/Kolkata"),
    ("the Maldives", "mv", "Indian/Maldives"),
    ("Pakistan", "pk", "Asia/Karachi"),
    ("Uzbekistan", "uz", "Asia/Tashkent"),
    ("Afghanistan", "af", "Asia/Kabul"),
    ("Mauritius", "mu", "Indian/Mauritius"),
    ("Oman", "om", "Asia/Muscat"),
    ("the United Arab Emirates", "ae", "Asia/Dubai"),
    ("Armenia", "am", "Asia/Yerevan"),
    ("Georgia", "ge", "Asia/Tbilisi"),
    ("Iran", "ir", "Asia/Tehran"),
    ("Qatar", "qa", "Asia/Qatar"),
    ("Madagascar", "mg", "Indian/Antananarivo"),
    ("Saudi Arabia", "sa", "Asia/Riyadh"),
    ("Iraq", "iq", "Asia/Baghdad"),
    ("Ethiopia", "et", "Africa/Addis_Ababa"),
    ("Kenya", "ke", "Africa/Nairobi"),
    ("Tanzania", "tz", "Africa/Dar_es_Salaam"),
    ("Turkey", "tr", "Europe/Istanbul"),
    ("Lebanon", "lb", "Asia/Beirut"),
    ("Egypt", "eg", "Africa/Cairo"),
    ("Ukraine", "ua", "Europe/Kyiv"),
    ("South Africa", "za", "Africa/Johannesburg"),
    ("Romania", "ro", "Europe/Bucharest"),
    ("Finland", "fi", "Europe/Helsinki"),
    ("Estonia", "ee", "Europe/Tallinn"),
    ("Greece", "gr", "Europe/Athens"),
    ("Poland", "pl", "Europe/Warsaw"),
    ("Sweden", "se", "Europe/Stockholm"),
    ("Austria", "at", "Europe/Vienna"),
    ("Germany", "de", "Europe/Berlin"),
    ("Italy", "it", "Europe/Rome"),
    ("Denmark", "dk", "Europe/Copenhagen"),
    ("Norway", "no", "Europe/Oslo"),
    ("Switzerland", "ch", "Europe/Zurich"),
    ("the Netherlands", "nl", "Europe/Amsterdam"),
    ("Nigeria", "ng", "Africa/Lagos"),
    ("France", "fr", "Europe/Paris"),
    ("Spain", "es", "Europe/Madrid"),
    ("the United Kingdom", "gb", "Europe/London"),
    ("Ghana", "gh", "Africa/Accra"),
    ("Ireland", "ie", "Europe/Dublin"),
    ("Portugal", "pt", "Europe/Lisbon"),
    ("Senegal", "sn", "Africa/Dakar"),
    ("Iceland", "is", "Atlantic/Reykjavik"),
    ("Cabo Verde", "cv", "Atlantic/Cape_Verde"),
    ("the Azores, Portugal", "pt", "Atlantic/Azores"),
    ("Greenland", "gl", "America/Nuuk"),
    ("Brazil", "br", "America/Sao_Paulo"),
    ("Suriname", "sr", "America/Paramaribo"),
    ("Uruguay", "uy", "America/Montevideo"),
    ("Argentina", "ar", "America/Argentina/Buenos_Aires"),
    ("Chile", "cl", "America/Santiago"),
    ("Guyana", "gy", "America/Guyana"),
    ("Barbados", "bb", "America/Barbados"),
    ("Trinidad and Tobago", "tt", "America/Port_of_Spain"),
    ("Puerto Rico", "pr", "America/Puerto_Rico"),
    ("Venezuela", "ve", "America/Caracas"),
    ("Bolivia", "bo", "America/La_Paz"),
    ("the Dominican Republic", "do", "America/Santo_Domingo"),
    ("Haiti", "ht", "America/Port-au-Prince"),
    ("Colombia", "co", "America/Bogota"),
    ("eastern Canada", "ca", "America/Toronto"),
    ("the eastern United States", "us", "America/New_York"),
    ("Jamaica", "jm", "America/Jamaica"),
    ("Peru", "pe", "America/Lima"),
    ("Cuba", "cu", "America/Havana"),
    ("Ecuador", "ec", "America/Guayaquil"),
    ("Panama", "pa", "America/Panama"),
))


@dataclass(frozen=True, slots=True)
class SantaView:
    country: Country
    bedtime: bool


@cache
def itinerary(year: int) -> tuple[tuple[float, Country], ...]:
    """(arrival in unix seconds, country), in order, for the night of December 24."""
    groups: dict[float, list[Country]] = {}
    for c in COUNTRIES:
        midnight = dt.datetime(year, 12, 25, tzinfo=ZoneInfo(c.tz)).timestamp()
        groups.setdefault(midnight, []).append(c)
    end = dt.datetime(year, 12, 24, END_HOUR, tzinfo=PACIFIC).timestamp()
    starts = sorted(groups)
    return tuple((start + i * (until - start) / len(groups[start]), c)
                 for start, until in zip(starts, [*starts[1:], end])
                 for i, c in enumerate(groups[start]))


def santa_view(now: dt.datetime) -> SantaView | None:
    """Where Santa is, or None outside 8 AM to 10 PM Pacific on December 24."""
    local = now.astimezone(PACIFIC)
    if (local.month, local.day) != (12, 24) or not START_HOUR <= local.hour < END_HOUR:
        return None
    here = [c for arrival, c in itinerary(local.year) if arrival <= now.timestamp()]
    return SantaView(here[-1], local.hour >= BEDTIME_HOUR) if here else None


def santa_turn(now: dt.datetime) -> SantaView | None:
    """santa_view(), but only on Santa's turn: one in every EVERY."""
    return santa_view(now) if int(now.timestamp() // TURN_S) % EVERY == EVERY - 1 else None


def santa_card(img: Image.Image, v: SantaView, box, s: float) -> None:
    x0, y0, x1, y1 = (round(b) for b in box)
    w, h = x1 - x0, y1 - y0
    img.paste(_sky(w, h, s), (x0, y0))
    d = ImageDraw.Draw(img)
    pad = round(20 * s)

    f = _font(BOLD, round(15 * s))
    label = "SANTA TRACKER"
    chip_w, cy = d.textlength(label, font=f) + 22 * s, y0 + 26 * s
    d.rounded_rectangle([x0 + pad, cy - 13 * s, x0 + pad + chip_w, cy + 13 * s], radius=13 * s, fill=RED)
    d.text((x0 + pad + chip_w / 2, cy), label, font=f, fill=INK, anchor="mm")

    sleigh = _sleigh(w - 2 * pad)
    img.paste(sleigh, (x0 + pad, round(y0 + 48 * s)), sleigh)

    # The flag, with "It's midnight in / Thailand!" beside it
    mid = y0 + (286 if v.bedtime else 312) * s
    fh = round(84 * s)
    paste_flag(img, v.country.flag, x0 + pad, mid, fh)
    tx = x0 + pad + flag_width(v.country.flag, fh) + 18 * s
    font, lines = _name_lines(v.country.name + "!", x1 - pad - tx, s)
    lead = font.size * 1.08
    top = mid - (30 * s + lead * len(lines)) / 2
    d.text((tx, top + 15 * s), "It’s midnight in", font=_font(REGULAR, round(25 * s)), fill=SOFT, anchor="lm")
    for i, line in enumerate(lines):
        d.text((tx, top + 30 * s + lead * (i + 0.5)), line, font=font, fill=INK, anchor="lm")

    if v.bedtime:
        by = y1 - 78 * s
        d.rounded_rectangle([x0 + pad, by, x1 - pad, y1 - 16 * s], radius=16 * s, fill=GOLD)
        f, text = _fit("Time to go to sleep!", BOLD, round(38 * s), w - 2 * pad - 24 * s)
        d.text(((x0 + x1) / 2, (by + y1 - 16 * s) / 2), text, font=f, fill=NIGHT, anchor="mm")


def _name_lines(name: str, max_w: float, s: float):
    """The name as large as it goes: on one line, or two if that's bigger."""
    words = name.split()
    splits = [[name]] + [[" ".join(words[:i]), " ".join(words[i:])] for i in range(1, len(words))]
    best = None
    # Most even split first, so it wins a tie
    for lines in sorted(splits, key=lambda ls: max(map(len, ls))):
        size = round((44 if len(lines) == 1 else 36) * s)
        while size > 12 and max(_font(BOLD, size).getlength(t) for t in lines) > max_w:
            size -= 1
        if best is None or size > best[0].size:
            best = (_font(BOLD, size), lines)
    return best


@cache
def _sky(w: int, h: int, s: float) -> Image.Image:
    """Night sky with stars, a moon, and snowy hills. The same every time, so the
    image's ETag holds still through a turn."""
    k = 2  # supersample
    sky = Image.new("RGB", (w * k, h * k))
    d = ImageDraw.Draw(sky)
    for y in range(h * k):
        t = y / (h * k)
        d.line([(0, y), (w * k, y)], fill=tuple(round(a + (b - a) * t) for a, b in zip(SKY_TOP, SKY_BOTTOM)))
    rng = random.Random(1224)
    for _ in range(55):
        x, y, r = rng.uniform(0, w * k), rng.uniform(0, h * k * 0.52), rng.uniform(0.6, 1.7) * s * k
        c = round(rng.uniform(120, 240))
        d.ellipse([x - r, y - r, x + r, y + r], fill=(c, c, min(255, c + 15)))
    mx, my, r = w * k - 52 * s * k, 46 * s * k, 26 * s * k
    d.ellipse([mx - r, my - r, mx + r, my + r], fill=(255, 244, 204))
    for cx, top, rx, color in ((0.2, 0.93, 0.6, (120, 142, 190)), (0.85, 0.95, 0.65, (160, 180, 216))):
        d.ellipse([(cx - rx) * w * k, top * h * k, (cx + rx) * w * k, (top + 0.5) * h * k], fill=color)
    return sky.resize((w, h), Image.LANCZOS)


def _art(name: str, height: int) -> Image.Image:
    img = Image.open(ART / f"{name}.png").convert("RGBA")
    img = img.crop(img.getbbox())
    return img.resize((round(img.width * height / img.height), height), Image.LANCZOS)


@cache
def _sleigh(width: int) -> Image.Image:
    """Santa's sleigh and three reindeer flying left (west), drawn at 900x360."""
    img = Image.new("RGBA", (900, 360))
    d = ImageDraw.Draw(img)

    # Reins, from Santa's hands along the reindeer's backs
    d.line([(655, 205), (490, 190), (330, 190), (170, 190), (75, 165)], fill=GOLD, width=5, joint="curve")

    for i, (x, tilt) in enumerate(((40, 9), (205, -4), (370, 9))):
        deer = _art("reindeer", 190)
        if i == 0:  # Rudolph: his nose is at the art's left edge
            glow = Image.new("RGBA", deer.size)
            nx, ny = deer.width * 0.075, deer.height * 0.37
            ImageDraw.Draw(glow).ellipse([nx - 10, ny - 10, nx + 10, ny + 10], fill=(255, 30, 40, 255))
            deer.alpha_composite(glow)
        deer = deer.rotate(tilt, resample=Image.BICUBIC, expand=True)
        img.alpha_composite(deer, (x, 90))
        d.line([(x + 62, 178), (x + 72, 232)], fill=RED, width=9)  # harness

    # Presents and Santa, then the sleigh's body in front of them
    for x, y, size, tilt in ((765, 92, 92, -12), (725, 128, 84, 8)):
        gift = _art("present", size).rotate(tilt, resample=Image.BICUBIC, expand=True)
        img.alpha_composite(gift, (x, y))
    img.alpha_composite(_art("santa", 140), (625, 72))
    curl = [(596 + 24 * math.cos(math.radians(a)), 186 + 24 * math.sin(math.radians(a))) for a in range(90, 400, 10)]
    d.line(curl, fill=DARK_RED, width=12, joint="curve")
    d.polygon([(590, 206), (622, 214), (650, 204), (740, 206), (800, 188), (845, 140), (872, 134),
               (866, 210), (835, 272), (650, 278), (608, 250)], fill=RED)
    d.line([(622, 214), (650, 204), (740, 206), (800, 188), (845, 140), (872, 134)], fill=SNOW, width=14,
           joint="curve")
    d.line([(620, 252), (655, 266), (832, 260), (852, 226)], fill=GOLD, width=5, joint="curve")
    for x in (675, 800):
        d.line([(x, 274), (x - 6, 312)], fill=GOLD, width=9)
    d.line([(872, 312), (610, 312), (580, 302), (562, 282), (566, 262)], fill=GOLD, width=10, joint="curve")

    img = img.rotate(-6, resample=Image.BICUBIC)  # climbing
    return img.resize((width, round(width * 360 / 900)), Image.LANCZOS)
