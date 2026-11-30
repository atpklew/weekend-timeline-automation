from weekend_timeline.profiles import get_profile


def test_ipl_profile_has_expected_visible_rows_and_ids():
    rows = get_profile("ipl_architect_mode2_mode1", "2025-09-06")
    assert len(rows) == 64
    assert max(row.row_id for row in rows) == 68
    assert len({row.row_id for row in rows}) == 64
    assert len({row.row_key for row in rows}) == 64
    assert {43,44,45,46}.isdisjoint({row.row_id for row in rows})


def test_no_outage_profile_is_intentionally_small():
    rows = get_profile("no_outage", "2026-12-26")
    assert len(rows) == 4
    assert all(row.duration_minutes >= 0 for row in rows)
