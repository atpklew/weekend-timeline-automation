from __future__ import annotations

from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from openpyxl import load_workbook

from weekend_timeline.artifacts import LocalArtifactStore
from weekend_timeline.config import load_settings
from weekend_timeline.database import Database
from weekend_timeline.models import ChangeRecord, ReleaseRecord
from weekend_timeline.readiness import ReadinessEvaluator
from weekend_timeline.service import WorkflowService
from weekend_timeline.utils import excel_safe
from weekend_timeline.validator import TimelineValidator
from weekend_timeline.workbook import WorkbookWriter


def _policy(mode: str = "strict") -> dict:
    return {
        "timezone": "America/New_York",
        "freeze_weekday": 2,
        "freeze_hour": 14,
        "freeze_minute": 0,
        "required_fields": [
            "implementation_plan",
            "backout_plan",
            "assignment_group",
            "planned_start",
            "planned_end",
            "dependencies",
            "approval",
        ],
        "approved_values": ["approved"],
        "emergency_values": ["emergency"],
        "historical_enforcement": mode,
    }


def _release(**overrides) -> ReleaseRecord:
    values = dict(
        number="RLSE0012658",
        sys_id="release1",
        cycle_type="On-cycle",
        state="Confirmed",
        planned_start="2026-09-12 17:30:00",
        planned_end="2026-09-13 00:30:00",
        expected_change_count=1,
        raw={},
        sys_updated_on="2026-09-09 12:00:00",
        sys_mod_count="1",
    )
    values.update(overrides)
    return ReleaseRecord(**values)


def _change(**overrides) -> ChangeRecord:
    values = dict(
        number="CHG0045706",
        sys_id="change1",
        short_description="Production database change",
        target_ci="Rules",
        state="Pending Release",
        change_type="Normal",
        subtype="DB",
        assignment_group="Ensono",
        planned_start="2026-09-12 20:00:00",
        planned_end="2026-09-12 20:10:00",
        implementation_plan="Run the approved job",
        backout_plan="Restore the prior state",
        test_plan="Validate results",
        dependencies="DBAPC backup",
        approval="Approved",
        emergency_justification="",
        director_approval="",
        rm_approval="",
        tier1_confirmation="",
        risk_impact="Low",
        sys_updated_on="2026-09-09 15:00:00",
        sys_mod_count="2",
        raw={},
    )
    values.update(overrides)
    return ChangeRecord(**values)


def test_freeze_without_historical_evidence_is_advisory():
    result = ReadinessEvaluator(_policy()).evaluate(
        _change(),
        _release(),
        now=datetime(2026, 9, 9, 15, 30, tzinfo=ZoneInfo("America/New_York")),
    )
    assert result.status == "attention"
    assert result.eligible
    assert result.advisory_only
    assert "HISTORICAL_FREEZE_EVIDENCE_UNAVAILABLE" in result.reason_codes


def test_explicit_readiness_before_freeze_is_accepted():
    result = ReadinessEvaluator(_policy()).evaluate(
        _change(readiness_completed_at="2026-09-09 13:45:00"),
        _release(),
        now=datetime(2026, 9, 9, 15, 30, tzinfo=ZoneInfo("America/New_York")),
    )
    assert result.status == "ready"
    assert result.eligible
    assert result.historical_evidence.startswith("explicit_readiness_completed_at_before_freeze")


def test_explicit_readiness_after_freeze_is_attention_only():
    result = ReadinessEvaluator(_policy()).evaluate(
        _change(readiness_completed_at="2026-09-09 14:05:00"),
        _release(),
        now=datetime(2026, 9, 9, 15, 30, tzinfo=ZoneInfo("America/New_York")),
    )
    assert result.status == "attention"
    assert result.eligible
    assert "READINESS_COMPLETED_AFTER_FREEZE" in result.reason_codes


def test_formula_injection_with_leading_whitespace_is_escaped():
    for value in ("  =HYPERLINK(\"x\")", "\t+SUM(1,2)", "\n@cmd", "\r-1+1"):
        assert excel_safe(value).startswith("'")


def test_artifact_signature_detects_metadata_tampering(project_copy: Path):
    settings = load_settings(project_copy)
    db = Database(settings.database_path)
    db.create_run(
        run_id="run-sign",
        release_number="RLSE0012658",
        release_sys_id="release1",
        weekend_date="2026-09-12",
        profile_name="standard_outage",
        output_mode="final",
        release_json=_release().to_dict(),
        created_by="Tester",
    )
    db.update_run("run-sign", draft_revision=3)
    source = project_copy / "sample.xlsx"
    source.write_bytes(b"sample workbook")
    store = LocalArtifactStore(settings, db)
    artifact = store.register(
        source_path=source,
        run=db.get_run("run-sign"),
        artifact_type="weekend_timeline",
        artifact_status="final",
        revision=1,
        actor="Tester",
    )
    assert artifact["source_draft_revision"] == 3
    assert artifact["integrity_signature"]
    tampered = dict(artifact)
    tampered["revision_number"] = 99
    with pytest.raises(RuntimeError, match="signature"):
        store.resolve(tampered)


def test_release_revalidation_detects_release_and_scope_change(project_copy: Path, monkeypatch):
    settings = load_settings(project_copy)
    service = WorkflowService(settings)
    service.db.create_run(
        run_id="run-release",
        release_number="RLSE0012658",
        release_sys_id="release1",
        weekend_date="2026-09-12",
        profile_name="standard_outage",
        output_mode="final",
        release_json=_release().to_dict(),
        created_by="Tester",
    )
    item = {
        "change": _change().to_dict(),
        "readiness": {"status": "ready", "eligible": True},
        "mapping": {"anchor": "PROD_DB_CHANGE", "representation": "individual"},
        "included": True,
        "reviewer_status": "pending",
    }
    service.db.replace_changes("run-release", [item])

    class FakeClient:
        def __init__(self, _settings):
            pass

        def inspect_release(self, _number):
            return (
                _release(planned_end="2026-09-13 01:00:00", sys_updated_on="2026-09-09 16:00:00", sys_mod_count="2"),
                [_change(), _change(number="CHG0045707", sys_id="change2")],
            )

    monkeypatch.setattr("weekend_timeline.service.ServiceNowClient", FakeClient)
    findings = service._release_revalidation(service.db.get_run("run-release"))
    codes = {finding["code"] for finding in findings}
    assert "RELEASE_RECORD_CHANGED" in codes
    assert "RELEASE_SCOPE_CHANGED" in codes


def test_source_coverage_distinguishes_profile_and_verified_rows(tmp_path: Path):
    path = tmp_path / "coverage.xlsx"
    rows = [
        {
            "row_id": 1, "start": "5:30 PM", "finish": "5:30 PM", "duration_minutes": 0,
            "task_name": "Static", "group": "", "predecessors": "", "notes": "",
            "anchor": "STATIC", "row_key": "PROFILE_STATIC", "row_style": "static",
            "source_type": "profile", "source_refs": [], "section": "",
        },
        {
            "row_id": 2, "start": "8:00 PM", "finish": "8:10 PM", "duration_minutes": 10,
            "task_name": "DB change", "group": "Team", "predecessors": "1", "notes": "",
            "anchor": "PROD_DB_CHANGE_1", "row_key": "PROFILE_DB1", "row_style": "dynamic",
            "source_type": "change", "source_refs": ["CHG0045706"], "section": "",
        },
    ]
    source_change = _change()
    source_change.raw = {"number": source_change.number, "sys_id": source_change.sys_id}
    change_items = [{
        "change": source_change.to_dict(),
        "readiness": {"status": "ready", "eligible": True, "missing_fields": [], "explanation": "Ready"},
        "mapping": {"anchor": "PROD_DB_CHANGE", "representation": "individual"},
        "included": True,
        "reviewer_status": "pending",
    }]
    mappings = [{
        "changeNumber": "CHG0045706", "targetCI": "Rules", "suggestedAnchor": "PROD_DB_CHANGE",
        "representation": "individual", "targetRow": "PROFILE_DB1", "reason": "DB work",
    }]
    WorkbookWriter().write(
        path,
        rows=rows,
        release=_release().to_dict(),
        summary={"expected_change_count": 1, "returned_change_count": 1, "included": 1, "final_row_count": 2},
        change_items=change_items,
        issues=[],
        mappings=mappings,
        run_summary={"sourceMode": "release", "weekendDate": "2026-09-12", "profileName": "standard_outage", "draftRevision": 1},
        artifact_label="FINAL",
    )
    book = load_workbook(path, data_only=True)
    sheet = book["Source Coverage"]
    values = list(sheet.values)
    header = values[2]
    verified_index = header.index("Live source verified")
    status_index = header.index("Verification status")
    assert values[3][verified_index] == "Profile row"
    assert values[4][verified_index] == "Yes"
    assert values[4][status_index] == "Verified"


def test_release_count_missing_is_information_for_release_context():
    issues = TimelineValidator().validate(
        rows=[],
        change_items=[],
        summary={"expected_change_count": None, "returned_change_count": 0, "count_reconciled": True, "release_context": True},
    )
    issue = next(item for item in issues if item["code"] == "RELEASE_COUNT_NOT_PROVIDED")
    assert issue["severity"] == "information"


def test_history_frontend_contains_no_inline_onclick():
    app_js = (Path(__file__).resolve().parents[1] / "static" / "app.js").read_text(encoding="utf-8")
    assert 'onclick="' not in app_js


def test_active_pdf_upload_is_rejected(tmp_path: Path):
    from fastapi import HTTPException
    from weekend_timeline.api import _validate_uploaded_file
    path = tmp_path / "active.pdf"
    path.write_bytes(b"%PDF-1.7\n1 0 obj << /OpenAction 2 0 R /JavaScript true >>")
    with pytest.raises(HTTPException):
        _validate_uploaded_file(path, ".pdf")


def test_review_and_correction_use_source_draft_revision(project_copy: Path):
    settings = load_settings(project_copy)
    service = WorkflowService(settings)
    release = _release().to_dict()
    service.db.create_run(
        run_id="run-lineage",
        release_number=release["number"],
        release_sys_id=release["sys_id"],
        weekend_date="2026-09-12",
        profile_name="standard_outage",
        output_mode="final",
        release_json=release,
        created_by="Tester",
    )
    row = {
        "row_id": 1, "start": "5:30 PM", "finish": "5:30 PM", "duration_minutes": 0,
        "task_name": "SATURDAY WINDOW", "group": "", "predecessors": "", "notes": "",
        "anchor": "SATURDAY_WINDOW", "row_key": "PROFILE_SATURDAY_WINDOW", "row_style": "static",
        "source_type": "profile", "source_refs": [], "section": "",
    }
    issue = {
        "issue_id": "issue-lineage", "severity": "information", "category": "validation",
        "code": "VALIDATION_COMPLETE", "title": "Complete", "description": "Complete",
        "recommended_action": "None", "blocking": False, "status": "open",
    }
    service.db.save_revision("run-lineage", 3, [row], [issue])
    service.db.update_run("run-lineage", draft_revision=3, summary_json='{}')
    source = project_copy / "lineage.xlsx"
    source.write_bytes(b"lineage")
    artifact = service.artifacts.register(
        source_path=source,
        run=service.db.get_run("run-lineage"),
        artifact_type="weekend_timeline",
        artifact_status="final",
        revision=1,
        actor="Tester",
    )
    record = service.review_record(artifact["artifact_id"])
    assert record["sourceDraftRevision"] == 3
    assert record["issues"][0]["issue_id"] == "issue-lineage"
    correction = service.create_correction(artifact["artifact_id"], actor="Tester")
    assert correction["timelineRows"][0]["row_key"] == "PROFILE_SATURDAY_WINDOW"
