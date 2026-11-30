"""Review decisions and a complete offline final/correction round trip."""

from copy import deepcopy
from dataclasses import replace
import json

from openpyxl import load_workbook
import pytest

from weekend_timeline.profiles import get_profile
from weekend_timeline.validator import TimelineValidator
from test_v40_5_oct10 import _create_offline_run, _observed_records


@pytest.mark.parametrize("decision", ["accept", "needs_info", "excluded"])
def test_non_placement_decisions_ignore_stale_dropdown_values(project_copy, monkeypatch, decision):
    service, run, numbers = _create_offline_run(project_copy, monkeypatch)
    number = numbers["CHG0045939"]
    original = next(item for item in run["changes"] if item["change_number"] == number)["mapping"]
    reviewed = service.review_change(
        run["run_id"], number, decision=decision, comment="Review the source phases",
        actor="Reviewer", target_anchor="GENERAL_RELEASE_CHANGE", representation="individual",
    )
    item = next(item for item in reviewed["changes"] if item["change_number"] == number)
    assert item["mapping"]["anchors"] == original["anchors"]
    assert item["mapping"]["representation"] == "aggregate"
    assert item["included"] == (decision != "excluded")
    assert item["mapping"]["review_required"] == (decision == "needs_info")


def test_reference_only_override_and_restore_keep_source_accounted(project_copy, monkeypatch):
    service, run, numbers = _create_offline_run(project_copy, monkeypatch)
    number = numbers["CHG0045811"]
    for decision in ("excluded", "accept"):
        result = service.review_change(run["run_id"], number, decision=decision, comment="Review source notice", actor="Reviewer")
    item = next(item for item in result["changes"] if item["change_number"] == number)
    assert item["included"] and item["mapping"]["representation"] == "reference_only"
    assert len(result["timelineRows"]) == 49
    assert not any(number in row["source_refs"] for row in result["timelineRows"])


def test_recognized_work_outside_profile_needs_review_until_confirmed(project_copy, monkeypatch):
    service, run, _ = _create_offline_run(project_copy, monkeypatch)
    release, changes, _ = _observed_records()
    extra = replace(changes[0], number="CHG0099999", sys_id="offline-extra", short_description="PROD mainframe COBOL transfer", target_ci="COBOL", implementation_plan="Transfer the approved modules")
    changes.append(extra)

    class UpdatedClient:
        def __init__(self, _settings):
            self.audit = []

        def inspect_release(self, _number):
            return deepcopy(release), deepcopy(changes)

    monkeypatch.setattr("weekend_timeline.service.ServiceNowClient", UpdatedClient)
    refreshed = service.refresh_run(run["run_id"], actor="Reviewer")["run"]
    warning = next(issue for issue in refreshed["issues"] if issue["source_ticket"] == extra.number and issue["code"] == "PLACEMENT_REVIEW_REQUIRED")
    assert warning["severity"] == "warning"
    assert refreshed["summary"]["needs_review"] == 1
    assert next(item for item in refreshed["changes"] if item["change_number"] == extra.number)["mapping"]["review_required"]
    confirmed = service.review_change(run["run_id"], extra.number, decision="accept", comment="Confirmed this execution slot and dependencies", actor="Reviewer")
    assert any(extra.number in row["source_refs"] for row in confirmed["timelineRows"])
    assert not any(issue["source_ticket"] == extra.number and issue["code"] == "PLACEMENT_REVIEW_REQUIRED" for issue in confirmed["issues"])
    assert confirmed["summary"]["needs_review"] == 0


@pytest.mark.parametrize("predecessors,code", [("999SS+75 mins,1", "MISSING_PREDECESSOR"), ("4SS+5 mins", "SELF_PREDECESSOR")])
def test_start_to_start_dependencies_are_validated_without_parsing_lag_as_id(predecessors, code):
    rows = [row.to_dict() for row in get_profile("standard_outage", "2026-10-10")]
    rows[3]["predecessors"] = predecessors
    issues = TimelineValidator().validate(rows=rows, change_items=[], summary={"expected_change_count": 0, "count_reconciled": True})
    assert any(issue["code"] == code for issue in issues)


def test_final_then_correction_preserves_sources_and_original_signed_artifact(project_copy, monkeypatch):
    service, run, _ = _create_offline_run(project_copy, monkeypatch)
    release, changes, _ = _observed_records()

    class OfflineClient:
        def __init__(self, _settings):
            self.audit = []

        def inspect_release(self, _number):
            return deepcopy(release), deepcopy(changes)

        def fetch_record_versions(self, _records):
            return {change.sys_id: {"sys_updated_on": change.sys_updated_on, "sys_mod_count": change.sys_mod_count} for change in changes}

    monkeypatch.setattr("weekend_timeline.service.ServiceNowClient", OfflineClient)
    for issue in run["issues"]:
        if issue["severity"] == "warning":
            service.acknowledge_issue(run["run_id"], issue["issue_id"], comment="Offline test only: confirm proposed scope", actor="Fixture reviewer")
    assert service.validate_final(run["run_id"])["valid"]
    first = service.finalize(run["run_id"], actor="Fixture reviewer")
    _, first_path = service.get_artifact(first["artifact_id"])
    first_bytes = first_path.read_bytes()
    correction = service.create_correction(first["artifact_id"], actor="Fixture reviewer")
    folder = service._run_folder(correction["run_id"])
    draft = next(folder.glob("*_REVIEW_DRAFT_R01.xlsx"))
    mappings = json.loads((folder / "change_mapping.json").read_text())
    assert len(mappings) == 11
    assert len(list(load_workbook(draft)["Change Mapping"].values)[3:]) == 11
    row = correction["timelineRows"][0]
    edited = service.edit_row(correction["run_id"], row["row_key"], expected_revision=1, changes={"notes": "Corrected review note"}, reason="Offline correction test", actor="Fixture reviewer")
    for issue in edited["issues"]:
        if issue["severity"] == "warning":
            service.acknowledge_issue(correction["run_id"], issue["issue_id"], comment="Offline test only: reconfirm scope", actor="Fixture reviewer")
    second = service.finalize(correction["run_id"], actor="Fixture reviewer")
    _, second_path = service.get_artifact(second["artifact_id"])
    assert second["revision_number"] == first["revision_number"] + 1
    assert second["supersedes_artifact_id"] == first["artifact_id"]
    assert len(list(load_workbook(second_path)["Change Mapping"].values)[3:]) == 11
    assert first_path.read_bytes() == first_bytes
    service.get_artifact(first["artifact_id"])  # Hash/HMAC check still succeeds.
