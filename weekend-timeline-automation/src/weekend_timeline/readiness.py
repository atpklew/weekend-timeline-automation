from __future__ import annotations

from datetime import datetime
from typing import Any

from .freeze import compute_freeze_deadline, parse_servicenow_datetime
from .models import ChangeRecord, ReadinessResult, ReleaseRecord


DISPLAY_NAMES = {
    "implementation_plan": "Implementation plan",
    "backout_plan": "Backout plan",
    "assignment_group": "Owning team",
    "planned_start": "Planned start",
    "planned_end": "Planned end",
    "dependencies": "Dependencies",
    "approval": "Approval",
    "emergency_justification": "Emergency justification",
    "director_approval": "Director approval",
    "rm_approval": "Release Management approval",
    "tier1_confirmation": "Tier 1 sequence confirmation",
}


class ReadinessEvaluator:
    """Evaluate attention signals without overruling confirmed release scope.

    A Change Request attached to the selected confirmed On-Cycle release stays in
    the working draft. Missing fields, freeze timing, and emergency evidence are
    surfaced as attention flags. ServiceNow/Release Management remains the
    authority for release membership and approval.
    """

    def __init__(self, policy: dict[str, Any]):
        self.policy = policy

    def evaluate(
        self,
        change: ChangeRecord,
        release: ReleaseRecord,
        *,
        now: datetime | None = None,
    ) -> ReadinessResult:
        timezone_name = self.policy.get("timezone", "America/New_York")
        freeze = compute_freeze_deadline(
            release.planned_start,
            timezone_name=timezone_name,
            weekday=int(self.policy.get("freeze_weekday", 2)),
            hour=int(self.policy.get("freeze_hour", 14)),
            minute=int(self.policy.get("freeze_minute", 0)),
        )
        current = now or datetime.now(freeze.tzinfo)
        after_freeze = current >= freeze

        required_fields = list(self.policy.get("required_fields", []))
        missing = [
            field
            for field in required_fields
            if not str(getattr(change, field, "") or "").strip()
        ]
        approved_values = {str(v).strip().lower() for v in self.policy.get("approved_values", [])}
        approval_ok = str(change.approval or "").strip().lower() in approved_values
        if "approval" in required_fields and not approval_ok and "approval" not in missing:
            missing.append("approval")

        emergency_values = {str(v).strip().lower() for v in self.policy.get("emergency_values", [])}
        is_emergency = (
            str(change.change_type or "").strip().lower() in emergency_values
            or "emergency" in str(change.change_type or "").lower()
        )

        historical_evidence, evidence_at = self._historical_evidence(
            change,
            freeze=freeze,
            timezone_name=timezone_name,
            after_freeze=after_freeze,
            missing=missing,
        )

        reasons: list[str] = [f"MISSING_{field.upper()}" for field in missing]
        attention_fields = list(missing)

        if is_emergency:
            if not change.emergency_justification.strip():
                attention_fields.append("emergency_justification")
                reasons.append("EMERGENCY_JUSTIFICATION_MISSING")
            if not _affirmative(change.director_approval):
                attention_fields.append("director_approval")
                reasons.append("EMERGENCY_DIRECTOR_APPROVAL_MISSING")
            if not _affirmative(change.rm_approval):
                attention_fields.append("rm_approval")
                reasons.append("EMERGENCY_RM_APPROVAL_MISSING")
            if not _affirmative(change.tier1_confirmation):
                attention_fields.append("tier1_confirmation")
                reasons.append("EMERGENCY_TIER1_CONFIRMATION_MISSING")

        if after_freeze and historical_evidence == "explicit_readiness_after_freeze":
            reasons.append("READINESS_COMPLETED_AFTER_FREEZE")
        elif after_freeze and historical_evidence == "historical_freeze_evidence_unavailable":
            reasons.append("HISTORICAL_FREEZE_EVIDENCE_UNAVAILABLE")

        if attention_fields or any(
            code in {"READINESS_COMPLETED_AFTER_FREEZE", "HISTORICAL_FREEZE_EVIDENCE_UNAVAILABLE"}
            for code in reasons
        ):
            status = "emergency_attention" if is_emergency else "attention"
            explanation = self._attention_explanation(
                attention_fields,
                after_freeze=after_freeze,
                is_emergency=is_emergency,
                historical_evidence=historical_evidence,
            )
        else:
            status = "ready"
            reasons.append("RELEASE_MEMBER_READY")
            explanation = "Included from the confirmed release and no attention flags were detected."

        return ReadinessResult(
            change_number=change.number,
            status=status,
            eligible=True,
            missing_fields=attention_fields,
            reason_codes=reasons,
            explanation=explanation,
            freeze_status="after_freeze" if after_freeze else "before_freeze",
            historical_evidence=historical_evidence,
            historical_evidence_at=evidence_at,
            release_member=True,
            advisory_only=True,
        )

    def _historical_evidence(
        self,
        change: ChangeRecord,
        *,
        freeze: datetime,
        timezone_name: str,
        after_freeze: bool,
        missing: list[str],
    ) -> tuple[str, str]:
        if not after_freeze:
            return "not_required_before_freeze", ""

        explicit_candidates = [
            ("readiness_completed_at", change.readiness_completed_at),
            ("approval_completed_at", change.approval_completed_at),
        ]
        parsed_candidates: list[tuple[str, datetime]] = []
        for label, value in explicit_candidates:
            if not str(value or "").strip():
                continue
            try:
                parsed_candidates.append((label, parse_servicenow_datetime(str(value), timezone_name)))
            except ValueError:
                continue

        if parsed_candidates:
            label, timestamp = max(parsed_candidates, key=lambda item: item[1])
            if timestamp <= freeze and not missing:
                return f"explicit_{label}_before_freeze", timestamp.isoformat()
            return "explicit_readiness_after_freeze", timestamp.isoformat()

        if change.sys_updated_on:
            try:
                source_updated = parse_servicenow_datetime(change.sys_updated_on, timezone_name)
            except ValueError:
                source_updated = None
            if source_updated and source_updated <= freeze and not missing:
                return "snapshot_updated_before_freeze", source_updated.isoformat()

        return "historical_freeze_evidence_unavailable", ""

    def _attention_explanation(
        self,
        attention_fields: list[str],
        *,
        after_freeze: bool,
        is_emergency: bool,
        historical_evidence: str,
    ) -> str:
        messages: list[str] = ["Included from the confirmed release."]
        if attention_fields:
            labels = [DISPLAY_NAMES.get(field, field.replace("_", " ").title()) for field in attention_fields]
            messages.append("Review these ServiceNow fields: " + ", ".join(labels) + ".")
        if after_freeze and historical_evidence == "explicit_readiness_after_freeze":
            messages.append("Available readiness evidence is after the Wednesday freeze.")
        elif after_freeze and historical_evidence == "historical_freeze_evidence_unavailable":
            messages.append("Historical freeze evidence was not available from the readable ServiceNow fields.")
        if is_emergency:
            messages.append("Emergency evidence is shown for operational review; the app does not replace ServiceNow approval.")
        return " ".join(messages)


def _affirmative(value: str) -> bool:
    return str(value or "").strip().lower() in {
        "yes", "true", "approved", "complete", "completed", "confirmed", "authorized", "1"
    }
