from __future__ import annotations

import re
from collections import defaultdict, deque
from datetime import datetime, timedelta
from typing import Any

from .models import DraftIssue
from .utils import opaque_id


class TimelineValidator:
    def validate(
        self,
        *,
        rows: list[dict[str, Any]],
        change_items: list[dict[str, Any]],
        summary: dict[str, Any],
        source_stale: list[str] | None = None,
        release_findings: list[dict[str, str]] | None = None,
    ) -> list[dict[str, Any]]:
        issues: list[DraftIssue] = []
        source_stale = source_stale or []
        release_findings = release_findings or []
        ids = [int(row["row_id"]) for row in rows]
        keys = [row["row_key"] for row in rows]
        if len(ids) != len(set(ids)):
            issues.append(self._blocking("identity", "DUPLICATE_ROW_ID", "Duplicate timeline ID", "Two or more rows use the same visible ID.", "Regenerate the draft or correct the duplicate IDs."))
        if len(keys) != len(set(keys)):
            issues.append(self._blocking("identity", "DUPLICATE_GENERATED_ROW_KEY", "Duplicate generated row key", "Two rows share the same internal identity.", "Regenerate the draft before finalization."))
        expected_count = summary.get("expected_change_count")
        if expected_count is not None and not summary.get("count_reconciled", False):
            issues.append(self._blocking("release", "RELEASE_COUNT_MISMATCH", "Release count mismatch", f"ServiceNow expected {expected_count} changes but returned {summary.get('returned_change_count')}.", "Re-check the on-cycle release and resolve the missing records."))
        elif expected_count is None:
            if summary.get("release_context", True):
                issues.append(self._information(
                    "release",
                    "RELEASE_COUNT_NOT_PROVIDED",
                    "Release count not provided by ServiceNow",
                    "The related Change Requests were loaded directly, but the release record did not expose an authoritative expected count.",
                    "The returned CHGs remain included. Compare the scope with FSR when an authoritative count is available; no acknowledgment is required.",
                ))
            else:
                issues.append(self._information(
                    "release",
                    "RELEASE_COUNT_NOT_PROVIDED",
                    "Release count not applicable for this source",
                    "This source does not provide an authoritative FSR release count.",
                    "Review the returned records before finalization.",
                ))

        id_set = set(ids)
        graph: dict[int, list[int]] = defaultdict(list)
        for row in rows:
            row_id = int(row["row_id"])
            if row.get("override_dependency_missing"):
                issues.append(self._blocking("dependency", "OVERRIDE_PREDECESSOR_REMOVED", f"A dependency of row {row_id} was removed", "A manually selected predecessor is no longer in this release: " + ", ".join(row["override_dependency_missing"]), "Select the intended current predecessor before finalization.", row_key=row["row_key"]))
            for pred in self._numeric_predecessors(str(row.get("predecessors") or "")):
                if pred not in id_set:
                    issues.append(self._blocking("dependency", "MISSING_PREDECESSOR", f"Row {row_id} has a missing predecessor", f"Predecessor ID {pred} does not exist in the timeline.", "Select a valid predecessor.", row_key=row["row_key"]))
                elif pred == row_id:
                    issues.append(self._blocking("dependency", "SELF_PREDECESSOR", f"Row {row_id} depends on itself", "A task cannot list itself as a predecessor.", "Remove the self-reference.", row_key=row["row_key"]))
                else:
                    graph[pred].append(row_id)
        if self._has_cycle(ids, graph):
            issues.append(self._blocking("dependency", "CIRCULAR_DEPENDENCY", "Circular dependency found", "The predecessor chain contains a cycle.", "Correct the predecessor chain before finalization."))

        for row in rows:
            calculated = self._duration(row.get("start", ""), row.get("finish", ""))
            expected = int(row.get("duration_minutes", 0))
            if calculated is None or expected < 0:
                issues.append(self._blocking("time", "INVALID_TASK_TIME", f"Invalid timing on row {row['row_id']}", "A task must have valid start/finish times and a non-negative duration.", "Correct the task timing before finalization.", row_key=row["row_key"]))
            if calculated is not None and calculated != expected:
                issues.append(self._warning("time", "DURATION_MISMATCH", f"Duration mismatch on row {row['row_id']}", f"The displayed times equal {calculated} minutes but the row says {expected} minutes.", "Review the row timing.", row_key=row["row_key"]))
            if row.get("scope_review_required"):
                issues.append(self._warning("mapping", "POSSIBLE_DUPLICATE_SCOPE", f"Confirm the database scope on row {row['row_id']}", row.get("scope_review_reason") or "Multiple CHGs describe a similar operational scope; their source relationship is unverified.", "Confirm that these source CHGs support the same operation, or place distinct work separately.", row_key=row["row_key"]))

        by_anchor = {row.get("anchor"): row for row in rows}
        if "OUTAGE" in by_anchor:
            for anchor in ("SMOKE_TESTING", "SNOOZE_MAINTENANCE", "EXECUTE_GO_LIVE", "OUTAGE_ENDS"):
                if anchor not in by_anchor:
                    issues.append(self._blocking("dependency", "REQUIRED_ANCHOR_MISSING", "Required operational gate is missing", f"The outage profile is missing {anchor}.", "Restore the required operational gate before finalization."))
        self._require_pred(by_anchor, "SNOOZE_MAINTENANCE", "SMOKE_TESTING", issues, "Snooze Maintenance must wait for smoke testing.")
        self._require_pred(by_anchor, "EXECUTE_GO_LIVE", "SNOOZE_MAINTENANCE", issues, "Execute Go Live must wait for Snooze Maintenance.")
        self._require_pred(by_anchor, "OUTAGE_ENDS", "EXECUTE_GO_LIVE", issues, "Outage Ends must follow Execute Go Live.")

        included_changes = {
            item["change"]["number"]
            for item in change_items
            if item.get("included") and item.get("reviewer_status") != "excluded"
        }
        mapped = {ref for row in rows for ref in row.get("source_refs", [])}
        mapped.update(
            item["change"]["number"] for item in change_items
            if item.get("included") and item.get("reviewer_status") != "excluded"
            and (item.get("mapping") or {}).get("representation") == "reference_only"
            and (item.get("mapping") or {}).get("anchor") == "REFERENCE_ONLY"
        )
        for ticket in sorted(included_changes - mapped):
            issues.append(self._blocking("mapping", "INCLUDED_CHANGE_NOT_REPRESENTED", f"{ticket} is not represented", "The change has no timeline, aggregate, support, or explicit reference-only representation.", "Map the change or return to inclusion review.", source_ticket=ticket))

        for item in change_items:
            if not item.get("included") or item.get("reviewer_status") == "excluded":
                continue
            mapping = item.get("mapping") or {}
            readiness = item.get("readiness") or {}
            if mapping.get("manual_override_stale"):
                issues.append(self._warning(
                    "mapping", "MANUAL_OVERRIDE_SOURCE_CHANGED",
                    f"Recheck the placement of {item['change']['number']}",
                    "The source changed after its placement was manually confirmed. The prior placement is preserved for review.",
                    "Review the changed source and confirm or adjust its placement.",
                    source_ticket=item["change"]["number"],
                ))
            elif mapping.get("review_required") and item.get("reviewer_status") not in {"approve", "accept", "map_existing"}:
                issues.append(self._warning(
                    "mapping",
                    "PLACEMENT_REVIEW_REQUIRED",
                    f"Review the suggested placement for {item['change']['number']}",
                    "The change is represented in the working draft using a provisional slot because no high-confidence placement rule matched.",
                    "Review the current timeline and accept or adjust the suggested placement.",
                    source_ticket=item["change"]["number"],
                ))
            if readiness.get("missing_fields") or readiness.get("status") in {"attention", "emergency_attention"}:
                issues.append(self._information(
                    "source",
                    "SERVICENOW_ATTENTION_FLAG",
                    f"ServiceNow attention flag for {item['change']['number']}",
                    readiness.get("explanation", "ServiceNow information should be reviewed."),
                    "Review the source record as needed; the release-member change remains represented in the working draft.",
                ))

        for ticket in source_stale:
            issues.append(self._blocking("source", "SOURCE_RECORD_CHANGED", f"{ticket} changed in ServiceNow", "The source record was updated after this draft was reviewed.", "Re-check the release before finalizing.", source_ticket=ticket))

        # A classifier can recognize work whose phase is absent from the
        # selected profile. Its provisional execution slot still needs review.
        for row in rows:
            if row.get("source_type") != "change_provisional":
                continue
            for ticket in row.get("source_refs", []):
                if any(issue.source_ticket == ticket and issue.code in {"PLACEMENT_REVIEW_REQUIRED", "MANUAL_OVERRIDE_SOURCE_CHANGED"} for issue in issues):
                    continue
                issues.append(self._warning(
                    "mapping", "PLACEMENT_REVIEW_REQUIRED",
                    f"Confirm the execution slot for {ticket}",
                    "This work has a provisional slot because the selected profile has no matching operational phase.",
                    "Confirm the proposed timing and predecessors, or select the appropriate placement.",
                    row_key=row["row_key"], source_ticket=ticket,
                ))

        for finding in release_findings:
            issues.append(self._blocking(
                "release",
                finding.get("code", "RELEASE_REVALIDATION_FAILED"),
                finding.get("title", "Release changed in ServiceNow"),
                finding.get("description", "The confirmed release changed after this draft was reviewed."),
                finding.get("recommended_action", "Re-check the release and rebuild the draft before finalizing."),
            ))

        if not issues:
            issues.append(self._information("validation", "VALIDATION_COMPLETE", "No draft issues found", "The timeline passed structural, release, and source validation.", "No action is required."))
        return [issue.to_dict() for issue in issues]

    def _require_pred(self, by_anchor: dict[str, dict[str, Any]], target: str, required: str, issues: list[DraftIssue], description: str) -> None:
        target_row = by_anchor.get(target)
        required_row = by_anchor.get(required)
        if not target_row or not required_row:
            return
        preds = self._numeric_predecessors(str(target_row.get("predecessors") or ""))
        if int(required_row["row_id"]) not in preds:
            issues.append(self._blocking("dependency", "REQUIRED_PREDECESSOR_MISSING", description, f"Row {target_row['row_id']} does not include row {required_row['row_id']} as a predecessor.", "Add the required predecessor.", row_key=target_row["row_key"]))

    def _numeric_predecessors(self, value: str) -> list[int]:
        # Dependency IDs occur at the start of each expression. Lag values
        # such as +75 mins are durations, and SS dependencies remain real edges.
        return [int(token) for token in re.findall(r"(?:^|[,;])\s*(\d+)", value)]

    def _has_cycle(self, ids: list[int], graph: dict[int, list[int]]) -> bool:
        indegree = {node: 0 for node in ids}
        for children in graph.values():
            for child in children:
                indegree[child] += 1
        queue = deque(node for node, degree in indegree.items() if degree == 0)
        visited = 0
        while queue:
            node = queue.popleft()
            visited += 1
            for child in graph.get(node, []):
                indegree[child] -= 1
                if indegree[child] == 0:
                    queue.append(child)
        return visited != len(ids)

    def _duration(self, start: str, finish: str) -> int | None:
        try:
            start_dt = datetime.strptime(start.strip(), "%I:%M %p")
            finish_dt = datetime.strptime(finish.strip(), "%I:%M %p")
        except (ValueError, AttributeError):
            return None
        if finish_dt < start_dt:
            finish_dt += timedelta(days=1)
        return int((finish_dt - start_dt).total_seconds() // 60)

    def _blocking(self, category: str, code: str, title: str, description: str, action: str, *, row_key: str = "", source_ticket: str = "") -> DraftIssue:
        return DraftIssue(opaque_id("issue"), "blocking", category, code, title, description, action, row_key, source_ticket, True)

    def _warning(self, category: str, code: str, title: str, description: str, action: str, *, row_key: str = "", source_ticket: str = "") -> DraftIssue:
        return DraftIssue(opaque_id("issue"), "warning", category, code, title, description, action, row_key, source_ticket, False)

    def _information(self, category: str, code: str, title: str, description: str, action: str) -> DraftIssue:
        return DraftIssue(opaque_id("issue"), "information", category, code, title, description, action, blocking=False)
