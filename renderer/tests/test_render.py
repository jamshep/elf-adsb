import datetime as dt
import io

import pytest
from PIL import Image

from ticker.names import describe
from ticker.routes import Route
from ticker.render import load_profiles, render_png

NOW = dt.datetime(2026, 11, 7, 20, 29)
PROFILES = load_profiles()


def rows():
    return [
        describe({"hex": "ad10e9", "flight": "ASA494 ", "t": "B739", "alt_baro": 4175},
                 Route.of("Alaska Airlines", ("ANC", "Anchorage"), ("SEA", "Seattle")), seen_ago_s=30),
        describe({"hex": "ae1460", "r": "04-4128", "t": "C17", "category": "A5", "dbFlags": 1,
                  "alt_baro": 8900}),
        describe({"hex": "780a3c", "flight": "CPA873", "t": "B77W", "alt_baro": 9875},
                 Route.of(None, ("LLF", "Llanfairpwllgwyngyll International"), ("VVI", "Santa Cruz de la Sierra"), ("XXX", "Another Very Long City Name")),
                 seen_ago_s=5000),
    ]


@pytest.mark.parametrize("name", PROFILES)
@pytest.mark.parametrize("scene", ["rows", "empty"])
def test_renders_at_profile_size(name, scene):
    p = PROFILES[name]
    png = render_png(rows() if scene == "rows" else [], NOW, p, footer="3 planes today")
    img = Image.open(io.BytesIO(png))
    assert img.size == (p.width, p.height)
    assert img.mode == ("L" if p.color == "grayscale" else "RGB")


def test_inkplate_uses_only_its_gray_levels():
    p = PROFILES["inkplate"]
    img = Image.open(io.BytesIO(render_png(rows(), NOW, p)))
    assert len(img.getcolors()) <= p.gray_levels


def test_describe_kid_friendly_names():
    r = describe({"hex": "a2c635", "flight": "SWA4220 ", "r": "N278WN", "t": "B737",
                  "category": "A3", "alt_baro": 3225})
    assert (r.title, r.model, r.icon, r.badge, r.note) == (
        "Southwest 4220", "Boeing 737-700", "jet", None, "route unknown")


def test_describe_fallbacks():
    ga = describe({"hex": "a12345", "flight": "N123AB", "t": "C172", "category": "A1"})
    assert (ga.title, ga.icon, ga.note) == ("N123AB", "small", "local flight")
    mil = describe({"hex": "ae1460", "r": "04-4128", "t": "C17", "dbFlags": 1})
    assert (mil.title, mil.badge, mil.note) == ("04-4128", "MILITARY", "route unknown")
    unknown = describe({"hex": "a5287c", "flight": "XYZ9", "category": "A3"})
    assert (unknown.title, unknown.model) == ("XYZ9", "Mystery plane")


def test_dashboard_with_up_next_only():
    from dataclasses import replace

    p = PROFILES["lcd_wide"]
    nxt = [replace(r, eta_s=eta) for r, eta in zip(rows(), (30, 200))]
    for scene in (rows(), []):
        img = Image.open(io.BytesIO(render_png(scene, NOW, p, upcoming=nxt)))
        assert img.size == (p.width, p.height)
