from __future__ import annotations

import json
import re

from .models import ChangeRecord


def suggest_timeline_mapping(change: ChangeRecord) -> dict[str, object]:
    """Classify operational work before consulting generic form keywords.

    ``anchors`` permits a source to support several operational phases. Every
    release member remains accounted for, including non-critical reference work.
    """
    identity = " ".join(str(value or "") for value in (
        change.target_ci, change.platform, change.subtype, change.environment,
        change.short_description,
    )).lower()
    details = " ".join(str(value or "") for value in (
        change.assignment_group, change.implementation_plan,
        change.deployment_instructions, change.dependencies,
        json.dumps(change.raw or {}, default=str),
    )).lower()
    text = identity + " " + details
    database_answer = re.search(
        r"(?:are there any database changes|database changes(?: required)?)\s*\??\s*[:=]?\s*[\"']?\s*(yes|no)\b",
        text.replace('"', "").replace("'", ""),
    )
    explicitly_no_database = bool(database_answer and database_answer.group(1) == "no")
    explicitly_database = bool(database_answer and database_answer.group(1) == "yes")

    summary_scope = _positive_scope(str(change.short_description or ""))
    deployment = not _informational_subject(summary_scope) and bool(re.search(r"\b(deploy\w*|migrat\w*|install\w*|upgrad\w*|mode ?2)\b", summary_scope))
    negated_architect = "architect" in str(change.short_description or "").lower() and "architect" not in summary_scope
    if deployment and not negated_architect and _contains(identity, "architect user help", "userhelp"):
        return _mapping("ARCHITECT_USER_HELP", "individual", "Architect User Help Mode2 deployment", .98, "ARCHITECT_USER_HELP")
    if deployment and not negated_architect and "architect" in _positive_scope(identity) and _contains(identity, "mode2", "mode 2", "deployment", "release"):
        return _mapping("ARCHITECT_TOOL_MODE2", "individual", "Architect Mode2 deployment", .95, "ARCHITECT_MODE2")

    # F5/iRules remains a validation phase when a form mentions DB/RTST.
    if _contains(identity, "f5", "irule", "i-rule") or (
        _contains(text, "irules", "i-rules") and _contains(text, "faremanager", "f5")
    ):
        return _mapping("F5_VALIDATION", "support", "F5/iRules validation after WAS cluster startup", .98, "F5_VALIDATION")

    application = _application_label(identity)
    distributed = bool(application) or _contains(
        identity, "distributed applications", "mode1", "mode 1",
        "distribution processing", "distribution utilities", "portal cluster",
    )
    if distributed:
        anchors = _distributed_anchors(change, text)
        if explicitly_database:
            anchors.append("RTST_DB_CHANGE" if anchors == ["RTST_DISTRIBUTED_MODE1"] else "PROD_DB_CHANGE")
        reason = "Application deployment grouped into its RTST/PROD Mode1 phases"
        if explicitly_database:
            reason += "; the explicit database operation also needs review in the DB execution slot"
        result = _mapping(anchors[-1], "aggregate", reason, .90 if explicitly_database else .97, "DISTRIBUTED_MODE1", anchors=anchors, review_required=explicitly_database)
        if application:
            result["application_label"] = application
        return result

    # A negative database answer outranks incidental DB2/backup form words.
    database_identity = bool(re.search(r"\b(db2p|dbp0|prod(?:uction)? db|database change|priqty|secqty|web_ind)\b", identity))
    database_subtype = bool(re.search(r"\b(db|database|db2)\b", str(change.subtype or "").lower()))
    table_copy = bool(re.search(r"\bcopy(?: data)?\s+from\s+[a-z_][\w.]*\s+to\s+[a-z_][\w.]*", text))
    if not explicitly_no_database and (explicitly_database or database_identity or database_subtype or table_copy):
        nonprod_only = bool(re.search(r"\b(rtst|utst|gtst)\b", identity)) and not bool(re.search(r"\b(prod|production|db2p|dbp0)\b", identity))
        if nonprod_only:
            return _mapping("RTST_DB_CHANGE", "support", "Non-production database work supports the RTST deployment phase", .92, "RTST_DATABASE")
        return _mapping("PROD_DB_CHANGE", "individual", "Production database operation after DBAPC backup", .97, "PROD_DATABASE")

    if _contains(identity, "data copy", "db copy", "database copy"):
        return _mapping("DATA_COPIES", "aggregate", "Data-copy work supports the Data Copies operational row", .93, "DATA_COPY")
    if _contains(identity, "cobol", "tranlib", "mainframe transfer"):
        anchor = "RTST_MAINFRAME_COBOL" if re.search(r"\b(rtst|utst|gtst)\b", identity) else "PROD_MAINFRAME_COBOL"
        return _mapping(anchor, "aggregate", "Mainframe transfer aggregate", .94, "MAINFRAME_TRANSFER")
    if _contains(identity, "all adds", "all-adds"):
        return _mapping("ALL_ADDS", "support", "Supports the standard post-Go-Live All Adds row", .94, "ALL_ADDS")

    maintenance = _contains(identity, "patching", "manual patch", "network", "router", "firewall", "https", "data center", "datacenter")
    sequence_text = re.sub(r"\b(?:no|not (?:in|on|part of)(?: the)?|outside(?: the)?)\s+(?:outage )?critical.path\b", "", text)
    sequence_impact = bool(re.search(
        r"\b(requires? (?:an? )?outage|critical.path|before go.live|requires? restart|must (?:finish|complete|wait))\b"
        r"|\b(?:before|after)\s+(?:the\s+)?(?:smoke(?:\s+testing)?|was|cics|dbapc|backup|shutdown|deployment)\b"
        r"|\brequires?\s+(?:the\s+)?(?:was|cics|backend|distributed|clusters?|containers?)\b"
        r"|\b(?:was|cics|backend|distributed|clusters?|containers?)\b.{0,35}\b(?:stopped|down|shutdown|restart)\b",
        sequence_text,
    ))
    reference_maintenance = "manual patch" in identity or (
        "scheduled maintenance" in identity and "shared network platform" in identity
    )
    if reference_maintenance and not sequence_impact:
        return _mapping("REFERENCE_ONLY", "reference_only", "Release-scope maintenance retained in source coverage; no explicit critical-path dependency was identified", .90, "NON_CRITICAL_REFERENCE")
    if _contains(identity, "mft", "control-m", "control m", "job scheduling"):
        return _mapping("CONTROL_M_MFT", "individual", "Control-M or MFT maintenance", .85, "CONTROL_M_MFT")
    if _contains(identity, "eks", "kubernetes", "openshift"):
        return _mapping("EKS_WORK", "individual", "Container-platform maintenance", .88, "EKS")
    if _contains(identity, "messaging", "mq", "subscription", "eod-prodsubs"):
        return _mapping("MESSAGING_WORK", "support", "Messaging validation supports the existing operational row", .86, "MESSAGING")
    if _contains(identity, "patching", "manual patch", "z/os", "zos", "lpar", "racf"):
        return _mapping("MAINFRAME_MAINTENANCE", "individual", "Sequence-affecting mainframe maintenance requires placement review", .65, "MAINFRAME_MAINTENANCE", review_required=True)
    if maintenance:
        return _mapping("INFRASTRUCTURE_MAINTENANCE", "individual", "Sequence-affecting infrastructure maintenance requires placement review", .65, "INFRASTRUCTURE", review_required=True)
    if _contains(text, "no bounce", "no restart", "properties only"):
        return _mapping("PROD_DISTRIBUTED_MODE1", "support", "No-bounce change supports the distributed deployment row", .70, "NO_BOUNCE_SUPPORT")
    return _mapping("GENERAL_RELEASE_CHANGE", "individual", "No deterministic placement rule matched; a provisional operational slot was created", .35, "GENERAL_PROVISIONAL", review_required=True)


def _application_label(identity: str) -> str:
    for terms, label in (
        (("dds aft",), "DDS AFT"),
        (("directory service",), "Directory Service"),
        (("distribution online",), "Distribution Online"),
        (("racf user management",), "RACF User Management API"),
    ):
        if _contains(identity, *terms):
            return label
    return ""


def _distributed_anchors(change: ChangeRecord, text: str) -> list[str]:
    environment = str(change.environment or "").strip().lower()
    if not environment:
        form_answer = re.search(r"which environment[^?:]*\??\s*:\s*([^\n]+)", str(change.implementation_plan or ""), re.I)
        environment = form_answer.group(1).lower() if form_answer else str(change.short_description or "").lower()
    # Incidental test-baseline references cannot expand an explicit PROD scope.
    rtst = bool(re.search(r"\brtst\b", environment))
    prod = bool(re.search(r"\b(prod|production)\b", environment))
    anchors = ["RTST_DISTRIBUTED_MODE1"] if rtst else []
    if prod or not anchors:
        anchors.append("PROD_DISTRIBUTED_MODE1")
    return anchors


def _contains(text: str, *terms: str) -> bool:
    return any(term in text for term in terms)


def _positive_scope(value: str) -> str:
    """Remove explicit negated work phrases before choosing a heavy profile."""
    text = str(value or "").lower()
    text = re.sub(r"\b(?:no|without)\s+(?:(?:planned|scheduled|active|actual|any)\s+)*(?:ipl\s+(?:or|and)\s+architect|architect\s+(?:or|and)\s+ipl|ipl|architect|deployments?|releases?)(?:\s+(?:work|changes?|deployments?))?\b", " ", text)
    text = re.sub(r"\b(?:ipl|architect)(?:\s+(?:work|changes?|deployments?))?\s+(?:(?:is|are|will be)\s+)?(?:not|never)\s+(?:required|planned|scheduled|needed|included|performed)\b", " ", text)
    return text


def _informational_subject(value: str) -> bool:
    return bool(re.search(r"^\s*(?:review|monitor(?:ing)?|document|update\s+(?:the\s+)?(?:documentation|user guide|runbook)|publish\s+(?:the\s+)?(?:documentation|runbook))\b", value))


def _mapping(anchor: str, representation: str, reason: str, confidence: float, rule_id: str, *, review_required: bool = False, anchors: list[str] | None = None) -> dict[str, object]:
    return {
        "anchor": anchor,
        "anchors": anchors or [anchor],
        "representation": representation,
        "reason": reason,
        "confidence": round(float(confidence), 3),
        "rule_id": rule_id,
        "review_required": bool(review_required),
        "automation_status": "needs_review" if review_required else ("reference_only" if representation == "reference_only" else "auto_grouped" if representation in {"aggregate", "support"} else "auto_placed"),
        "reviewer_locked": False,
        "delta_status": "initial",
    }
