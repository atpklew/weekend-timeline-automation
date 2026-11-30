from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from weekend_timeline.api import create_app
from weekend_timeline.config import load_settings
from weekend_timeline.freeze import parse_servicenow_datetime
from weekend_timeline.models import ReleaseRecord
from weekend_timeline.servicenow import ServiceNowClient


def test_release_machine_dates_prefer_raw_values(project_copy: Path):
    client = ServiceNowClient(load_settings(project_copy))
    row = {
        "sys_id": "release-id",
        "number": "RLSE0012710",
        "type": "On-cycle",
        "planned_start_date": "10/10/2026 05:30:00 PM EDT",
        "planned_end_date": "10/11/2026 12:30:00 AM EDT",
        "__raw_values": {
            "planned_start_date": "2026-10-10 21:30:00",
            "planned_end_date": "2026-10-11 04:30:00",
        },
    }
    release = client._release_from_row(row)
    assert release.planned_start == "2026-10-10T17:30:00-04:00"
    assert release.planned_end == "2026-10-11T00:30:00-04:00"


def test_parse_servicenow_datetime_accepts_12_hour_display_values():
    parsed = parse_servicenow_datetime("10/10/2026 05:30:00 PM EDT")
    assert parsed.year == 2026
    assert parsed.month == 10
    assert parsed.day == 10
    assert parsed.hour == 17
    assert parsed.minute == 30


def test_release_inspect_reports_unreadable_planned_start(project_copy: Path, mutation_headers, monkeypatch):
    release = ReleaseRecord(
        number="RLSE0012710",
        sys_id="release-id",
        cycle_type="On-cycle",
        state="Confirmed",
        planned_start="",
        planned_end="",
        expected_change_count=9,
        raw={},
    )
    monkeypatch.setattr(ServiceNowClient, "inspect_release", lambda self, number: (release, []))
    client = TestClient(create_app(project_copy))
    response = client.post(
        "/api/releases/inspect",
        headers=mutation_headers,
        json={"release_number": "RLSE0012710"},
    )
    assert response.status_code == 422
    payload = response.json()["error"]
    assert payload["code"] == "RELEASE_PLANNED_START_UNREADABLE"
    assert "planned start date is not readable" in payload["message"]
    assert payload["requestId"]


def test_release_inspect_reports_invalid_planned_start(project_copy: Path, mutation_headers, monkeypatch):
    release = ReleaseRecord(
        number="RLSE0012710",
        sys_id="release-id",
        cycle_type="On-cycle",
        state="Confirmed",
        planned_start="Saturday evening",
        planned_end="",
        expected_change_count=9,
        raw={},
    )
    monkeypatch.setattr(ServiceNowClient, "inspect_release", lambda self, number: (release, []))
    client = TestClient(create_app(project_copy))
    response = client.post(
        "/api/releases/inspect",
        headers=mutation_headers,
        json={"release_number": "RLSE0012710"},
    )
    assert response.status_code == 422
    payload = response.json()["error"]
    assert payload["code"] == "RELEASE_PLANNED_START_INVALID"
    assert "DIAGNOSE_RLSE_V40_5.bat" in payload["message"]
    assert payload["requestId"]
