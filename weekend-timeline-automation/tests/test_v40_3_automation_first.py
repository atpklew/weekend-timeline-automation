from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from weekend_timeline.builder import TimelineBuilder
from weekend_timeline.config import load_settings
from weekend_timeline.mapping import suggest_timeline_mapping
from weekend_timeline.models import ChangeRecord, ReleaseRecord
from weekend_timeline.readiness import ReadinessEvaluator
from weekend_timeline.service import WorkflowService
from weekend_timeline.summary import build_inclusion_summary


def release() -> ReleaseRecord:
    return ReleaseRecord(
        number="RLSE0012710",
        sys_id="release-1",
        cycle_type="On-cycle",
        state="Confirmed",
        planned_start="2026-10-10 17:30:00",
        planned_end="2026-10-11 00:30:00",
        expected_change_count=1,
        raw={"source_mode": "release", "release_context": True},
        sys_updated_on="2026-10-07 12:00:00",
        sys_mod_count="1",
    )


def change(**overrides) -> ChangeRecord:
    values = dict(
        number="CHG0045811",
        sys_id="change-1",
        short_description="Scheduled maintenance on shared network platform",
        target_ci="Information",
        state="Pending Release",
        change_type="Normal",
        subtype="Infrastructure",
        assignment_group="Release Management",
        planned_start="2026-10-10 19:00:00",
        planned_end="2026-10-10 19:30:00",
        implementation_plan="",
        backout_plan="Restore prior configuration",
        test_plan="Validate service",
        dependencies="",
        approval="",
        emergency_justification="",
        director_approval="",
        rm_approval="",
        tier1_confirmation="",
        risk_impact="Low",
        sys_updated_on="2026-10-07 15:00:00",
        sys_mod_count="1",
        raw={},
    )
    values.update(overrides)
    return ChangeRecord(**values)


def policy() -> dict:
    return {
        "timezone": "America/New_York",
        "freeze_weekday": 2,
        "freeze_hour": 14,
        "freeze_minute": 0,
        "required_fields": [
            "implementation_plan", "backout_plan", "assignment_group",
            "planned_start", "planned_end", "dependencies", "approval",
        ],
        "approved_values": ["approved"],
        "emergency_values": ["emergency"],
        "historical_enforcement": "advisory",
    }


def test_release_membership_keeps_incomplete_change_in_working_draft():
    result = ReadinessEvaluator(policy()).evaluate(
        change(),
        release(),
        now=datetime(2026, 10, 7, 15, 30, tzinfo=ZoneInfo("America/New_York")),
    )
    assert result.eligible is True
    assert result.release_member is True
    assert result.advisory_only is True
    assert result.status == "attention"
    assert {"implementation_plan", "dependencies", "approval"}.issubset(result.missing_fields)


def test_unknown_change_gets_provisional_row_instead_of_exclusion():
    candidate = change(short_description="Unmapped specialized production maintenance")
    mapping = suggest_timeline_mapping(candidate)
    assert mapping["anchor"] == "GENERAL_RELEASE_CHANGE"
    assert mapping["review_required"] is True

    item = {
        "change": candidate.to_dict(),
        "readiness": ReadinessEvaluator(policy()).evaluate(candidate, release()).to_dict(),
        "mapping": mapping,
        "included": True,
        "reviewer_status": "pending",
    }
    rows, mappings = TimelineBuilder().build(
        profile_name="ipl_architect_mode2_mode1",
        weekend_date="2026-10-10",
        change_items=[item],
    )
    dynamic = next(row for row in rows if row["source_refs"] == [candidate.number])
    assert dynamic["row_style"] == "dynamic_review"
    assert dynamic["row_key"] == "CHANGE_CHG0045811"
    assert mappings[0]["reviewRequired"] is True


def test_summary_counts_automation_and_never_blocks_release_member():
    auto = change(number="CHG1", sys_id="1", short_description="DB2P change after DBAPC", subtype="DB")
    ambiguous = change(number="CHG2", sys_id="2", short_description="Specialized production task")
    items = []
    for candidate in (auto, ambiguous):
        items.append({
            "change": candidate.to_dict(),
            "readiness": ReadinessEvaluator(policy()).evaluate(candidate, release()).to_dict(),
            "mapping": suggest_timeline_mapping(candidate),
            "included": True,
            "reviewer_status": "pending",
        })
    summary = build_inclusion_summary(
        release_number="RLSE0012710",
        expected_count=2,
        changes=items,
        profile_row_count=64,
    )
    assert summary.included == 2
    assert summary.blocked == 0
    assert summary.auto_placed == 1
    assert summary.needs_review == 1
    assert summary.manually_excluded == 0


def test_refresh_updates_same_run_and_preserves_manual_override(project_copy, monkeypatch):
    settings = load_settings(project_copy)
    service = WorkflowService(settings)
    rel = release()
    original = change(short_description="Initial specialized task")
    item = {
        "change": original.to_dict(),
        "readiness": ReadinessEvaluator(policy()).evaluate(original, rel).to_dict(),
        "mapping": {
            **suggest_timeline_mapping(original),
            "anchor": "MESSAGING_WORK",
            "representation": "individual",
            "reviewer_locked": True,
            "review_required": False,
            "automation_status": "manually_adjusted",
        },
        "included": True,
        "reviewer_status": "map_existing",
        "reviewer_comment": "Joann confirmed messaging placement",
        "reviewed_by": "Joann",
        "reviewed_at": "2026-10-07T13:00:00-04:00",
    }
    service.db.create_run(
        run_id="run-refresh",
        release_number=rel.number,
        release_sys_id=rel.sys_id,
        weekend_date="2026-10-10",
        profile_name="ipl_architect_mode2_mode1",
        output_mode="final",
        release_json=rel.to_dict(),
        created_by="Tester",
    )
    service.db.replace_changes("run-refresh", [item])
    service._auto_build_initial_draft("run-refresh", actor="Tester")
    original_revision = service.db.get_run("run-refresh")["draft_revision"]

    updated = change(short_description="Updated specialized task", sys_mod_count="2", sys_updated_on="2026-10-07 16:00:00")

    class FakeClient:
        def __init__(self, _settings):
            self.audit = []

        def inspect_release(self, _number):
            return rel, [updated]

    monkeypatch.setattr("weekend_timeline.service.ServiceNowClient", FakeClient)
    payload = service.refresh_run("run-refresh", actor="Tester")
    refreshed = next(row for row in payload["run"]["changes"] if row["change_number"] == updated.number)
    assert payload["diff"]["updated"] == [updated.number]
    assert refreshed["mapping"]["anchor"] == "MESSAGING_WORK"
    assert refreshed["mapping"]["reviewer_locked"] is True
    assert refreshed["mapping"]["manual_override_stale"] is True
    assert refreshed["mapping"]["review_required"] is True
    assert payload["run"]["draft_revision"] > original_revision
