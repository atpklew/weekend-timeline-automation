from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import TYPE_CHECKING, Any

from .config import Settings
from .models import ChangeRecord, ReleaseRecord
from .utils import first_nonempty

if TYPE_CHECKING:
    from .servicenow import ServiceNowClient


@dataclass(frozen=True)
class WeekWindow:
    weekend_date: str
    intake_start_date: str
    intake_end_date: str
    intake_start_ts: str
    intake_end_ts: str
    include_saturday_late: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "weekendDate": self.weekend_date,
            "intakeStartDate": self.intake_start_date,
            "intakeEndDate": self.intake_end_date,
            "intakeStart": self.intake_start_ts,
            "intakeEnd": self.intake_end_ts,
            "includeSaturdayLate": self.include_saturday_late,
        }


@dataclass
class WeeklyPullResult:
    release: ReleaseRecord
    changes: list[ChangeRecord]
    window: WeekWindow
    excluded: list[dict[str, Any]]
    parent_count: int
    task_count: int
    change_request_count: int = 0
    source_warnings: list[str] | None = None


def sunday_friday_window(weekend_date: str, *, include_saturday_late: bool = False) -> WeekWindow:
    try:
        target = date.fromisoformat(weekend_date)
    except ValueError as exc:
        raise ValueError("Choose a valid Saturday date in YYYY-MM-DD format.") from exc
    if target.weekday() != 5:
        raise ValueError("Historical weekly mode requires a Saturday date.")
    start = target - timedelta(days=6)
    end = target if include_saturday_late else target - timedelta(days=1)
    return WeekWindow(
        weekend_date=target.isoformat(),
        intake_start_date=start.isoformat(),
        intake_end_date=end.isoformat(),
        intake_start_ts=f"{start.isoformat()} 00:00:00",
        intake_end_ts=f"{end.isoformat()} 23:59:59",
        include_saturday_late=include_saturday_late,
    )


def suggest_weekly_mapping(change: ChangeRecord) -> dict[str, str]:
    text = _search_text(change)

    if _has(text, "architect user help", "userhelp"):
        return _mapping("ARCHITECT_USER_HELP", "individual", "Architect User Help deployment detected from the weekly candidate.", "ARCHITECT_USER_HELP")
    if "architect" in text and _has(text, "mode2", "mode 2", "deployment", "release"):
        return _mapping("ARCHITECT_TOOL_MODE2", "individual", "Architect Mode2 deployment detected from the weekly candidate.", "ARCHITECT_MODE2")
    if _is_prod_db(text):
        return _mapping("PROD_DB_CHANGE", "individual", "Production database work that belongs after DBAPC backup.", "PROD_DB_CHANGE")
    if _has(text, "utst", "gtst", "rtst") and _has(text, "db2", "database", "overlib", "db change"):
        return _mapping("RTST_DB_CHANGE", "aggregate", "Non-production database work supporting the RTST deployment block.", "RTST_DB_CHANGE")
    if _has(text, "all adds", "all-adds"):
        return _mapping("ALL_ADDS", "aggregate", "All Adds activity supports the standard post-go-live All Adds row.", "ALL_ADDS")
    if _has(text, "dds aft", "distribution processing", "mode1", "mode 1", "distributed deployment", "distributed applications"):
        return _mapping("PROD_DISTRIBUTED_MODE1", "aggregate", "Production distributed deployment candidate.", "PROD_DISTRIBUTED_MODE1")
    if _has(text, "cobol", "tranlib", "transfer super macro", "mainframe transfer", "move m"):
        if _has(text, "prod", "production", "new way"):
            return _mapping("PROD_MAINFRAME_COBOL", "aggregate", "Production mainframe transfer candidate.", "PROD_MAINFRAME_COBOL")
        return _mapping("RTST_MAINFRAME_COBOL", "aggregate", "RTST/UTST/GTST mainframe transfer candidate.", "RTST_MAINFRAME_COBOL")
    if _has(text, "control-m", "control m", "mft"):
        return _mapping("CONTROL_M_MFT", "aggregate", "Control-M or managed-file-transfer work supports the outage resource block.", "CONTROL_M_MFT")
    if _has(text, "eks", "kubernetes"):
        return _mapping("EKS_WORK", "aggregate", "EKS work supports the distributed deployment block.", "EKS_WORK")
    if _has(text, "messaging", "mq ", "mqseries"):
        return _mapping("MESSAGING_WORK", "aggregate", "Messaging work supports the post-deployment validation row.", "MESSAGING_WORK")
    if _is_noise(text):
        return _mapping("NON_TIMELINE", "excluded", "The record appears to be general support work rather than Saturday outage work.", "NON_TIMELINE")
    if _has(text, "saturday", "outage", "prod", "production", "deployment", "ftp", "subscription", "rass", "westjet", "joblib", "overlib"):
        return _mapping("CANDIDATE_REVIEW", "candidate", "The record may affect the weekend but needs a reviewer-selected placement.", "MANUAL_REVIEW")
    return _mapping("CANDIDATE_REVIEW", "candidate", "No deterministic historical-week placement rule matched.", "MANUAL_REVIEW")


class WeeklySourcePuller:
    """Pull Sunday-Friday DEV candidates without depending on an FSR release record."""

    def __init__(self, client: ServiceNowClient, settings: Settings):
        self.client = client
        self.settings = settings
        self._option_cache: dict[str, dict[str, str]] = {}
        self._question_cache: dict[str, dict[str, str]] = {}
        self._window_excluded: list[dict[str, Any]] = []
        self._source_warnings: list[str] = []

    def pull(self, weekend_date: str, *, include_saturday_late: bool | None = None) -> WeeklyPullResult:
        include_sat = self.settings.week_pull_include_saturday_late if include_saturday_late is None else include_saturday_late
        window = sunday_friday_window(weekend_date, include_saturday_late=include_sat)
        self._window_excluded = []
        self._source_warnings = []
        parents = self._pull_parents(window)
        parent_numbers: set[str] = set()
        child_numbers: set[str] = set()
        change_records: list[ChangeRecord] = []
        excluded: list[dict[str, Any]] = []

        for parent in parents:
            number = str(parent.get("number") or parent.get("task_effective_number") or parent.get("sys_id") or "")
            sys_id = str(parent.get("sys_id") or "")
            parent_numbers.add(number)
            variables: list[dict[str, str]] = []
            children: list[dict[str, Any]] = []
            attachments: list[dict[str, Any]] = []
            if self.settings.week_pull_fetch_variables and sys_id:
                variables = self._pull_variables(sys_id)
            if self.settings.week_pull_fetch_child_tasks and sys_id:
                children = self.client.query_table(
                    "sc_task",
                    f"parent={sys_id}^ORDERBYnumber",
                    label=f"week_child_tasks_{number}",
                    limit=self.settings.week_pull_child_limit,
                )
                child_numbers.update(str(row.get("number") or "") for row in children if row.get("number"))
            if self.settings.week_pull_fetch_attachments and sys_id:
                attachments = self.client.query_table(
                    "sys_attachment",
                    f"table_sys_id={sys_id}^ORDERBYfile_name",
                    label=f"week_attachments_{number}",
                    limit=self.settings.week_pull_attachment_limit,
                )
            record = self._normalize_parent(parent, variables, children, attachments)
            mapping = suggest_weekly_mapping(record)
            record.raw["weekly_mapping"] = mapping
            if mapping["representation"] == "excluded":
                excluded.append(_excluded(record, "filtered_non_timeline_parent"))
            else:
                change_records.append(record)

        change_request_added = 0
        if self.settings.week_pull_fetch_change_requests:
            for change_row in self._pull_change_requests(window):
                record = self._normalize_change_request(change_row)
                mapping = suggest_weekly_mapping(record)
                record.raw["weekly_mapping"] = mapping
                if mapping["representation"] == "excluded":
                    excluded.append(_excluded(record, "filtered_non_timeline_change"))
                else:
                    change_records.append(record)
                    change_request_added += 1

        task_rows = self._pull_tasks(window)
        task_added = 0
        for task in task_rows:
            number = str(task.get("number") or task.get("task_effective_number") or task.get("sys_id") or "")
            if number in child_numbers or number in parent_numbers:
                continue
            record = self._normalize_task(task)
            if record is None:
                continue
            mapping = suggest_weekly_mapping(record)
            record.raw["weekly_mapping"] = mapping
            if mapping["representation"] == "excluded":
                excluded.append(_excluded(record, "filtered_non_timeline_task"))
                continue
            change_records.append(record)
            task_added += 1

        excluded.extend(self._window_excluded)
        change_records = _dedupe_changes(change_records)
        target = date.fromisoformat(window.weekend_date)
        next_day = target + timedelta(days=1)
        release = ReleaseRecord(
            number=f"WEEK-{window.weekend_date}",
            sys_id=f"historical-week-{window.weekend_date}",
            cycle_type="Historical Sunday-Friday pull",
            state="DEV historical review",
            planned_start=f"{window.weekend_date} 17:30:00",
            planned_end=f"{next_day.isoformat()} 00:30:00",
            expected_change_count=len(change_records),
            raw={
                "source_mode": "historical_week",
                "selection_method": "sunday_friday_submission_window",
                "window": window.to_dict(),
                "excludedCount": len(excluded),
                "parentRecords": len(parents),
                "standaloneTasks": task_added,
                "changeRequests": change_request_added,
                "sourceWarnings": self._source_warnings,
                "serviceNowEnvironment": self.settings.snow_environment,
                "serviceNowInstance": self.settings.snow_base_url,
            },
        )
        return WeeklyPullResult(
            release=release,
            changes=change_records,
            window=window,
            excluded=excluded,
            parent_count=len(parents),
            task_count=task_added,
            change_request_count=change_request_added,
            source_warnings=list(self._source_warnings),
        )

    def _pull_parents(self, window: WeekWindow) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        for field in self.settings.week_pull_parent_date_fields:
            query = (
                f"cat_item={self.settings.week_pull_cat_item_sys_id}"
                f"^{field}>={window.intake_start_ts}"
                f"^{field}<={window.intake_end_ts}"
                f"^ORDERBYASC{field}"
            )
            rows.extend(
                self.client.query_table(
                    "sc_req_item",
                    query,
                    label=f"historical_week_parents_{field}",
                    limit=self.settings.week_pull_parent_limit,
                )
            )
        return self._enforce_window(_dedupe_rows(rows), window, source_table="sc_req_item")

    def _pull_change_requests(self, window: WeekWindow) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        try:
            for field in self.settings.week_pull_change_date_fields:
                query = f"{field}>={window.intake_start_ts}^{field}<={window.intake_end_ts}^ORDERBYASC{field}"
                rows.extend(
                    self.client.query_table(
                        "change_request",
                        query,
                        label=f"historical_week_changes_{field}",
                        limit=self.settings.week_pull_change_limit,
                    )
                )
        except Exception as exc:
            self._source_warnings.append(f"change_request was not available for this DEV pull: {type(exc).__name__}: {exc}")
            return []
        return self._enforce_window(_dedupe_rows(rows), window, source_table="change_request")

    def _pull_tasks(self, window: WeekWindow) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        mode = self.settings.week_pull_task_query_mode
        keywords = list(self.settings.week_pull_task_keywords)
        if mode == "broad" or not keywords:
            for field in self.settings.week_pull_task_date_fields:
                query = f"{field}>={window.intake_start_ts}^{field}<={window.intake_end_ts}^ORDERBYASC{field}"
                rows.extend(
                    self.client.query_table(
                        "sc_task",
                        query,
                        label=f"historical_week_tasks_{field}_broad",
                        limit=self.settings.week_pull_task_limit,
                    )
                )
        else:
            for date_field in self.settings.week_pull_task_date_fields:
                for text_field in self.settings.week_pull_task_text_fields:
                    for chunk_index, chunk in enumerate(_chunks(keywords, self.settings.week_pull_keyword_chunk_size), 1):
                        text_query = f"{text_field}LIKE{chunk[0]}" + "".join(
                            f"^OR{text_field}LIKE{keyword}" for keyword in chunk[1:]
                        )
                        query = (
                            f"{date_field}>={window.intake_start_ts}"
                            f"^{date_field}<={window.intake_end_ts}"
                            f"^{text_query}^ORDERBYASC{date_field}"
                        )
                        rows.extend(
                            self.client.query_table(
                                "sc_task",
                                query,
                                label=f"historical_week_tasks_{date_field}_{text_field}_chunk{chunk_index}",
                                limit=self.settings.week_pull_task_limit,
                            )
                        )
        return self._enforce_window(_dedupe_rows(rows), window, source_table="sc_task")

    def _enforce_window(
        self,
        rows: list[dict[str, Any]],
        window: WeekWindow,
        *,
        source_table: str,
    ) -> list[dict[str, Any]]:
        included: list[dict[str, Any]] = []
        for row in rows:
            observed = str(row.get("opened_at") or row.get("sys_created_on") or "")[:10]
            if observed and window.intake_start_date <= observed <= window.intake_end_date:
                included.append(row)
                continue
            self._window_excluded.append({
                "ticket": str(row.get("number") or row.get("task_effective_number") or row.get("sys_id") or ""),
                "sysId": str(row.get("sys_id") or ""),
                "sourceTable": source_table,
                "openedAt": str(row.get("opened_at") or ""),
                "reason": f"outside_week_window_{observed or 'blank'}",
                "summary": str(row.get("short_description") or ""),
            })
        return included

    def _pull_variables(self, parent_sys_id: str) -> list[dict[str, str]]:
        mtom_rows = self.client.query_table(
            "sc_item_option_mtom",
            f"request_item={parent_sys_id}",
            label=f"week_variables_{parent_sys_id}",
            limit=self.settings.week_pull_variable_limit,
        )
        option_ids = list(dict.fromkeys(
            option_id
            for row in mtom_rows
            if _is_sys_id(option_id := (_raw_value(row, "sc_item_option") or _raw_value(row, "value")))
        ))
        self._load_options(option_ids)
        return [self._option_cache[option_id] for option_id in option_ids if option_id in self._option_cache]

    def _load_options(self, option_ids: list[str]) -> None:
        unresolved = [option_id for option_id in option_ids if option_id not in self._option_cache]
        if not unresolved:
            return
        option_rows: dict[str, dict[str, Any]] = {}
        for chunk_index, chunk in enumerate(_chunks(unresolved, 50), 1):
            rows = self.client.query_table(
                "sc_item_option",
                "sys_idIN" + ",".join(chunk),
                label=f"week_options_batch_{chunk_index}",
                limit=len(chunk),
            )
            for row in rows:
                sys_id = _raw_value(row, "sys_id") or str(row.get("sys_id") or "")
                if sys_id:
                    option_rows[sys_id] = row

        question_ids = list(dict.fromkeys(
            question_id
            for row in option_rows.values()
            if _is_sys_id(question_id := (_raw_value(row, "item_option_new") or _raw_value(row, "question")))
        ))
        self._load_questions(question_ids)

        for option_id in unresolved:
            row = option_rows.get(option_id)
            if row is None:
                self._option_cache[option_id] = {"questionName": "", "questionText": "", "value": "", "rawValue": ""}
                continue
            question_id = _raw_value(row, "item_option_new") or _raw_value(row, "question")
            question = self._question_cache.get(question_id, {"name": "", "label": ""})
            raw = _raw_value(row, "value")
            display = str(row.get("value") or raw or "")
            self._option_cache[option_id] = {
                "questionName": _norm_key(question.get("name") or str(row.get("name") or row.get("variable_name") or "")),
                "questionText": question.get("label") or str(row.get("question_text") or row.get("label") or ""),
                "value": _clean(display or raw),
                "rawValue": raw,
            }

    def _load_questions(self, question_ids: list[str]) -> None:
        unresolved = [question_id for question_id in question_ids if question_id not in self._question_cache]
        for chunk_index, chunk in enumerate(_chunks(unresolved, 50), 1):
            rows = self.client.query_table(
                "item_option_new",
                "sys_idIN" + ",".join(chunk),
                label=f"week_questions_batch_{chunk_index}",
                limit=len(chunk),
            )
            for row in rows:
                sys_id = _raw_value(row, "sys_id") or str(row.get("sys_id") or "")
                if not sys_id:
                    continue
                self._question_cache[sys_id] = {
                    "name": str(row.get("name") or row.get("variable_name") or ""),
                    "label": str(row.get("question_text") or row.get("label") or row.get("text") or ""),
                }
        for question_id in unresolved:
            self._question_cache.setdefault(question_id, {"name": "", "label": ""})

    def _normalize_parent(
        self,
        parent: dict[str, Any],
        variables: list[dict[str, str]],
        children: list[dict[str, Any]],
        attachments: list[dict[str, Any]],
    ) -> ChangeRecord:
        var_map: dict[str, str] = {}
        for variable in variables:
            name = _norm_key(variable.get("questionName") or variable.get("questionText") or "")
            value = _clean(variable.get("value") or "")
            if name and value:
                var_map[name] = value

        number = str(parent.get("number") or parent.get("task_effective_number") or parent.get("sys_id") or "")
        sys_id = str(parent.get("sys_id") or "")
        short_description = str(parent.get("short_description") or "")
        assignment_group = str(parent.get("assignment_group") or parent.get("u_assignment_group") or "")
        if not assignment_group and children:
            counts = Counter(str(row.get("assignment_group") or "") for row in children if row.get("assignment_group"))
            if counts:
                assignment_group = counts.most_common(1)[0][0]
        summary = _first(
            var_map.get("brief_description"),
            var_map.get("brief_description_"),
            str(parent.get("description") or ""),
            short_description,
        )
        start_date = _first(
            var_map.get("request_start_date"),
            str(parent.get("u_spr_start_date") or ""),
            str(parent.get("opened_at") or "")[:10],
        )
        start_time = _first(var_map.get("request_start_time"), str(parent.get("u_spr_start_time") or ""))
        special = _first(var_map.get("special_instructions"), var_map.get("special_instruction"))
        child_numbers = [str(row.get("number") or "") for row in children if row.get("number")]
        attachment_names = [str(row.get("file_name") or "") for row in attachments if row.get("file_name")]
        notes_parts: list[str] = []
        if special:
            notes_parts.append(f"Special Instructions: {special}")
        if child_numbers:
            notes_parts.append("Child tasks: " + ", ".join(child_numbers))
        if attachment_names:
            notes_parts.append("Attachments: " + ", ".join(attachment_names))
        notes = "\n".join(notes_parts)
        target_ci = _first(
            str(parent.get("cmdb_ci") or ""),
            str(parent.get("configuration_item") or ""),
            str(parent.get("u_service") or ""),
            var_map.get("job_environment"),
        )
        planned_start = _planned_start(start_date, start_time)
        raw = {
            **parent,
            "source_table": "sc_req_item",
            "weekly_source": True,
            "variables": var_map,
            "raw_variables": variables,
            "child_tasks": children,
            "attachments": attachments,
            "start_date": start_date,
            "start_time": start_time,
            "special_instructions": special,
            "notes": notes,
        }
        return ChangeRecord(
            number=number,
            sys_id=sys_id,
            short_description=summary,
            target_ci=target_ci,
            state=str(parent.get("state") or parent.get("stage") or ""),
            change_type="Historical weekly candidate",
            subtype="",
            assignment_group=assignment_group,
            planned_start=planned_start,
            planned_end="",
            implementation_plan=special or notes,
            backout_plan="",
            test_plan="",
            dependencies="",
            approval="Historical review",
            emergency_justification="",
            director_approval="",
            rm_approval="",
            tier1_confirmation="",
            risk_impact="",
            sys_updated_on=str(parent.get("sys_updated_on") or ""),
            sys_mod_count=str(parent.get("sys_mod_count") or ""),
            raw=raw,
        )

    def _normalize_change_request(self, row: dict[str, Any]) -> ChangeRecord:
        record = self.client._change_from_row(row, source_table="change_request")
        record.raw = {**record.raw, "weekly_source": True}
        if not record.planned_start:
            record.planned_start = self.client._machine_datetime(row, ["opened_at"])
        return record

    def _normalize_task(self, task: dict[str, Any]) -> ChangeRecord | None:
        number = str(task.get("number") or task.get("task_effective_number") or task.get("sys_id") or "")
        summary = str(task.get("short_description") or "")
        if re.match(r"^Special Processing Request - (Execute|Schedule) Job", summary, re.I):
            return None
        notes_parts: list[str] = []
        for label, field in (
            ("Description", "description"),
            ("Work notes", "work_notes"),
            ("Comments", "comments"),
            ("Comments/work notes", "comments_and_work_notes"),
        ):
            value = str(task.get(field) or "")
            if value:
                notes_parts.append(f"{label}: {value[:1500]}")
        refs = [f"{field}: {task.get(field)}" for field in ("parent", "request_item", "request") if task.get(field)]
        if refs:
            notes_parts.append("Refs: " + "; ".join(refs))
        opened = str(task.get("opened_at") or task.get("sys_created_on") or "")
        raw = {**task, "source_table": "sc_task", "weekly_source": True, "notes": "\n".join(notes_parts)}
        return ChangeRecord(
            number=number,
            sys_id=str(task.get("sys_id") or ""),
            short_description=summary,
            target_ci=str(task.get("cmdb_ci") or task.get("configuration_item") or task.get("u_service") or ""),
            state=str(task.get("state") or task.get("stage") or ""),
            change_type="Historical weekly candidate",
            subtype="",
            assignment_group=str(task.get("assignment_group") or task.get("u_assignment_group") or ""),
            planned_start=opened,
            planned_end="",
            implementation_plan="\n".join(notes_parts),
            backout_plan="",
            test_plan="",
            dependencies="",
            approval="Historical review",
            emergency_justification="",
            director_approval="",
            rm_approval="",
            tier1_confirmation="",
            risk_impact="",
            sys_updated_on=str(task.get("sys_updated_on") or ""),
            sys_mod_count=str(task.get("sys_mod_count") or ""),
            raw=raw,
        )


def _mapping(anchor: str, representation: str, reason: str, classification: str) -> dict[str, str]:
    return {"anchor": anchor, "representation": representation, "reason": reason, "classification": classification}


def _search_text(change: ChangeRecord) -> str:
    raw = change.raw or {}
    parts = [
        change.number,
        change.short_description,
        change.target_ci,
        change.assignment_group,
        change.change_type,
        change.subtype,
        change.implementation_plan,
        change.backout_plan,
        change.test_plan,
        change.dependencies,
        change.risk_impact,
        str(raw.get("notes") or ""),
        " ".join(str(value) for value in (raw.get("variables") or {}).values()),
        " ".join(str(row.get("file_name") or "") for row in (raw.get("attachments") or [])),
    ]
    return _clean("\n".join(parts)).lower()


def _is_prod_db(text: str) -> bool:
    return _has(text, "db2p", "prod db", "database change", "dbapc", "priqty", "secqty", "web_ind", "cat_003_seasnlt", "qry_mkt_ctria") or (
        "apl.prod.overlib" in text and _has(text, "backup", "ctmdbap", "prod job")
    )


def _is_noise(text: str) -> bool:
    strong = _has(
        text,
        "saturday outage",
        "db2p",
        "dbapc",
        "mode1",
        "mode2",
        "deployment",
        "architect",
        "cobol",
        "tranlib",
        "all adds",
        "control-m",
        "control m",
        "mft",
        "eks",
        "messaging",
        "shutdown mvs",
        "ipl mvs",
        "apl.prod.overlib",
    )
    if strong:
        return False
    return _has(
        text,
        "laptop support",
        "new hire onboarding",
        "software request",
        "github access",
        "user access",
        "jira license",
        "user account setup",
        "password",
        "tax question",
        "data input request",
        "retailing request",
        "pricing management request",
        "generic request - fw:",
        "e-learning enrollment",
        "shipping request",
        "employee offboarding",
        "microphone",
        "cost center manager change",
        "visa letter request",
    )


def _excluded(record: ChangeRecord, reason: str) -> dict[str, Any]:
    return {
        "ticket": record.number,
        "sysId": record.sys_id,
        "sourceTable": str(record.raw.get("source_table") or ""),
        "openedAt": str(record.raw.get("opened_at") or record.raw.get("sys_created_on") or ""),
        "reason": reason,
        "summary": record.short_description,
    }


def _chunks(values: list[str], size: int) -> list[list[str]]:
    return [values[index:index + size] for index in range(0, len(values), size)]


def _dedupe_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen: set[str] = set()
    output: list[dict[str, Any]] = []
    for row in rows:
        key = str(row.get("sys_id") or row.get("number") or "")
        if not key or key in seen:
            continue
        seen.add(key)
        output.append(row)
    return output


def _dedupe_changes(rows: list[ChangeRecord]) -> list[ChangeRecord]:
    seen: set[str] = set()
    output: list[ChangeRecord] = []
    for row in rows:
        key = row.sys_id or row.number
        if not key or key in seen:
            continue
        seen.add(key)
        output.append(row)
    return output


def _raw_value(row: dict[str, Any], key: str) -> str:
    raw = row.get("__raw_values") or {}
    value = raw.get(key, row.get(key, ""))
    return str(value or "")


def _is_sys_id(value: str) -> bool:
    return bool(re.fullmatch(r"[0-9a-fA-F]{32}", str(value or "")))


def _norm_key(value: str) -> str:
    text = re.sub(r"[^a-zA-Z0-9]+", "_", str(value or "").strip().lower())
    return re.sub(r"_+", "_", text).strip("_")


def _clean(value: Any) -> str:
    text = str(value or "").replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _first(*values: Any) -> str:
    for value in values:
        text = str(value or "").strip()
        if text:
            return text
    return ""


def _planned_start(start_date: str, start_time: str) -> str:
    date_text = str(start_date or "").strip()[:10]
    time_text = str(start_time or "").strip()
    if not date_text:
        return ""
    if not time_text or time_text.lower() in {"asap", "now"}:
        return date_text
    for fmt in ("%H:%M:%S", "%H:%M", "%I:%M %p"):
        try:
            parsed = datetime.strptime(time_text, fmt)
            return f"{date_text} {parsed.strftime('%H:%M:%S')}"
        except ValueError:
            continue
    return f"{date_text} {time_text}"


def _has(text: str, *terms: str) -> bool:
    return any(term.lower() in text for term in terms)
