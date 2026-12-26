from ticker.predict import ArrivalModel, UpNext

STATION = (46.00, -120.00)  # arbitrary; positions below are offsets from it
LAT, LON = STATION


def snap(now, *aircraft):
    return {"now": now, "aircraft": list(aircraft)}


def plane(hex_, lat, lon, track, gs=180, alt=4000, rate=0):
    return {"hex": hex_, "lat": lat, "lon": lon, "track": track, "gs": gs, "alt_baro": alt,
            "baro_rate": rate}


def test_straight_line_eta_for_a_plane_heading_at_us():
    m = ArrivalModel(*STATION)  # untrained: falls back to straight lines
    # 0.1 deg north (6 nm), heading south at 180 kt (3 nm/min); the zone edge is 2.7 nm out.
    [u] = m.upcoming(snap(0, plane("abc", LAT + 0.10, LON, 180)))
    assert u.how == "straight" and 60 < u.eta_s < 75


def test_heading_away_is_not_up_next():
    m = ArrivalModel(*STATION)
    assert m.upcoming(snap(0, plane("abc", LAT + 0.10, LON, 0))) == []


def test_pattern_learns_a_dogleg_that_straight_lines_miss():
    # Training: planes fly north east of the station, then turn west and south over it.
    snaps = []
    for k in range(6):
        t0, h = k * 1000, f"p{k}"
        for i in range(30):  # northbound leg, 10 s apart
            snaps.append(snap(t0 + i * 10, plane(h, LAT + 0.02 + i * 0.004, LON + 0.08, 0)))
        for i in range(30):  # southbound back over the station
            snaps.append(snap(t0 + 300 + i * 10, plane(h, LAT + 0.10 - i * 0.004, LON, 180)))
    m = ArrivalModel(*STATION).train(sorted(snaps, key=lambda s: s["now"]))
    northbound = plane("new", LAT + 0.06, LON + 0.08, 0)
    assert m.upcoming(snap(0, northbound))[0].how == "pattern"


def test_up_next_survives_a_missing_snapshot_and_counts_down():
    m = ArrivalModel(*STATION)
    un = UpNext(m)
    a = plane("abc", LAT + 0.10, LON, 180)
    un.update(snap(0, a))
    [first] = un.update(snap(5, {**a, "lat": LAT + 0.0975}))
    gone = un.update(snap(10, {**a, "track": 90}))  # one odd snapshot: still listed
    assert [u.hex for u in gone] == ["abc"] and gone[0].eta_s < first.eta_s


def test_a_repeated_position_counts_once():
    # Heatmap replay repeats a position (seen_pos growing) until a newer one arrives.
    # One sighting that never came overhead must not make its cell "known", or
    # it would hide the straight-line prediction there.
    a = plane("abc", LAT + 0.10, LON, 180)
    snaps = [snap(t, {**a, "seen_pos": t}) for t in (0, 15, 30, 45)]
    snaps.append(snap(2000, plane("zzz", LAT + 1, LON + 1, 0)))  # the data runs on past the horizon
    m = ArrivalModel(*STATION).train(snaps)
    assert sum(n for n, _, _ in m.cells.values()) == 1
    [u] = m.upcoming(snap(0, plane("new", LAT + 0.10, LON, 180)))
    assert u.how == "straight"


def test_no_negatives_from_the_end_of_the_data():
    # A plane still inbound when the recording stops: we don't know it missed.
    m = ArrivalModel(*STATION).train([snap(t, plane("abc", LAT + 0.10, LON + 0.2, 180)) for t in (0, 15)])
    assert m.cells == {}
