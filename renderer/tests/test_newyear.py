import datetime as dt
from zoneinfo import ZoneInfo

import pytest

from ticker.dashboard import render_dashboard
from ticker.midnight import EVERY, TURN_S
from ticker.newyear import EVERYWHERE, MIDNIGHT_MIN, _left, itinerary, newyear_turn, newyear_view
from ticker.preview import synthetic_boeing, synthetic_chinook, synthetic_rows
from ticker.render import FLAGS, load_profiles

SEATTLE = ZoneInfo("America/Los_Angeles")


def test_window():
    assert newyear_view(dt.datetime(2026, 12, 31, 1, 59, tzinfo=SEATTLE)) is None
    assert newyear_view(dt.datetime(2026, 12, 31, 2, tzinfo=SEATTLE)).country.name == "Kiribati"
    assert newyear_view(dt.datetime(2026, 12, 30, 12, tzinfo=SEATTLE)) is None
    assert newyear_view(dt.datetime(2027, 1, 1, 0, 59, tzinfo=SEATTLE)).country is None
    assert newyear_view(dt.datetime(2027, 1, 1, 1, tzinfo=SEATTLE)) is None


@pytest.mark.parametrize("home", ["America/Los_Angeles", "America/New_York", "Europe/London"])
def test_the_new_year_really_just_began_there(home):
    end = dt.datetime(2027, 1, 1, tzinfo=ZoneInfo(home))
    t = end - dt.timedelta(minutes=1)
    checked = 0
    while (v := newyear_view(t)):
        assert v.country or v.party in ("london", "early")
        checked += 1
        if v.party:
            t -= dt.timedelta(minutes=1)
            continue
        there = t.astimezone(ZoneInfo(v.country.tz))
        assert (there.year, there.month, there.day, there.hour) == (v.year, 1, 1, 0), (v.country, t)
        assert v.minutes_left == checked
        t -= dt.timedelta(minutes=1)
    assert t.astimezone(dt.timezone.utc).hour == 9  # back to Kiribati's midnight, 10:00 UTC


def test_every_country_gets_a_turn_and_has_a_flag():
    stops = [t for t, _ in itinerary(2027, SEATTLE)] + [dt.datetime(2027, 1, 1, tzinfo=SEATTLE).timestamp()]
    assert min(b - a for a, b in zip(stops, stops[1:])) >= EVERY * TURN_S
    assert len(stops) == len(EVERYWHERE) + 1
    assert all((FLAGS / f"{c.flag}.png").exists() for c in EVERYWHERE)
    assert "ru" not in {c.flag for c in EVERYWHERE}


def test_holds_the_spot_at_midnight_then_takes_turns():
    def turns(minute):
        t = dt.datetime(2027, 1, 1, 0, minute, tzinfo=SEATTLE)
        return sum(bool(newyear_turn(t + dt.timedelta(seconds=i * TURN_S))) for i in range(EVERY))

    assert turns(0) == EVERY
    assert turns(MIDNIGHT_MIN) == 1


def test_bedtime_starts_at_7pm():
    assert not newyear_view(dt.datetime(2026, 12, 31, 18, 59, tzinfo=SEATTLE)).bedtime
    assert newyear_view(dt.datetime(2026, 12, 31, 19, tzinfo=SEATTLE)).bedtime


@pytest.mark.parametrize("hour, minute, length, party", [(16, 0, 45, "london"), (18, 45, 60, "early")])
def test_parties_hold_the_spot_throughout(hour, minute, length, party):
    start = dt.datetime(2026, 12, 31, hour, minute, tzinfo=SEATTLE)
    before = newyear_view(start - dt.timedelta(seconds=1))
    assert before.party is None
    for i in range(length * 60 // TURN_S):
        assert newyear_turn(start + dt.timedelta(seconds=i * TURN_S)).party == party
    assert newyear_view(start + dt.timedelta(minutes=length)).party is None


def test_london_party_is_at_midnight_in_london_wherever_home_is():
    v = newyear_view(dt.datetime(2026, 12, 31, 19, 5, tzinfo=ZoneInfo("America/New_York")))
    assert v.party == "london"


def test_time_left():
    assert [_left(m) for m in (61, 120, 5)] == ["1 hr 1 min", "2 hr", "5 min"]


@pytest.mark.parametrize("profile", ["lcd_7in", "lcd_wide"])
def test_card_shares_with_boeing_but_not_chinooks_or_look_up(profile, seattle):
    p = load_profiles()[profile]
    now = dt.datetime(2027, 1, 1, 0, 1, tzinfo=SEATTLE)

    def card(boeing):
        img = render_dashboard(synthetic_rows(), now, p, None, [], boeing)
        return img.crop((0, p.height // 8, p.width * 3 // 5, p.height)).tobytes()

    happy = card(None)
    assert card(synthetic_boeing(overhead=False)) == happy
    assert card(synthetic_boeing(overhead=True)) != happy
    assert card(synthetic_chinook(overhead=False)) != happy
    for hour, minute in ((16, 1), (18, 46)):
        render_dashboard([], dt.datetime(2026, 12, 31, hour, minute, tzinfo=SEATTLE), p)
