"""Workflow integrity checks using explicitly offline October 10 evidence."""

from copy import deepcopy
from dataclasses import replace
import json

from openpyxl import load_workbook
import pytest

from weekend_timeline.service import WorkflowError

from test_v40_5_oct10 import _create_offline_run, _observed_records


@pytest.mark.parametrize("operation", ["review", "build", "edit"])
def test_finalized_run_requires_corrected_revision_for_mutations(project_copy, monkeypatch, operation):
    service, run, numbers = _create_offline_run(project_copy, monkeypatch)
    service.db.update_run(run["run_id"], status="finalized")
    original_revision = run["draft_revision"]
    original_rows = service.db.get_revision_rows(run["run_id"], original_revision)
    with pytest.raises(WorkflowError) as caught:
        if operation == "review":
            service.review_change(
                run["run_id"], numbers["CHG0045939"], decision="excluded", comment="Exclude source", actor="Reviewer",
            )
        elif operation == "build":
            service.build_draft(run["run_id"], acknowledge_exclusions=True, actor="Reviewer")
        else:
            service.edit_row(
                run["run_id"], original_rows[0]["row_key"], expected_revision=original_revision,
                changes={"notes": "Changed after finalization"}, reason="Correct notes", actor="Reviewer",
            )
    assert caught.value.code == "FINALIZED_RUN"
    unchanged = service.db.get_run(run["run_id"])
    assert unchanged["status"] == "finalized"
    assert unchanged["draft_revision"] == original_revision
    assert service.db.get_revision_rows(run["run_id"], original_revision) == original_rows


def test_row_edit_preserves_many_to_many_and_reference_only_mapping_audit(project_copy, monkeypatch):
    service, run, _ = _create_offline_run(project_copy, monkeypatch)
    folder = service._run_folder(run["run_id"])
    before = json.loads((folder / "change_mapping.json").read_text())
    row = next(row for row in run["timelineRows"] if row["anchor"] == "PROD_DISTRIBUTED_MODE1")
    edited_row_key = row["row_key"]
    result = service.edit_row(
        run["run_id"], row["row_key"], expected_revision=run["draft_revision"],
        changes={"notes": "Reviewer-confirmed operational instructions"},
        reason="Clarify deployment instructions", actor="Reviewer",
    )
    after = json.loads((folder / "change_mapping.json").read_text())
    assert after == before
    assert len(after) == 11
    assert sum(mapping["representation"] == "reference_only" for mapping in after) == 2
    workbook_path = next(folder.glob(f"*_R{result['draft_revision']:02d}.xlsx"))
    workbook = load_workbook(workbook_path)
    assert len(list(workbook["Change Mapping"].values)[3:]) == 11
    edited = next(row for row in result["timelineRows"] if row["row_key"] == edited_row_key)
    assert edited["notes"] == "Reviewer-confirmed operational instructions"


def test_changed_previously_accepted_override_requires_fresh_review(project_copy, monkeypatch):
    service, run, numbers = _create_offline_run(project_copy, monkeypatch)
    target = numbers["CHG0045939"]
    service.review_change(run["run_id"], target, decision="accept", comment="Confirm both deployment phases", actor="Reviewer")
    release, changes, _ = _observed_records()
    changed = next(change for change in changes if change.number == target)
    changed.short_description += " - revised execution scope"
    changed.sys_mod_count = "2"

    class UpdatedObservedClient:
        def __init__(self, _settings):
            self.audit = []

        def inspect_release(self, _number):
            return deepcopy(release), deepcopy(changes)

    monkeypatch.setattr("weekend_timeline.service.ServiceNowClient", UpdatedObservedClient)
    refreshed = service.refresh_run(run["run_id"], actor="Reviewer")["run"]
    item = next(item for item in refreshed["changes"] if item["change_number"] == target)
    assert item["mapping"]["manual_override_stale"] is True
    warning = next(issue for issue in refreshed["issues"] if issue["code"] == "MANUAL_OVERRIDE_SOURCE_CHANGED" and issue["source_ticket"] == target)
    assert warning["severity"] == "warning"
    assert warning["status"] == "open"
    acknowledged = service.acknowledge_issue(run["run_id"], warning["issue_id"], actor="Reviewer")
    reviewed_warning = next(issue for issue in acknowledged["issues"] if issue["issue_id"] == warning["issue_id"])
    assert reviewed_warning["status"] == "acknowledged"
    assert reviewed_warning["resolved_by"] == "Reviewer"
    assert reviewed_warning["resolution_comment"] == ""
    accepted = service.review_change(run["run_id"], target, decision="accept", comment="Reviewed revised source scope", actor="Reviewer")
    confirmed = next(item for item in accepted["changes"] if item["change_number"] == target)
    assert not confirmed["mapping"].get("manual_override_stale")
    assert not any(issue["code"] == "MANUAL_OVERRIDE_SOURCE_CHANGED" and issue["source_ticket"] == target for issue in accepted["issues"])


def test_reference_only_sources_do_not_count_as_change_backed_execution_rows(project_copy, monkeypatch):
    service, run, _ = _create_offline_run(project_copy, monkeypatch)
    mappings = json.loads((service._run_folder(run["run_id"]) / "change_mapping.json").read_text())
    actual_targets = {mapping["targetRow"] for mapping in mappings if mapping["targetRow"] not in {"reference_only", "excluded", ""}}
    assert run["summary"]["reference_only"] == 2
    assert run["summary"]["change_backed_rows"] == len(actual_targets)


def _refresh_with_sources(service, run_id, monkeypatch, release, changes):
    class ChangedSourceClient:
        def __init__(self, _settings):
            self.audit = []

        def inspect_release(self, _number):
            return deepcopy(release), deepcopy(changes)

    monkeypatch.setattr("weekend_timeline.service.ServiceNowClient", ChangedSourceClient)
    return service.refresh_run(run_id, actor="Reviewer")["run"]


def _new_provisional_source(changes):
    return replace(
        changes[0], number="CHG0099999", sys_id="offline-new-source",
        short_description="Specialized execution not yet classified", target_ci="", subtype="",
        assignment_group="Initial owner", platform="", environment="",
        implementation_plan="Perform the specialized operation", dependencies="", backout_plan="",
        planned_start="2026-10-10T19:10:00-04:00", planned_end="2026-10-10T19:30:00-04:00",
        raw={"fixture_provenance": "integration fixture; no live API"},
    )


def test_refresh_preserves_only_edited_fields_and_updates_fresh_source_fields(project_copy, monkeypatch):
    service, run, _ = _create_offline_run(project_copy, monkeypatch)
    release, changes, _ = _observed_records()
    provisional = _new_provisional_source(changes)
    first = _refresh_with_sources(service, run["run_id"], monkeypatch, release, changes + [provisional])
    target = next(row for row in first["timelineRows"] if row["source_refs"] == [provisional.number])
    service.edit_row(
        run["run_id"], target["row_key"], expected_revision=first["draft_revision"],
        changes={"notes": "Keep this reviewer instruction"}, reason="Clarify the action", actor="Reviewer",
    )
    revised_source = replace(
        provisional, short_description="Updated specialized execution scope", assignment_group="New owner",
        planned_start="2026-10-10T20:00:00-04:00", planned_end="2026-10-10T20:25:00-04:00",
    )
    refreshed = _refresh_with_sources(service, run["run_id"], monkeypatch, release, changes + [revised_source])
    current = next(row for row in refreshed["timelineRows"] if row["row_key"] == target["row_key"])
    assert current["notes"] == "Keep this reviewer instruction"
    assert current["task_name"].startswith("Updated specialized execution scope")
    assert current["group"] == "New owner"
    assert current["modified_fields"] == ["notes"]


def test_edited_predecessors_follow_row_identity_after_insert_and_removed_source_blocks(project_copy, monkeypatch):
    service, run, _ = _create_offline_run(project_copy, monkeypatch)
    release, changes, _ = _observed_records()
    by_anchor = {row["anchor"]: row for row in run["timelineRows"]}
    go_live = by_anchor["EXECUTE_GO_LIVE"]
    expected_dependency_keys = {by_anchor["SNOOZE_MAINTENANCE"]["row_key"], by_anchor["DBAPC_BACKUP"]["row_key"]}
    service.edit_row(
        run["run_id"], go_live["row_key"], expected_revision=run["draft_revision"],
        changes={"predecessors": f"{by_anchor['SNOOZE_MAINTENANCE']['row_id']},{by_anchor['DBAPC_BACKUP']['row_id']}"},
        reason="Confirm both operational dependencies", actor="Reviewer",
    )
    provisional = _new_provisional_source(changes)
    inserted = _refresh_with_sources(service, run["run_id"], monkeypatch, release, changes + [provisional])
    current = next(row for row in inserted["timelineRows"] if row["row_key"] == go_live["row_key"])
    rows_by_id = {int(row["row_id"]): row for row in inserted["timelineRows"]}
    assert {rows_by_id[int(token)]["row_key"] for token in current["predecessors"].split(",")} == expected_dependency_keys
    assert current["row_id"] != go_live["row_id"]

    inserted_source = next(row for row in inserted["timelineRows"] if row["source_refs"] == [provisional.number])
    current_snooze = next(row for row in inserted["timelineRows"] if row["anchor"] == "SNOOZE_MAINTENANCE")
    service.edit_row(
        run["run_id"], current["row_key"], expected_revision=inserted["draft_revision"],
        changes={"predecessors": f"{current_snooze['row_id']},{inserted_source['row_id']}"},
        reason="Wait for the added operational source", actor="Reviewer",
    )
    removed = _refresh_with_sources(service, run["run_id"], monkeypatch, release, changes)
    missing = next(issue for issue in removed["issues"] if issue["code"] == "OVERRIDE_PREDECESSOR_REMOVED" and issue["row_key"] == go_live["row_key"])
    assert missing["blocking"] is True
    assert provisional.number in missing["description"]
