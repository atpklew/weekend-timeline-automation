from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Literal


@dataclass
class ReleaseRecord:
    number: str
    sys_id: str
    cycle_type: str
    state: str
    planned_start: str
    planned_end: str
    expected_change_count: int | None
    raw: dict[str, Any] = field(default_factory=dict)
    sys_updated_on: str = ""
    sys_mod_count: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class ChangeRecord:
    number: str
    sys_id: str
    short_description: str
    target_ci: str
    state: str
    change_type: str
    subtype: str
    assignment_group: str
    planned_start: str
    planned_end: str
    implementation_plan: str
    backout_plan: str
    test_plan: str
    dependencies: str
    approval: str
    emergency_justification: str
    director_approval: str
    rm_approval: str
    tier1_confirmation: str
    risk_impact: str
    sys_updated_on: str
    sys_mod_count: str
    requested_by: str = ""
    assigned_to: str = ""
    platform: str = ""
    fsr_required: str = ""
    environment: str = ""
    deployment_instructions: str = ""
    justification: str = ""
    risk: str = ""
    impact: str = ""
    conflict_status: str = ""
    conflict_last_run: str = ""
    readiness_completed_at: str = ""
    approval_completed_at: str = ""
    raw: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class RecentReleaseInspection:
    window_start: str
    window_label: str
    start_field: str
    encoded_query: str
    cycle_filter: str
    releases: list[ReleaseRecord] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "windowStart": self.window_start,
            "windowLabel": self.window_label,
            "startField": self.start_field,
            "encodedQuery": self.encoded_query,
            "cycleFilter": self.cycle_filter,
            "count": len(self.releases),
            "releases": [row.to_dict() for row in self.releases],
            "warnings": list(self.warnings),
        }


# Release membership is authoritative for the working draft. Readiness is an
# attention signal, not a second approval gate.
ReadinessStatus = Literal[
    "ready",
    "attention",
    "emergency_attention",
    "excluded",
    "removed",
]


@dataclass
class ReadinessResult:
    change_number: str
    status: ReadinessStatus
    eligible: bool
    missing_fields: list[str]
    reason_codes: list[str]
    explanation: str
    freeze_status: str
    historical_evidence: str
    mapping_anchor: str = ""
    mapping_reason: str = ""
    representation: str = "candidate"
    historical_evidence_at: str = ""
    release_member: bool = True
    advisory_only: bool = True

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class TimelineRow:
    row_id: int
    start: str
    finish: str
    duration_minutes: int
    task_name: str
    group: str
    predecessors: str
    notes: str
    anchor: str
    row_key: str
    row_style: str = "static"
    source_type: str = "profile"
    source_refs: list[str] = field(default_factory=list)
    section: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


IssueSeverity = Literal["blocking", "warning", "information"]


@dataclass
class DraftIssue:
    issue_id: str
    severity: IssueSeverity
    category: str
    code: str
    title: str
    description: str
    recommended_action: str
    row_key: str = ""
    source_ticket: str = ""
    blocking: bool = False
    status: str = "open"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class InclusionSummary:
    release_number: str
    expected_change_count: int | None
    returned_change_count: int
    count_reconciled: bool
    total_changes: int
    included: int
    needs_attention: int
    blocked: int
    emergency_review: int
    reviewer_excluded: int
    profile_rows: int
    change_backed_rows: int
    aggregate_rows: int
    final_row_count: int
    can_build: bool
    requires_acknowledgement: bool
    auto_placed: int = 0
    auto_grouped: int = 0
    needs_review: int = 0
    attention_flags: int = 0
    manually_excluded: int = 0
    new_changes: int = 0
    updated_changes: int = 0
    reference_only: int = 0
    included_changes: list[dict[str, Any]] = field(default_factory=list)
    excluded_changes: list[dict[str, Any]] = field(default_factory=list)
    aggregation_groups: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
