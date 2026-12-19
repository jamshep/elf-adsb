import datetime as dt
from dataclasses import replace

from ticker.dashboard import BOEING_TURN_S, OTHER_TRAFFIC_S, _boeing_steps_aside
from ticker.names import describe
from ticker.preview import synthetic_boeing, synthetic_chinook, synthetic_upcoming

TZ = dt.timezone.utc
BOEING_TURN = dt.datetime.fromtimestamp(BOEING_TURN_S * 1000, TZ)  # an even turn: the Boeing's
OTHERS_TURN = BOEING_TURN + dt.timedelta(seconds=BOEING_TURN_S)


def recent_pass(ago=30):
    return describe({"hex": "a2c635", "flight": "SWA4220", "t": "B38M", "alt_baro": 4200}, seen_ago_s=ago)


def test_boeing_takes_turns_while_other_planes_are_around():
    b = synthetic_boeing(overhead=False)
    assert not _boeing_steps_aside(b, BOEING_TURN, [recent_pass()], [])
    assert _boeing_steps_aside(b, OTHERS_TURN, [recent_pass()], [])
    assert _boeing_steps_aside(b, OTHERS_TURN, [], synthetic_upcoming())


def test_boeing_keeps_the_spot_when_the_sky_is_otherwise_quiet():
    b = synthetic_boeing(overhead=False)
    assert not _boeing_steps_aside(b, OTHERS_TURN, [], [])
    assert not _boeing_steps_aside(b, OTHERS_TURN, [recent_pass(OTHER_TRAFFIC_S + 1)], [])


def test_look_up_cards_and_chinooks_never_step_aside():
    assert not _boeing_steps_aside(synthetic_boeing(overhead=True), OTHERS_TURN, [recent_pass()], [])
    chinook = synthetic_chinook(overhead=False)
    assert chinook.kind == "chinook"
    assert not _boeing_steps_aside(chinook, OTHERS_TURN, [recent_pass()], synthetic_upcoming())
