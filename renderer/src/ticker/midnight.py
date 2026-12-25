"""Where in the world it's midnight: countries by time zone, for the holiday cards.

Midnight sweeps west around the world. itinerary() groups countries by when it
reaches them (from the time zone database, so India gets its half hour). A group
lasts until midnight reaches the next one, and its countries split that time
evenly, east to west. So at any moment, it's 12-something AM in the country
country_at() names. Russia is left out: it has 11 time zones. Big countries that
are only partly at midnight say which part.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from functools import cache
from zoneinfo import ZoneInfo

from PIL import ImageDraw

from ticker.render import BOLD, REGULAR, _font, flag_width, paste_flag

TURN_S = 20  # the same length as the Boeing card's turns
BEDTIME_HOUR = 19  # from here on, the cards say it's time to go to sleep
EVERY = 4  # a holiday card gets one turn in this many
INK = (245, 247, 250)
SOFT = (190, 205, 235)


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


# Midnight gets to these before Santa's 8 AM Pacific start...
PACIFIC_ISLANDS = tuple(Country(*c) for c in (
    ("Kiribati", "ki", "Pacific/Kiritimati"),
    ("Samoa", "ws", "Pacific/Apia"),
    ("Tonga", "to", "Pacific/Tongatapu"),
    ("New Zealand", "nz", "Pacific/Auckland"),
    ("Tuvalu", "tv", "Pacific/Funafuti"),
    ("Fiji", "fj", "Pacific/Fiji"),
    ("the Marshall Islands", "mh", "Pacific/Majuro"),
    ("Vanuatu", "vu", "Pacific/Efate"),
    ("the Solomon Islands", "sb", "Pacific/Guadalcanal"),
    ("eastern Australia", "au", "Australia/Sydney"),
    ("Papua New Guinea", "pg", "Pacific/Port_Moresby"),
    ("Guam", "gu", "Pacific/Guam"),
    ("Japan", "jp", "Asia/Tokyo"),
    ("Palau", "pw", "Pacific/Palau"),
    ("South Korea", "kr", "Asia/Seoul"),
    ("Timor-Leste", "tl", "Asia/Dili"),
))
# ...and to these after his 10 PM finish.
WESTERN_AMERICAS = tuple(Country(*c) for c in (
    ("Costa Rica", "cr", "America/Costa_Rica"),
    ("Nicaragua", "ni", "America/Managua"),
    ("Honduras", "hn", "America/Tegucigalpa"),
    ("the central United States", "us", "America/Chicago"),
    ("Belize", "bz", "America/Belize"),
    ("El Salvador", "sv", "America/El_Salvador"),
    ("Guatemala", "gt", "America/Guatemala"),
    ("central Canada", "ca", "America/Winnipeg"),
    ("Mexico", "mx", "America/Mexico_City"),
    ("Colorado", "us", "America/Denver"),
    ("Arizona", "us", "America/Phoenix"),
    ("Alberta, Canada", "ca", "America/Edmonton"),
))

Stop = tuple[float, Country]  # (arrival in unix seconds, country)


@cache
def itinerary(countries: tuple[Country, ...], day: dt.date, end: float) -> tuple[Stop, ...]:
    """The stops, in order, as `day` begins around the world, up to `end` (unix seconds)."""
    groups: dict[float, list[Country]] = {}
    for c in countries:
        start = dt.datetime(day.year, day.month, day.day, tzinfo=ZoneInfo(c.tz)).timestamp()
        if start < end:
            groups.setdefault(start, []).append(c)
    starts = sorted(groups)
    return tuple((start + i * (until - start) / len(groups[start]), c)
                 for start, until in zip(starts, [*starts[1:], end])
                 for i, c in enumerate(groups[start]))


def country_at(stops: tuple[Stop, ...], now: dt.datetime) -> Country | None:
    here = [c for arrival, c in stops if arrival <= now.timestamp()]
    return here[-1] if here else None


def is_turn(now: dt.datetime) -> bool:
    """Whether a holiday card has the dashboard's big spot: one turn in every EVERY."""
    return int(now.timestamp() // TURN_S) % EVERY == EVERY - 1


def draw_place(img, country: Country, lead_in: str, xs: tuple[float, float], mid: float, s: float) -> None:
    """The flag, with "It's midnight in / Thailand!" beside it, centered on the line y = mid."""
    d = ImageDraw.Draw(img)
    x, right = xs
    fh = round(84 * s)
    paste_flag(img, country.flag, x, mid, fh)
    tx = x + flag_width(country.flag, fh) + 18 * s
    font, lines = _name_lines(country.name + "!", right - tx, s)
    lead = font.size * 1.08
    top = mid - (30 * s + lead * len(lines)) / 2
    d.text((tx, top + 15 * s), lead_in, font=_font(REGULAR, round(25 * s)), fill=SOFT, anchor="lm")
    for i, line in enumerate(lines):
        d.text((tx, top + 30 * s + lead * (i + 0.5)), line, font=font, fill=INK, anchor="lm")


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
