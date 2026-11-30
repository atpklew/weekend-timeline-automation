from __future__ import annotations

import json
import shutil
import sqlite3
import threading
from copy import deepcopy
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from .artifacts import LocalArtifactStore
from .builder import TimelineBuilder
from .config import Settings, load_json_config
from .database import Database
from .freeze import compute_freeze_deadline, weekend_date_from_release
from .mapping import suggest_timeline_mapping
from .profiles import get_profile, list_profiles, recommend_profile
from .readiness import ReadinessEvaluator
from .servicenow import ServiceNowClient, ServiceNowError
from .summary import build_inclusion_summary
from .utils import iso_now, json_dumps, opaque_id, sha256_file
from .validator import TimelineValidator
from .workbook import WorkbookWriter
from .weekly_source import suggest_weekly_mapping


class WorkflowError(RuntimeError):
    def __init__(self, message: str, *, code: str = "WORKFLOW_ERROR", status_code: int = 400):
        super().__init__(message)
        self.code = code
        self.status_code = status_code


class WorkflowService:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.db = Database(settings.database_path)
        self.freeze_policy = load_json_config(settings.freeze_policy_file)
        self.readiness = ReadinessEvaluator(self.freeze_policy)
        self.builder = TimelineBuilder()
        self.validator = TimelineValidator()
        self.writer = WorkbookWriter()
        self.artifacts = LocalArtifactStore(settings, self.db)
        self._finalize_lock = threading.RLock()

    def system_status(self, *, refresh: bool = False) -> dict[str, Any]:
        service_now = {
            "status": "configured" if self.settings.snow_configured else "not_configured",
            "environment": self.settings.snow_environment,
            "environmentLabel": self.settings.snow_environment_label,
            "instance": self.settings.snow_base_url,
            "hostname": self.settings.snow_hostname,
            "authHeader": self.settings.snow_auth_header,
            "keyConfigured": bool(self.settings.snow_api_key),
            "secretProvider": self.settings.snow_secret_provider,
            "tlsVerification": self.settings.snow_verify_tls,
        }
        if refresh and self.settings.snow_configured:
            service_now.update(ServiceNowClient(self.settings).diagnose_access())
        return {
            "serviceNow": service_now,
            "artifactBackend": self.settings.artifact_backend,
            "database": str(self.settings.database_path.relative_to(self.settings.base_dir)),
            "profiles": list_profiles(),
            "defaultSourceMode": self.settings.default_source_mode,
            "defaultWeekendDate": self.settings.default_weekend_date,
            "autoRefreshSeconds": self.settings.auto_refresh_seconds,
            "recentReleases": {
                "label": "Releases on and after last week",
                "limit": self.settings.recent_release_limit,
                "table": "rm_release",
                "directTableApi": True,
            },
            "security": {
                "authMode": self.settings.auth_mode,
                "loopbackOnly": self.settings.loopback_only,
                "clientIdentityHeadersAccepted": self.settings.allow_client_identity_headers,
                "maxUploadBytes": self.settings.max_upload_bytes,
            },
        }

    def test_authentication(self) -> dict[str, Any]:
        return ServiceNowClient(self.settings).test_authentication()





    def available_releases(self, *, limit: int = 30, on_cycle_only: bool = True) -> dict[str, Any]:
        client = ServiceNowClient(self.settings)
        releases = client.list_releases(limit=limit, on_cycle_only=on_cycle_only)
        return {
            "environment": self.settings.snow_environment,
            "environmentLabel": self.settings.snow_environment_label,
            "instance": self.settings.snow_base_url,
            "count": len(releases),
            "releases": releases,
        }


    def recent_releases(
        self,
        *,
        cycle: str = "all",
        limit: int | None = None,
    ) -> dict[str, Any]:
        client = ServiceNowClient(self.settings)
        inspection = client.list_recent_releases(
            cycle=cycle,
            limit=limit or self.settings.recent_release_limit,
        )
        payload = inspection.to_dict()
        payload.update({
            "environment": self.settings.snow_environment,
            "environmentLabel": self.settings.snow_environment_label,
            "instance": self.settings.snow_base_url,
            "sourceMode": "recent_releases",
            "queryAudit": [entry.to_dict() for entry in client.audit],
        })
        return payload

    def inspect_recent_release(self, release_number: str) -> dict[str, Any]:
        client = ServiceNowClient(self.settings)
        recent = client.list_recent_releases(cycle="all", limit=self.settings.recent_release_limit)
        selected = release_number.strip().upper()
        available = {release.number.upper() for release in recent.releases}
        if selected not in available:
            raise WorkflowError(
                f"{selected} is not in the current recent-release window. Refresh the list and choose a returned release.",
                code="RELEASE_NOT_IN_RECENT_WINDOW",
            )
        release, changes = client.inspect_release(selected)
        self._validate_release_cycle(release.to_dict())
        raw = dict(release.raw or {})
        raw.update({
            "source_mode": "recent_releases",
            "selection_method": "direct_rm_release_date_window",
            "recent_release_window_start": recent.window_start,
            "recent_release_start_field": recent.start_field,
            "recent_release_query": recent.encoded_query,
            "release_context": True,
        })
        release.raw = raw
        freeze = compute_freeze_deadline(release.planned_start, timezone_name=self.freeze_policy["timezone"])
        weekend_date = weekend_date_from_release(release.planned_start, self.freeze_policy["timezone"])
        return {
            "environment": self.settings.snow_environment,
            "environmentLabel": self.settings.snow_environment_label,
            "instance": self.settings.snow_base_url,
            "sourceMode": "recent_releases",
            "recentReleaseWindow": recent.to_dict(),
            "release": release.to_dict(),
            "weekendDate": weekend_date,
            "freezeDeadline": freeze.isoformat(),
            "changeCount": len(changes),
            "expectedChangeCount": release.expected_change_count,
            "countReconciled": release.expected_change_count in (None, len(changes)),
            "changes": [self._change_preview(change.to_dict()) for change in changes],
            "profile_recommendation": recommend_profile(changes),
            "queryAudit": [entry.to_dict() for entry in client.audit],
        }



    def preflight_change(self, payload: dict[str, Any]) -> dict[str, Any]:
        from .models import ChangeRecord, ReleaseRecord
        client = ServiceNowClient(self.settings)
        release, _ = client.inspect_release(payload["release_number"])
        self._validate_release_cycle(release.to_dict())
        change = ChangeRecord(
            number="PREFLIGHT",
            sys_id="preflight",
            short_description=payload.get("short_description", "Proposed change"),
            target_ci=payload.get("target_ci", ""),
            state="Proposed",
            change_type=payload.get("change_type", "Normal"),
            subtype=payload.get("subtype", ""),
            assignment_group=payload.get("assignment_group", ""),
            planned_start=payload.get("planned_start", ""),
            planned_end=payload.get("planned_end", ""),
            implementation_plan=payload.get("implementation_plan", ""),
            backout_plan=payload.get("backout_plan", ""),
            test_plan=payload.get("test_plan", ""),
            dependencies=payload.get("dependencies", ""),
            approval=payload.get("approval", ""),
            emergency_justification=payload.get("emergency_justification", ""),
            director_approval=payload.get("director_approval", ""),
            rm_approval=payload.get("rm_approval", ""),
            tier1_confirmation=payload.get("tier1_confirmation", ""),
            risk_impact=payload.get("risk_impact", ""),
            sys_updated_on=iso_now(),
            sys_mod_count="0",
            raw={},
        )
        result = self.readiness.evaluate(change, release).to_dict()
        freeze = compute_freeze_deadline(release.planned_start, timezone_name=self.freeze_policy["timezone"])
        return {
            "allowed": bool(result["eligible"]),
            "release": release.to_dict(),
            "freezeDeadline": freeze.isoformat(),
            "result": result,
            "submissionEnabled": False,
            "message": "Preflight passed. ServiceNow submission remains disabled." if result["eligible"] else result["explanation"],
        }

    def inspect_release(self, release_number: str) -> dict[str, Any]:
        client = ServiceNowClient(self.settings)
        try:
            release, changes = client.inspect_release(release_number)
        except ValueError as exc:
            raise WorkflowError(str(exc), code="INVALID_RELEASE_NUMBER", status_code=422) from exc

        self._validate_release_cycle(release.to_dict())
        if not str(release.planned_start or "").strip():
            raise WorkflowError(
                f"Release {release.number} was found, but its planned start date is not readable through the ServiceNow API. "
                "Confirm the Production API user can read the release planned-start field.",
                code="RELEASE_PLANNED_START_UNREADABLE",
                status_code=422,
            )
        try:
            freeze = compute_freeze_deadline(release.planned_start, timezone_name=self.freeze_policy["timezone"])
            weekend_date = weekend_date_from_release(release.planned_start, self.freeze_policy["timezone"])
        except ValueError as exc:
            raise WorkflowError(
                f"Release {release.number} was found, but its planned start value could not be interpreted: "
                f"{release.planned_start!r}. Run DIAGNOSE_RLSE_V40_5.bat {release.number} to inspect the returned fields.",
                code="RELEASE_PLANNED_START_INVALID",
                status_code=422,
            ) from exc
        return {
            "environment": self.settings.snow_environment,
            "environmentLabel": self.settings.snow_environment_label,
            "instance": self.settings.snow_base_url,
            "release": release.to_dict(),
            "weekendDate": weekend_date,
            "freezeDeadline": freeze.isoformat(),
            "changeCount": len(changes),
            "expectedChangeCount": release.expected_change_count,
            "countReconciled": release.expected_change_count in (None, len(changes)),
            "changes": [self._change_preview(change.to_dict()) for change in changes],
            "profile_recommendation": recommend_profile(changes),
            "queryAudit": [entry.to_dict() for entry in client.audit],
        }

    def inspect_week(self, weekend_date: str, *, include_saturday_late: bool = False) -> dict[str, Any]:
        client = ServiceNowClient(self.settings)
        result = client.inspect_week(weekend_date, include_saturday_late=include_saturday_late)
        return {
            "environment": self.settings.snow_environment,
            "environmentLabel": self.settings.snow_environment_label,
            "instance": self.settings.snow_base_url,
            "sourceMode": "historical_week",
            "release": result.release.to_dict(),
            "weekendDate": result.window.weekend_date,
            "intakeWindow": result.window.to_dict(),
            "changeCount": len(result.changes),
            "expectedChangeCount": len(result.changes),
            "countReconciled": True,
            "parentRecordCount": result.parent_count,
            "standaloneTaskCount": result.task_count,
            "changeRequestCount": result.change_request_count,
            "sourceWarnings": result.source_warnings or [],
            "excludedNoiseCount": len(result.excluded),
            "changes": [self._change_preview(change.to_dict()) for change in result.changes],
            "profile_recommendation": recommend_profile(result.changes),
            "excluded": result.excluded,
            "queryAudit": [entry.to_dict() for entry in client.audit],
        }



    def create_run(
        self,
        *,
        release_number: str = "",
        profile_name: str,
        output_mode: str,
        actor: str,
        source_mode: str = "release",
        weekend_date: str = "",
        include_saturday_late: bool = False,
        supersedes_artifact_id: str | None = None,
    ) -> dict[str, Any]:
        if source_mode == "recent_releases":
            return self._create_recent_release_run(
                release_number=release_number,
                profile_name=profile_name,
                output_mode=output_mode,
                actor=actor,
                supersedes_artifact_id=supersedes_artifact_id,
            )
        if source_mode == "historical_week":
            return self._create_week_run(
                weekend_date=weekend_date,
                profile_name=profile_name,
                output_mode=output_mode,
                actor=actor,
                include_saturday_late=include_saturday_late,
                supersedes_artifact_id=supersedes_artifact_id,
            )
        return self._create_release_run(
            release_number=release_number,
            profile_name=profile_name,
            output_mode=output_mode,
            actor=actor,
            supersedes_artifact_id=supersedes_artifact_id,
        )


    def _create_recent_release_run(
        self,
        *,
        release_number: str,
        profile_name: str,
        output_mode: str,
        actor: str,
        supersedes_artifact_id: str | None = None,
    ) -> dict[str, Any]:
        client = ServiceNowClient(self.settings)
        recent = client.list_recent_releases(cycle="all", limit=self.settings.recent_release_limit)
        selected = release_number.strip().upper()
        available = {release.number.upper() for release in recent.releases}
        if not selected:
            raise WorkflowError("Choose a release from the recent release list.", code="RECENT_RELEASE_REQUIRED")
        if selected not in available:
            raise WorkflowError(
                f"{selected} is not in the current recent-release window. Refresh the list and choose a returned release.",
                code="RELEASE_NOT_IN_RECENT_WINDOW",
            )
        release, changes = client.inspect_release(selected)
        profile_name = self._resolve_profile(profile_name, changes)
        release_dict = release.to_dict()
        self._validate_release_cycle(release_dict)
        raw = dict(release.raw or {})
        raw.update({
            "source_mode": "recent_releases",
            "selection_method": "direct_rm_release_date_window",
            "recent_release_window_start": recent.window_start,
            "recent_release_start_field": recent.start_field,
            "recent_release_query": recent.encoded_query,
            "release_context": True,
        })
        release.raw = raw
        release_dict = release.to_dict()
        weekend_date = weekend_date_from_release(release.planned_start, self.freeze_policy["timezone"])
        run_id = self._run_id(release.number)
        self.db.create_run(
            run_id=run_id,
            release_number=release.number,
            release_sys_id=release.sys_id,
            weekend_date=weekend_date,
            profile_name=profile_name,
            output_mode=output_mode,
            release_json=release_dict,
            created_by=actor,
            supersedes_artifact_id=supersedes_artifact_id,
        )
        items = self._evaluate_changes(changes, release_dict)
        self.db.replace_changes(run_id, items)
        self.db.add_audit({
            "event_id": opaque_id("event"),
            "run_id": run_id,
            "event_type": "recent_release_confirmed",
            "actor": actor,
            "details": {
                "release": release.number,
                "changeCount": len(changes),
                "windowStart": recent.window_start,
                "startField": recent.start_field,
            },
        })
        run_folder = self._run_folder(run_id)
        run_folder.mkdir(parents=True, exist_ok=True)
        (run_folder / "release_snapshot.json").write_text(json.dumps(release_dict, indent=2, default=str), encoding="utf-8")
        (run_folder / "recent_release_selection.json").write_text(
            json.dumps({
                "windowStart": recent.window_start,
                "windowLabel": recent.window_label,
                "startField": recent.start_field,
                "encodedQuery": recent.encoded_query,
                "selectedRelease": release.number,
            }, indent=2, default=str),
            encoding="utf-8",
        )
        (run_folder / "query_audit.json").write_text(json.dumps([a.to_dict() for a in client.audit], indent=2), encoding="utf-8")
        self._auto_build_initial_draft(run_id, actor=actor)
        return self.get_run(run_id)

    def _create_release_run(
        self,
        *,
        release_number: str,
        profile_name: str,
        output_mode: str,
        actor: str,
        supersedes_artifact_id: str | None = None,
    ) -> dict[str, Any]:
        client = ServiceNowClient(self.settings)
        release, changes = client.inspect_release(release_number)
        profile_name = self._resolve_profile(profile_name, changes)
        release_dict = release.to_dict()
        self._validate_release_cycle(release_dict)
        weekend_date = weekend_date_from_release(release.planned_start, self.freeze_policy["timezone"])
        run_id = self._run_id(release.number)
        self.db.create_run(
            run_id=run_id,
            release_number=release.number,
            release_sys_id=release.sys_id,
            weekend_date=weekend_date,
            profile_name=profile_name,
            output_mode=output_mode,
            release_json=release_dict,
            created_by=actor,
            supersedes_artifact_id=supersedes_artifact_id,
        )
        items = self._evaluate_changes(changes, release_dict)
        self.db.replace_changes(run_id, items)
        self.db.add_audit({
            "event_id": opaque_id("event"),
            "run_id": run_id,
            "event_type": "release_confirmed",
            "actor": actor,
            "details": {"release": release.number, "changeCount": len(changes)},
        })
        run_folder = self._run_folder(run_id)
        run_folder.mkdir(parents=True, exist_ok=True)
        (run_folder / "release_snapshot.json").write_text(json.dumps(release_dict, indent=2, default=str), encoding="utf-8")
        (run_folder / "query_audit.json").write_text(json.dumps([a.to_dict() for a in client.audit], indent=2), encoding="utf-8")
        self._auto_build_initial_draft(run_id, actor=actor)
        return self.get_run(run_id)

    def _create_week_run(
        self,
        *,
        weekend_date: str,
        profile_name: str,
        output_mode: str,
        actor: str,
        include_saturday_late: bool = False,
        supersedes_artifact_id: str | None = None,
    ) -> dict[str, Any]:
        if not weekend_date:
            raise WorkflowError("Choose the historical Saturday before continuing.", code="WEEKEND_DATE_REQUIRED")
        client = ServiceNowClient(self.settings)
        result = client.inspect_week(weekend_date, include_saturday_late=include_saturday_late)
        profile_name = self._resolve_profile(profile_name, result.changes)
        release = result.release
        release_dict = release.to_dict()
        run_id = self._run_id(release.number)
        self.db.create_run(
            run_id=run_id,
            release_number=release.number,
            release_sys_id=release.sys_id,
            weekend_date=result.window.weekend_date,
            profile_name=profile_name,
            output_mode=output_mode,
            release_json=release_dict,
            created_by=actor,
            supersedes_artifact_id=supersedes_artifact_id,
        )
        items = self._evaluate_weekly_changes(result.changes)
        self.db.replace_changes(run_id, items)
        self.db.add_audit({
            "event_id": opaque_id("event"),
            "run_id": run_id,
            "event_type": "historical_week_confirmed",
            "actor": actor,
            "details": {
                "weekendDate": result.window.weekend_date,
                "intakeStart": result.window.intake_start_ts,
                "intakeEnd": result.window.intake_end_ts,
                "candidateCount": len(result.changes),
                "excludedNoiseCount": len(result.excluded),
            },
        })
        run_folder = self._run_folder(run_id)
        run_folder.mkdir(parents=True, exist_ok=True)
        (run_folder / "release_snapshot.json").write_text(json.dumps(release_dict, indent=2, default=str), encoding="utf-8")
        (run_folder / "query_audit.json").write_text(json.dumps([a.to_dict() for a in client.audit], indent=2), encoding="utf-8")
        (run_folder / "weekly_selection_audit.json").write_text(
            json.dumps({
                "sourceMode": "historical_week",
                "window": result.window.to_dict(),
                "candidateCount": len(result.changes),
                "parentRecordCount": result.parent_count,
                "standaloneTaskCount": result.task_count,
                "changeRequestCount": result.change_request_count,
                "sourceWarnings": result.source_warnings or [],
                "excludedNoiseCount": len(result.excluded),
                "excludedRecords": result.excluded,
            }, indent=2, default=str),
            encoding="utf-8",
        )
        self._auto_build_initial_draft(run_id, actor=actor)
        return self.get_run(run_id)

    def get_run(self, run_id: str) -> dict[str, Any]:
        run = self.db.get_run(run_id)
        if not run:
            raise WorkflowError("The requested timeline run was not found.", code="RUN_NOT_FOUND", status_code=404)
        run["changes"] = self.db.list_changes(run_id)
        run["profile_recommendation"] = recommend_profile([item["change"] for item in run["changes"]])
        if run["draft_revision"]:
            run["timelineRows"] = self.db.get_revision_rows(run_id, run["draft_revision"])
            run["issues"] = self.db.list_issues(run_id, run["draft_revision"])
            run["changes"] = self._placement_review_view(run["changes"], run["issues"])
        else:
            run["timelineRows"] = []
            run["issues"] = []
        return run

    @staticmethod
    def _placement_review_view(changes: list[dict[str, Any]], issues: list[dict[str, Any]]) -> list[dict[str, Any]]:
        pending = {
            issue.get("source_ticket") for issue in issues
            if issue.get("status", "open") == "open"
            and issue.get("code") in {"PLACEMENT_REVIEW_REQUIRED", "MANUAL_OVERRIDE_SOURCE_CHANGED"}
        }
        return [
            {**item, "mapping": {**item.get("mapping", {}), "review_required": True, "automation_status": "needs_review"}}
            if item["change"]["number"] in pending and item.get("included") else item
            for item in changes
        ]

    @staticmethod
    def _resolve_profile(profile_name: str, changes: list[Any]) -> str:
        selected = profile_name if profile_name and profile_name != "auto" else recommend_profile(changes)["recommendedProfile"]
        if selected not in {profile["id"] for profile in list_profiles()}:
            raise WorkflowError("Choose a supported weekend profile.", code="INVALID_PROFILE", status_code=422)
        return selected

    def review_change(
        self,
        run_id: str,
        change_number: str,
        *,
        decision: str,
        comment: str,
        actor: str,
        target_anchor: str | None = None,
        representation: str | None = None,
    ) -> dict[str, Any]:
        self._require_editable_run(run_id)
        allowed = {"pending", "accept", "approve", "excluded", "needs_info", "map_existing"}
        if decision not in allowed:
            raise WorkflowError("Unsupported review decision.")
        item = next((row for row in self.db.list_changes(run_id) if row["change_number"] == change_number), None)
        if not item:
            raise WorkflowError("The change was not found in this release.", status_code=404)

        mapping = dict(item.get("mapping") or {})
        if decision == "map_existing":
            if not target_anchor:
                raise WorkflowError("Select a timeline placement before saving an override.", code="PLACEMENT_REQUIRED", status_code=422)
            if representation == "reference_only" and target_anchor != "REFERENCE_ONLY":
                raise WorkflowError("Reference-only representation requires the Reference only placement.", code="INVALID_PLACEMENT", status_code=422)
            mapping["anchor"] = target_anchor
            mapping["anchors"] = [target_anchor]
            mapping["representation"] = "reference_only" if target_anchor == "REFERENCE_ONLY" else representation or "aggregate"
            mapping["reason"] = "Reviewer-selected timeline placement"
            mapping["reviewer_locked"] = True
            mapping["review_required"] = False
            mapping["automation_status"] = "manually_adjusted"
            mapping["manual_override_stale"] = False
        elif decision in {"accept", "approve"}:
            mapping["review_required"] = False
            mapping["reviewer_locked"] = True
            mapping["automation_status"] = "reviewer_confirmed"
            mapping["manual_override_stale"] = False
        elif decision == "needs_info":
            mapping["review_required"] = True
            mapping["automation_status"] = "needs_review"

        included = decision != "excluded"
        self.db.update_change_review(
            run_id,
            change_number,
            reviewer_status=decision,
            reviewer_comment=comment,
            reviewed_by=actor,
            included=included,
            mapping=mapping,
        )
        self.db.add_audit({
            "event_id": opaque_id("event"), "run_id": run_id, "event_type": "change_reviewed", "actor": actor,
            "details": {"changeNumber": change_number, "decision": decision, "comment": comment},
        })
        run = self.db.get_run(run_id)
        if run and run.get("draft_revision"):
            self._rebuild_working_draft(run_id, actor=actor, reason="review_decision")
        else:
            self._refresh_summary(run_id)
        return self.get_run(run_id)

    def get_summary(self, run_id: str) -> dict[str, Any]:
        return self._refresh_summary(run_id)

    def build_draft(self, run_id: str, *, acknowledge_exclusions: bool, actor: str) -> dict[str, Any]:
        run = self._require_editable_run(run_id)
        summary = self._refresh_summary(run_id)
        if not summary["can_build"]:
            raise WorkflowError("The timeline cannot be built until the release counts reconcile.", code="SUMMARY_NOT_BUILDABLE")
        if summary["requires_acknowledgement"] and not acknowledge_exclusions:
            raise WorkflowError("Acknowledge the manually excluded changes before continuing.", code="EXCLUSIONS_NOT_ACKNOWLEDGED")
        return self._rebuild_working_draft(run_id, actor=actor, reason="manual_rebuild")

    def refresh_run(self, run_id: str, *, actor: str) -> dict[str, Any]:
        run = self.db.get_run(run_id)
        if not run:
            raise WorkflowError("The requested run was not found.", status_code=404)
        if run.get("status") == "finalized":
            raise WorkflowError("This timeline is finalized. Create a corrected revision before refreshing it.", code="FINALIZED_RUN")

        old_items = {item["change_number"]: item for item in self.db.list_changes(run_id)}
        source_mode = str((run.get("release", {}).get("raw") or {}).get("source_mode") or "release")
        client = ServiceNowClient(self.settings)
        if source_mode == "historical_week":
            result = client.inspect_week(run["weekend_date"], include_saturday_late=False)
            release = result.release
            fresh_items = self._evaluate_weekly_changes(result.changes)
        else:
            release, changes = client.inspect_release(run["release_number"])
            self._validate_release_cycle(release.to_dict())
            fresh_items = self._evaluate_changes(changes, release.to_dict())

        added: list[str] = []
        updated: list[str] = []
        unchanged: list[str] = []
        for item in fresh_items:
            number = item["change"]["number"]
            previous = old_items.get(number)
            if previous is None:
                item["mapping"]["delta_status"] = "new"
                added.append(number)
                continue

            changed = self._change_materially_changed(previous["change"], item["change"])
            item["mapping"]["delta_status"] = "updated" if changed else "unchanged"
            (updated if changed else unchanged).append(number)

            reviewer_status = str(previous.get("reviewer_status") or "pending")
            item["reviewer_status"] = reviewer_status
            item["reviewer_comment"] = previous.get("reviewer_comment", "")
            item["reviewed_by"] = previous.get("reviewed_by")
            item["reviewed_at"] = previous.get("reviewed_at")
            item["included"] = reviewer_status != "excluded"

            old_mapping = dict(previous.get("mapping") or {})
            if old_mapping.get("reviewer_locked"):
                preserved = old_mapping
                preserved["delta_status"] = "updated" if changed else "unchanged"
                if changed:
                    preserved["manual_override_stale"] = True
                    preserved["review_required"] = True
                    preserved["automation_status"] = "needs_review"
                item["mapping"] = preserved

        fresh_numbers = {item["change"]["number"] for item in fresh_items}
        removed = sorted(set(old_items) - fresh_numbers)

        self.db.replace_changes(run_id, fresh_items)
        checked_at = iso_now()
        self.db.update_run(
            run_id,
            release_json=json_dumps(release.to_dict()),
            source_checked_at=checked_at,
        )

        if run.get("draft_revision"):
            self._rebuild_working_draft(run_id, actor=actor, reason="servicenow_refresh")
        else:
            self._auto_build_initial_draft(run_id, actor=actor)

        diff = {
            "added": added,
            "updated": updated,
            "removed": removed,
            "unchangedCount": len(unchanged),
            "addedCount": len(added),
            "updatedCount": len(updated),
            "removedCount": len(removed),
            "checkedAt": checked_at,
        }
        run_folder = self._run_folder(run_id)
        run_folder.mkdir(parents=True, exist_ok=True)
        (run_folder / "latest_refresh_diff.json").write_text(json.dumps(diff, indent=2), encoding="utf-8")
        (run_folder / "release_snapshot.json").write_text(json.dumps(release.to_dict(), indent=2, default=str), encoding="utf-8")
        (run_folder / "query_audit.json").write_text(json.dumps([entry.to_dict() for entry in client.audit], indent=2), encoding="utf-8")
        self.db.add_audit({
            "event_id": opaque_id("event"), "run_id": run_id, "event_type": "release_refreshed", "actor": actor,
            "details": diff,
        })
        return {"run": self.get_run(run_id), "diff": diff}

    def _auto_build_initial_draft(self, run_id: str, *, actor: str) -> None:
        summary = self._refresh_summary(run_id)
        if summary.get("can_build"):
            self._rebuild_working_draft(run_id, actor=actor, reason="automatic_initial_build")

    def _rebuild_working_draft(self, run_id: str, *, actor: str, reason: str) -> dict[str, Any]:
        run = self._require_editable_run(run_id)
        change_items = self.db.list_changes(run_id)
        rows, mappings = self.builder.build(
            profile_name=run["profile_name"],
            weekend_date=run["weekend_date"],
            change_items=change_items,
        )

        # Reviewer row edits survive source refreshes and automatic rebuilds.
        current_revision = int(run.get("draft_revision") or 0)
        if current_revision:
            previous_rows = {row["row_key"]: row for row in self.db.get_revision_rows(run_id, current_revision)}
            editable = {"task_name", "group", "start", "finish", "duration_minutes", "predecessors", "notes"}
            audited_fields: dict[str, set[str]] = {}
            for edit in self.db.all("SELECT row_key,field_name FROM draft_edits WHERE run_id=?", (run_id,)):
                audited_fields.setdefault(edit["row_key"], set()).add(edit["field_name"])
            new_ids = {row["row_key"]: int(row["row_id"]) for row in rows}
            old_keys = {int(row["row_id"]): row["row_key"] for row in previous_rows.values()}
            for row in rows:
                previous = previous_rows.get(row["row_key"])
                if previous and previous.get("modified_by"):
                    modified = set(previous.get("modified_fields") or audited_fields.get(row["row_key"]) or editable) & editable
                    for field in modified:
                        row[field] = previous.get(field, row.get(field))
                    if "predecessors" in modified:
                        import re
                        missing = list(previous.get("override_dependency_missing") or [])
                        def remap(match):
                            prefix, token = match.groups()
                            key = old_keys.get(int(token))
                            if key not in new_ids:
                                missing.append(key or f"Previous row {token}")
                                return match.group(0)
                            return prefix + str(new_ids[key])
                        row["predecessors"] = re.sub(r"(^|[,;]\s*)(\d+)", remap, str(row.get("predecessors") or ""))
                        if missing:
                            row["override_dependency_missing"] = missing
                    row["modified_fields"] = sorted(modified)
                    row["modified_by"] = previous.get("modified_by")
                    row["modified_at"] = previous.get("modified_at")

        summary = self._refresh_summary(run_id)
        summary["change_backed_rows"] = len({m["targetRow"] for m in mappings if m.get("targetRow") not in {"excluded", "reference_only", ""}})
        summary["final_row_count"] = len(rows)
        issues = self.validator.validate(rows=rows, change_items=change_items, summary=summary)
        revision = current_revision + 1
        self.db.save_revision(run_id, revision, rows, issues)
        self.db.update_run(
            run_id,
            status="draft_ready",
            current_step=max(2, int(run.get("current_step") or 2)),
            draft_revision=revision,
            summary_json=json_dumps(summary),
        )
        summary = self._refresh_summary(run_id)
        self._write_run_outputs(run_id, revision, rows, issues, mappings, artifact_label="REVIEW DRAFT")
        self.db.add_audit({
            "event_id": opaque_id("event"), "run_id": run_id, "event_type": "working_draft_rebuilt", "actor": actor,
            "details": {"revision": revision, "rows": len(rows), "includedChanges": summary.get("included", 0), "reason": reason},
        })
        return self.get_run(run_id)

    @staticmethod
    def _change_materially_changed(before: dict[str, Any], after: dict[str, Any]) -> bool:
        fields = (
            "sys_mod_count", "sys_updated_on", "short_description", "target_ci", "state",
            "change_type", "subtype", "assignment_group", "planned_start", "planned_end",
            "implementation_plan", "backout_plan", "dependencies", "approval", "platform",
            "environment", "deployment_instructions",
        )
        return any(str(before.get(field) or "") != str(after.get(field) or "") for field in fields)

    def edit_row(
        self,
        run_id: str,
        row_key: str,
        *,
        expected_revision: int,
        changes: dict[str, Any],
        reason: str,
        actor: str,
    ) -> dict[str, Any]:
        run = self._require_editable_run(run_id)
        if run["draft_revision"] != expected_revision:
            raise WorkflowError("This draft was updated by another reviewer. Refresh before saving.", code="STALE_DRAFT", status_code=409)
        allowed = {"task_name", "group", "start", "finish", "duration_minutes", "predecessors", "notes"}
        invalid = set(changes) - allowed
        if invalid:
            raise WorkflowError(f"Unsupported editable fields: {sorted(invalid)}")
        rows = self.db.get_revision_rows(run_id, expected_revision)
        target = next((row for row in rows if row["row_key"] == row_key), None)
        if not target:
            raise WorkflowError("The timeline row was not found.", status_code=404)
        next_revision = expected_revision + 1
        edit_records = []
        for field, value in changes.items():
            old = target.get(field)
            if old == value:
                continue
            target[field] = value
            target["modified_by"] = actor
            target["modified_at"] = iso_now()
            target["modified_fields"] = sorted(set(target.get("modified_fields") or []) | {field})
            if field == "predecessors":
                target.pop("override_dependency_missing", None)
            edit_records.append({
                "edit_id": opaque_id("edit"), "run_id": run_id, "from_revision": expected_revision,
                "to_revision": next_revision, "row_key": row_key, "field_name": field,
                "old_value": old, "new_value": value, "reason": reason, "changed_by": actor, "changed_at": iso_now(),
            })
        change_items = self.db.list_changes(run_id)
        summary = self._refresh_summary(run_id)
        issues = self.validator.validate(rows=rows, change_items=change_items, summary=summary)
        self.db.save_revision(run_id, next_revision, rows, issues)
        for edit in edit_records:
            self.db.add_edit(edit)
        self.db.update_run(run_id, draft_revision=next_revision, status="draft_ready")
        self._refresh_summary(run_id)
        self._write_run_outputs(run_id, next_revision, rows, issues, self._load_json_file(self._run_folder(run_id) / "change_mapping.json", []), artifact_label="REVIEW DRAFT")
        return self.get_run(run_id)

    def acknowledge_issue(self, run_id: str, issue_id: str, *, comment: str = "", actor: str) -> dict[str, Any]:
        run = self._require_editable_run(run_id)
        issue = self.db.one("SELECT * FROM issues WHERE issue_id=? AND run_id=?", (issue_id, run_id))
        if not issue:
            raise WorkflowError("The issue was not found.", status_code=404)
        if issue["blocking"]:
            raise WorkflowError("Blocking issues cannot be acknowledged away.", code="BLOCKING_ISSUE")
        if issue["severity"] == "information":
            return self.get_run(run_id)
        self.db.acknowledge_issue(issue_id, comment=comment, actor=actor)
        return self.get_run(run_id)

    def _require_editable_run(self, run_id: str) -> dict[str, Any]:
        run = self.db.get_run(run_id)
        if not run:
            raise WorkflowError("The requested run was not found.", status_code=404)
        if run.get("status") == "finalized" or run.get("final_artifact_id"):
            raise WorkflowError("This timeline is finalized. Create a corrected revision before changing it.", code="FINALIZED_RUN", status_code=409)
        return run

    def validate_final(self, run_id: str) -> dict[str, Any]:
        run = self.db.get_run(run_id)
        if not run or not run["draft_revision"]:
            raise WorkflowError("Build the draft before running final validation.")
        stale = self._stale_changes(run_id)
        release_findings = self._release_revalidation(run)
        rows = self.db.get_revision_rows(run_id, run["draft_revision"])
        changes = self.db.list_changes(run_id)
        summary = self._refresh_summary(run_id)
        existing_issues = self.db.list_issues(run_id, run["draft_revision"])
        acknowledgements = {
            (item["code"], item.get("row_key") or "", item.get("source_ticket") or ""): item
            for item in existing_issues
            if item.get("status") == "acknowledged" and not item.get("blocking")
        }
        issues = self.validator.validate(
            rows=rows,
            change_items=changes,
            summary=summary,
            source_stale=stale,
            release_findings=release_findings,
        )
        for issue in issues:
            previous = acknowledgements.get((issue["code"], issue.get("row_key") or "", issue.get("source_ticket") or ""))
            if previous and not issue.get("blocking"):
                issue.update({
                    "status": "acknowledged",
                    "resolution_type": previous.get("resolution_type"),
                    "resolution_comment": previous.get("resolution_comment"),
                    "resolved_by": previous.get("resolved_by"),
                    "resolved_at": previous.get("resolved_at"),
                })
        self.db.save_revision(run_id, run["draft_revision"], rows, issues)
        stored = self.db.list_issues(run_id, run["draft_revision"])
        open_blocking = [issue for issue in stored if issue["blocking"] and issue["status"] == "open"]
        open_warnings = [issue for issue in stored if issue["severity"] == "warning" and issue["status"] == "open"]
        return {
            "valid": not open_blocking and not open_warnings,
            "blockingIssues": len(open_blocking),
            "warningsToAcknowledge": len(open_warnings),
            "issues": stored,
        }

    def finalize(self, run_id: str, *, actor: str) -> dict[str, Any]:
        # Serializes finalization inside this process. The database unique index
        # provides an additional cross-request safeguard for the desktop pilot.
        with self._finalize_lock:
            return self._finalize_locked(run_id, actor=actor)

    def _finalize_locked(self, run_id: str, *, actor: str) -> dict[str, Any]:
        run = self.db.get_run(run_id)
        if not run or not run["draft_revision"]:
            raise WorkflowError("Build and review the draft before finalization.")
        existing = self.db.one(
            "SELECT * FROM artifacts WHERE run_id=? AND artifact_status='final'",
            (run_id,),
        )
        if existing:
            return existing
        validation = self.validate_final(run_id)
        if not validation["valid"]:
            raise WorkflowError(
                f"Final validation found {validation['blockingIssues']} blocking issues and {validation['warningsToAcknowledge']} unacknowledged warnings.",
                code="FINAL_VALIDATION_FAILED",
            )
        rows = self.db.get_revision_rows(run_id, run["draft_revision"])
        issues = self.db.list_issues(run_id, run["draft_revision"])
        changes = self.db.list_changes(run_id)
        summary = self._refresh_summary(run_id)
        run_folder = self._run_folder(run_id)
        final_temp = run_folder / "final_workbook.xlsx"
        run_summary = self._run_summary(run, summary, issues)
        self.writer.write(
            final_temp,
            rows=rows,
            release=run["release"],
            summary=summary,
            change_items=changes,
            issues=issues,
            mappings=self._load_json_file(run_folder / "change_mapping.json", []),
            run_summary=run_summary,
            artifact_label="FINAL",
        )
        prior = self.db.one(
            "SELECT MAX(revision_number) AS max_revision FROM artifacts WHERE release_number=? AND weekend_date=?",
            (run["release_number"], run["weekend_date"]),
        )
        artifact_revision = int((prior or {}).get("max_revision") or 0) + 1
        try:
            artifact = self.artifacts.register(
                source_path=final_temp,
                run=run,
                artifact_type="weekend_timeline",
                artifact_status="final",
                revision=artifact_revision,
                actor=actor,
                supersedes_artifact_id=run.get("supersedes_artifact_id"),
            )
        except sqlite3.IntegrityError:
            # A second worker/process finalized the same run first. Return the
            # authoritative stored artifact instead of creating a conflict.
            existing = self.db.one(
                "SELECT * FROM artifacts WHERE run_id=? AND artifact_status='final'",
                (run_id,),
            )
            if existing:
                return existing
            raise
        self.db.update_run(run_id, status="finalized", current_step=5, final_artifact_id=artifact["artifact_id"])
        (run_folder / "finalization_manifest.json").write_text(
            json.dumps({
                "artifactId": artifact["artifact_id"],
                "fileName": artifact["file_name"],
                "sha256": artifact["sha256"],
                "fileSize": artifact["file_size"],
                "finalizedBy": actor,
                "finalizedAt": artifact["finalized_at"],
                "draftRevision": run["draft_revision"],
                "sourceDraftRevision": artifact.get("source_draft_revision", run["draft_revision"]),
                "artifactRevision": artifact_revision,
                "integrityAlgorithm": artifact.get("integrity_algorithm", ""),
                "integritySignature": artifact.get("integrity_signature", ""),
            }, indent=2),
            encoding="utf-8",
        )
        self.db.add_audit({
            "event_id": opaque_id("event"), "run_id": run_id, "artifact_id": artifact["artifact_id"],
            "event_type": "timeline_finalized", "actor": actor,
            "details": {"revision": run["draft_revision"], "sha256": artifact["sha256"]},
        })
        return artifact

    def history(self, **filters: Any) -> list[dict[str, Any]]:
        return self.db.list_artifacts(**filters)

    def get_artifact(self, artifact_id: str) -> tuple[dict[str, Any], Path]:
        artifact = self.db.get_artifact(artifact_id)
        if not artifact:
            raise WorkflowError("The requested timeline artifact was not found.", status_code=404)
        return artifact, self.artifacts.resolve(artifact)

    def register_download(self, artifact_id: str, *, actor: str, client_ip: str = "", request_id: str = "") -> None:
        self.db.execute(
            "INSERT INTO artifact_downloads(download_id,artifact_id,downloaded_by,downloaded_at,client_ip,request_id) VALUES(?,?,?,?,?,?)",
            (opaque_id("download"), artifact_id, actor, iso_now(), client_ip, request_id),
        )


    def artifact_revisions(self, artifact_id: str) -> list[dict[str, Any]]:
        artifact = self.db.get_artifact(artifact_id)
        if not artifact:
            raise WorkflowError("The requested timeline artifact was not found.", status_code=404)
        return self.db.all(
            "SELECT * FROM artifacts WHERE release_number=? AND weekend_date=? ORDER BY revision_number DESC,created_at DESC",
            (artifact["release_number"], artifact["weekend_date"]),
        )

    def review_record(self, artifact_id: str) -> dict[str, Any]:
        artifact = self.db.get_artifact(artifact_id)
        if not artifact:
            raise WorkflowError("The requested timeline artifact was not found.", status_code=404)
        run = self.db.get_run(artifact["run_id"])
        if not run:
            raise WorkflowError("The review record for this timeline is unavailable.")
        source_revision = int(
            artifact.get("source_draft_revision")
            or (artifact.get("metadata") or {}).get("sourceDraftRevision")
            or run.get("draft_revision")
            or 0
        )
        return {
            "artifact": artifact,
            "run": run,
            "sourceDraftRevision": source_revision,
            "issues": self.db.list_issues(run["run_id"], source_revision),
            "edits": self.db.all("SELECT * FROM draft_edits WHERE run_id=? ORDER BY changed_at", (run["run_id"],)),
            "audit": self.db.all("SELECT * FROM audit_events WHERE run_id=? ORDER BY created_at", (run["run_id"],)),
        }

    def compare_artifacts(self, artifact_id: str, other_artifact_id: str) -> dict[str, Any]:
        from openpyxl import load_workbook
        first, first_path = self.get_artifact(artifact_id)
        second, second_path = self.get_artifact(other_artifact_id)
        if first_path.suffix.lower() != ".xlsx" or second_path.suffix.lower() != ".xlsx":
            raise WorkflowError("Timeline comparison currently supports Excel artifacts only.")
        left = self._timeline_rows_from_workbook(first_path, load_workbook)
        right = self._timeline_rows_from_workbook(second_path, load_workbook)
        left_by_id = {str(row.get("ID")): row for row in left}
        right_by_id = {str(row.get("ID")): row for row in right}
        differences = []
        for row_id in sorted(set(left_by_id) | set(right_by_id), key=lambda value: int(value) if value.isdigit() else 999999):
            a = left_by_id.get(row_id)
            b = right_by_id.get(row_id)
            if a is None:
                differences.append({"rowId": row_id, "changeType": "added", "before": None, "after": b})
            elif b is None:
                differences.append({"rowId": row_id, "changeType": "removed", "before": a, "after": None})
            else:
                changed = {key: {"before": a.get(key), "after": b.get(key)} for key in a if a.get(key) != b.get(key)}
                if changed:
                    differences.append({"rowId": row_id, "changeType": "changed", "fields": changed})
        return {
            "left": {"artifactId": artifact_id, "fileName": first["file_name"]},
            "right": {"artifactId": other_artifact_id, "fileName": second["file_name"]},
            "differenceCount": len(differences),
            "differences": differences,
        }

    def _timeline_rows_from_workbook(self, path: Path, load_workbook) -> list[dict[str, Any]]:
        workbook = load_workbook(path, data_only=True, read_only=True)
        if "Timeline Draft" not in workbook.sheetnames:
            return []
        sheet = workbook["Timeline Draft"]
        header_row = None
        headers = []
        for row in sheet.iter_rows(min_row=1, max_row=3, values_only=True):
            values = [str(value or "").strip() for value in row]
            if "ID" in values and "Task Name" in values:
                header_row = row
                headers = values
                break
        if header_row is None:
            return []
        start_index = next(index for index, row in enumerate(sheet.iter_rows(values_only=True), 1) if [str(v or "").strip() for v in row] == headers)
        result = []
        for row in sheet.iter_rows(min_row=start_index + 1, values_only=True):
            if not any(value not in (None, "") for value in row):
                continue
            result.append({headers[index]: row[index] if index < len(row) else None for index in range(len(headers))})
        return result

    def create_correction(self, artifact_id: str, *, actor: str) -> dict[str, Any]:
        artifact = self.db.get_artifact(artifact_id)
        if not artifact:
            raise WorkflowError("The source timeline was not found.", status_code=404)
        source_run = self.db.get_run(artifact["run_id"])
        if not source_run:
            raise WorkflowError("The source run for this artifact is unavailable.")
        new_run_id = self._run_id(source_run["release_number"])
        self.db.create_run(
            run_id=new_run_id,
            release_number=source_run["release_number"],
            release_sys_id=source_run["release_sys_id"],
            weekend_date=source_run["weekend_date"],
            profile_name=source_run["profile_name"],
            output_mode="review",
            release_json=source_run["release"],
            created_by=actor,
            supersedes_artifact_id=artifact_id,
        )
        source_changes = self.db.list_changes(source_run["run_id"])
        self.db.replace_changes(new_run_id, source_changes)
        source_revision = int(
            artifact.get("source_draft_revision")
            or (artifact.get("metadata") or {}).get("sourceDraftRevision")
            or source_run.get("draft_revision")
            or 0
        )
        rows = self.db.get_revision_rows(source_run["run_id"], source_revision)
        if not rows:
            raise WorkflowError("The finalized draft revision for this artifact is unavailable.", code="ARTIFACT_SOURCE_REVISION_MISSING")
        summary = source_run.get("summary", {})
        issues = self.validator.validate(rows=rows, change_items=source_changes, summary=summary)
        self.db.save_revision(new_run_id, 1, rows, issues)
        self.db.update_run(new_run_id, status="draft_ready", current_step=4, draft_revision=1, summary_json=json_dumps(summary))
        source_folder = self._run_folder(source_run["run_id"])
        mappings = self._load_json_file(source_folder / "change_mapping.json", [])
        self._write_run_outputs(new_run_id, 1, rows, issues, mappings, artifact_label="REVIEW DRAFT")
        self.db.add_audit({
            "event_id": opaque_id("event"), "run_id": new_run_id,
            "event_type": "correction_created", "actor": actor,
            "details": {"sourceArtifactId": artifact_id, "sourceDraftRevision": source_revision},
        })
        return self.get_run(new_run_id)

    def import_historical(
        self,
        *,
        source_path: Path,
        weekend_date: str,
        release_number: str,
        actor: str,
    ) -> dict[str, Any]:
        if source_path.suffix.lower() not in {".xlsx", ".pdf"}:
            raise WorkflowError("Only Excel and PDF timeline files can be imported.")
        release = release_number.strip().upper() or "HISTORICAL"
        run_id = self._run_id(release)
        self.db.create_run(
            run_id=run_id,
            release_number=release,
            release_sys_id="",
            weekend_date=weekend_date,
            profile_name="historical_import",
            output_mode="final",
            release_json={"number": release, "planned_start": weekend_date},
            created_by=actor,
        )
        folder = self.settings.archive_root / weekend_date[:4] / weekend_date[5:7] / weekend_date[8:10] / release / "imported"
        folder.mkdir(parents=True, exist_ok=True)
        destination = folder / source_path.name
        shutil.copy2(source_path, destination)
        artifact = {
            "artifact_id": opaque_id("artifact"), "run_id": run_id, "release_number": release,
            "weekend_date": weekend_date, "artifact_type": "historical_timeline",
            "artifact_status": "imported_historical_final", "revision_number": 1,
            "source_draft_revision": 0,
            "profile_name": "historical_import", "file_name": destination.name,
            "storage_backend": "local", "storage_location": str(destination.relative_to(self.settings.base_dir)),
            "sha256": sha256_file(destination), "file_size": destination.stat().st_size,
            "created_by": actor, "created_at": iso_now(), "finalized_by": actor, "finalized_at": iso_now(),
            "supersedes_artifact_id": None,
            "integrity_algorithm": "hmac-sha256",
            "metadata": {"sourceFormat": source_path.suffix.lower(), "sourceDraftRevision": 0},
        }
        artifact = self.artifacts.sign_existing(artifact, destination)
        self.db.add_artifact(artifact)
        self.db.update_run(run_id, status="finalized", current_step=5, final_artifact_id=artifact["artifact_id"])
        return artifact

    def _validate_release_cycle(self, release: dict[str, Any]) -> None:
        raw = release.get("raw") or {}
        source_mode = str(raw.get("source_mode") or "")
        if source_mode == "historical_week" or raw.get("release_context") is False:
            return
        cycle = str(release.get("cycle_type") or "").strip().lower()
        on_values = {v.lower() for v in load_json_config(self.settings.release_mapping_file).get("on_cycle_values", [])}
        off_values = {v.lower() for v in load_json_config(self.settings.release_mapping_file).get("off_cycle_values", [])}
        if self.settings.strict_on_cycle_release and cycle in off_values:
            raise WorkflowError("This is an Off-cycle release. Weekend Timelines require a confirmed On-cycle release.", code="OFF_CYCLE_RELEASE")
        if self.settings.strict_on_cycle_release and not any(value in cycle for value in on_values):
            raise WorkflowError("The release could not be confirmed as On-cycle.", code="ON_CYCLE_NOT_CONFIRMED")

    def _evaluate_changes(self, changes: list[Any], release: dict[str, Any]) -> list[dict[str, Any]]:
        from .models import ReleaseRecord
        release_model = ReleaseRecord(
            number=str(release.get("number") or ""),
            sys_id=str(release.get("sys_id") or ""),
            cycle_type=str(release.get("cycle_type") or ""),
            state=str(release.get("state") or ""),
            planned_start=str(release.get("planned_start") or ""),
            planned_end=str(release.get("planned_end") or ""),
            expected_change_count=release.get("expected_change_count"),
            raw=dict(release.get("raw") or {}),
            sys_updated_on=str(release.get("sys_updated_on") or ""),
            sys_mod_count=str(release.get("sys_mod_count") or ""),
        )
        items: list[dict[str, Any]] = []
        for change in changes:
            readiness = self.readiness.evaluate(change, release_model).to_dict()
            mapping = suggest_timeline_mapping(change)
            readiness["mapping_anchor"] = mapping["anchor"]
            readiness["mapping_reason"] = mapping["reason"]
            readiness["representation"] = mapping["representation"]
            # Membership in the confirmed release is authoritative. Mapping
            # confidence controls review, never inclusion.
            items.append({
                "change": change.to_dict(),
                "readiness": readiness,
                "mapping": mapping,
                "included": True,
                "reviewer_status": "pending",
                "reviewer_comment": "",
                "reviewed_by": None,
                "reviewed_at": None,
            })
        return items

    def _evaluate_weekly_changes(self, changes: list[Any]) -> list[dict[str, Any]]:
        return self._evaluate_rule_mapped_changes(
            changes,
            evidence="sunday_friday_submission_window",
            freeze_status="not_applicable_historical_week",
            match_code="HISTORICAL_WEEK_RULE_MATCH",
            excluded_code="HISTORICAL_WEEK_NON_TIMELINE",
        )


    def _evaluate_rule_mapped_changes(
        self,
        changes: list[Any],
        *,
        evidence: str,
        freeze_status: str,
        match_code: str,
        excluded_code: str,
    ) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        for change in changes:
            mapping = suggest_weekly_mapping(change)
            change.subtype = mapping.get("classification", "")
            representation = mapping.get("representation", "candidate")
            if representation == "excluded":
                readiness = {
                    "change_number": change.number,
                    "status": "excluded",
                    "eligible": False,
                    "missing_fields": [],
                    "reason_codes": [excluded_code],
                    "explanation": mapping.get("reason", "Not a weekend timeline candidate."),
                    "freeze_status": freeze_status,
                    "historical_evidence": evidence,
                    "mapping_anchor": mapping.get("anchor", ""),
                    "mapping_reason": mapping.get("reason", ""),
                    "representation": representation,
                }
                included = False
                reviewer_status = "excluded"
            elif representation in {"individual", "aggregate"}:
                readiness = {
                    "change_number": change.number,
                    "status": "ready",
                    "eligible": True,
                    "missing_fields": [],
                    "reason_codes": [match_code],
                    "explanation": mapping.get("reason", "Matched a deterministic placement rule."),
                    "freeze_status": freeze_status,
                    "historical_evidence": evidence,
                    "mapping_anchor": mapping.get("anchor", ""),
                    "mapping_reason": mapping.get("reason", ""),
                    "representation": representation,
                }
                included = True
                reviewer_status = "pending"
            else:
                readiness = {
                    "change_number": change.number,
                    "status": "needs_attention",
                    "eligible": True,
                    "missing_fields": [],
                    "reason_codes": ["PLACEMENT_REVIEW_REQUIRED"],
                    "explanation": mapping.get("reason", "Select a timeline placement before inclusion."),
                    "freeze_status": freeze_status,
                    "historical_evidence": evidence,
                    "mapping_anchor": mapping.get("anchor", ""),
                    "mapping_reason": mapping.get("reason", ""),
                    "representation": representation,
                }
                included = False
                reviewer_status = "pending"
            items.append({
                "change": change.to_dict(),
                "readiness": readiness,
                "mapping": mapping,
                "included": included,
                "reviewer_status": reviewer_status,
            })
        return items

    def _refresh_summary(self, run_id: str) -> dict[str, Any]:
        run = self.db.get_run(run_id)
        if not run:
            raise WorkflowError("The requested run was not found.", status_code=404)
        changes = self.db.list_changes(run_id)
        if run.get("draft_revision"):
            changes = self._placement_review_view(changes, self.db.list_issues(run_id, run["draft_revision"]))
        profile_count = len(get_profile(run["profile_name"], run["weekend_date"]))
        expected_raw = run["release"].get("expected_change_count")
        expected = int(expected_raw) if expected_raw not in (None, "") else None
        summary = build_inclusion_summary(
            release_number=run["release_number"],
            expected_count=expected,
            changes=changes,
            profile_row_count=profile_count,
        ).to_dict()
        if int(run.get("draft_revision") or 0):
            rows = self.db.get_revision_rows(run_id, int(run["draft_revision"]))
            summary["final_row_count"] = len(rows)
            summary["change_backed_rows"] = sum(bool(row.get("source_refs")) for row in rows)
        release_raw = (run.get("release") or {}).get("raw") or {}
        summary["release_context"] = bool(release_raw.get("release_context", True)) and str(release_raw.get("source_mode") or "release") != "historical_week"
        self.db.update_run(run_id, summary_json=json_dumps(summary), current_step=max(3, int(run["current_step"])))
        return summary

    def _release_revalidation(self, run: dict[str, Any]) -> list[dict[str, str]]:
        raw = run.get("release", {}).get("raw") or {}
        source_mode = str(raw.get("source_mode") or "release")
        if source_mode == "historical_week" or raw.get("release_context") is False:
            return []

        findings: list[dict[str, str]] = []
        try:
            current_release, current_changes = ServiceNowClient(self.settings).inspect_release(run["release_number"])
        except Exception as exc:
            return [{
                "code": "RELEASE_REVALIDATION_FAILED",
                "title": "Release could not be revalidated",
                "description": "The confirmed release could not be re-read from ServiceNow before finalization.",
                "recommended_action": "Restore ServiceNow access, re-check the release, and validate again.",
            }]

        original = run.get("release") or {}
        compared_fields = ("sys_id", "cycle_type", "state", "planned_start", "planned_end")
        changed_fields = [
            field for field in compared_fields
            if str(original.get(field) or "").strip() != str(getattr(current_release, field) or "").strip()
        ]
        original_mod = str(original.get("sys_mod_count") or "")
        current_mod = str(current_release.sys_mod_count or "")
        original_updated = str(original.get("sys_updated_on") or "")
        current_updated = str(current_release.sys_updated_on or "")
        if (original_mod and current_mod and original_mod != current_mod) or (
            original_updated and current_updated and original_updated != current_updated
        ):
            changed_fields.append("record version")
        if changed_fields:
            findings.append({
                "code": "RELEASE_RECORD_CHANGED",
                "title": "The confirmed release changed in ServiceNow",
                "description": "Release fields changed after review: " + ", ".join(sorted(set(changed_fields))) + ".",
                "recommended_action": "Re-check the release and rebuild the draft before finalizing.",
            })

        stored_changes = self.db.list_changes(run["run_id"])
        stored_ids = {str(item["change"].get("sys_id") or "") for item in stored_changes if item["change"].get("sys_id")}
        current_ids = {str(change.sys_id or "") for change in current_changes if change.sys_id}
        if stored_ids != current_ids:
            added = len(current_ids - stored_ids)
            removed = len(stored_ids - current_ids)
            findings.append({
                "code": "RELEASE_SCOPE_CHANGED",
                "title": "The release change scope changed",
                "description": f"ServiceNow now contains {added} added and {removed} removed related Change Requests compared with the reviewed snapshot.",
                "recommended_action": "Re-check the release, review the new scope, and rebuild the draft.",
            })

        expected = current_release.expected_change_count
        if expected is not None and expected != len(current_changes):
            findings.append({
                "code": "RELEASE_COUNT_MISMATCH",
                "title": "Release count no longer reconciles",
                "description": f"ServiceNow reports an expected count of {expected}, but {len(current_changes)} related Change Requests were returned.",
                "recommended_action": "Resolve the missing or hidden Change Requests before finalization.",
            })
        return findings

    def _stale_changes(self, run_id: str) -> list[str]:
        changes = self.db.list_changes(run_id)
        included = [item for item in changes if item.get("included")]
        if not included:
            return []
        records = []
        for item in included:
            change = item["change"]
            source_table = str((change.get("raw") or {}).get("source_table") or "change_request")
            records.append({"sys_id": change.get("sys_id", ""), "source_table": source_table})
        client = ServiceNowClient(self.settings)
        versions = client.fetch_record_versions(records)
        stale = []
        for item in included:
            change = item["change"]
            current = versions.get(change["sys_id"])
            if not current:
                stale.append(change["number"])
                continue
            if current.get("sys_mod_count") != change.get("sys_mod_count") or current.get("sys_updated_on") != change.get("sys_updated_on"):
                stale.append(change["number"])
        return stale

    def _write_run_outputs(
        self,
        run_id: str,
        revision: int,
        rows: list[dict[str, Any]],
        issues: list[dict[str, Any]],
        mappings: list[dict[str, Any]],
        *,
        artifact_label: str,
    ) -> Path:
        run = self.db.get_run(run_id)
        assert run is not None
        changes = self.db.list_changes(run_id)
        summary = run.get("summary") or self._refresh_summary(run_id)
        folder = self._run_folder(run_id)
        folder.mkdir(parents=True, exist_ok=True)
        workbook = folder / f"Weekend_Timeline_{run['weekend_date']}_{run['release_number']}_{artifact_label.replace(' ','_')}_R{revision:02d}.xlsx"
        run_summary = self._run_summary(run, summary, issues)
        self.writer.write(
            workbook,
            rows=rows,
            release=run["release"],
            summary=summary,
            change_items=changes,
            issues=issues,
            mappings=mappings,
            run_summary=run_summary,
            artifact_label=artifact_label,
        )
        (folder / "timeline.json").write_text(json.dumps(rows, indent=2, default=str), encoding="utf-8")
        (folder / "issues.json").write_text(json.dumps(issues, indent=2, default=str), encoding="utf-8")
        (folder / "change_mapping.json").write_text(json.dumps(mappings, indent=2, default=str), encoding="utf-8")
        (folder / "run_manifest.json").write_text(json.dumps(run_summary, indent=2, default=str), encoding="utf-8")
        return workbook

    def _run_summary(self, run: dict[str, Any], summary: dict[str, Any], issues: list[dict[str, Any]]) -> dict[str, Any]:
        source_mode = str((run["release"].get("raw") or {}).get("source_mode") or "release")
        freeze_value = ""
        release_context = (run["release"].get("raw") or {}).get("release_context")
        if source_mode != "historical_week" and release_context is not False:
            freeze_value = compute_freeze_deadline(run["release"]["planned_start"], timezone_name=self.freeze_policy["timezone"]).isoformat()
        import hashlib
        timeline_rows = self.db.get_revision_rows(run["run_id"], run["draft_revision"]) if run.get("draft_revision") else []
        timeline_digest = hashlib.sha256(json.dumps(timeline_rows, sort_keys=True, default=str).encode("utf-8")).hexdigest() if timeline_rows else ""
        return {
            "applicationVersion": "0.40.5",
            "runId": run["run_id"],
            "releaseNumber": run["release_number"],
            "weekendDate": run["weekend_date"],
            "sourceMode": source_mode,
            "intakeWindow": (run["release"].get("raw") or {}).get("window", {}),
            "freezeDeadline": freeze_value,
            "profileName": run["profile_name"],
            "policyVersion": self.freeze_policy.get("policy_version", ""),
            "draftRevision": run["draft_revision"],
            "includedChanges": summary.get("included", 0),
            "timelineRows": summary.get("final_row_count", 0),
            "blockingIssues": sum(1 for issue in issues if issue.get("blocking") and issue.get("status") == "open"),
            "warnings": sum(1 for issue in issues if issue.get("severity") == "warning"),
            "generatedAt": iso_now(),
            "sourceInstance": self.settings.snow_base_url,
            "timelineContentSha256": timeline_digest,
            "artifactSha256": "Stored after finalization in history and finalization_manifest.json",
        }

    def _change_preview(self, change: dict[str, Any]) -> dict[str, Any]:
        raw = change.get("raw") or {}
        return {
            "number": change.get("number", ""),
            "sourceTable": raw.get("source_table", "change_request"),
            "openedAt": raw.get("opened_at") or raw.get("sys_created_on") or "",
            "targetCI": change.get("target_ci", ""),
            "state": change.get("state", ""),
            "type": change.get("change_type", ""),
            "subtype": change.get("subtype", ""),
            "assignmentGroup": change.get("assignment_group", ""),
            "assignedTo": change.get("assigned_to", ""),
            "requestedBy": change.get("requested_by", ""),
            "platform": change.get("platform", ""),
            "fsrRequired": change.get("fsr_required", ""),
            "environment": change.get("environment", ""),
            "summary": change.get("short_description", ""),
            "classification": (raw.get("weekly_mapping") or {}).get("classification", ""),
            "representation": (raw.get("weekly_mapping") or {}).get("representation", ""),
        }

    def _run_id(self, release_number: str) -> str:
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        return f"{stamp}_{release_number}_{opaque_id('run').split('_',1)[1]}"

    def _run_folder(self, run_id: str) -> Path:
        return self.settings.runs_root / run_id

    def _load_json_file(self, path: Path, default: Any) -> Any:
        if not path.exists():
            return default
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return default
