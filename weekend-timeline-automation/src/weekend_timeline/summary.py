from __future__ import annotations

from collections import defaultdict
from typing import Any

from .models import InclusionSummary


def build_inclusion_summary(
    *,
    release_number: str,
    expected_count: int | None,
    changes: list[dict[str, Any]],
    profile_row_count: int,
) -> InclusionSummary:
    included_rows: list[dict[str, Any]] = []
    excluded_rows: list[dict[str, Any]] = []
    aggregate_groups: dict[str, list[str]] = defaultdict(list)
    change_backed_anchors: set[str] = set()

    auto_placed = 0
    auto_grouped = 0
    needs_review = 0
    attention_flags = 0
    manually_excluded = 0
    new_changes = 0
    updated_changes = 0
    reference_only = 0

    for item in changes:
        readiness = item.get("readiness") or {}
        mapping = item.get("mapping") or {}
        reviewer_status = str(item.get("reviewer_status") or "pending")
        if mapping.get("delta_status") == "new":
            new_changes += 1
        elif mapping.get("delta_status") == "updated":
            updated_changes += 1

        if readiness.get("status") in {"attention", "emergency_attention"} or readiness.get("missing_fields"):
            attention_flags += 1

        if reviewer_status == "excluded" or not item.get("included", True):
            manually_excluded += 1
            excluded_rows.append(_change_summary(item, "Manually excluded by reviewer"))
            continue

        automation_status = str(mapping.get("automation_status") or "needs_review")
        is_reference_only = mapping.get("representation") == "reference_only" or mapping.get("anchor") == "REFERENCE_ONLY"
        review_required = bool(mapping.get("review_required")) and reviewer_status not in {"approve", "map_existing"}
        if reviewer_status == "needs_info":
            review_required = True

        if review_required or automation_status == "needs_review":
            needs_review += 1
        elif is_reference_only:
            reference_only += 1
        elif automation_status == "auto_grouped":
            auto_grouped += 1
        else:
            auto_placed += 1

        included_rows.append(_change_summary(
            item,
            "Accounted for as a release reference; no execution row" if is_reference_only else "Included from confirmed release",
        ))
        anchors = list(dict.fromkeys(mapping.get("anchors") or [mapping.get("anchor") or "GENERAL_RELEASE_CHANGE"]))
        if not is_reference_only:
            for anchor in anchors:
                change_backed_anchors.add(str(anchor))
                if mapping.get("representation") in {"aggregate", "support"}:
                    aggregate_groups[str(anchor)].append(item["change"]["number"])

    returned = len(changes)
    count_reconciled = expected_count is None or expected_count == returned
    aggregates = [
        {"anchor": anchor, "changeNumbers": tickets, "changeCount": len(tickets), "timelineRows": 1}
        for anchor, tickets in sorted(aggregate_groups.items())
    ]
    included = returned - manually_excluded
    can_build = count_reconciled and profile_row_count > 0

    return InclusionSummary(
        release_number=release_number,
        expected_change_count=expected_count,
        returned_change_count=returned,
        count_reconciled=count_reconciled,
        total_changes=returned,
        included=included,
        # Backward-compatible fields remain available to workbook/API clients,
        # but "blocked" is deliberately always zero for release-member changes.
        needs_attention=attention_flags,
        blocked=0,
        emergency_review=sum(1 for item in changes if item.get("readiness", {}).get("status") == "emergency_attention"),
        reviewer_excluded=manually_excluded,
        profile_rows=profile_row_count,
        change_backed_rows=len(change_backed_anchors),
        aggregate_rows=len(aggregate_groups),
        final_row_count=profile_row_count,
        can_build=can_build,
        requires_acknowledgement=manually_excluded > 0,
        auto_placed=auto_placed,
        auto_grouped=auto_grouped,
        needs_review=needs_review,
        attention_flags=attention_flags,
        manually_excluded=manually_excluded,
        new_changes=new_changes,
        updated_changes=updated_changes,
        reference_only=reference_only,
        included_changes=included_rows,
        excluded_changes=excluded_rows,
        aggregation_groups=aggregates,
    )


def _change_summary(item: dict[str, Any], note: str) -> dict[str, Any]:
    change = item["change"]
    mapping = item.get("mapping") or {}
    readiness = item.get("readiness") or {}
    return {
        "changeNumber": change["number"],
        "targetCI": change.get("target_ci", ""),
        "summary": change.get("short_description", ""),
        "assignmentGroup": change.get("assignment_group", ""),
        "plannedStart": change.get("planned_start", ""),
        "plannedEnd": change.get("planned_end", ""),
        "anchor": mapping.get("anchor", ""),
        "anchors": list(mapping.get("anchors") or [mapping.get("anchor", "")]),
        "representation": mapping.get("representation", ""),
        "automationStatus": mapping.get("automation_status", "needs_review"),
        "confidence": mapping.get("confidence", 0),
        "reviewRequired": bool(mapping.get("review_required")),
        "attention": readiness.get("missing_fields", []),
        "note": note,
    }
