from __future__ import annotations

from copy import deepcopy
from dataclasses import MISSING, fields
from datetime import date, datetime
import re
from typing import Any
from typing import Iterable

from .models import TimelineRow
from .utils import opaque_id


PROFILE_LABELS = {
    "ipl_architect_mode2_mode1": "IPL + Architect Mode2 + Mode1 outage",
    "standard_outage": "Standard outage + RTST/PROD Mode1 + data-copy placeholders + F5",
    "no_outage": "No-outage / holiday weekend",
}


def list_profiles() -> list[dict[str, str]]:
    return [{"id": key, "label": value} for key, value in PROFILE_LABELS.items()]


def recommend_profile(changes: list[Any]) -> dict[str, Any]:
    """Score source-work compatibility with each available operating profile.

    These deterministic rules scores are not statistical probabilities. A
    reviewer confirms the recommended profile before generating the run.
    """
    from .mapping import _informational_subject, _positive_scope, suggest_timeline_mapping
    from .models import ChangeRecord

    sources = [change.to_dict() if hasattr(change, "to_dict") else dict(change) for change in changes]
    required_fields = {field.name for field in fields(ChangeRecord) if field.default is MISSING and field.default_factory is MISSING}
    mappings = []
    for source in sources:
        values = {field: source.get(field, "") for field in required_fields}
        values.update({key: value for key, value in source.items() if key in ChangeRecord.__dataclass_fields__})
        mappings.append(suggest_timeline_mapping(ChangeRecord(**values)))

    subjects = [_positive_scope(str(source.get("short_description") or "")) for source in sources]
    explicit_ipl = any(re.search(r"\bipl\b", subject) and not _informational_subject(subject) for subject in subjects)
    architect = any(mapping.get("rule_id") in {"ARCHITECT_MODE2", "ARCHITECT_USER_HELP"} for mapping in mappings)
    distributed = sum(mapping.get("rule_id") == "DISTRIBUTED_MODE1" for mapping in mappings)
    db = sum(mapping.get("anchor") == "PROD_DB_CHANGE" for mapping in mappings)
    f5 = any(mapping.get("anchor") == "F5_VALIDATION" for mapping in mappings)
    explicit_monitoring = [bool(re.search(
        r"\bno[- ]outage (?:weekend|holiday)\b|\b(?:weekend|holiday)\b.{0,25}\bno (?:active )?outage(?: work)?\b|\bholiday monitoring\b|\bno active outage work\b",
        str(source.get("short_description") or "").lower(),
    )) for source in sources]
    known_execution = any(mapping.get("rule_id") not in {"GENERAL_PROVISIONAL", "NON_CRITICAL_REFERENCE"} for mapping in mappings)
    no_outage = bool(sources) and all(explicit_monitoring) and not known_execution and not explicit_ipl

    standard_score = .94 if distributed >= 2 and db and f5 else .82 if distributed else .65 if db or f5 else .45
    if explicit_ipl or architect:
        standard_score = min(standard_score, .35)
    scores = {
        "ipl_architect_mode2_mode1": .94 if explicit_ipl and architect else .78 if explicit_ipl or architect else .05,
        "standard_outage": standard_score,
        "no_outage": .88 if no_outage else .15 if any(explicit_monitoring) else .05,
    }
    if explicit_ipl or architect:
        selected = "ipl_architect_mode2_mode1"
        reasons = [reason for condition, reason in ((explicit_ipl, "Explicit IPL work found"), (architect, "Explicit Architect deployment work found")) if condition]
    elif no_outage:
        selected = "no_outage"
        reasons = ["Every source explicitly identifies no-outage weekend monitoring", "No explicit deployment or database execution work found"]
    else:
        selected = "standard_outage"
        reasons = ["No explicit IPL work found", "No Architect deployment work found"]
        if distributed:
            reasons.append(f"{distributed} distributed Mode1 application sources found")
        if db:
            reasons.append("Production database operation found; scope consolidation is reviewed separately")
        if f5:
            reasons.append("F5 validation work found")
        if any(explicit_monitoring) and known_execution:
            reasons.append("A no-outage notice does not override active work elsewhere in the release")
        if not sources:
            reasons = ["No readable changes were supplied; the operating profile needs confirmation"]
    return {
        "recommendedProfile": selected,
        "profile_name": selected,
        "confidence": scores[selected],
        "scores": scores,
        "scoreType": "heuristic_compatibility",
        "reasons": reasons,
        "requiresConfirmation": True,
    }


def get_profile(name: str, weekend_date: str) -> list[TimelineRow]:
    if name == "ipl_architect_mode2_mode1":
        return _ipl_profile(weekend_date)
    if name == "standard_outage":
        return _standard_profile(weekend_date)
    if name == "no_outage":
        return _no_outage_profile(weekend_date)
    raise ValueError(f"Unknown weekend profile: {name}")


def _row(
    row_id: int,
    start: str,
    finish: str,
    duration: int,
    task: str,
    group: str = "",
    pred: str = "",
    notes: str = "",
    anchor: str = "",
    style: str = "static",
    section: str = "",
) -> TimelineRow:
    resolved_anchor = anchor or _anchor(task)
    return TimelineRow(
        row_id=row_id,
        start=start,
        finish=finish,
        duration_minutes=duration,
        task_name=task,
        group=group,
        predecessors=pred,
        notes=notes,
        anchor=resolved_anchor,
        row_key=f"PROFILE_{resolved_anchor}_{row_id}",
        row_style=style,
        source_type="profile",
        section=section,
    )


def _anchor(task: str) -> str:
    text = "".join(ch if ch.isalnum() else "_" for ch in task.upper())
    while "__" in text:
        text = text.replace("__", "_")
    return text.strip("_")[:72]


def _date_label(value: str) -> str:
    parsed = date.fromisoformat(value)
    return parsed.strftime("%m-%d-%Y")


def _ipl_profile(weekend_date: str) -> list[TimelineRow]:
    d = _date_label(weekend_date)
    rows = [
        _row(1,"5:30 PM","5:30 PM",0,f"SATURDAY WINDOW {d}",anchor="SATURDAY_WINDOW",section="Opening"),
        _row(2,"5:30 PM","6:50 PM",80,"PRE-OUTAGE",anchor="PRE_OUTAGE",style="milestone",section="Pre-outage"),
        _row(3,"5:30 PM","5:50 PM",20,"BACKUP : UTST/GTST Catalog & Directory","Tier 1","","Execute DBABDB2U, DBABDB2G on MVSD.","BACKUP_UTST_GTST",section="Pre-outage"),
        _row(4,"5:50 PM","6:10 PM",20,"Shutdown MVSD","Tier 1","3","Tier 1 must deactivate LPAR in HMC.","SHUTDOWN_MVSD",style="dynamic",section="Pre-outage"),
        _row(5,"6:10 PM","6:30 PM",20,"IPL MVSD","Tier 1","4","ATP0C1.","IPL_MVSD",style="dynamic",section="Pre-outage"),
        _row(6,"6:30 PM","6:50 PM",20,"Verification after IPL (Shared ZFS)","Ensono/ESM","5","Ensono POC: Adrian Topp & Atpco POC: Torrie Mclaughlin & Rob Boost.","VERIFY_MVSD",style="dynamic",section="Pre-outage"),
        _row(7,"5:30 PM","5:35 PM",5,"RTST Deployment","","","","RTST_DEPLOYMENT",section="RTST"),
        _row(8,"5:30 PM","5:30 PM",0,"Bring RTST back end up","","","","RTST_BACKEND_UP",section="RTST"),
        _row(9,"5:30 PM","5:30 PM",0,"Tier 1 Confirms DBARRPLV (RTST Refresh)","Tier 1","8","Runs on the last Saturday of every month (15 mins).","RTST_REFRESH_CONFIRM",section="RTST"),
        _row(10,"5:30 PM","5:30 PM",0,"RTST MAINFRAME COBOL TRANSFERS","Tier 1","8","","RTST_MAINFRAME_COBOL",style="dynamic",section="RTST"),
        _row(11,"5:30 PM","5:30 PM",0,"RTST START WAS DMGRs & NODES","Tier 1","","Tier 1 REPLIES ALL to timeline email when task is complete.","RTST_START_WAS",section="RTST"),
        _row(12,"5:30 PM","5:30 PM",0,"RTST DISTRIBUTED DEPLOYMENT","Tier 1","11","","RTST_DISTRIBUTED",style="dynamic",section="RTST"),
        _row(13,"5:30 PM","5:35 PM",5,"RTST STOP WAS NODES & DMGRS","Tier 1","12","","RTST_STOP_WAS",section="RTST"),
        _row(14,"6:45 PM","6:50 PM",5,"DRAIN ALL INITIATORS","Tier 1","1SS+75 mins","Stop Initiator S at 6:55pm.","DRAIN_INITIATORS",section="Pre-outage"),
        _row(15,"7:00 PM","12:20 AM",320,"OUTAGE","","1SS+90 mins","","OUTAGE",style="milestone",section="Outage"),
        _row(16,"7:00 PM","7:05 PM",5,"NO FMHOME ACCESS","Tier 1","","Execute APLJ9901. Disable customer external access in FMHome.","NO_FMHOME_ACCESS",section="Outage"),
        _row(17,"7:00 PM","7:05 PM",5,"STOP RESOURCES FOR FTP TRANSMISSIONS","Tier 1","","Verify PCOJINTR executed. Drain init-R resources for FTP transmissions.","STOP_FTP_RESOURCES",section="Outage"),
        _row(18,"7:00 PM","8:00 PM",60,"DBAPC@@1 Backup Jobs (DBAPPL01/ DBABDB2P/ DBABDB2D)","Tier 1","","","DBAPC_BACKUP",section="Outage"),
        _row(19,"7:05 PM","7:20 PM",15,"Architect User Help 19.0 - Mode2 Deployment in PROD","Training","16,17","POC: Jeff Pankratz.","ARCHITECT_USER_HELP",style="dynamic",section="Deployments"),
        _row(20,"8:00 PM","8:10 PM",10,"PROD DB Change 1","Tier 1/Ensono","18","Wait for successful completion of Backup Job DBAPC@@1.","PROD_DB_CHANGE_1",style="dynamic",section="Database"),
        _row(21,"8:00 PM","8:15 PM",15,"PROD DB Change 2","Tier 1/Ensono","18","Wait for successful completion of Backup Job DBAPC@@1.","PROD_DB_CHANGE_2",style="dynamic",section="Database"),
        _row(22,"8:10 PM","10:10 PM",120,"Architect Tool 19.0 Release-Mode2 Deployment in PROD","Architect","20","POC: Badri Narayan Krishnan & Amith Gurudu.","ARCHITECT_TOOL_MODE2",style="dynamic",section="Deployments"),
        _row(23,"8:15 PM","8:15 PM",0,"PROD MAINFRAME COBOL TRANSFERS","Tier 1","20,21","","PROD_MAINFRAME_COBOL",style="dynamic",section="Mainframe"),
        _row(24,"7:05 PM","8:05 PM",60,"Bring Distributed Down","","16","","BRING_DISTRIBUTED_DOWN",section="Distributed"),
        _row(25,"7:05 PM","7:30 PM",25,"STOP BATCH CONTAINERS & WAS CLUSTERS","Tier 1","24","Stops PROD WAS and Batch Container servers.","STOP_BATCH_WAS",section="Distributed"),
        _row(26,"7:30 PM","8:00 PM",30,"PROD DISTRIBUTED MODE1 DEPLOYMENTS (DDS AFT, Distribution Processing-GFS)","Tier 1","25","","PROD_DISTRIBUTED_MODE1",style="dynamic",section="Distributed"),
        _row(27,"8:00 PM","8:05 PM",5,"STOP WAS NODES & DMGRs","Tier 1","25,26","Tier 1 send email.","STOP_WAS_NODES",section="Distributed"),
        _row(28,"8:00 PM","8:10 PM",10,"Shutdown MVSB","Tier 1","25,18","Tier 1 must deactivate LPAR in HMC.","SHUTDOWN_MVSB_1",style="dynamic",section="IPL"),
        _row(29,"8:10 PM","8:20 PM",10,"IPL MVSB","Tier 1","28","ATP0C1.","IPL_MVSB_1",style="dynamic",section="IPL"),
        _row(30,"8:20 PM","8:40 PM",20,"Verification after IPL (Shared ZFS)","Ensono/ESM","29","Ensono POC: Adrian Topp & Atpco POC: Torrie Mclaughlin & Rob Boost.","VERIFY_MVSB_1",style="dynamic",section="IPL"),
        _row(31,"8:40 PM","8:50 PM",10,"Shutdown MVSB","Tier 1","30","","SHUTDOWN_MVSB_2",style="dynamic",section="IPL"),
        _row(32,"8:50 PM","9:00 PM",10,"IPL MVSB","Tier 1","31","ATP0C1.","IPL_MVSB_2",style="dynamic",section="IPL"),
        _row(33,"9:00 PM","9:10 PM",10,"Verification after IPL (Shared ZFS)","Ensono/ESM","32","Ensono POC: Adrian Topp & Atpco POC: Torrie Mclaughlin & Rob Boost.","VERIFY_MVSB_2",style="dynamic",section="IPL"),
        _row(34,"9:10 PM","9:20 PM",10,"Shutdown MVSA","Tier 1","30,33","Tier 1 must deactivate LPAR in HMC.","SHUTDOWN_MVSA_1",style="dynamic",section="IPL"),
        _row(35,"9:20 PM","9:30 PM",10,"IPL MVSA","Tier 1","34","ATP0C1.","IPL_MVSA_1",style="dynamic",section="IPL"),
        _row(36,"9:30 PM","9:50 PM",20,"Verification after IPL (Shared ZFS)","Ensono/ESM","35","Ensono POC: Adrian Topp & Atpco POC: Torrie Mclaughlin & Rob Boost.","VERIFY_MVSA_1",style="dynamic",section="IPL"),
        _row(37,"9:50 PM","10:00 PM",10,"Shutdown MVSA","Tier 1","36","","SHUTDOWN_MVSA_2",style="dynamic",section="IPL"),
        _row(38,"10:00 PM","10:10 PM",10,"IPL MVSA","Tier 1","37","ATP0C1.","IPL_MVSA_2",style="dynamic",section="IPL"),
        _row(39,"10:10 PM","10:20 PM",10,"Verification after IPL (Shared ZFS)","Ensono/ESM","38","Ensono POC: Adrian Topp & Atpco POC: Torrie Mclaughlin & Rob Boost.","VERIFY_MVSA_2",style="dynamic",section="IPL"),
        _row(40,"8:15 PM","8:15 PM",0,"Bring Backend Systems Down","","17,23,25","","BACKEND_DOWN",section="Backend"),
        _row(41,"10:10 PM","10:10 PM",0,"Bring Backend Systems Up","","40,35,38","For all environments","BACKEND_UP",section="Backend"),
        _row(42,"10:20 PM","10:20 PM",0,"Data Copies","","18,25,35,36,38,39","DBAPC@@1 must be completed before this task can begin.","DATA_COPIES",section="Backend"),
        _row(47,"10:20 PM","10:25 PM",5,"START ALL INITIATORS","Tier 1","42","","START_INITIATORS",section="Recovery"),
        _row(48,"10:25 PM","10:25 PM",0,"MAINFRAME COBOL ONLY SMOKE TEST","Tier 2/DEV/PT","47","","MAINFRAME_SMOKE",section="Validation"),
        _row(49,"10:20 PM","10:25 PM",5,"Post-Outage Maintenance Schedule","","41,42","Confirm PCOJIPL1 to start (run) VSAM Routing process.","POST_OUTAGE_MAINT",section="Recovery"),
        _row(50,"10:25 PM","10:26 PM",1,"Broadcast all backend apps are available","Tier 1","49","Tier 1 send email.","BROADCAST_BACKEND",section="Recovery"),
        _row(51,"10:20 PM","11:10 PM",50,"Bring Distributed Up","","39","For PROD and RTST only","BRING_DISTRIBUTED_UP",section="Recovery"),
        _row(52,"10:20 PM","10:30 PM",10,"START WAS DMGRs & NODES to confirm PCOSTRT2","Tier 1","27,39","","START_WAS_DMGRS",section="Recovery"),
        _row(53,"10:20 PM","10:20 PM",0,"Start RTST cell to confirm PCOSTRT1","Tier 1","","","START_RTST_CELL",section="Recovery"),
        _row(54,"10:30 PM","11:10 PM",40,"START WAS CLUSTERS & CONTAINERS","Tier 1","52","PROD WAS is started. Tier 1 send email.","START_WAS_CLUSTERS",section="Recovery"),
        _row(55,"11:10 PM","12:10 AM",60,"SMOKE TESTING (Architect, Architect UserHelp and Mode1 Deployments)","DEV/PT","50,51,22,19","","SMOKE_TESTING",style="dynamic",section="Validation"),
        _row(56,"12:10 AM","12:15 AM",5,"Snooze Maintenance in Site 24x7","Tier 1","55","PSS Tier 1 Please confirm > Site24x7GoLive (Folder > OnDemand_prod).","SNOOZE_MAINTENANCE",section="Go-live"),
        _row(57,"12:15 AM","12:20 AM",5,"Execute Go Live","","50,51,55,56","PSS Tier 1 will give Go Live.","EXECUTE_GO_LIVE",style="milestone",section="Go-live"),
        _row(58,"12:15 AM","12:20 AM",5,"prod-message-testing","Tier 1","","Please Confirm eod-prodsubs (JOBS)","PROD_MESSAGE_TESTING",section="Go-live"),
        _row(59,"12:15 AM","12:20 AM",5,"Run Split Smoke Test (SmokeTestSplit.sh)","Tier 1","57","PSS Tier 1 will conduct this task after Go Live for every weekend. This Subscription validation process will be performed prior to 6:00AM Subs and output checked. 81_1 SPR process to be scheduled and validated. No dependencies around this task.","SPLIT_SMOKE",section="Go-live"),
        _row(60,"12:15 AM","12:15 AM",0,"START RESOURCES FOR FTP TRANSMISSIONS","Tier 1","","Confirm PCOJINTR executed. Adds init-R resources back for FTP transmissions.","START_FTP_RESOURCES",section="Go-live"),
        _row(61,"12:15 AM","12:15 AM",0,"FMHOME - CUSTOMERS IN","Tier 1","","Execute APLJ9902. Enables customer external access in FMHome.","FMHOME_CUSTOMERS_IN",section="Go-live"),
        _row(62,"12:20 AM","12:20 AM",0,"OUTAGE ENDS","","57","","OUTAGE_ENDS",style="milestone",section="Go-live"),
        _row(63,"12:20 AM","12:30 AM",10,"Confirm External FMHome access","Tier 1","62","Follow Lead Knowledge Sharing - Weekend Timeline (Go Live) document.","CONFIRM_EXTERNAL_FMHOME",section="Post-go-live"),
        _row(64,"12:30 AM","12:32 AM",2,"Broadcast Go Live time","Tier 1","63","Auditor sends final notice to #OUTAGE NOTIFICATION that installs are complete and system is ready for XXXX Go Live. Auditor also verify SUBS Option #23; (REPLY ALL to original RM notification email).","BROADCAST_GO_LIVE",section="Post-go-live"),
        _row(65,"12:32 AM","12:32 AM",0,"All Adds Processes","Tier 1","64","Not in outage critical path. PCOJIPL2-4 schedule initiates starting All Adds Processes.","ALL_ADDS",style="post_go_live",section="Post-go-live"),
        _row(66,"12:32 AM","12:32 AM",0,"Bring up Distributed Staging to confirm PCOSTRT1 in UTST environment - Option 81","","64","Not in critical path; Starts UTST and GTST cell (be sure to check which data copy is running, if any).","BRING_STAGING",style="post_go_live",section="Post-go-live"),
        _row(67,"12:32 AM","12:32 AM",0,"Bring up Distributed Non-Prod environments","Tier 1","64","CONFIRM > PCOQSTRT a OPTION > 72 (CTMQTST) to start NON-PROD (Cells).","BRING_NONPROD",style="post_go_live",section="Post-go-live"),
        _row(68,"12:30 AM","12:30 AM",0,"Tier 1 Confirm PCOJAM01, 02, 03 & 04 Jobs","Tier 1","1SS+420 mins","","CONFIRM_PCOJAM",section="Post-go-live"),
    ]
    return rows


def _standard_profile(weekend_date: str) -> list[TimelineRow]:
    """Reusable standard Mode1 outage learned from the approved October profile.

    Operational slots own their timing; release windows never replace them.
    Source-specific application labels and DB references are filled by the builder.
    """
    d = _date_label(weekend_date)
    return [
        _row(1, '5:30 PM', '5:30 PM', 0, f'SATURDAY WINDOW {d}', '', '', '', 'SATURDAY_WINDOW', style='static', section='Standard outage'),
        _row(2, '5:30 PM', '6:50 PM', 80, 'PRE-OUTAGE', '', '', '', 'PRE_OUTAGE', style='milestone', section='Standard outage'),
        _row(3, '5:30 PM', '5:50 PM', 20, 'BACKUP : UTST/GTST Catalog & Directory', 'Tier 1', '', 'Execute DBABDB2U, DBABDB2G on MVSD.', 'BACKUP_UTST_GTST', style='static', section='Standard outage'),
        _row(4, '5:30 PM', '6:05 PM', 35, 'RTST Deployment', '', '', '', 'RTST_DEPLOYMENT', style='static', section='Standard outage'),
        _row(5, '5:30 PM', '5:30 PM', 0, 'Bring RTST back end up', '', '', '', 'RTST_BACKEND_UP', style='static', section='Standard outage'),
        _row(6, '5:30 PM', '5:30 PM', 0, 'Tier 1 Confirms DBARRPLV (RTST Refresh)', 'Tier 1', '5', '', 'RTST_REFRESH_CONFIRM', style='static', section='Standard outage'),
        _row(7, '5:30 PM', '5:30 PM', 0, 'RTST START WAS DMGRs & NODES', 'Tier 1', '', 'Tier 1 REPLIES ALL to timeline email when task is complete.', 'RTST_START_WAS', style='static', section='Standard outage'),
        _row(8, '5:30 PM', '6:00 PM', 30, 'RTST DISTRIBUTED MODE1 DEPLOYMENTS', 'Tier 1', '7', '', 'RTST_DISTRIBUTED_MODE1', style='dynamic', section='Standard outage'),
        _row(9, '6:00 PM', '6:05 PM', 5, 'RTST STOP WAS NODES & DMGRS', 'Tier 1', '8', '', 'RTST_STOP_WAS', style='static', section='Standard outage'),
        _row(10, '6:45 PM', '6:50 PM', 5, 'DRAIN ALL INITIATORS (Keep 1 class x and ps open)', 'Tier 1', '1SS+75 mins', '', 'DRAIN_INITIATORS', style='static', section='Standard outage'),
        _row(11, '7:00 PM', '9:50 PM', 170, 'OUTAGE', '', '1SS+90 mins', '', 'OUTAGE', style='milestone', section='Standard outage'),
        _row(12, '7:00 PM', '7:05 PM', 5, 'NO FMHOME ACCESS', 'Tier 1', '', 'Execute APLJ9901. Disable customer external access in FMHome.', 'NO_FMHOME_ACCESS', style='static', section='Standard outage'),
        _row(13, '7:00 PM', '7:05 PM', 5, 'STOP RESOURCES FOR FTP TRANSMISSIONS', 'Tier 1', '', 'Verify PCOJINTR executed. Drain init-R resources for FTP transmissions.', 'STOP_FTP_RESOURCES', style='static', section='Standard outage'),
        _row(14, '7:00 PM', '8:00 PM', 60, 'DBAPC@@1 Backup Jobs (DBAPPL01/ DBABDB2P/ DBABDB2D)', 'Tier 1', '', '', 'DBAPC_BACKUP', style='static', section='Standard outage'),
        _row(15, '8:00 PM', '8:20 PM', 20, 'PROD Database Change', 'Ensono/Tier 1', '14', 'Run after the successful completion of the nightly DBA backup job, DBAPC@@1.', 'PROD_DB_CHANGE_1', style='dynamic', section='Standard outage'),
        _row(16, '7:05 PM', '8:05 PM', 60, 'Bring Distributed Down', '', '12', '', 'BRING_DISTRIBUTED_DOWN', style='static', section='Standard outage'),
        _row(17, '7:05 PM', '7:20 PM', 15, 'STOP BATCH CONTAINERS & WAS CLUSTERS', 'Tier 1', '', 'Stops PROD WAS and Batch Container servers.', 'STOP_BATCH_WAS', style='static', section='Standard outage'),
        _row(18, '7:20 PM', '8:00 PM', 40, 'PROD DISTRIBUTED MODE1 DEPLOYMENTS', 'Tier 1', '17', '', 'PROD_DISTRIBUTED_MODE1', style='dynamic', section='Standard outage'),
        _row(19, '8:00 PM', '8:05 PM', 5, 'STOP WAS NODES & DMGRs', 'Tier 1', '17,18', 'Tier 1 send email.', 'STOP_WAS_NODES', style='static', section='Standard outage'),
        _row(20, '7:20 PM', '7:20 PM', 0, 'Bring Backend Systems Down', '', '13,17', '', 'BACKEND_DOWN', style='static', section='Standard outage'),
        _row(21, '7:20 PM', '7:20 PM', 0, 'Bring Backend Systems Up', '', '20', 'For all environments', 'BACKEND_UP', style='static', section='Standard outage'),
        _row(22, '8:00 PM', '8:00 PM', 0, 'Data Copies', '', '14,17', 'DBAPC@@1 must be completed before this task can begin.', 'DATA_COPIES', style='static', section='Standard outage'),
        _row(23, '8:00 PM', '8:00 PM', 0, 'DATA COPY Part 2: PROD to GTST/UTST - VSAM copies (Canceled)', 'Tier 1', '', 'Requires CICS down (USP/GLD).', 'DATA_COPY_PART2', style='cancelled', section='Standard outage'),
        _row(24, '8:00 PM', '8:00 PM', 0, 'DATA COPY Part 3: PROD to UTST (Canceled)', 'Tier 1', '23', 'DB2P/DB2U must be up.', 'DATA_COPY_PART3_UTST', style='cancelled', section='Standard outage'),
        _row(25, '8:00 PM', '8:00 PM', 0, 'DATA COPY Part 3: PROD to GTST (Canceled)', 'Tier 1', '24', 'DB2P/DB2G must be up; runs on the last Saturday of every month unless requested otherwise.', 'DATA_COPY_PART3_GTST', style='cancelled', section='Standard outage'),
        _row(26, '8:00 PM', '8:00 PM', 0, 'DATA COPY Part 4: GTST/UTST Target Jobs (Canceled)', 'Tier 1', '25', 'Not in Outage Critical Path. 2 to 4 hours to complete.', 'DATA_COPY_PART4', style='cancelled', section='Standard outage'),
        _row(27, '8:00 PM', '8:05 PM', 5, 'START ALL INITIATORS (Confirm that All 4 LPARS are up inlcuding MVSC)', 'Tier 1', '22', '', 'START_INITIATORS', style='static', section='Standard outage'),
        _row(28, '8:05 PM', '8:05 PM', 0, 'MAINFRAME COBOL ONLY SMOKE TEST', 'Tier 2/DEV/PT', '27', '', 'MAINFRAME_SMOKE', style='static', section='Standard outage'),
        _row(29, '8:00 PM', '8:05 PM', 5, 'Confirm PCOJIPL1 for the Post-Outage Maintenance Schedule', '', '21,22', '', 'POST_OUTAGE_MAINT', style='static', section='Standard outage'),
        _row(30, '8:05 PM', '8:06 PM', 1, 'Broadcast all backend apps are available', 'Tier 1', '29', '', 'BROADCAST_BACKEND', style='static', section='Standard outage'),
        _row(31, '8:20 PM', '9:05 PM', 45, 'Bring Distributed Up', '', '19,15', 'For PROD and RTST only', 'BRING_DISTRIBUTED_UP', style='static', section='Standard outage'),
        _row(32, '8:20 PM', '8:30 PM', 10, 'Confirm PCOSTRT2 to START WAS DMGRs & NODES', 'Tier 1', '19', '', 'START_WAS_DMGRS', style='static', section='Standard outage'),
        _row(33, '8:20 PM', '8:20 PM', 0, 'Confirm PCOSTRT1 to Start RTST cell', 'Tier 1', '', '', 'START_RTST_CELL', style='static', section='Standard outage'),
        _row(34, '8:30 PM', '8:55 PM', 25, 'START WAS CLUSTERS & CONTAINERS', 'Tier 1', '32', 'PROD WAS is started. Tier 1 send email.', 'START_WAS_CLUSTERS', style='static', section='Standard outage'),
        _row(35, '8:55 PM', '9:05 PM', 10, 'Check F5 changes for U and G on PROD F5', 'DIS', '34', 'POC: Lakshmi Gudavalli.', 'F5_VALIDATION', style='static', section='Standard outage'),
        _row(36, '9:05 PM', '9:35 PM', 30, 'SMOKE TESTING', 'DEV/PT', '35', '', 'SMOKE_TESTING', style='static', section='Standard outage'),
        _row(37, '9:35 PM', '9:40 PM', 5, 'Snooze Maintenance in Site 24x7', 'Tier 1', '36', 'PSS Tier 1 Please confirm > Site24x7GoLive (Folder > OnDemand_prod). No dependencies around this task.', 'SNOOZE_MAINTENANCE', style='static', section='Standard outage'),
        _row(38, '9:40 PM', '9:50 PM', 10, 'Execute Go Live', '', '30,37', 'PSS Tier 1 will give Go Live.', 'EXECUTE_GO_LIVE', style='milestone', section='Standard outage'),
        _row(39, '9:40 PM', '9:45 PM', 5, 'prod-message-testing', 'Tier 1', '', 'Please Confirm eod-prodsubs (JOBS)', 'PROD_MESSAGE_TESTING', style='static', section='Standard outage'),
        _row(40, '9:40 PM', '9:50 PM', 10, 'Run Split Smoke Test (SmokeTestSplit.sh)', 'Tier 1', '', 'PSS Tier 1 will conduct this task after Go Live for every weekend. This Subscription validation process will be performed prior to 6:00AM Subs and output checked. 81_1 SPR process to be scheduled and validated. No dependencies around this task.', 'SPLIT_SMOKE', style='static', section='Standard outage'),
        _row(41, '9:40 PM', '9:40 PM', 0, 'START RESOURCES FOR FTP TRANSMISSIONS', 'Tier 1', '', 'Confirm PCOJINTR executed. Adds init-R resources back for FTP transmissions.', 'START_FTP_RESOURCES', style='static', section='Standard outage'),
        _row(42, '9:40 PM', '9:40 PM', 0, 'Execute APLJ9902 to let Customers access FMHome', 'Tier 1', '', 'Enables customer external access in FMHome.', 'FMHOME_CUSTOMERS_IN', style='static', section='Standard outage'),
        _row(43, '9:40 PM', '9:42 PM', 2, 'Broadcast Go Live time', 'Tier 1', '42', 'Auditor sends final notice to outadvisory@atpco.net (!OUTAGE NOTIFICATION) that installs are complete and system is ready for XXXX Go Live. Auditor also verify SUBS Option #23; (REPLY ALL to original RM notification email).', 'BROADCAST_GO_LIVE', style='static', section='Standard outage'),
        _row(44, '9:50 PM', '9:50 PM', 0, 'OUTAGE ENDS', '', '38', '', 'OUTAGE_ENDS', style='milestone', section='Standard outage'),
        _row(45, '9:50 PM', '10:00 PM', 10, 'Confirm External FMHome access', 'Tier 1', '44', 'Follow Lead Knowledge Sharing - Weekend Timeline (Go Live) document.', 'CONFIRM_EXTERNAL_FMHOME', style='static', section='Standard outage'),
        _row(46, '9:42 PM', '9:42 PM', 0, 'All Adds Processes', 'Tier 1', '43', 'Not in outage critical path. PCOJIPL2-4 schedule initiates starting All Adds Processes.', 'ALL_ADDS', style='post_go_live', section='Standard outage'),
        _row(47, '9:42 PM', '9:42 PM', 0, 'Bring up Distributed Staging to confirm PCOSTRT1 in UTST environment - Option 81', '', '43', 'Not in critical path; Starts UTST and GTST cell (be sure to check which data copy is running, if any).', 'BRING_STAGING', style='post_go_live', section='Standard outage'),
        _row(48, '9:42 PM', '9:42 PM', 0, 'Bring up Distributed Non-Prod environments', 'Tier 1', '43', 'CONFIRM > PCOQSTRT a OPTION > 72 (CTMQTST) to start NON-PROD (Cells).', 'BRING_NONPROD', style='post_go_live', section='Standard outage'),
        _row(49, '12:30 AM', '12:30 AM', 0, 'Tier 1 Confirm PCOJAM01, 02, 03 & 04 Jobs', 'Tier 1', '1SS+420 mins', '', 'CONFIRM_PCOJAM', style='static', section='Standard outage'),
    ]

def _no_outage_profile(weekend_date: str) -> list[TimelineRow]:
    d = _date_label(weekend_date)
    return [
        _row(1,"5:30 PM","5:30 PM",0,f"SATURDAY WINDOW {d}",anchor="SATURDAY_WINDOW"),
        _row(2,"5:30 PM","6:00 PM",30,"STANDARD BACKUPS","Tier 1","","Backups may run while the environment remains available.","STANDARD_BACKUPS"),
        _row(3,"6:00 PM","6:05 PM",5,"Confirm no active outage work","Tier 1","2","No deployments, database copies, or active maintenance are scheduled.","CONFIRM_NO_OUTAGE"),
        _row(4,"6:05 PM","6:05 PM",0,"Weekend monitoring remains active","Tier 1","3","No customer access or FTP resources are suspended.","MONITORING_ACTIVE"),
    ]
