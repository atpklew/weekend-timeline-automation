from __future__ import annotations

import pytest

from weekend_timeline.config import load_settings
from weekend_timeline.freeze import parse_servicenow_datetime, weekend_date_from_release
from weekend_timeline.servicenow import ServiceNowClient
from weekend_timeline.validator import TimelineValidator


def test_database_utc_values_convert_once_before_release_date_calculation(project_copy):
    client = ServiceNowClient(load_settings(project_copy))
    release = client._release_from_row({
        "number": "RLSE0012710", "sys_id": "release-1", "type": "On-cycle",
        "planned_start_date": "10/10/2026 05:30:00 PM EDT",
        "__raw_values": {"planned_start_date": "2026-10-10 21:30:00"},
    })
    assert release.planned_start == "2026-10-10T17:30:00-04:00"
    assert release.raw["__raw_values"]["planned_start_date"] == "2026-10-10 21:30:00"
    assert weekend_date_from_release(release.planned_start) == "2026-10-10"
    assert client._machine_datetime({"__raw_values": {"start": release.planned_start}}, ["start"]) == release.planned_start
    assert client._machine_datetime({"__raw_values": {"start": "2026-10-11 02:00:00"}}, ["start"]) == "2026-10-10T22:00:00-04:00"


@pytest.mark.parametrize("source,expected", [
    ("2026-10-10 21:30:00 UTC", "2026-10-10T17:30:00-04:00"),
    ("2026-10-10 21:30:00Z", "2026-10-10T17:30:00-04:00"),
    ("10/10/2026 05:30 PM EDT", "2026-10-10T17:30:00-04:00"),
    ("2026-11-01 01:30:00 EDT", "2026-11-01T01:30:00-04:00"),
    ("2026-11-01 01:30:00 EST", "2026-11-01T01:30:00-05:00"),
    ("2026-12-12 22:30:00 UTC", "2026-12-12T17:30:00-05:00"),
])
def test_explicit_timezone_labels_and_dst_are_preserved(source, expected):
    assert parse_servicenow_datetime(source).isoformat() == expected


def test_local_intake_times_remain_local_and_change_raw_times_are_utc(project_copy):
    client = ServiceNowClient(load_settings(project_copy))
    assert parse_servicenow_datetime("2026-10-10 17:30:00").hour == 17
    change = client._change_from_row({
        "number": "CHG1", "sys_id": "chg-1", "start_date": "5:30 PM",
        "__raw_values": {"start_date": "2026-10-10 21:30:00"},
    })
    assert change.planned_start == "2026-10-10T17:30:00-04:00"


def test_missing_count_and_source_attention_need_no_acknowledgment():
    issues = TimelineValidator().validate(rows=[], change_items=[], summary={"expected_change_count": None})
    assert all(issue["severity"] == "information" for issue in issues)


def test_reference_only_is_explicit_accounting_not_silent_loss():
    item = {"change": {"number": "CHG1"}, "included": True, "mapping": {"anchor": "REFERENCE_ONLY", "representation": "reference_only"}}
    validator = TimelineValidator()
    summary = {"expected_change_count": 1, "returned_change_count": 1, "count_reconciled": True}
    assert not any(issue["blocking"] for issue in validator.validate(rows=[], change_items=[item], summary=summary))
    item["mapping"] = {}
    assert any(issue["code"] == "INCLUDED_CHANGE_NOT_REPRESENTED" for issue in validator.validate(rows=[], change_items=[item], summary=summary))
