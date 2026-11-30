from weekend_timeline.profiles import get_profile
from weekend_timeline.validator import TimelineValidator


def rows(): return [row.to_dict() for row in get_profile("ipl_architect_mode2_mode1","2025-09-06")]


def summary(): return {"count_reconciled":True,"expected_change_count":0,"returned_change_count":0}


def test_valid_profile_has_no_blocking_identity_or_dependency_issue():
    issues=TimelineValidator().validate(rows=rows(),change_items=[],summary=summary())
    assert not [i for i in issues if i["blocking"]]


def test_duplicate_id_is_blocking():
    data=rows(); data[1]["row_id"]=data[0]["row_id"]
    issues=TimelineValidator().validate(rows=data,change_items=[],summary=summary())
    assert any(i["code"]=="DUPLICATE_ROW_ID" for i in issues)


def test_missing_predecessor_is_blocking():
    data=rows(); data[10]["predecessors"]="999"
    issues=TimelineValidator().validate(rows=data,change_items=[],summary=summary())
    assert any(i["code"]=="MISSING_PREDECESSOR" for i in issues)


def test_outage_ends_requires_go_live():
    data=rows(); next(r for r in data if r["anchor"]=="OUTAGE_ENDS")["predecessors"]=""
    issues=TimelineValidator().validate(rows=data,change_items=[],summary=summary())
    assert any(i["code"]=="REQUIRED_PREDECESSOR_MISSING" for i in issues)
