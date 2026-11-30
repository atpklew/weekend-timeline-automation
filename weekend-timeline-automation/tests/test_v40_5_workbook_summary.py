from openpyxl import Workbook, load_workbook

from weekend_timeline.summary import build_inclusion_summary
from weekend_timeline.workbook import WorkbookWriter


def _item(number, *, anchors=None, reference_only=False, excluded=False, source_evidence=True):
    anchors = anchors or ["REFERENCE_ONLY" if reference_only else "PROD_DISTRIBUTED_MODE1"]
    return {
        "change": {
            "number": number, "sys_id": f"source-{number}",
            "raw": {"number": number, "sys_id": f"source-{number}"} if source_evidence else {},
            "target_ci": "Distribution Online", "short_description": "Release work",
            "assignment_group": "Development", "planned_start": "", "planned_end": "",
        },
        "mapping": {
            "anchor": anchors[0], "anchors": anchors,
            "representation": "reference_only" if reference_only else "aggregate",
            "automation_status": "reference_only" if reference_only else "auto_grouped",
            "confidence": 0.98, "review_required": False,
            "reason": "Release reference outside the operational chain" if reference_only else "Shared deployment phases",
        },
        "readiness": {"status": "ready", "missing_fields": [], "explanation": "Ready"},
        "included": not excluded,
        "reviewer_status": "excluded" if excluded else "pending",
    }


def test_summary_counts_each_source_once_and_all_execution_anchors():
    items = [
        _item("CHG1", anchors=["RTST_DISTRIBUTED_MODE1", "PROD_DISTRIBUTED_MODE1"]),
        _item("CHG2", reference_only=True),
        _item("CHG3", reference_only=True, excluded=True),
    ]
    summary = build_inclusion_summary(
        release_number="RLSE1", expected_count=3, changes=items, profile_row_count=49,
    )
    assert summary.included == 2
    assert summary.reference_only == 1
    assert summary.auto_grouped == 1
    assert summary.auto_placed == 0
    assert summary.manually_excluded == 1
    assert summary.change_backed_rows == 2
    assert summary.aggregate_rows == 2
    assert summary.included_changes[0]["anchors"] == ["RTST_DISTRIBUTED_MODE1", "PROD_DISTRIBUTED_MODE1"]
    assert summary.included_changes[1]["representation"] == "reference_only"


def test_workbook_preserves_all_mapping_targets_and_reference_audit_without_comments(tmp_path):
    items = [
        _item("CHG1", anchors=["RTST_DISTRIBUTED_MODE1", "PROD_DISTRIBUTED_MODE1"]),
        _item("CHG2", reference_only=True),
    ]
    rows = [
        {
            "row_id": index, "start": "5:30 PM", "finish": "6:00 PM", "duration_minutes": 30,
            "task_name": anchor, "group": "Tier 1", "predecessors": "", "notes": "Operational instruction",
            "anchor": anchor, "row_key": f"PROFILE_{anchor}", "row_style": "dynamic",
            "source_type": "change_aggregate", "source_refs": ["CHG1"],
        }
        for index, anchor in enumerate(items[0]["mapping"]["anchors"], 1)
    ]
    mappings = [
        {"changeNumber": "CHG1", "suggestedAnchor": row["anchor"], "targetRow": row["row_key"], "representation": "aggregate"}
        for row in rows
    ] + [{"changeNumber": "CHG2", "suggestedAnchor": "REFERENCE_ONLY", "targetRow": "reference_only", "representation": "reference_only"}]
    summary = build_inclusion_summary(
        release_number="RLSE1", expected_count=2, changes=items, profile_row_count=2,
    ).to_dict()
    path = tmp_path / "timeline.xlsx"
    WorkbookWriter().write(
        path, rows=rows, release={"number": "RLSE1"}, summary=summary,
        change_items=items, issues=[], mappings=mappings, run_summary={}, artifact_label="FINAL",
    )
    book = load_workbook(path)
    timeline = book["Timeline Draft"]
    assert timeline.max_row == 3
    assert all(cell.comment is None for sheet in book for row in sheet for cell in row)
    assert timeline["H2"].value == "Operational instruction"

    coverage = list(book["Source Coverage"].values)
    assert [row[7] for row in coverage[3:5]] == ["Verified", "Verified"]
    reference = next(row for row in coverage[3:] if row[3] == "CHG2")
    assert reference[0] is None
    assert reference[1] == "REFERENCE_ONLY"
    assert reference[7] == "Accounted for; reference only"

    mapping_rows = list(book["Change Mapping"].values)[3:]
    assert len(mapping_rows) == 3
    assert {row[2] for row in mapping_rows if row[0] == "CHG1"} == set(items[0]["mapping"]["anchors"])
    candidates = list(book["Candidate Review"].values)[3:]
    assert len(candidates) == 1
    assert candidates[0][0] == "CHG2"
    assert candidates[0][5] == "reference_only"
    release_summary = dict((row[0], row[1]) for row in book["Release Summary"].values if row[0])
    assert release_summary["Reference only"] == 1
    assert release_summary["Reference-only source records"] == "CHG2"


def test_coverage_requires_source_evidence_and_never_verifies_illustrative_rows(tmp_path):
    for label, raw, release_example in [
        ("normalized_only", {}, False),
        ("fixture", {"sys_id": "source-CHG1", "number": "CHG1", "fixture": True}, False),
        ("example_release", {"sys_id": "source-CHG1", "number": "CHG1"}, True),
    ]:
        item = _item("CHG1", reference_only=True)
        item["change"]["raw"] = raw
        path = tmp_path / f"{label}.xlsx"
        WorkbookWriter().write(
            path, rows=[], release={"raw": {"example_data": release_example}}, summary={},
            change_items=[item], issues=[], mappings=[{
                "changeNumber": "CHG1", "representation": "reference_only", "targetRow": "reference_only",
            }], run_summary={}, artifact_label="FINAL",
        )
        coverage = list(load_workbook(path)["Source Coverage"].values)[3:]
        assert coverage[0][4] == "No"
        assert coverage[0][6] == "No"
        assert coverage[0][7] == "Reference only; not live verified"


def test_matching_execution_anchor_without_raw_evidence_is_not_live_verified():
    item = _item("CHG1", source_evidence=False)
    sheet = Workbook().active
    WorkbookWriter()._write_source_coverage(
        sheet,
        [{"row_id": 1, "anchor": "PROD_DISTRIBUTED_MODE1", "row_key": "PROFILE_MODE1", "source_refs": ["CHG1"]}],
        [{"changeNumber": "CHG1", "suggestedAnchor": "PROD_DISTRIBUTED_MODE1", "targetRow": "PROFILE_MODE1"}],
        [item],
    )
    row = list(sheet.values)[3]
    assert row[4:8] == ("No", "Yes", "No", "Source context only; not live verified")


def test_offline_reconstruction_summary_does_not_claim_confirmed_live_release():
    sheet = Workbook().active
    WorkbookWriter()._write_release_summary(
        sheet, {"number": "RLSE1"}, {}, {"sourceMode": "offline_reconstruction"},
    )
    assert sheet["A1"].value == "Offline Review Summary"
    rows = {row[0]: row[1] for row in sheet.values if row[0]}
    assert rows["Source mode"] == "Supplied workbook reconstruction; no live API"
