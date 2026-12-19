from PIL import Image, ImageDraw

from ticker.dashboard import _route_width, tail_number
from ticker.names import describe
from ticker.routes import Route

S = 1.0  # the 800x480 dashboard's scale
ROUTE_W = 440  # the main card's route row at that scale
TAG_ROOM = 315  # about what the route may use and still leave the tail number its spot


def draw():
    return ImageDraw.Draw(Image.new("RGB", (1, 1)))


def test_tail_number_comes_from_aircraft_json():
    row = describe({"hex": "a4f5f3", "flight": "SKW3433", "r": "N431SY", "t": "E75L"})
    assert row.reg == "N431SY"
    assert tail_number(row) == "N431SY"


def test_no_tail_number_when_it_is_already_the_name():
    row = describe({"hex": "ae1460", "r": "04-4128", "t": "C17", "dbFlags": 1})
    assert row.title == "04-4128"
    assert tail_number(row) is None
    assert tail_number(describe({"hex": "a00001", "flight": "SKW3433"})) is None  # no registration


def test_short_route_leaves_room_and_a_long_one_takes_it():
    seattle = ("SEA", "Seattle")
    short = describe({"hex": "a00001", "flight": "ASA787", "r": "N557AS"},
                     Route.of("Alaska Airlines", ("LAS", "Las Vegas"), seattle))
    long = describe({"hex": "780a3c", "flight": "CPA873", "r": "B-KQA"},
                    Route.of(None, ("HKG", "Hong Kong"), ("YVR", "Vancouver"), ("LAX", "Los Angeles")))
    assert _route_width(draw(), short, ROUTE_W, S) <= TAG_ROOM
    assert _route_width(draw(), long, ROUTE_W, S) > TAG_ROOM


def boeing(reg=None, callsign="BOE586", overhead=False):
    from ticker.dashboard import BoeingView

    a = {"hex": "71c756", "flight": callsign, "t": "B789", "alt_baro": 12600, "gs": 300, "track": 330}
    if reg:
        a["r"] = reg
    return BoeingView(describe(a), callsign, "South Korea", ((0.0, -10.0), (2.0, 1.0)), overhead, 600, 1)


def test_boeing_cards_show_the_tail_number_unless_it_is_the_callsign():
    from ticker.dashboard import spot_tail_number

    assert spot_tail_number(boeing("HL8536")) == "HL8536"
    assert spot_tail_number(boeing()) is None
    assert spot_tail_number(boeing("N1786B", callsign="N1786B")) is None


def test_look_up_card_keeps_the_other_planes_on_screen():
    import datetime as dt
    import io

    from ticker.render import load_profiles, render_png

    p = load_profiles()["lcd_7in"]
    now = dt.datetime(2026, 11, 18, 11, 38)
    other = describe({"hex": "a00001", "flight": "ASA787", "r": "N557AS", "t": "B738", "alt_baro": 4000},
                     seen_ago_s=90)
    side = (round(p.width * 0.62), 60, p.width, p.height)
    with_other = Image.open(io.BytesIO(render_png([other], now, p, boeing=boeing("HL8536", overhead=True))))
    alone = Image.open(io.BytesIO(render_png([], now, p, boeing=boeing("HL8536", overhead=True))))
    assert with_other.size == (p.width, p.height)
    assert with_other.crop(side).tobytes() != alone.crop(side).tobytes()  # JUST NOW lists the Alaska
