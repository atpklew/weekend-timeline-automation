from __future__ import annotations

from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from weekend_timeline.api import create_app
from weekend_timeline.config import load_settings
from weekend_timeline.models import ChangeRecord, ReleaseRecord
from weekend_timeline.servicenow import QueryAudit, ServiceNowClient
from weekend_timeline.weekly_source import (
    WeekWindow,
    WeeklyPullResult,
    WeeklySourcePuller,
    sunday_friday_window,
    suggest_weekly_mapping,
)


def record(summary: str, *, target: str = "", number: str = "TEST001") -> ChangeRecord:
    return ChangeRecord(
        number=number,
        sys_id=number.lower(),
        short_description=summary,
        target_ci=target,
        state="Closed Complete",
        change_type="Historical weekly candidate",
        subtype="",
        assignment_group="OCC Operational Control Center",
        planned_start="2025-09-02 19:00:00",
        planned_end="",
        implementation_plan="",
        backout_plan="",
        test_plan="",
        dependencies="",
        approval="Historical review",
        emergency_justification="",
        director_approval="",
        rm_approval="",
        tier1_confirmation="",
        risk_impact="",
        sys_updated_on="2025-09-02 12:00:00",
        sys_mod_count="1",
        raw={"source_table": "sc_task", "weekly_source": True},
    )


def test_sunday_friday_window_is_strict():
    window = sunday_friday_window("2025-09-06")
    assert window.intake_start_date == "2025-08-31"
    assert window.intake_end_date == "2025-09-05"
    assert window.include_saturday_late is False

    late = sunday_friday_window("2025-09-06", include_saturday_late=True)
    assert late.intake_end_date == "2025-09-06"

    with pytest.raises(ValueError, match="Saturday"):
        sunday_friday_window("2025-09-05")


def test_weekly_mapping_uses_explainable_rules():
    assert suggest_weekly_mapping(record("DB Change in PROD for DB2P after DBAPC"))["anchor"] == "PROD_DB_CHANGE"
    assert suggest_weekly_mapping(record("Please move M123456 into Prod"))["anchor"] == "PROD_MAINFRAME_COBOL"
    assert suggest_weekly_mapping(record("Please transfer APL.TRAN.TRANLIB to UTST"))["anchor"] == "RTST_MAINFRAME_COBOL"
    assert suggest_weekly_mapping(record("Please run GTST all adds for LATAM"))["anchor"] == "ALL_ADDS"
    assert suggest_weekly_mapping(record("Laptop Support Request - New Hire Onboarding"))["representation"] == "excluded"


class FakeWeeklyClient:
    def __init__(self):
        self.audit = [QueryAudit("fake", "sc_req_item", "", 200, 1, 1)]

    def query_table(self, table, query, *, fields=None, label="query", limit=None):
        if table == "sc_req_item":
            return [{
                "sys_id": "a" * 32,
                "number": "RITM0196889",
                "opened_at": "2025-09-02 15:29:49",
                "sys_created_on": "2025-09-02 15:29:49",
                "short_description": "Special Processing Request for Ana Paula Badain",
                "description": "Please move M123456 into Prod",
                "assignment_group": "OCC Operational Control Center",
                "state": "Closed Complete",
                "sys_updated_on": "2025-09-02 16:00:00",
                "sys_mod_count": "3",
            }]
        if table == "sc_task" and label.startswith("week_child_tasks"):
            return []
        if table == "sc_task":
            return [
                {
                    "sys_id": "b" * 32,
                    "number": "SCTASK0261502",
                    "opened_at": "2025-09-03 13:22:18",
                    "sys_created_on": "2025-09-03 13:22:18",
                    "short_description": "Run PROD DB2P job after DBAPC backup",
                    "description": "APL.PROD.OVERLIB(C3652927)",
                    "assignment_group": "OCC Operational Control Center",
                    "state": "New",
                    "sys_updated_on": "2025-09-03 13:25:00",
                    "sys_mod_count": "1",
                },
                {
                    "sys_id": "c" * 32,
                    "number": "SCTASK0261413",
                    "opened_at": "2025-09-03 04:43:53",
                    "sys_created_on": "2025-09-03 04:43:53",
                    "short_description": "Software Request - Need Github access",
                    "description": "Please provide access",
                    "assignment_group": "Configuration Management",
                    "state": "New",
                    "sys_updated_on": "2025-09-03 05:00:00",
                    "sys_mod_count": "1",
                },
            ]
        if table in {"sc_item_option_mtom", "sys_attachment"}:
            return []
        return []


def test_weekly_puller_builds_synthetic_source(project_copy):
    settings = replace(
        load_settings(project_copy),
        week_pull_fetch_variables=False,
        week_pull_fetch_child_tasks=False,
        week_pull_fetch_attachments=False,
        week_pull_task_query_mode="broad",
    )
    result = WeeklySourcePuller(FakeWeeklyClient(), settings).pull("2025-09-06")
    assert result.release.number == "WEEK-2025-09-06"
    assert result.window.intake_start_date == "2025-08-31"
    assert {row.number for row in result.changes} == {"RITM0196889", "SCTASK0261502"}
    assert any(row["ticket"] == "SCTASK0261413" for row in result.excluded)


def fake_pull_result() -> WeeklyPullResult:
    window = WeekWindow(
        weekend_date="2025-09-06",
        intake_start_date="2025-08-31",
        intake_end_date="2025-09-05",
        intake_start_ts="2025-08-31 00:00:00",
        intake_end_ts="2025-09-05 23:59:59",
        include_saturday_late=False,
    )
    changes = [
        record("Please move M123456 into Prod", number="RITM0196889"),
        record("Run PROD DB2P job after DBAPC backup", number="SCTASK0261502"),
    ]
    release = ReleaseRecord(
        number="WEEK-2025-09-06",
        sys_id="historical-week-2025-09-06",
        cycle_type="Historical Sunday-Friday pull",
        state="DEV historical review",
        planned_start="2025-09-06 17:30:00",
        planned_end="2025-09-07 00:30:00",
        expected_change_count=2,
        raw={"source_mode": "historical_week", "window": window.to_dict()},
    )
    return WeeklyPullResult(release, changes, window, [], 1, 1)


def test_week_inspection_and_run_api(monkeypatch, project_copy, mutation_headers):
    monkeypatch.setattr(ServiceNowClient, "inspect_week", lambda self, weekend_date, include_saturday_late=False: fake_pull_result())
    client = TestClient(create_app(project_copy))

    inspection = client.post("/api/weeks/inspect", json={"weekend_date": "2025-09-06"}, headers=mutation_headers)
    assert inspection.status_code == 200
    assert inspection.json()["intakeWindow"]["intakeStartDate"] == "2025-08-31"
    assert inspection.json()["changeCount"] == 2

    created = client.post(
        "/api/runs",
        json={
            "source_mode": "historical_week",
            "weekend_date": "2025-09-06",
            "profile_name": "ipl_architect_mode2_mode1",
            "output_mode": "final",
        },
        headers=mutation_headers,
    )
    assert created.status_code == 200
    payload = created.json()
    assert payload["release_number"] == "WEEK-2025-09-06"
    assert payload["release"]["raw"]["source_mode"] == "historical_week"
    assert len(payload["changes"]) == 2
    assert any(item["included"] for item in payload["changes"])

    summary = client.get(f"/api/runs/{payload['run_id']}/summary")
    assert summary.status_code == 200
    assert summary.json()["count_reconciled"] is True

    built = client.post(
        f"/api/runs/{payload['run_id']}/build",
        json={"acknowledge_exclusions": False},
        headers=mutation_headers,
    )
    assert built.status_code == 200
    draft = built.json()
    assert len(draft["timelineRows"]) == 64
    assert max(row["row_id"] for row in draft["timelineRows"]) == 68
    refs = {ref for row in draft["timelineRows"] for ref in row.get("source_refs", [])}
    assert "RITM0196889" in refs
    assert "SCTASK0261502" in refs

    monkeypatch.setattr(
        ServiceNowClient,
        "fetch_record_versions",
        lambda self, records: {
            record["sys_id"]: {
                "number": "",
                "sys_updated_on": "2025-09-02 12:00:00",
                "sys_mod_count": "1",
                "source_table": record["source_table"],
            }
            for record in records
        },
    )
    validation = client.post(f"/api/runs/{payload['run_id']}/validate", headers=mutation_headers)
    assert validation.status_code == 200
    assert validation.json()["valid"] is True

    finalized = client.post(f"/api/runs/{payload['run_id']}/finalize", headers=mutation_headers)
    assert finalized.status_code == 200
    assert finalized.json()["artifact_status"] == "final"

    history = client.get("/api/history?status=final")
    assert history.status_code == 200
    assert any(item["release_number"] == "WEEK-2025-09-06" for item in history.json())
