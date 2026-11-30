"""Offline replay from observed workbook evidence, not a live API backtest."""

from __future__ import annotations

from copy import deepcopy
from dataclasses import fields
from datetime import date, datetime, timedelta
import json
from pathlib import Path
import re

from openpyxl import load_workbook
import pytest

from weekend_timeline.config import load_settings
from weekend_timeline.models import ChangeRecord, ReleaseRecord
from weekend_timeline.service import WorkflowService


FIXTURES = Path(__file__).parent / "fixtures"


def _load(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def _observed_records(*, shifted_days: int = 0, renumber: bool = False):
    """Only reconstruct fields visible in the supplied generated workbook.

    An empty field means unavailable evidence, not an approved or missing field
    proven from the live source. Fixture identifiers are explicitly synthetic.
    """
    snapshot = _load("oct10_observed_workbook_source.json")
    release_details = snapshot["release"]
    start, end = release_details["Timeline window"].split(" — ")
    if shifted_days:
        start = _shift_timestamp(start, shifted_days)
        end = _shift_timestamp(end, shifted_days)
    release = ReleaseRecord(
        number="RLSE0099999" if renumber else release_details["Source identifier"],
        sys_id="offline-observed-release-fixture",
        cycle_type="On-cycle",
        state="Confirmed",
        planned_start=start,
        planned_end=end,
        expected_change_count=None,
        raw={"source_mode": "release", "release_context": True,
             "fixture_provenance": "observed generated workbook; not raw API"},
    )
    changes = []
    original_numbers = {}
    for index, observed in enumerate(snapshot["changes"], 1):
        values = {field.name: "" for field in fields(ChangeRecord)}
        original_number = observed["number"]
        number = f"CHG00999{index:02}" if renumber else original_number
        original_numbers[original_number] = number
        notes = "\n".join(row["notes_raw"] for row in observed["timeline_representations"])
        # Remove source labels introduced by the old writer. Retain the form's
        # actual wording and negative DB answers, without old mapping outputs.
        notes = re.sub(r"(?m)^Source:.*$", "", notes).strip()
        implementation, separator, backout = notes.partition("\nBackout: ")
        values.update(
            number=number,
            sys_id=f"offline-observed-{number}",
            short_description=observed["summary"],
            target_ci=observed["target_ci"],
            assignment_group=observed["owning_team"],
            planned_start=_shift_timestamp(observed["planned_start_raw"], shifted_days),
            planned_end=_shift_timestamp(observed["planned_end_raw"], shifted_days),
            implementation_plan=implementation,
            backout_plan=backout if separator else "",
            raw={"source_table": observed["source_table"],
                 "fixture_provenance": "observed generated workbook; not raw API"},
        )
        changes.append(ChangeRecord(**values))
    return release, changes, original_numbers


def _shift_timestamp(value: str, days: int) -> str:
    if not value or not days:
        return value
    return (datetime.fromisoformat(value) + timedelta(days=days)).strftime("%Y-%m-%d %H:%M:%S")


def _create_offline_run(project_copy, monkeypatch, *, shifted_days=0, renumber=False):
    release, changes, numbers = _observed_records(shifted_days=shifted_days, renumber=renumber)

    class ObservedWorkbookClient:
        def __init__(self, _settings):
            self.audit = []

        def inspect_release(self, number):
            assert number == release.number
            return deepcopy(release), deepcopy(changes)

    monkeypatch.setattr("weekend_timeline.service.ServiceNowClient", ObservedWorkbookClient)
    service = WorkflowService(load_settings(project_copy))
    run = service.create_run(
        release_number=release.number, profile_name="auto", output_mode="draft",
        actor="Offline regression fixture",
    )
    return service, run, numbers


def _assert_official_schedule(rows, *, shifted_days=0):
    official = _load("oct10_official_rows.json")["rows"]
    assert len(rows) == len(official) == 49
    assert [row["row_id"] for row in rows] == list(range(1, 50))
    for actual, expected in zip(rows, official):
        assert actual["start"] == expected["start"], actual["row_id"]
        assert actual["finish"] == expected["finish"], actual["row_id"]
        assert actual["duration_minutes"] == expected["duration_minutes"], actual["row_id"]
        assert actual["group"] == expected["group"], actual["row_id"]
        assert actual["predecessors"] == expected["pred"], actual["row_id"]
        expected_task = expected["task_name"]
        if actual["row_id"] == 1 and shifted_days:
            weekend = date(2026, 10, 10) + timedelta(days=shifted_days)
            expected_task = f"SATURDAY WINDOW {weekend:%m-%d-%Y}"
        if actual["row_id"] == 15:
            # Child-task IDs/contacts in the official PDF are absent from the
            # observed workbook source fields, so the builder must not invent
            # them solely to make the historical comparison exact.
            assert "EATEN_USCA_FARE" in actual["task_name"]
            assert "EATEN_USCA_FARE_AUDT" in actual["task_name"]
            assert "SCTASK0296194" not in actual["task_name"]
            assert "CS005256208" not in actual["task_name"]
        else:
            assert actual["task_name"] == expected_task, actual["row_id"]


def test_observed_fixture_preserves_source_limits_and_raw_time_anomalies():
    snapshot = _load("oct10_observed_workbook_source.json")
    assert "not a raw" in snapshot["provenance"]["role"]
    assert len(snapshot["changes"]) == 9
    by_number = {change["number"]: change for change in snapshot["changes"]}
    assert by_number["CHG0045979"]["planned_end_raw"] == "2026-10-10 20:00:00"
    assert by_number["CHG0046012"]["planned_end_raw"] == "2026-10-12 17:30:00"
    _, reconstructed, _ = _observed_records()
    assert all(not change.approval and not change.sys_updated_on for change in reconstructed)
    assert all(not change.readiness_completed_at for change in reconstructed)


def test_oct10_offline_service_replay_matches_official_operational_schedule(project_copy, monkeypatch):
    service, run, numbers = _create_offline_run(project_copy, monkeypatch)
    assert run["profile_name"] == "standard_outage"
    assert run["weekend_date"] == "2026-10-10"
    assert run["summary"]["included"] == 9
    assert run["summary"]["reference_only"] == 2
    _assert_official_schedule(run["timelineRows"])
    by_id = {row["row_id"]: row for row in run["timelineRows"]}
    assert set(by_id[8]["source_refs"]) == {numbers["CHG0045939"], numbers["CHG0046000"]}
    assert set(by_id[18]["source_refs"]) == {
        numbers[number] for number in ("CHG0045854", "CHG0045939", "CHG0045976", "CHG0046000")
    }
    assert set(by_id[15]["source_refs"]) == {numbers["CHG0045941"], numbers["CHG0046012"]}
    assert by_id[35]["source_refs"] == [numbers["CHG0046010"]]
    assert by_id[15].get("scope_review_required") is True
    assert [by_id[index]["duration_minutes"] for index in range(23, 27)] == [0, 0, 0, 0]

    folder = service._run_folder(run["run_id"])
    mappings = json.loads((folder / "change_mapping.json").read_text())
    assert {mapping["changeNumber"] for mapping in mappings} == set(numbers.values())
    assert len(mappings) == 11  # Two records support both RTST and PROD phases.
    reference_sources = {mapping["changeNumber"] for mapping in mappings
                         if mapping["representation"] == "reference_only"}
    assert reference_sources == {numbers["CHG0045811"], numbers["CHG0045979"]}
    for number in ("CHG0045939", "CHG0046000"):
        assert {mapping["suggestedAnchor"] for mapping in mappings
                if mapping["changeNumber"] == numbers[number]} == {
                    "RTST_DISTRIBUTED_MODE1", "PROD_DISTRIBUTED_MODE1"}

    # Incomplete source fields remain advisory; unproven DB scope consolidation
    # is a real review exception, rather than nine duplicate approval gates.
    assert any(issue["severity"] == "information" and issue["code"] == "SERVICENOW_ATTENTION_FLAG"
               for issue in run["issues"])
    assert any(issue["severity"] in {"warning", "blocking"}
               and "scope" in (issue["code"] + " " + issue["description"]).lower()
               for issue in run["issues"])
    assert not any(issue["code"] == "INCLUDED_CHANGE_NOT_REPRESENTED" for issue in run["issues"])


def test_oct10_offline_writer_accounts_for_all_sources_without_bloating_timeline(project_copy, monkeypatch):
    service, run, numbers = _create_offline_run(project_copy, monkeypatch)
    workbook_path = next(service._run_folder(run["run_id"]).glob("*.xlsx"))
    workbook = load_workbook(workbook_path)
    timeline = workbook["Timeline Draft"]
    assert timeline.max_row == 51  # Review banner + headers + 49 operational rows.
    assert [timeline.cell(2, col).value for col in range(1, 9)] == _load("oct10_official_rows.json")["columns"]
    assert [timeline.cell(10, col).value for col in range(2, 5)] == ["5:30 PM", "6:00 PM", "30 mins"]
    assert timeline["E37"].value == "Check F5 changes for U and G on PROD F5"
    assert timeline["E46"].value == "OUTAGE ENDS"
    assert all(cell.comment is None for sheet in workbook for row in sheet for cell in row)

    source_rows = list(workbook["Source Coverage"].values)
    coverage_headers = source_rows[2]
    coverage = [dict(zip(coverage_headers, row)) for row in source_rows[3:]]
    represented = {number for row in coverage for number in re.findall(r"CHG\d+", str(row.get("Source references", "")))}
    assert represented == set(numbers.values())
    reference_rows = [row for row in coverage if row.get("Anchor") == "REFERENCE_ONLY"]
    assert len(reference_rows) == 2
    assert all(row["Timeline row"] is None for row in reference_rows)
    assert all(row["Verification status"] == "Reference only; not live verified" for row in reference_rows)
    assert all(row.get("Live source verified") != "Yes" for row in coverage)
    mapping_rows = list(workbook["Change Mapping"].values)[3:]
    assert len(mapping_rows) == 11


@pytest.mark.parametrize("shifted_days", [7, 35])
def test_standard_profile_reuses_rules_for_another_release_and_saturday(project_copy, monkeypatch, shifted_days):
    service, run, numbers = _create_offline_run(
        project_copy, monkeypatch, shifted_days=shifted_days, renumber=True,
    )
    assert run["release_number"] == "RLSE0099999"
    assert run["weekend_date"] == (date(2026, 10, 10) + timedelta(days=shifted_days)).isoformat()
    assert run["profile_name"] == "standard_outage"
    _assert_official_schedule(run["timelineRows"], shifted_days=shifted_days)
    folder = service._run_folder(run["run_id"])
    mappings = json.loads((folder / "change_mapping.json").read_text())
    assert {mapping["changeNumber"] for mapping in mappings} == set(numbers.values())
    assert all("RLSE0012710" not in str(row) for row in run["timelineRows"])
