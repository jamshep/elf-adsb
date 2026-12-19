from dataclasses import replace

from ticker.dashboard import (JUST_NOW_COLORS, MAP_STEPS_MI, NM_PER_MI, UP_NEXT_COLORS, MapPlane, _heading,
                              _others, _zoom)
from ticker.names import describe


def row(hex_="a1b2c3", trail=(), eta_s=None):
    return replace(describe({"hex": hex_, "flight": "ASA97", "t": "B738", "alt_baro": 6000, "track": 90}),
                   trail=tuple(trail), eta_s=eta_s)


def plane_at(e_mi, n_mi):
    return MapPlane(row(), (e_mi * NM_PER_MI, n_mi * NM_PER_MI), (), (0, 0, 0))


def test_zoom_stays_close_when_everything_is_near():
    assert _zoom([plane_at(1, 1), plane_at(-3, 2)]) == MAP_STEPS_MI[0]


def test_zoom_steps_out_for_a_farther_plane_and_caps():
    assert _zoom([plane_at(0, 0), plane_at(6, 0)]) == 8
    assert _zoom([plane_at(0, 0), plane_at(0, -40)]) == MAP_STEPS_MI[-1]  # pinned to the edge beyond this


def test_others_colors_up_next_in_order_and_skips_a_stale_just_now():
    up = [row(f"a0000{i}", trail=[(i, 5.0), (i, 4.0)], eta_s=60 * i) for i in range(1, 4)]
    stale = row("b00001")  # no trail: it's long gone, so it isn't drawn
    planes = _others(up, [stale])
    assert [p.color for p in planes] == list(reversed(UP_NEXT_COLORS))  # soonest drawn last, on top
    fresh = row("b00002", trail=[(0.0, -1.0), (0.0, -2.0)])
    assert _others(up, [fresh])[0].color == JUST_NOW_COLORS[0]


def test_heading_follows_the_path_not_the_old_track():
    p = MapPlane(row(), (0.0, -2.0), ((0.0, -1.0), (0.0, -2.0)), (0, 0, 0))  # flying south
    assert round(_heading(p)) == 180
    assert _heading(replace(p, trail=())) == 90


def test_dashboard_map_setting_overrides_every_profile():
    import pytest

    from ticker.render import load_profiles

    assert {p.map_planes for p in load_profiles().values()} == {"all"}
    assert {p.map_planes for p in load_profiles(map_planes="one").values()} == {"one"}
    with pytest.raises(ValueError):
        load_profiles(map_planes="some")


def test_just_now_grows_into_empty_up_next_slots():
    from ticker.dashboard import just_now_rows

    assert [just_now_rows(n) for n in (3, 2, 1, 0, 5)] == [1, 2, 3, 3, 1]
