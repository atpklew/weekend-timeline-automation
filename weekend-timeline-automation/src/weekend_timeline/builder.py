from __future__ import annotations

import re
from collections import Counter
from datetime import datetime, timedelta
from typing import Any

from .profiles import get_profile


class TimelineBuilder:
    """Build a working timeline where release membership is authoritative.

    Deterministic matches fill or support known profile rows. Ambiguous changes
    receive a stable provisional row so the reviewer can judge the whole
    timeline instead of manually placing every ticket before seeing a draft.
    """

    def build(
        self,
        *,
        profile_name: str,
        weekend_date: str,
        change_items: list[dict[str, Any]],
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        rows = [row.to_dict() for row in get_profile(profile_name, weekend_date)]
        mappings: list[dict[str, Any]] = []
        by_anchor = {row["anchor"]: row for row in rows}
        dynamic_items: list[dict[str, Any]] = []
        database_groups: dict[str, list[dict[str, Any]]] = {}
        distributed_labels: dict[str, set[str]] = {}

        for item in sorted(change_items, key=lambda entry: entry["change"]["number"]):
            change = item["change"]
            mapping = dict(item.get("mapping") or {})
            if not item.get("included", True) or item.get("reviewer_status") == "excluded":
                mappings.append(self._mapping_record(change, mapping, "excluded", "excluded"))
                continue
            anchor = str(mapping.get("anchor") or "GENERAL_RELEASE_CHANGE")
            representation = str(mapping.get("representation") or "individual")
            if representation == "reference_only":
                mappings.append(self._mapping_record(change, mapping, "reference_only", "reference_only"))
                continue
            anchors = list(dict.fromkeys(mapping.get("anchors") or [anchor]))
            # A reviewer-selected anchor supersedes an earlier automatic list.
            if anchor not in anchors:
                anchors = [anchor]
            for phase_anchor in anchors:
                phase_mapping = {**mapping, "anchor": phase_anchor}
                if phase_anchor == "PROD_DB_CHANGE":
                    database_groups.setdefault(_database_scope(change), []).append({**item, "mapping": phase_mapping})
                    continue
                target_anchor = {
                    "RTST_DB_CHANGE": "RTST_DEPLOYMENT",
                    "MESSAGING_WORK": "PROD_MESSAGE_TESTING",
                }.get(phase_anchor, phase_anchor)
                target = by_anchor.get(target_anchor)
                active_copies_in_cancelled_profile = phase_anchor == "DATA_COPIES" and any(row.get("row_style") == "cancelled" for row in rows)
                if target and not active_copies_in_cancelled_profile:
                    if phase_anchor in {"ARCHITECT_USER_HELP", "ARCHITECT_TOOL_MODE2"}:
                        self._apply_individual(target, change, preserve_task=True)
                    else:
                        _attach_source(target, change["number"], representation)
                    label = str(mapping.get("application_label") or "").strip()
                    if target_anchor in {"RTST_DISTRIBUTED_MODE1", "PROD_DISTRIBUTED_MODE1"}:
                        label = label or _application_name(change)
                        if label:
                            distributed_labels.setdefault(target_anchor, set()).add(label)
                    mappings.append(self._mapping_record(change, phase_mapping, representation, target["row_key"]))
                    continue
                # An unsupported profile phase is a genuine placement exception,
                # never evidence that the cancelled copy placeholders ran.
                confirmed = _confirmed_placement(item, mapping)
                unresolved = {**item, "mapping": {**phase_mapping, "review_required": not confirmed, "automation_status": "reviewer_confirmed" if confirmed else "needs_review"}}
                if active_copies_in_cancelled_profile:
                    unresolved["mapping"]["reason"] = "Active data-copy work conflicts with this profile's cancelled placeholders; review an active copy sequence."
                dynamic_items.append({"item": unresolved, "anchor": "ACTIVE_DATA_COPY" if active_copies_in_cancelled_profile else phase_anchor})

        slots = [row for row in rows if re.fullmatch(r"PROD_DB_CHANGE_\d+", str(row.get("anchor") or ""))]
        for index, group in enumerate(database_groups.values()):
            if index >= len(slots):
                for item in group:
                    confirmed = _confirmed_placement(item, item.get("mapping", {}))
                    unresolved = {**item, "mapping": {**item.get("mapping", {}), "review_required": not confirmed, "automation_status": "reviewer_confirmed" if confirmed else "needs_review"}}
                    dynamic_items.append({"item": unresolved, "anchor": "PROD_DB_CHANGE_EXTRA"})
                continue
            row = slots[index]
            # Prefer the source with actual execution detail for the concise label.
            primary = max(group, key=lambda item: len(str(item["change"].get("implementation_plan") or "")))
            self._apply_individual(row, primary["change"])
            row["task_name"] = _database_task([item["change"] for item in group])
            for item in group:
                _attach_source(row, item["change"]["number"], "aggregate" if len(group) > 1 else "individual")
            if len(group) > 1 and not _verified_same_operation([item["change"] for item in group]):
                row["scope_review_required"] = True
                row["scope_review_reason"] = "Sources share the same table-copy scope, but their parent/child or duplicate relationship was not verified. Confirm that they describe one execution."
            for item in group:
                mapping = dict(item.get("mapping") or {})
                if row.get("scope_review_required"):
                    mapping.update(review_required=True, automation_status="needs_review")
                record = self._mapping_record(item["change"], mapping, "aggregate" if len(group) > 1 else "individual", row["row_key"])
                if len(group) > 1:
                    record["consolidatedScope"] = "potential_same_operation" if row.get("scope_review_required") else "verified_same_operation"
                mappings.append(record)

        for anchor, labels in distributed_labels.items():
            base = "RTST DISTRIBUTED MODE1 DEPLOYMENTS" if anchor.startswith("RTST") else "PROD DISTRIBUTED MODE1 DEPLOYMENTS"
            order = {"DDS AFT": 0, "Directory Service": 1, "Distribution Online": 2, "RACF User Management API": 3}
            by_anchor[anchor]["task_name"] = base + " (" + ", ".join(sorted(labels, key=lambda label: (order.get(label, 99), label))) + ")"

        if dynamic_items:
            dynamic_rows, dynamic_mappings = self._dynamic_rows(rows, dynamic_items)
            rows.extend(dynamic_rows)
            mappings.extend(dynamic_mappings)
        rows.sort(key=lambda row: int(row["row_id"]))
        return rows, mappings

    def _dynamic_rows(
        self,
        rows: list[dict[str, Any]],
        dynamic_items: list[dict[str, Any]],
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        ids = self._allocate_dynamic_ids(rows, len(dynamic_items))
        by_anchor = {row["anchor"]: row for row in rows}
        dynamic_rows: list[dict[str, Any]] = []
        mappings: list[dict[str, Any]] = []
        phases_per_source = Counter(str(wrapper["item"]["change"].get("number") or "CHANGE") for wrapper in dynamic_items)

        for row_id, wrapper in zip(ids, dynamic_items):
            item = wrapper["item"]
            change = item["change"]
            mapping = dict(item.get("mapping") or {})
            anchor = wrapper["anchor"]
            # Planned CHG windows describe release eligibility, not an execution
            # estimate. Unresolved work gets a provisional operational slot.
            start, finish = self._default_time(anchor)
            duration = _duration_minutes(start, finish)
            if duration is None:
                duration = 30
                finish = _add_minutes(start, duration)
            pred = self._default_predecessor(anchor, by_anchor)
            review_required = bool(mapping.get("review_required"))
            source_number = str(change.get("number") or "CHANGE")
            task = str(change.get("short_description") or "Release change").strip()
            task_name = f"{task} ({source_number})" if source_number not in task else task
            notes = [_concise_source_note(change), f"Source: {source_number}"]
            row = {
                "row_id": row_id,
                "start": start,
                "finish": finish,
                "duration_minutes": duration,
                "task_name": task_name,
                "group": change.get("assignment_group") or "",
                "predecessors": pred,
                "notes": "\n".join(notes),
                "anchor": f"{anchor}_{_safe_token(source_number)}",
                "row_key": f"CHANGE_{_safe_token(source_number)}" + (f"_{_safe_token(anchor)}" if phases_per_source[source_number] > 1 else ""),
                "row_style": "dynamic_review" if review_required else "dynamic",
                "source_type": "change_provisional" if review_required else "change",
                "source_refs": [source_number],
                "section": self._section(anchor),
            }
            dynamic_rows.append(row)
            mappings.append(self._mapping_record(change, mapping, "provisional" if review_required else "individual", row["row_key"]))

        return dynamic_rows, mappings

    def _allocate_dynamic_ids(self, rows: list[dict[str, Any]], count: int) -> list[int]:
        used = {int(row["row_id"]) for row in rows}
        preferred = [row_id for row_id in range(43, 47) if row_id not in used]
        selected = preferred[:count]
        remaining = count - len(selected)
        if remaining <= 0:
            return selected

        # Keep additional release work before the standard recovery sequence.
        recovery = next((row for row in rows if row.get("anchor") == "START_INITIATORS"), None)
        if recovery:
            threshold = int(recovery["row_id"])
            id_map = {old: old + remaining for old in sorted(used) if old >= threshold}
            for row in rows:
                old = int(row["row_id"])
                if old in id_map:
                    row["row_id"] = id_map[old]
                row["predecessors"] = _remap_predecessors(str(row.get("predecessors") or ""), id_map)
            selected.extend(range(threshold, threshold + remaining))
            return selected

        next_id = max(used or {0}) + 1
        selected.extend(range(next_id, next_id + remaining))
        return selected

    def _default_predecessor(self, anchor: str, by_anchor: dict[str, dict[str, Any]]) -> str:
        candidates = {
            "PROD_DB_CHANGE_EXTRA": ["DBAPC_BACKUP"],
            "INFRASTRUCTURE_MAINTENANCE": ["NO_FMHOME_ACCESS", "STOP_FTP_RESOURCES"],
            "MAINFRAME_MAINTENANCE": ["DBAPC_BACKUP", "STOP_BATCH_WAS"],
            "CONTROL_M_MFT": ["STOP_WAS_NODES"],
            "EKS_WORK": ["STOP_BATCH_WAS"],
            "MESSAGING_WORK": ["NO_FMHOME_ACCESS", "STOP_FTP_RESOURCES"],
            "GENERAL_RELEASE_CHANGE": ["NO_FMHOME_ACCESS", "STOP_FTP_RESOURCES"],
        }.get(anchor, ["NO_FMHOME_ACCESS"])
        return ",".join(str(by_anchor[name]["row_id"]) for name in candidates if name in by_anchor)

    def _default_time(self, anchor: str) -> tuple[str, str]:
        return {
            "PROD_DB_CHANGE_EXTRA": ("8:00 PM", "8:15 PM"),
            "MAINFRAME_MAINTENANCE": ("8:00 PM", "8:30 PM"),
            "CONTROL_M_MFT": ("8:05 PM", "8:35 PM"),
            "EKS_WORK": ("8:05 PM", "8:35 PM"),
            "MESSAGING_WORK": ("7:05 PM", "7:35 PM"),
            "INFRASTRUCTURE_MAINTENANCE": ("7:05 PM", "7:35 PM"),
        }.get(anchor, ("7:05 PM", "7:35 PM"))

    def _section(self, anchor: str) -> str:
        return {
            "PROD_DB_CHANGE_EXTRA": "Database",
            "INFRASTRUCTURE_MAINTENANCE": "Infrastructure",
            "MAINFRAME_MAINTENANCE": "Mainframe",
            "CONTROL_M_MFT": "Infrastructure",
            "EKS_WORK": "Distributed",
            "MESSAGING_WORK": "Messaging",
        }.get(anchor, "Release work")

    def _apply_individual(self, row: dict[str, Any], change: dict[str, Any], *, preserve_task: bool = False) -> None:
        # Profile timing, operational group and predecessors remain authoritative.
        if not preserve_task:
            row["task_name"] = str(change.get("short_description") or "Change")
        source_note = _concise_source_note(change)
        if source_note and source_note not in str(row.get("notes") or ""):
            row["notes"] = " ".join(part for part in (str(row.get("notes") or ""), source_note) if part)
        _attach_source(row, change["number"], "individual")

    def _mapping_record(self, change: dict[str, Any], mapping: dict[str, Any], representation: str, target: str) -> dict[str, Any]:
        return {
            "changeNumber": change["number"],
            "targetCI": change.get("target_ci", ""),
            "suggestedAnchor": mapping.get("anchor", ""),
            "representation": representation,
            "targetRow": target,
            "reason": mapping.get("reason", ""),
            "confidence": mapping.get("confidence", 0),
            "automationStatus": mapping.get("automation_status", "needs_review"),
            "reviewRequired": bool(mapping.get("review_required")),
            "ruleId": mapping.get("rule_id", ""),
            "deltaStatus": mapping.get("delta_status", "initial"),
        }


def _display_time(value: str) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    parsed = None
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%m/%d/%Y %H:%M:%S"):
        try:
            parsed = datetime.strptime(text, fmt)
            break
        except ValueError:
            continue
    if parsed is None:
        try:
            parsed = datetime.fromisoformat(text)
        except ValueError:
            return ""
    return parsed.strftime("%I:%M %p").lstrip("0")


def _duration_minutes(start: str, finish: str) -> int | None:
    try:
        start_dt = datetime.strptime(start, "%I:%M %p")
        finish_dt = datetime.strptime(finish, "%I:%M %p")
    except ValueError:
        return None
    if finish_dt < start_dt:
        finish_dt += timedelta(days=1)
    return int((finish_dt - start_dt).total_seconds() // 60)


def _add_minutes(start: str, minutes: int) -> str:
    try:
        parsed = datetime.strptime(start, "%I:%M %p") + timedelta(minutes=minutes)
    except ValueError:
        return start
    return parsed.strftime("%I:%M %p").lstrip("0")


def _safe_token(value: str) -> str:
    token = re.sub(r"[^A-Za-z0-9]+", "_", value.upper()).strip("_")
    return token[:72] or "CHANGE"


def _remap_predecessors(value: str, id_map: dict[int, int]) -> str:
    if not value or not id_map:
        return value

    def replace(match: re.Match[str]) -> str:
        prefix, token = match.groups()
        return prefix + str(id_map.get(int(token), int(token)))

    # Change dependency IDs only, never offsets such as +75 mins.
    return re.sub(r"(^|[,;]\s*)(\d+)", replace, value)


def _attach_source(row: dict[str, Any], number: str, representation: str) -> None:
    if number not in row["source_refs"]:
        row["source_refs"].append(number)
        row["source_refs"].sort()
    row["source_type"] = "change_aggregate" if len(row["source_refs"]) > 1 or representation == "aggregate" else "change_support" if representation == "support" else "change"


def _confirmed_placement(item: dict[str, Any], mapping: dict[str, Any]) -> bool:
    return (
        item.get("reviewer_status") in {"accept", "approve", "map_existing"}
        and bool(mapping.get("reviewer_locked"))
        and not mapping.get("review_required")
        and not mapping.get("manual_override_stale")
    )


def _application_name(change: dict[str, Any]) -> str:
    ci = str(change.get("target_ci") or "").strip()
    if ci:
        return ci
    summary = str(change.get("short_description") or "").strip()
    return re.sub(r"^(?:deploy|migrate)\s+", "", summary, flags=re.I).split(" (")[0][:90]


def _database_scope(change: dict[str, Any]) -> str:
    text = " ".join(str(change.get(key) or "") for key in ("short_description", "implementation_plan", "deployment_instructions"))
    pair = re.search(r"\bcopy(?: data)?\s+from\s+([A-Z_][\w.]*)\s+to\s+([A-Z_][\w.]*)", text, re.I)
    if pair:
        return "copy:" + pair.group(1).upper().rstrip(".") + ":" + pair.group(2).upper().rstrip(".")
    # No reliable operation identity means no automatic consolidation.
    return "source:" + str(change.get("number") or change.get("sys_id"))


def _verified_same_operation(changes: list[dict[str, Any]]) -> bool:
    owner = {str(change.get(key)): index for index, change in enumerate(changes) for key in ("number", "sys_id") if change.get(key)}
    links: dict[int, set[int]] = {index: set() for index in range(len(changes))}
    for index, change in enumerate(changes):
        raw = change.get("raw") or {}
        for field in ("parent", "parent_change", "u_parent_change", "duplicate_of"):
            value = raw.get(field)
            if isinstance(value, dict):
                value = value.get("value") or value.get("display_value")
            target = owner.get(str(value or ""))
            if target is not None and target != index:
                links[index].add(target)
                links[target].add(index)
    reached: set[int] = set()
    pending = [0] if changes else []
    while pending:
        index = pending.pop()
        if index not in reached:
            reached.add(index)
            pending.extend(links[index] - reached)
    return len(reached) == len(changes)


def _database_task(changes: list[dict[str, Any]]) -> str:
    summaries = " ".join(str(change.get("short_description") or "") for change in changes)
    pair = re.search(r"\bcopy(?: data)?\s+from\s+([A-Z_][\w.]*)\s+to\s+([A-Z_][\w.]*)", summaries, re.I)
    if not pair:
        return "PROD Database Change - " + str(changes[0].get("short_description") or "Approved database operation")
    lpar = re.search(r"LPAR\s*\(\s*([\w]+)\s*\)", summaries, re.I)
    subsystems = sorted(set(re.findall(r"\b(?:DBP0|DB2P)\b", summaries, re.I)), key=lambda name: (name.upper() != "DBP0", name.upper()))
    context = ("LPAR(" + lpar.group(1).upper() + ") " if lpar else "")
    if subsystems:
        context += "SUBSYSTEM (" + "/".join(name.upper() for name in subsystems) + ") "
    if re.search(r"\bD\s*=\s*Y\b", summaries, re.I):
        context += "D=Y "
    task = "PROD Database Change - " + (context.rstrip() + ": " if context else "") + "Copy data from " + pair.group(1).upper() + " to " + pair.group(2).upper()
    references = _child_references(changes)
    return task + (" (" + "/ ".join(references) + ")" if references else "")


def _child_references(changes: list[dict[str, Any]]) -> list[str]:
    import json
    text = json.dumps(changes, default=str)
    refs = sorted(set(re.findall(r"\b(?:SCTASK\d{6,14}|CS\d{6,14})\b", text, re.I)))
    return [reference.upper() for reference in refs]


def _concise_source_note(change: dict[str, Any]) -> str:
    text = str(change.get("implementation_plan") or change.get("deployment_instructions") or "")
    jobs = list(dict.fromkeys(re.findall(r"\b[A-Z][A-Z0-9_.]*\([A-Z0-9_]+\)", text.upper())))
    if jobs:
        return "Execute " + ", ".join(jobs[:2]) + ". See the source record for the full implementation and backout plan."
    # Keep execution instructions in the source record instead of pasting a
    # complete ServiceNow questionnaire into an execution-facing timeline.
    clean = re.sub(r"\s+", " ", text).strip()
    if not clean:
        return ""
    if "?" in clean or len(clean) > 220:
        return "Follow the approved implementation and backout plan in the source record."
    return clean
