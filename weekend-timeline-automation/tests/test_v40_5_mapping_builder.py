from dataclasses import MISSING, fields

from weekend_timeline.builder import TimelineBuilder, _remap_predecessors
from weekend_timeline.mapping import suggest_timeline_mapping
from weekend_timeline.models import ChangeRecord
from weekend_timeline.profiles import recommend_profile


def change(number='CHG1', **overrides):
    values = {field.name: '' for field in fields(ChangeRecord) if field.default is MISSING and field.default_factory is MISSING}
    values.update(number=number, sys_id='id-' + number, short_description='Specialized work')
    values.update(overrides)
    return ChangeRecord(**values)


def build(*changes):
    items = [{'change': source.to_dict(), 'mapping': suggest_timeline_mapping(source), 'included': True, 'reviewer_status': 'pending'} for source in changes]
    return TimelineBuilder().build(profile_name='standard_outage', weekend_date='2027-01-09', change_items=items)


def test_structured_application_and_explicit_negative_db_beat_incidental_form_words():
    source = change(target_ci='DDS AFT', subtype='Distributed Applications', environment='PROD', implementation_plan='Are there any Database Changes?: No\nBackups DBAPC@@1 / DB2P ready')
    mapping = suggest_timeline_mapping(source)
    assert mapping['anchors'] == ['PROD_DISTRIBUTED_MODE1']
    assert mapping['application_label'] == 'DDS AFT'


def test_environment_controls_phases_instead_of_incidental_test_baseline():
    source = change(target_ci='Distribution Online', environment='PROD', implementation_plan='Validated last RTST baseline; release the PROD version')
    assert suggest_timeline_mapping(source)['anchors'] == ['PROD_DISTRIBUTED_MODE1']
    source.environment = 'PROD, RTST'
    assert suggest_timeline_mapping(source)['anchors'] == ['RTST_DISTRIBUTED_MODE1', 'PROD_DISTRIBUTED_MODE1']


def test_known_f5_work_never_becomes_database_work():
    source = change(short_description='F5 iRules for USP/UTST FareManager', implementation_plan='DB2P job backup is complete')
    assert suggest_timeline_mapping(source)['anchor'] == 'F5_VALIDATION'


def test_unidentified_infrastructure_stays_a_placement_exception():
    source = change(short_description='Network firewall replacement')
    mapping = suggest_timeline_mapping(source)
    assert mapping['representation'] == 'individual'
    assert mapping['review_required'] is True
    rows, _ = build(source)
    assert len(rows) == 50
    assert next(row for row in rows if row['source_refs'])['row_style'] == 'dynamic_review'


def test_sequence_affecting_manual_patching_is_not_reference_only():
    source = change(short_description='Manual patching of production hosts', dependencies='Requires outage before Go Live')
    assert suggest_timeline_mapping(source)['representation'] != 'reference_only'


def test_distinct_database_operations_are_not_silently_consolidated():
    first = change('CHG1', short_description='Copy data from SOURCE_A to TARGET_A in DB2P')
    second = change('CHG2', short_description='Copy data from SOURCE_B to TARGET_B in DB2P')
    rows, mappings = build(first, second)
    assert len(rows) == 50
    assert len({mapping['targetRow'] for mapping in mappings}) == 2
    assert any(row['source_refs'] == ['CHG2'] and row['row_style'] == 'dynamic_review' for row in rows)


def test_same_copy_scope_needs_relationship_review_and_uses_profile_duration():
    first = change('CHG1', short_description='Copy data from TABLE_A to TABLE_B in DB2P', planned_start='2027-01-09 21:30:00', planned_end='2027-01-11 17:30:00')
    second = change('CHG2', short_description='LPAR(MVSA) SUBSYSTEM(DBP0): Copy data from TABLE_A to TABLE_B')
    rows, mappings = build(first, second)
    row = next(row for row in rows if row['anchor'] == 'PROD_DB_CHANGE_1')
    assert row['source_refs'] == ['CHG1', 'CHG2']
    assert (row['start'], row['finish'], row['duration_minutes']) == ('8:00 PM', '8:20 PM', 20)
    assert row['scope_review_required'] is True
    assert all(mapping['consolidatedScope'] == 'potential_same_operation' for mapping in mappings)
    assert 'SCTASK' not in row['task_name'] and 'CS005' not in row['task_name']
    second.raw = {'parent': first.sys_id, 'child_task': 'SCTASK0123456', 'vendor_case': 'CS005256208'}
    rows, mappings = build(first, second)
    row = next(row for row in rows if row['anchor'] == 'PROD_DB_CHANGE_1')
    assert not row.get('scope_review_required')
    assert 'SCTASK0123456' in row['task_name'] and 'CS005256208' in row['task_name']


def test_one_verified_link_does_not_prove_three_same_scope_sources():
    a = change('CHG1', short_description='Copy data from TABLE_A to TABLE_B in DB2P')
    b = change('CHG2', short_description='Copy data from TABLE_A to TABLE_B in DB2P', raw={'parent': a.sys_id})
    c = change('CHG3', short_description='Copy data from TABLE_A to TABLE_B in DB2P')
    rows, _ = build(a, b, c)
    assert next(row for row in rows if row['anchor'] == 'PROD_DB_CHANGE_1')['scope_review_required']


def test_active_copy_is_an_exception_to_cancelled_copy_profile():
    source = change(short_description='Data copy PROD to UTST')
    rows, mappings = build(source)
    assert len(rows) == 50
    assert sum(row['row_style'] == 'cancelled' for row in rows) == 4
    assert mappings[0]['reviewRequired'] is True
    assert mappings[0]['targetRow'].startswith('CHANGE_')


def test_dependency_renumbering_does_not_rewrite_lag_minutes():
    assert _remap_predecessors('1SS+75 mins,47', {47: 50, 75: 78}) == '1SS+75 mins,50'


def test_recommendation_does_not_treat_empty_source_as_proven_no_outage():
    recommendation = recommend_profile([])
    assert recommendation['recommendedProfile'] == 'standard_outage'
    assert recommendation['confidence'] < .5
    assert recommendation['requiresConfirmation']


def test_negative_and_informational_subjects_do_not_select_heavy_profile():
    for description in ('No IPL or Architect work this weekend', 'No planned IPL changes; standard deployment only', 'IPL is not required', 'Review IPL runbook', 'Update Architect user guide documentation', 'Monitor Architect deployment documentation'):
        source = change(short_description=description, target_ci='Architect' if 'documentation' in description or 'user guide' in description else '')
        recommendation = recommend_profile([source])
        assert recommendation['recommendedProfile'] == 'standard_outage', description
        assert set(recommendation['scores']) == {'standard_outage', 'ipl_architect_mode2_mode1', 'no_outage'}
        assert recommendation['scoreType'] == 'heuristic_compatibility'


def test_positive_ipl_and_architect_deployments_still_recommend_matching_profile():
    for source in (change(short_description='IPL MVSA'), change(short_description='Architect Tool Mode2 deployment to PROD')):
        recommendation = recommend_profile([source])
        assert recommendation['recommendedProfile'] == 'ipl_architect_mode2_mode1'
        assert recommendation['confidence'] == max(recommendation['scores'].values())


def test_no_outage_phrase_does_not_override_active_release_work():
    active = change('CHG1', target_ci='Directory Service', short_description='Deploy Directory Service to PROD; no outage needed')
    notice = change('CHG2', short_description='No-outage weekend monitoring')
    assert recommend_profile([active])['recommendedProfile'] == 'standard_outage'
    assert recommend_profile([notice, active])['recommendedProfile'] == 'standard_outage'
    assert recommend_profile([notice])['recommendedProfile'] == 'no_outage'


def test_many_unsupported_phases_keep_unique_provisional_identity():
    source = change(target_ci='Distribution Online', environment='PROD/RTST', short_description='Deploy to PROD and RTST')
    item = {'change': source.to_dict(), 'mapping': suggest_timeline_mapping(source), 'included': True, 'reviewer_status': 'pending'}
    rows, mappings = TimelineBuilder().build(profile_name='no_outage', weekend_date='2027-01-09', change_items=[item])
    assert len(rows) == 6
    assert len({row['row_key'] for row in rows}) == 6
    assert len({mapping['targetRow'] for mapping in mappings}) == 2


def test_explicit_noncritical_note_does_not_create_false_sequence_impact():
    source = change(short_description='Scheduled maintenance on shared network platform', dependencies='Not in outage critical path')
    assert suggest_timeline_mapping(source)['representation'] == 'reference_only'


def test_explicit_operational_shutdown_or_smoke_dependency_prevents_reference_only():
    for instruction in ('Implementation requires WAS clusters stopped before deployment', 'Perform before smoke testing', 'Wait until after DBAPC backup'):
        source = change(short_description='Production manual patching', implementation_plan=instruction)
        mapping = suggest_timeline_mapping(source)
        assert mapping['representation'] == 'individual'
        assert mapping['review_required'] is True


def test_one_application_source_can_have_database_and_deployment_execution_phases():
    source = change(target_ci='DDS AFT', short_description='Deploy DDS AFT to PROD', environment='PROD', implementation_plan='Are there any Database Changes?: Yes\nRun approved schema migration')
    mapping = suggest_timeline_mapping(source)
    assert mapping['anchors'] == ['PROD_DISTRIBUTED_MODE1', 'PROD_DB_CHANGE']
    rows, mappings = build(source)
    assert len(rows) == 49
    represented = {row['anchor'] for row in rows if source.number in row['source_refs']}
    assert represented == {'PROD_DISTRIBUTED_MODE1', 'PROD_DB_CHANGE_1'}
    assert {record['suggestedAnchor'] for record in mappings} == {'PROD_DISTRIBUTED_MODE1', 'PROD_DB_CHANGE'}
    assert all(record['reviewRequired'] for record in mappings)


def test_rtst_only_application_database_work_does_not_claim_production_db_slot():
    source = change(target_ci='Directory Service', short_description='Deploy Directory Service to RTST', environment='RTST', implementation_plan='Are there any Database Changes?: Yes')
    assert suggest_timeline_mapping(source)['anchors'] == ['RTST_DISTRIBUTED_MODE1', 'RTST_DB_CHANGE']
