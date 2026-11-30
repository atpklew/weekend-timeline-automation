from datetime import datetime
from zoneinfo import ZoneInfo

from weekend_timeline.freeze import compute_freeze_deadline, weekend_date_from_release


def test_freeze_is_wednesday_2pm_before_saturday():
    freeze = compute_freeze_deadline("2026-09-12 17:30:00")
    assert freeze.weekday() == 2
    assert freeze.hour == 14
    assert freeze.date().isoformat() == "2026-09-09"


def test_release_date_drives_weekend_date():
    assert weekend_date_from_release("2026-09-12 17:30:00") == "2026-09-12"


def test_wednesday_release_uses_prior_wednesday():
    freeze = compute_freeze_deadline("2026-09-09 17:30:00")
    assert freeze.date().isoformat() == "2026-09-02"
