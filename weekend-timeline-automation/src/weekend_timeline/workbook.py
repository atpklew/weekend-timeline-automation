from __future__ import annotations

from pathlib import Path
from typing import Any, Iterable
import json

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.table import Table, TableStyleInfo

from .utils import excel_safe


NAVY = "17365D"
NAVY_LIGHT = "DCE6F1"
BLUE = "D9E7F5"
YELLOW = "FFF200"
GREEN = "EAF5E7"
ORANGE = "FCE4D6"
RED = "F4CCCC"
GRAY = "F3F5F7"
DARK = "1F2937"
WHITE = "FFFFFF"
BORDER_COLOR = "C9D1D9"


class WorkbookWriter:
    def write(
        self,
        path: Path,
        *,
        rows: list[dict[str, Any]],
        release: dict[str, Any],
        summary: dict[str, Any],
        change_items: list[dict[str, Any]],
        issues: list[dict[str, Any]],
        mappings: list[dict[str, Any]],
        run_summary: dict[str, Any],
        artifact_label: str,
    ) -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        workbook = Workbook()
        timeline = workbook.active
        timeline.title = "Timeline Draft"
        self._write_timeline(timeline, rows, artifact_label)
        self._write_release_summary(workbook.create_sheet("Release Summary"), release, summary, run_summary)
        self._write_change_readiness(workbook.create_sheet("Change Readiness"), change_items)
        self._write_issue_review(workbook.create_sheet("Issue Review"), issues)
        self._write_source_coverage(
            workbook.create_sheet("Source Coverage"), rows, mappings, change_items,
            example_data=bool((release.get("raw") or {}).get("example_data") or run_summary.get("exampleData")),
        )
        self._write_candidate_review(workbook.create_sheet("Candidate Review"), change_items)
        self._write_change_mapping(workbook.create_sheet("Change Mapping"), mappings)
        self._write_run_summary(workbook.create_sheet("Run Summary"), run_summary)
        workbook.save(path)
        return path

    def _write_timeline(self, sheet, rows: list[dict[str, Any]], artifact_label: str) -> None:
        if artifact_label != "FINAL":
            sheet.merge_cells("A1:H1")
            cell = sheet["A1"]
            cell.value = f"{artifact_label} — Not approved for weekend execution"
            cell.fill = PatternFill("solid", fgColor=ORANGE)
            cell.font = Font(bold=True, color=DARK, size=12)
            cell.alignment = Alignment(horizontal="center")
            header_row = 2
        else:
            header_row = 1
        headers = ["ID", "Start", "Finish", "Duration", "Task Name", "Group", "Pred", "Notes"]
        for column, header in enumerate(headers, 1):
            cell = sheet.cell(header_row, column, header)
            cell.fill = PatternFill("solid", fgColor=WHITE)
            cell.font = Font(bold=True, color=DARK)
            cell.alignment = Alignment(horizontal="left", vertical="center")
            cell.border = self._border()
        for row_index, row in enumerate(rows, header_row + 1):
            values = [
                row["row_id"], row["start"], row["finish"], f"{row['duration_minutes']} mins",
                row["task_name"], row.get("group", ""), row.get("predecessors", ""), row.get("notes", ""),
            ]
            for column, value in enumerate(values, 1):
                cell = sheet.cell(row_index, column, self._excel_value(value))
                cell.alignment = Alignment(vertical="top", wrap_text=True)
                cell.border = self._border()
                if column in {1, 2, 3, 4, 7}:
                    cell.alignment = Alignment(horizontal="left", vertical="top", wrap_text=True)
            fill, bold, italic = self._timeline_style(row.get("row_style", "static"))
            for column in range(1, 9):
                cell = sheet.cell(row_index, column)
                if fill:
                    cell.fill = PatternFill("solid", fgColor=fill)
                cell.font = Font(bold=bold or column in {2, 3, 4, 5} and row.get("row_style") == "milestone", italic=italic, color=DARK)
        widths = {1: 7, 2: 13, 3: 13, 4: 12, 5: 42, 6: 27, 7: 18, 8: 62}
        for column, width in widths.items():
            sheet.column_dimensions[get_column_letter(column)].width = width
        sheet.freeze_panes = f"A{header_row + 1}"
        sheet.auto_filter.ref = f"A{header_row}:H{header_row + len(rows)}"
        sheet.sheet_view.showGridLines = False
        sheet.page_setup.orientation = "landscape"
        sheet.page_setup.fitToWidth = 1
        sheet.print_title_rows = f"{header_row}:{header_row}"
        sheet.print_area = f"A1:H{header_row + len(rows)}"

    def _write_release_summary(self, sheet, release: dict[str, Any], summary: dict[str, Any], run_summary: dict[str, Any]) -> None:
        source_mode = str(run_summary.get("sourceMode") or "release")
        historical = source_mode == "historical_week"
        recent_release = source_mode == "recent_releases"
        raw = release.get("raw") or {}
        release_context = raw.get("release_context") is not False

        if source_mode == "offline_reconstruction":
            title = "Offline Review Summary"
            source_identifier = release.get("number", "")
            source_label = "Supplied workbook reconstruction; no live API"
        elif historical:
            title = "Historical Week Summary"
            source_identifier = release.get("number", "")
            source_label = "Sunday-Friday historical pull"
        elif recent_release:
            title = "Recent Release Summary"
            source_identifier = release.get("number", "")
            source_label = "Direct rm_release date window"
        else:
            title = "Release Summary"
            source_identifier = release.get("number", "")
            source_label = "Confirmed on-cycle release"

        sheet["A1"] = title
        self._title(sheet["A1"])
        intake = run_summary.get("intakeWindow") or {}
        items = [
            ("Source identifier", source_identifier),
            ("Source mode", source_label),
            ("Saturday date", run_summary.get("weekendDate", "")),
            ("Timeline window", f"{release.get('planned_start','')} — {release.get('planned_end','')}"),
        ]
        if recent_release:
            items.extend([
                ("Release discovery window", raw.get("recent_release_window_start", "")),
                ("Release date field", raw.get("recent_release_start_field", "")),
                ("Release discovery query", raw.get("recent_release_query", "")),
            ])
        if historical:
            items.extend([
                ("Intake start", intake.get("intakeStart", "")),
                ("Intake end", intake.get("intakeEnd", "")),
            ])
            if historical:
                items.append(("Saturday late requests", "Included" if intake.get("includeSaturdayLate") else "Excluded"))
        else:
            items.append(("Freeze deadline", run_summary.get("freezeDeadline", "")))
        non_release_source = historical
        items.extend([
            (("Expected source-record count" if non_release_source else "Expected change count"), summary.get("expected_change_count") if summary.get("expected_change_count") is not None else "Not provided"),
            (("Returned source-record count" if non_release_source else "Returned change count"), summary.get("returned_change_count", 0)),
            (("Included source records" if non_release_source else "Included changes"), summary.get("included", 0)),
            ("Automatically placed", summary.get("auto_placed", 0)),
            ("Automatically grouped", summary.get("auto_grouped", 0)),
            ("Reference only", summary.get("reference_only", 0)),
            ("Reference-only source records", ", ".join(
                str(item.get("changeNumber") or "")
                for item in summary.get("included_changes", [])
                if item.get("representation") == "reference_only" or item.get("anchor") == "REFERENCE_ONLY"
            )),
            ("Placement review", summary.get("needs_review", 0)),
            ("ServiceNow attention flags", summary.get("attention_flags", 0)),
            ("Reviewer excluded", summary.get("manually_excluded", summary.get("reviewer_excluded", 0))),
            ("Final timeline rows", summary.get("final_row_count", 0)),
            ("Profile", run_summary.get("profileName", "")),
            ("Draft revision", run_summary.get("draftRevision", 0)),
            ("Generated at", run_summary.get("generatedAt", "")),
        ])
        self._key_value_table(sheet, 3, items)
        sheet.column_dimensions["A"].width = 30
        sheet.column_dimensions["B"].width = 85
        sheet.sheet_view.showGridLines = False

    def _write_change_readiness(self, sheet, change_items: list[dict[str, Any]]) -> None:
        headers = [
            "Source record", "Source table", "Target CI", "Summary", "Owning team",
            "Planned start", "Planned end", "Release membership", "Working draft",
            "Automation result", "Suggested anchor", "Confidence", "Placement review",
            "ServiceNow attention", "Freeze information", "Explanation",
        ]
        rows = []
        for item in change_items:
            change = item["change"]
            readiness = item["readiness"]
            mapping = item.get("mapping") or {}
            rows.append([
                change["number"], (change.get("raw") or {}).get("source_table", "change_request"),
                change.get("target_ci", ""), change.get("short_description", ""),
                change.get("assignment_group", ""), change.get("planned_start", ""), change.get("planned_end", ""),
                "Confirmed release member" if readiness.get("release_member", True) else "Other source",
                "Included" if item.get("included") else "Reviewer excluded",
                str(mapping.get("automation_status") or "needs_review").replace("_", " ").title(),
                ", ".join(mapping.get("anchors") or [mapping.get("anchor", "")]), mapping.get("confidence", 0),
                "Yes" if mapping.get("review_required") else "No",
                ", ".join(readiness.get("missing_fields", [])),
                readiness.get("historical_evidence", "").replace("_", " ").title(),
                readiness.get("explanation", ""),
            ])
        self._table_sheet(sheet, "Change Readiness", headers, rows, "ChangeReadinessTable")

    def _write_issue_review(self, sheet, issues: list[dict[str, Any]]) -> None:
        headers = ["Issue ID", "Severity", "Code", "Affected row", "Source ticket", "Description", "Recommended action", "Status", "Resolution", "Reviewer", "Reviewed at"]
        rows = [
            [
                issue.get("issue_id", ""), issue.get("severity", ""), issue.get("code", ""),
                issue.get("row_key", ""), issue.get("source_ticket", ""), issue.get("description", ""),
                issue.get("recommended_action", ""), issue.get("status", ""), issue.get("resolution_comment", ""),
                issue.get("resolved_by", ""), issue.get("resolved_at", ""),
            ]
            for issue in issues
        ]
        self._table_sheet(sheet, "Issue Review", headers, rows, "IssueReviewTable")

    def _write_source_coverage(
        self,
        sheet,
        rows: list[dict[str, Any]],
        mappings: list[dict[str, Any]],
        change_items: list[dict[str, Any]],
        *,
        example_data: bool = False,
    ) -> None:
        headers = [
            "Timeline row", "Anchor", "Source type", "Source references",
            "Live source pulled", "Context matched", "Live source verified",
            "Verification status", "Notes",
        ]
        item_by_number = {item["change"]["number"]: item for item in change_items}
        mappings_by_number: dict[str, list[dict[str, Any]]] = {}
        for mapping in mappings:
            mappings_by_number.setdefault(str(mapping.get("changeNumber") or ""), []).append(mapping)
        rows_out = []
        represented_sources: set[str] = set()
        for row in rows:
            refs = list(row.get("source_refs", []))
            represented_sources.update(refs)
            if not refs:
                rows_out.append([
                    row["row_id"], row.get("anchor", ""), row.get("source_type", "profile"),
                    "", "Not applicable", "Not applicable", "Profile row",
                    "Operational profile row", "No direct ServiceNow source is required for this recurring operational step.",
                ])
                continue

            pulled = [ref for ref in refs if self._has_source_evidence(item_by_number.get(ref), example_data=example_data)]
            context_matched = []
            verified = []
            notes = []
            for ref in refs:
                item = item_by_number.get(ref)
                if not item:
                    notes.append(f"{ref}: not present in the reviewed ServiceNow snapshot")
                    continue
                matched = any(
                    str(mapping.get("targetRow") or "") == row.get("row_key") or (
                        mapping.get("suggestedAnchor") == row.get("anchor")
                        and str(mapping.get("targetRow") or "") not in {"excluded", "review", "reference_only", ""}
                    )
                    for mapping in mappings_by_number.get(ref, [])
                )
                if matched:
                    context_matched.append(ref)
                is_verified = ref in pulled and bool(item.get("included", True)) and item.get("reviewer_status") != "excluded" and matched
                if is_verified:
                    verified.append(ref)
                else:
                    notes.append(f"{ref}: {'pulled but placement is not verified' if ref in pulled else 'no fetched raw ServiceNow evidence; not live verified'}")

            if len(verified) == len(refs):
                status = "Verified"
            elif verified:
                status = "Partially verified"
            elif pulled:
                status = "Pulled; placement not verified"
            elif any(ref in item_by_number for ref in refs):
                status = "Source context only; not live verified"
            else:
                status = "Source not pulled"

            rows_out.append([
                row["row_id"],
                row.get("anchor", ""),
                row.get("source_type", "profile"),
                ", ".join(refs),
                "Yes" if len(pulled) == len(refs) else ("Partial" if pulled else "No"),
                "Yes" if len(context_matched) == len(refs) else ("Partial" if context_matched else "No"),
                "Yes" if len(verified) == len(refs) else ("Partial" if verified else "No"),
                status,
                "; ".join(notes),
            ])

        # Coverage includes release references even when they intentionally do
        # not create an execution row on the operational timeline.
        for source_number, item in item_by_number.items():
            if source_number in represented_sources:
                continue
            mapping = item.get("mapping") or {}
            source_mappings = mappings_by_number.get(source_number, [])
            reference_only = mapping.get("representation") == "reference_only" or any(
                entry.get("representation") == "reference_only" for entry in source_mappings
            )
            included = bool(item.get("included", True)) and item.get("reviewer_status") != "excluded"
            pulled = self._has_source_evidence(item, example_data=example_data)
            if reference_only and included:
                status = "Accounted for; reference only" if pulled else "Reference only; not live verified"
                source_type = "change_reference"
                context = "Yes"
                verified = "Yes" if pulled else "No"
                reason = mapping.get("reason") or "Release reference; no execution row is required."
            elif not included:
                status = "Reviewer excluded"
                source_type = "change_excluded"
                context = "Not applicable"
                verified = "Not applicable"
                reason = item.get("reviewer_comment") or "Excluded from the working draft by the reviewer."
            else:
                status = "Pulled; placement not verified"
                source_type = "change_unplaced"
                context = "No"
                verified = "No"
                reason = mapping.get("reason") or "No execution row or reference-only representation was found."
            rows_out.append([
                "", "REFERENCE_ONLY" if reference_only else mapping.get("anchor", ""),
                source_type, source_number, "Yes" if pulled else "No", context, verified, status, reason,
            ])
        self._table_sheet(sheet, "Source Coverage", headers, rows_out, "SourceCoverageTable")

    @staticmethod
    def _has_source_evidence(item: dict[str, Any] | None, *, example_data: bool = False) -> bool:
        if not item or example_data:
            return False
        change = item.get("change") or {}
        raw = change.get("raw") or {}
        if any(raw.get(flag) for flag in ("example_data", "fixture", "synthetic", "illustrative")):
            return False
        # Normalized fields or a target PDF alone do not establish a live pull.
        # The preserved API snapshot must identify the same source record.
        return bool(
            change.get("sys_id")
            and raw.get("sys_id") == change.get("sys_id")
            and raw.get("number") == change.get("number")
        )

    def _write_candidate_review(self, sheet, change_items: list[dict[str, Any]]) -> None:
        headers = ["Source record", "Source table", "Target CI", "Summary", "Automation result", "Representation", "Attention flags", "Suggested anchor", "Confidence", "Review status", "Reviewer comment", "Explanation"]
        rows = []
        for item in change_items:
            change = item["change"]
            readiness = item.get("readiness") or {}
            mapping = item.get("mapping") or {}
            is_exception = bool(mapping.get("review_required")) or bool(readiness.get("missing_fields")) or item.get("reviewer_status") in {"excluded", "needs_info"}
            if not is_exception and mapping.get("representation") != "reference_only":
                continue
            rows.append([
                change["number"], (change.get("raw") or {}).get("source_table", "change_request"),
                change.get("target_ci", ""), change.get("short_description", ""),
                mapping.get("automation_status", "needs_review"), mapping.get("representation", ""),
                ", ".join(readiness.get("missing_fields", [])),
                ", ".join(mapping.get("anchors") or [mapping.get("anchor", "")]),
                mapping.get("confidence", 0), item.get("reviewer_status", "pending"),
                item.get("reviewer_comment", ""), mapping.get("reason", ""),
            ])
        self._table_sheet(sheet, "Candidate Review", headers, rows, "CandidateReviewTable")

    def _write_change_mapping(self, sheet, mappings: list[dict[str, Any]]) -> None:
        headers = ["Source record", "Target CI", "Suggested anchor", "Representation", "Target row", "Automation result", "Confidence", "Review required", "Rule", "Source delta", "Reason"]
        rows = [[
            m.get("changeNumber", ""), m.get("targetCI", ""), m.get("suggestedAnchor", ""),
            m.get("representation", ""), m.get("targetRow", ""), m.get("automationStatus", ""),
            m.get("confidence", 0), "Yes" if m.get("reviewRequired") else "No", m.get("ruleId", ""),
            m.get("deltaStatus", ""), m.get("reason", ""),
        ] for m in mappings]
        self._table_sheet(sheet, "Change Mapping", headers, rows, "ChangeMappingTable")

    def _write_run_summary(self, sheet, run_summary: dict[str, Any]) -> None:
        sheet["A1"] = "Run Summary"
        self._title(sheet["A1"])
        items = [(key, value) for key, value in run_summary.items()]
        self._key_value_table(sheet, 3, items)
        sheet.column_dimensions["A"].width = 30
        sheet.column_dimensions["B"].width = 80
        sheet.sheet_view.showGridLines = False

    def _table_sheet(self, sheet, title: str, headers: list[str], rows: list[list[Any]], table_name: str) -> None:
        sheet["A1"] = title
        self._title(sheet["A1"])
        header_row = 3
        for column, header in enumerate(headers, 1):
            cell = sheet.cell(header_row, column, header)
            cell.fill = PatternFill("solid", fgColor=NAVY)
            cell.font = Font(bold=True, color=WHITE)
            cell.alignment = Alignment(vertical="center", wrap_text=True)
        for row_index, row in enumerate(rows, header_row + 1):
            for column, value in enumerate(row, 1):
                cell = sheet.cell(row_index, column, self._excel_value(value))
                cell.alignment = Alignment(vertical="top", wrap_text=True)
                cell.border = self._border()
        if rows:
            ref = f"A{header_row}:{get_column_letter(len(headers))}{header_row + len(rows)}"
            table = Table(displayName=table_name, ref=ref)
            table.tableStyleInfo = TableStyleInfo(name="TableStyleMedium2", showRowStripes=True, showFirstColumn=False, showLastColumn=False)
            sheet.add_table(table)
        sheet.freeze_panes = f"A{header_row + 1}"
        for index, header in enumerate(headers, 1):
            width = min(max(len(header) + 4, 14), 40)
            if header.lower() in {"summary", "description", "explanation", "recommended action", "reason"}:
                width = 48
            sheet.column_dimensions[get_column_letter(index)].width = width
        sheet.sheet_view.showGridLines = False

    def _key_value_table(self, sheet, start_row: int, items: Iterable[tuple[str, Any]]) -> None:
        for offset, (label, value) in enumerate(items):
            row = start_row + offset
            sheet.cell(row, 1, label).font = Font(bold=True, color=DARK)
            sheet.cell(row, 1).fill = PatternFill("solid", fgColor=GRAY)
            sheet.cell(row, 2, self._excel_value(value))
            for column in (1, 2):
                sheet.cell(row, column).border = self._border()
                sheet.cell(row, column).alignment = Alignment(vertical="top", wrap_text=True)


    def _excel_value(self, value: Any) -> Any:
        """Convert structured runtime values into Excel-safe scalar values."""
        if isinstance(value, (dict, list, tuple, set)):
            return excel_safe(json.dumps(value, ensure_ascii=False, indent=2, default=str))
        return excel_safe(value)

    def _title(self, cell) -> None:
        cell.font = Font(bold=True, size=16, color=NAVY)

    def _border(self) -> Border:
        thin = Side(style="thin", color=BORDER_COLOR)
        return Border(left=thin, right=thin, top=thin, bottom=thin)

    def _timeline_style(self, row_style: str) -> tuple[str | None, bool, bool]:
        if row_style == "milestone":
            return YELLOW, True, False
        if row_style == "dynamic":
            return BLUE, True, False
        if row_style == "dynamic_review":
            return ORANGE, True, False
        if row_style == "post_go_live":
            return GREEN, False, True
        return None, False, False
