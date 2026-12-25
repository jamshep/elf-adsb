import datetime as dt
from zoneinfo import ZoneInfo

import pytest

from ticker.dashboard import render_dashboard
from ticker.preview import synthetic_boeing, synthetic_chinook, synthetic_rows, synthetic_upcoming
from ticker.render import FLAGS, load_profiles
from ticker.midnight import COUNTRIES, EVERY, TURN_S
from ticker.santa import PACIFIC, itinerary, santa_turn, santa_view


def pst(hour, minute=0, day=24, second=0):
    return dt.datetime(2026, 12, day, hour, minute, second, tzinfo=PACIFIC)


def on_turn(hour):
    return next(t for i in range(EVERY) if santa_turn(t := pst(hour) + dt.timedelta(seconds=i * TURN_S)))


def test_only_on_christmas_eve_from_8am_to_10pm():
    assert santa_view(pst(7, 59)) is None
    assert santa_view(pst(8))
    assert santa_view(pst(21, 59))
    assert santa_view(pst(22)) is None
    assert santa_view(pst(12, day=23)) is None
    assert santa_view(pst(12, day=25)) is None


def test_bedtime_starts_at_7pm():
    assert not santa_view(pst(18, 59)).bedtime
    assert santa_view(pst(19)).bedtime


@pytest.mark.parametrize("year", [2026, 2027])
def test_it_really_is_midnight_there(year):
    t = dt.datetime(year, 12, 24, 8, tzinfo=PACIFIC)
    while (v := santa_view(t)):
        there = t.astimezone(ZoneInfo(v.country.tz))
        assert (there.month, there.day, there.hour) == (12, 25, 0), (v.country, t)
        t += dt.timedelta(minutes=1)
    assert t.hour == 22


def test_every_country_gets_a_turn_and_has_a_flag():
    stops = [t for t, _ in itinerary(2026)] + [pst(22).timestamp()]
    assert min(b - a for a, b in zip(stops, stops[1:])) >= EVERY * TURN_S
    assert len(stops) == len(COUNTRIES) + 1
    assert stops[0] == pst(8).timestamp()
    assert all((FLAGS / f"{c.flag}.png").exists() for c in COUNTRIES)
    assert "ru" not in {c.flag for c in COUNTRIES}


def test_one_turn_in_four():
    turns = [bool(santa_turn(pst(12) + dt.timedelta(seconds=i * TURN_S))) for i in range(40)]
    assert sum(turns) == 10


def test_santa_shares_with_boeing_but_not_with_chinooks_or_look_up_cards():
    profile = load_profiles()["lcd_7in"]
    now = on_turn(12)

    def card(boeing):
        img = render_dashboard(synthetic_rows(), now, profile, None, synthetic_upcoming(), boeing)
        return img.crop((0, 57, 480, 480)).tobytes()

    santa = card(None)
    assert card(synthetic_boeing(overhead=False)) == santa
    assert card(synthetic_boeing(overhead=True)) != santa
    assert card(synthetic_chinook(overhead=False)) != santa


@pytest.mark.parametrize("profile", ["lcd_7in", "lcd_wide"])
def test_renders_with_an_empty_sky(profile):
    render_dashboard([], on_turn(20), load_profiles()[profile])
