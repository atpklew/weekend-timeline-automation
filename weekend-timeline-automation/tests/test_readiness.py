from datetime import datetime
from zoneinfo import ZoneInfo

from weekend_timeline.models import ChangeRecord, ReleaseRecord
from weekend_timeline.readiness import ReadinessEvaluator


POLICY = {
    "timezone":"America/New_York","freeze_weekday":2,"freeze_hour":14,"freeze_minute":0,
    "required_fields":["implementation_plan","backout_plan","assignment_group","planned_start","planned_end","dependencies","approval"],
    "approved_values":["approved"],"emergency_values":["emergency"],"historical_enforcement":"advisory"
}


def change(**overrides):
    values = dict(
        number="CHG1",sys_id="1",short_description="Test",target_ci="App",state="Pending Release",
        change_type="Normal",subtype="Distributed Applications",assignment_group="Team",
        planned_start="2026-09-12 19:00:00",planned_end="2026-09-12 19:30:00",
        implementation_plan="Deploy",backout_plan="Rollback",test_plan="Test",dependencies="DB backup",
        approval="Approved",emergency_justification="",director_approval="",rm_approval="",tier1_confirmation="",
        risk_impact="Low",sys_updated_on="2026-09-09 12:00:00",sys_mod_count="1",raw={}
    )
    values.update(overrides)
    return ChangeRecord(**values)


def release():
    return ReleaseRecord("RLSE1","r1","On-cycle","Confirmed","2026-09-12 17:30:00","2026-09-13 00:30:00",1,{})


def test_complete_change_before_freeze_ready():
    result = ReadinessEvaluator(POLICY).evaluate(change(), release(), now=datetime(2026,9,9,13,0,tzinfo=ZoneInfo("America/New_York")))
    assert result.status == "ready"
    assert result.eligible


def test_incomplete_before_freeze_needs_attention():
    result = ReadinessEvaluator(POLICY).evaluate(change(backout_plan=""), release(), now=datetime(2026,9,9,13,0,tzinfo=ZoneInfo("America/New_York")))
    assert result.status == "attention"
    assert "backout_plan" in result.missing_fields


def test_incomplete_after_freeze_is_attention_only():
    result = ReadinessEvaluator(POLICY).evaluate(change(backout_plan=""), release(), now=datetime(2026,9,9,15,0,tzinfo=ZoneInfo("America/New_York")))
    assert result.status == "attention"
    assert result.eligible


def test_emergency_requires_all_approvals():
    result = ReadinessEvaluator(POLICY).evaluate(change(change_type="Emergency", emergency_justification="Prod incident"), release(), now=datetime(2026,9,9,15,0,tzinfo=ZoneInfo("America/New_York")))
    assert result.status == "emergency_attention"
    assert result.eligible
    assert "director_approval" in result.missing_fields


def test_complete_emergency_eligible():
    result = ReadinessEvaluator(POLICY).evaluate(change(change_type="Emergency", emergency_justification="Prod incident",director_approval="Approved",rm_approval="Approved",tier1_confirmation="Confirmed"), release(), now=datetime(2026,9,9,15,0,tzinfo=ZoneInfo("America/New_York")))
    assert result.status == "ready"
    assert result.eligible
