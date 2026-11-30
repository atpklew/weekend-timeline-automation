from __future__ import annotations

from dataclasses import replace
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from fastapi.testclient import TestClient

from weekend_timeline.api import create_app
from weekend_timeline.config import load_settings
from weekend_timeline.models import ChangeRecord, RecentReleaseInspection, ReleaseRecord
from weekend_timeline.servicenow import ServiceNowClient


class FakeResponse:
    def __init__(self, status_code: int, rows=None, text: str = ""):
        self.status_code = status_code
        self._rows = rows or []
        self.text = text

    def json(self):
        return {"result": self._rows}


def release_row(number: str, start: str, description: str, cycle: str = ""):
    return {
        "sys_id": number.lower().replace("rlse", "") * 2,
        "number": number,
        "type": cycle,
        "state": "Scheduled",
        "planned_start_date": start,
        "planned_end_date": start[:10] + " 23:59:00",
        "short_description": description,
    }


def change_record() -> ChangeRecord:
    return ChangeRecord(
        number="CHG0045706",
        sys_id="c" * 32,
        short_description="DB change in PROD after DBAPC backup",
        target_ci="Rules",
        state="Pending Release",
        change_type="Normal",
        subtype="DB",
        assignment_group="Ensono Mainframe DB2 Logical",
        planned_start="2025-09-06 20:00:00",
        planned_end="2025-09-06 20:10:00",
        implementation_plan="Run DB2P change after DBAPC backup.",
        backout_plan="Restore prior DB2 definition.",
        test_plan="Validate DB2P application queries.",
        dependencies="DBAPC@@1 backup complete",
        approval="Approved",
        emergency_justification="",
        director_approval="",
        rm_approval="",
        tier1_confirmation="",
        risk_impact="Low risk",
        sys_updated_on="2025-09-03 13:25:00",
        sys_mod_count="1",
        raw={"source_table": "change_request"},
    )


def inspection() -> RecentReleaseInspection:
    return RecentReleaseInspection(
        window_start="2025-08-25T00:00:00-04:00",
        window_label="Releases on and after last week",
        start_field="planned_start_date",
        encoded_query="planned_start_dateRELATIVEGE@week@ago@1^numberSTARTSWITHRLSE^ORDERBYplanned_start_date",
        cycle_filter="on_cycle",
        releases=[ReleaseRecord(
            number="RLSE0012251",
            sys_id="r" * 32,
            cycle_type="On-cycle",
            state="Scheduled",
            planned_start="2025-09-06 17:30:00",
            planned_end="2025-09-07 00:30:00",
            expected_change_count=1,
            raw={"short_description": "On-Cycle Release for 2025-09-06"},
        )],
    )


def test_direct_recent_release_query_matches_last_week_semantics(project_copy: Path):
    settings = replace(load_settings(project_copy), snow_api_key="x" * 90)
    client = ServiceNowClient(settings)
    queries = []

    def fake_get(url, **kwargs):
        query = kwargs["params"]["sysparm_query"]
        queries.append(query)
        if "ORDERBYDESCsys_updated_on" in query:
            return FakeResponse(200, [release_row("RLSE0012251", "2025-09-06 17:30:00", "On-Cycle Release for 2025-09-06")])
        return FakeResponse(200, [
            release_row("RLSE0012251", "2025-09-06 17:30:00", "On-Cycle Release for 2025-09-06"),
            release_row("RLSE0012252", "2025-09-08 08:00:00", "Off-Cycle Release for 2025-09-08"),
        ])

    client.session.get = fake_get
    result = client.list_recent_releases(
        cycle="on_cycle",
        now=datetime(2025, 9, 10, 10, 0, tzinfo=ZoneInfo("America/New_York")),
    )
    assert result.window_start.startswith("2025-09-01")
    assert "planned_start_dateRELATIVEGE@week@ago@1" in result.encoded_query
    assert result.releases[0].number == "RLSE0012251"
    assert result.releases[0].cycle_type == "On-cycle"
    assert len(result.releases) == 1
    assert any("RELATIVEGE@week@ago@1" in query for query in queries)


def test_recent_release_api(monkeypatch, project_copy: Path):
    monkeypatch.setattr(ServiceNowClient, "list_recent_releases", lambda self, **kwargs: inspection())
    client = TestClient(create_app(project_copy))
    response = client.get("/api/releases/recent?cycle=on_cycle")
    assert response.status_code == 200
    payload = response.json()
    assert payload["sourceMode"] == "recent_releases"
    assert payload["count"] == 1
    assert payload["releases"][0]["number"] == "RLSE0012251"


def test_recent_release_inspection_loads_related_changes(monkeypatch, project_copy: Path, mutation_headers):
    recent = inspection()
    release = recent.releases[0]
    monkeypatch.setattr(ServiceNowClient, "list_recent_releases", lambda self, **kwargs: recent)
    monkeypatch.setattr(ServiceNowClient, "inspect_release", lambda self, number: (release, [change_record()]))
    client = TestClient(create_app(project_copy))
    response = client.post("/api/releases/recent/inspect", json={"release_number": release.number}, headers=mutation_headers)
    assert response.status_code == 200
    payload = response.json()
    assert payload["release"]["number"] == release.number
    assert payload["changeCount"] == 1
    assert payload["changes"][0]["number"] == "CHG0045706"


def test_recent_release_can_create_run(monkeypatch, project_copy: Path, mutation_headers):
    recent = inspection()
    release = recent.releases[0]
    monkeypatch.setattr(ServiceNowClient, "list_recent_releases", lambda self, **kwargs: recent)
    monkeypatch.setattr(ServiceNowClient, "inspect_release", lambda self, number: (release, [change_record()]))
    client = TestClient(create_app(project_copy))
    response = client.post("/api/runs", json={
        "source_mode": "recent_releases",
        "release_number": release.number,
        "profile_name": "ipl_architect_mode2_mode1",
        "output_mode": "final",
    }, headers=mutation_headers)
    assert response.status_code == 200
    payload = response.json()
    assert payload["release_number"] == release.number
    assert payload["release"]["raw"]["source_mode"] == "recent_releases"
    assert payload["release"]["raw"]["selection_method"] == "direct_rm_release_date_window"
