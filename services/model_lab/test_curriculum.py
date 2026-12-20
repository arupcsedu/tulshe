"""CPU-only progression checks; fixture receipts never claim real inference."""
from copy import deepcopy
import hashlib
import json
import pytest
from . import curriculum as c

SOURCES = {'dataset_import': 'importer', 'split_audit': 'verifier',
    'resource_profile': 'native_controller', 'baseline': 'native_controller',
    'metric_qualification': 'verifier', 'matrix_freeze': 'verifier',
    'technique_result': 'native_controller', 'final_evaluation': 'verifier',
    'independent_review': 'independent_human', 'distribution_rights': 'release_controller',
    'release_publication': 'release_controller', 'no_release_report': 'verifier'}


def receipt(kind, **content):
    if kind == 'dataset_import': content = {'manifest_digest': 'c'*64, **content}
    if kind == 'final_evaluation': content = {'dataset_digest': 'c'*64, 'matrix_digest': 'a'*64, 'evaluation_digest': 'd'*64, **content}
    return {'kind': kind, 'source': SOURCES[kind], 'content': {'status': 'verified', **content}}


def complete_fixture():
    rows = [receipt(kind, dataset_digest='c'*64) for kind, _ in c.PREREQUISITES if kind != 'matrix_freeze']
    comparisons = [{'id': ident, 'techniques': [ident], 'recipe_digest': 'b' * 64} for ident, _ in c.TECHNIQUES]
    rows.append(receipt('matrix_freeze', matrix_digest='a'*64, dataset_digest='c'*64, comparisons=comparisons))
    for slot in comparisons:
        rows.append(receipt('technique_result', comparison_id=slot['id'], recipe_digest=slot['recipe_digest'],
                            matrix_digest='a'*64, dataset_digest='c'*64, outcome='negative'))
    return rows


def test_no_receipt_never_claims_progress_or_release():
    state = c.derive([])
    assert state['state'] == 'planned' and not state['closed'] and not state['release_qualified']
    assert len(state['techniques']) == 10 and all(t['status'] == 'pending' for t in state['techniques'])
    assert len(state['prerequisites']) == 6


def test_all_techniques_required_even_for_no_release_closure():
    rows = complete_fixture()
    rows.extend([receipt('final_evaluation', outcome='no_gain', evaluation_digest='d'*64),
                 receipt('no_release_report', final_evaluation_digest='d'*64)])
    assert c.derive(rows)['state'] == 'closed_no_release'
    rows = [r for r in rows if r['content'].get('comparison_id') != 'T7']
    assert not c.derive(rows)['closed'] and c.derive(rows)['state'] != 'closed_no_release'


@pytest.mark.parametrize('field', ['matrix_digest', 'recipe_digest', 'dataset_digest'])
def test_result_from_different_matrix_recipe_or_dataset_does_not_complete(field):
    rows = complete_fixture()
    next(r for r in rows if r['kind'] == 'technique_result')['content'][field] = 'f'*64
    assert not c.derive(rows)['matrix_complete']


def test_blocked_technique_keeps_dataset_open():
    rows = complete_fixture(); item = next(r for r in rows if r['kind'] == 'technique_result')
    item['content']['status'] = 'blocked'
    result = c.derive(rows)
    assert result['techniques'][0]['status'] == 'blocked' and not result['closed']


def test_model_opinion_cannot_substitute_for_executed_controller_receipt():
    rows = complete_fixture()
    next(r for r in rows if r['kind'] == 'technique_result')['source'] = 'agent'
    assert not c.derive(rows)['matrix_complete']


def test_improvement_without_reviews_and_rights_remains_blocked():
    rows = complete_fixture(); rows.append(receipt('final_evaluation', outcome='improved', candidate_digest='e'*64, all_release_gates_passed=True))
    assert c.derive(rows)['state'] == 'release_blocked'
    rows.extend([receipt('independent_review', candidate_digest='e'*64, independent=True, blinded=True, reviewer_count=3, decision='approve'),
                 receipt('distribution_rights', candidate_digest='e'*64, distribution_approved=True)])
    assert c.derive(rows)['state'] == 'release_blocked'
    rows.append(receipt('release_publication', candidate_digest='e'*64))
    assert c.derive(rows)['state'] == 'closed'


def test_stale_candidate_review_and_self_review_do_not_release():
    rows = complete_fixture()
    rows.extend([receipt('final_evaluation', outcome='improved', candidate_digest='e'*64, all_release_gates_passed=True),
        receipt('independent_review', candidate_digest='f'*64, independent=True, blinded=True, reviewer_count=3, decision='approve'),
        receipt('distribution_rights', candidate_digest='e'*64, distribution_approved=True),
        receipt('release_publication', candidate_digest='e'*64)])
    assert c.derive(rows)['state'] == 'release_blocked'
    rows[-3]['content'].update(candidate_digest='e'*64, independent=False)
    assert c.derive(rows)['state'] == 'release_blocked'


def test_unrelated_no_release_report_cannot_close_campaign():
    rows = complete_fixture()
    rows.extend([receipt('final_evaluation', outcome='inconclusive', evaluation_digest='d'*64),
                 receipt('no_release_report', final_evaluation_digest='e'*64)])
    assert not c.derive(rows)['closed']


def test_policy_copy_cannot_change_registered_device_budget_or_order():
    policy = c.policy(); policy['devices'].append(1); policy['dataset_order'].reverse()
    assert c.policy()['devices'] == [0, 4] and c.policy()['dataset_order'][0] == 'kubric5d-tiny-v1'


def activation_rows():
    rows=[r for r in complete_fixture()if r['kind']!='technique_result']
    matrix=next(r for r in rows if r['kind']=='matrix_freeze')
    matrix['content']['execution_envelope']={'max_steps':8}
    for row in rows:
        row['content_sha256']=hashlib.sha256(json.dumps(row['content'],sort_keys=True,separators=(',',':'),ensure_ascii=False).encode()).hexdigest()
    return rows


def snapshot(rows,**fields):
    arguments={'campaign_id':'campaign','workspace_id':'workspace','campaign_config_sha256':'a'*64,
        'runtime':{'image':'d'*64},'recipe_digests':['b'*64]}
    arguments.update(fields)
    return c.activation_snapshot(rows,**arguments)


def test_activation_snapshot_binds_all_six_prerequisites_and_scope():
    value=snapshot(activation_rows())
    assert set(value['prerequisite_receipts'])=={kind for kind,_ in c.PREREQUISITES}
    assert value['dataset_digest']=='c'*64 and value['matrix_digest']=='a'*64
    assert value['campaign_id']=='campaign'and value['workspace_id']=='workspace'
    assert c.policy()['native_training_admitted']is False


@pytest.mark.parametrize('mutation',['missing','blocked','changed_hash','wrong_source'])
def test_unverified_prerequisites_cannot_form_an_activation_snapshot(mutation):
    rows=activation_rows();baseline=next(r for r in rows if r['kind']=='baseline')
    if mutation=='missing':rows.remove(baseline)
    if mutation=='blocked':baseline['content']['status']='blocked'
    if mutation=='changed_hash':baseline['content_sha256']='f'*64
    if mutation=='wrong_source':baseline['source']='verifier'
    with pytest.raises(ValueError):snapshot(rows)


def test_activation_snapshot_cannot_extend_frozen_recipe_scope():
    with pytest.raises(ValueError):snapshot(activation_rows(),recipe_digests=['f'*64])


def test_failed_executed_metric_is_visible_as_a_blocker_and_cannot_close_dataset():
    rows = [receipt('dataset_import'), {'kind':'metric_qualification','source':'verifier',
        'content':{'status':'blocked','dataset_digest':'c'*64,'reason':'Camera scorer failed independent calibration.'}}]
    state = c.derive(rows)
    assert state['state'] == 'blocked' and not state['closed']
    metric = next(p for p in state['prerequisites'] if p['id'] == 'metric_qualification')
    assert metric['status'] == 'blocked' and metric['reason'] == 'Camera scorer failed independent calibration.'


def test_private_research_rights_do_not_substitute_for_or_block_candidate_release_rights():
 rows=complete_fixture()+[receipt('distribution_rights',dataset_digest='c'*64,distribution_approved=False,scope='noncommercial_research')]
 rows.extend([receipt('final_evaluation',outcome='improved',candidate_digest='e'*64,all_release_gates_passed=True),
  receipt('independent_review',candidate_digest='e'*64,independent=True,blinded=True,reviewer_count=3,decision='approve'),
  receipt('release_publication',candidate_digest='e'*64)])
 assert c.derive(rows)['state']=='release_blocked'
 rows.append(receipt('distribution_rights',candidate_digest='e'*64,distribution_approved=True))
 assert c.derive(rows)['state']=='closed'
 rows.append(receipt('distribution_rights',candidate_digest='e'*64,distribution_approved=False))
 assert c.derive(rows)['state']=='release_blocked'
