from ticker import region
from ticker.basemap import WATER, _render_map, label_name, project, render_map
from ticker.dashboard import MAP_RADIUS_MI, NM_PER_MI

DOWNTOWN = (47.60, -122.30)  # public coordinates, not the station


def test_project_matches_the_trails():
    e, n = project(DOWNTOWN, 47.50, -122.30)
    assert abs(e) < 1e-9 and abs(n + 6.0) < 1e-9  # 0.1 deg south = -6 nm
    e, _ = project(DOWNTOWN, 47.60, -122.20)
    assert 4.0 < e < 4.1  # 0.1 deg east at 47.6 N


def test_render_map_size_and_water():
    img = render_map(204, DOWNTOWN, MAP_RADIUS_MI * NM_PER_MI, 11)
    assert img.size == (204, 204) and img.mode == "RGB"
    # Lake Washington is a few miles east of downtown: plenty of water pixels.
    colors = img.getcolors(204 * 204)
    water = sum(n for n, c in colors if abs(c[0] - WATER[0]) + abs(c[1] - WATER[1]) + abs(c[2] - WATER[2]) < 20)
    assert water > 204 * 204 * 0.15


def test_label_names_are_spelled_out():
    assert label_name("Lk Washington") == "Lake Washington"
    assert label_name("Salish Sea") == "Puget Sound"
    assert label_name(None) is None


def test_each_water_name_is_labelled_once(monkeypatch):
    from collections import Counter

    from PIL import ImageDraw

    drawn = []
    real = ImageDraw.ImageDraw.text
    monkeypatch.setattr(ImageDraw.ImageDraw, "text",
                        lambda self, xy, text, *a, **kw: (drawn.append(text), real(self, xy, text, *a, **kw)))
    for miles in (5, 8, 16):  # the Sound is several polygons around its islands
        drawn.clear()
        _render_map.__wrapped__(204, DOWNTOWN, miles * NM_PER_MI, 11, region.current())
        assert drawn and max(Counter(drawn).values()) == 1, drawn
