from weekend_timeline.mapping import suggest_timeline_mapping
from weekend_timeline.models import ChangeRecord
from weekend_timeline.summary import build_inclusion_summary


def make_change(number, summary, subtype="Distributed Applications"):
    return ChangeRecord(number,"id"+number,summary,"App","Pending Release","Normal",subtype,"Team","","","Plan","Backout","Test","Depends","Approved","","","","","","","1",{})


def test_database_mapping():
    mapping = suggest_timeline_mapping(make_change("CHG1","DB2P table change after DBAPC","DB"))
    assert mapping["anchor"] == "PROD_DB_CHANGE"


def test_aggregate_summary_explains_many_changes_one_row():
    items=[]
    for number in ["CHG1","CHG2"]:
        c=make_change(number,"Mode1 distributed application deployment")
        items.append({"change":c.to_dict(),"readiness":{"status":"ready","eligible":True,"explanation":"Ready"},"mapping":{"anchor":"PROD_DISTRIBUTED_MODE1","representation":"aggregate","reason":"Rule"},"included":True,"reviewer_status":"pending"})
    summary=build_inclusion_summary(release_number="RLSE1",expected_count=2,changes=items,profile_row_count=64)
    assert summary.included==2
    assert summary.aggregate_rows==1
    assert summary.change_backed_rows==1


def test_missing_authoritative_release_count_is_not_fabricated():
    summary = build_inclusion_summary(
        release_number='RLSE0019999',
        expected_count=None,
        changes=[],
        profile_row_count=64,
    )
    assert summary.expected_change_count is None
    assert summary.returned_change_count == 0
    assert summary.count_reconciled is True
    assert summary.can_build is True
