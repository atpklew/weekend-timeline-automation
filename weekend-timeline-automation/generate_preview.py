"""Build an offline review example from observed workbook evidence.

This utility does not contact ServiceNow. Its input is a read-only extraction
from the supplied V40.3 review workbook, not a raw or complete API export.
"""

from __future__ import annotations

import argparse
from dataclasses import fields
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import sys
from zoneinfo import ZoneInfo

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE / "src"))

from weekend_timeline import __version__
from weekend_timeline.builder import TimelineBuilder
from weekend_timeline.config import load_json_config
from weekend_timeline.freeze import compute_freeze_deadline, parse_servicenow_datetime
from weekend_timeline.mapping import suggest_timeline_mapping
from weekend_timeline.models import ChangeRecord, ReleaseRecord
from weekend_timeline.profiles import get_profile, recommend_profile
from weekend_timeline.readiness import ReadinessEvaluator
from weekend_timeline.summary import build_inclusion_summary
from weekend_timeline.validator import TimelineValidator
from weekend_timeline.workbook import WorkbookWriter


def _preview_local_time(value: str) -> str:
    # The previous generator exposed raw database-style dates without timezone
    # labels. This explicit reconstruction assumption is recorded in Run Summary
    # and never alters the preserved source fixture or repairs its anomalies.
    return parse_servicenow_datetime(value, naive_timezone="UTC").isoformat() if value else ""


def reconstruct_records(snapshot: dict) -> tuple[ReleaseRecord, list[ChangeRecord]]:
    details = snapshot["release"]
    start, end = details["Timeline window"].split(" — ")
    release = ReleaseRecord(
        number=details["Source identifier"],
        sys_id="offline-observed-release-fixture",
        cycle_type="On-cycle",
        state="Confirmed in supplied workbook",
        planned_start=_preview_local_time(start),
        planned_end=_preview_local_time(end),
        expected_change_count=None,
        raw={
            "source_mode": "offline_reconstruction", "release_context": True,
            "example_data": True, "fixture": True,
            "fixture_provenance": snapshot["provenance"]["role"],
            "observed_planned_start": start, "observed_planned_end": end,
        },
    )
    changes = []
    for observed in snapshot["changes"]:
        values = {field.name: "" for field in fields(ChangeRecord)}
        notes = "\n".join(row["notes_raw"] for row in observed["timeline_representations"])
        notes = re.sub(r"(?m)^Source:.*$", "", notes).strip()
        implementation, separator, backout = notes.partition("\nBackout: ")
        values.update(
            number=observed["number"],
            sys_id=f"offline-observed-{observed['number']}",
            short_description=observed["summary"],
            target_ci=observed["target_ci"],
            assignment_group=observed["owning_team"],
            planned_start=_preview_local_time(observed["planned_start_raw"]),
            planned_end=_preview_local_time(observed["planned_end_raw"]),
            implementation_plan=implementation,
            backout_plan=backout if separator else "",
            raw={
                "source_table": observed["source_table"], "example_data": True,
                "fixture": True, "fixture_provenance": snapshot["provenance"]["role"],
                "observed_planned_start": observed["planned_start_raw"],
                "observed_planned_end": observed["planned_end_raw"],
            },
        )
        changes.append(ChangeRecord(**values))
    return release, changes


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--metadata-path", type=Path, help="Optional JSON output for offline review/QA")
    args = parser.parse_args()
    fixture = BASE / "tests" / "fixtures" / "oct10_observed_workbook_source.json"
    snapshot = json.loads(fixture.read_text(encoding="utf-8"))
    release, changes = reconstruct_records(snapshot)
    recommendation = recommend_profile(changes)
    profile = recommendation["recommendedProfile"]
    weekend = snapshot["release"]["Saturday date"]
    policy = load_json_config(BASE / "config" / "freeze_policy.json")
    evaluator = ReadinessEvaluator(policy)
    items = []
    for record in changes:
        items.append({
            "change": record.to_dict(),
            "readiness": evaluator.evaluate(
                record, release,
                now=datetime(2026, 10, 7, 13, 0, tzinfo=ZoneInfo("America/New_York")),
            ).to_dict(),
            "mapping": suggest_timeline_mapping(record),
            "included": True, "reviewer_status": "pending", "reviewer_comment": "",
        })
    rows, mappings = TimelineBuilder().build(profile_name=profile, weekend_date=weekend, change_items=items)
    summary = build_inclusion_summary(
        release_number=release.number, expected_count=None, changes=items,
        profile_row_count=len(get_profile(profile, weekend)),
    ).to_dict()
    summary["final_row_count"] = len(rows)
    summary["change_backed_rows"] = len({
        mapping["targetRow"] for mapping in mappings
        if mapping.get("targetRow") not in {"", "excluded", "reference_only"}
    })
    issues = TimelineValidator().validate(rows=rows, change_items=items, summary=summary)
    issues.append({
        "issue_id": "offline-observed-source", "severity": "information",
        "category": "preview", "code": "OFFLINE_RECONSTRUCTION",
        "title": "Offline reconstruction of supplied workbook",
        "description": "Built from observed V40.3 workbook fields. No live ServiceNow data was fetched or verified. Unavailable source fields remain blank.",
        "recommended_action": "Configure V40.5 on the approved workstation and compare the live draft with Joann's posted timeline before execution use.",
        "row_key": "", "source_ticket": "", "blocking": False, "status": "open",
    })
    run_summary = {
        "applicationVersion": __version__,
        "runId": "offline_observed_v40_5_oct10",
        "sourceMode": "offline_reconstruction", "exampleData": True,
        "sourceIdentifier": release.number, "weekendDate": weekend,
        "profileName": profile, "profileRecommendation": recommendation,
        "policyVersion": policy.get("policy_version", ""),
        "freezeDeadline": compute_freeze_deadline(release.planned_start).isoformat(),
        "draftRevision": 1, "includedRecords": summary["included"],
        "automaticallyPlaced": summary["auto_placed"],
        "automaticallyGrouped": summary["auto_grouped"],
        "referenceOnly": summary["reference_only"],
        "placementReview": summary["needs_review"],
        "attentionFlags": summary["attention_flags"],
        "timelineRows": len(rows),
        "blockingIssues": sum(issue["severity"] == "blocking" for issue in issues),
        "warnings": sum(issue["severity"] == "warning" for issue in issues),
        "generatedAt": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "sourceInstance": "OFFLINE: supplied workbook extraction; no ServiceNow request",
        "sourceFile": snapshot["provenance"]["source_file"],
        "sourceProvenance": snapshot["provenance"]["role"],
        "sourceLimitations": snapshot["provenance"]["unavailable_fields"],
        "timeAssumption": "Observed database-style timestamps interpreted as UTC and displayed in America/New_York. Original text and anomalies remain in the fixture; this is not verified raw API evidence.",
        "identityLimit": "ServiceNow sys_ids are unavailable. Fixture sys_ids are synthetic offline identifiers. No child-task ID or contact was invented.",
        "databaseScope": "CHG0045941 and CHG0046012 share observed table-copy scope. Their relationship is unverified; the row remains subject to scope review.",
        "approvalStatus": "OFFLINE REVIEW - not approved for weekend execution",
    }
    path = BASE / "examples" / "Weekend_Timeline_V40_5_Automation_First_Preview.xlsx"
    WorkbookWriter().write(
        path, rows=rows, release=release.to_dict(), summary=summary,
        change_items=items, issues=issues, mappings=mappings,
        run_summary=run_summary, artifact_label="OFFLINE REVIEW",
    )
    if args.metadata_path:
        args.metadata_path.parent.mkdir(parents=True, exist_ok=True)
        args.metadata_path.write_text(json.dumps({
            "run_summary": run_summary, "summary": summary, "rows": rows,
            "mappings": mappings, "issues": issues,
        }, indent=2, ensure_ascii=False), encoding="utf-8")
    print(path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
