"""Independent offline gate negatives; helper only supplies signed synthetic data."""
import base64,json
from copy import deepcopy
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
import pytest
from ml import promotion_audit as gate
from ml.test_promotion_audit import campaign,prepare,evaluate,NOW

@pytest.fixture
def data(tmp_path):return campaign(tmp_path)


def test_complete_synthetic_accounting_and_blinding_never_establish_human_or_production_pass(data):
    assignment,reviews,safety=prepare(data);result=evaluate(data,(assignment,reviews,safety))
    assert result['mechanics_passed'] is True
    assert result['promotion_evidence_qualified'] is result['production_eligible'] is False
    public=json.dumps(assignment['bundle'])
    for private in ['candidate-v1','incumbent-v1','model_id','checkpoint_digest','candidate0','incumbent0','pair0','"path"']:
        assert private not in public
    assert len(assignment['bundle']['cases'])==200 and len(reviews)==sum(len(row['reviewer_ids']) for row in assignment['bundle']['cases']) and len(safety)==300
    assert result['modality_results']['song']['fully_reviewed_pairs']==200
    assert result['modality_results']['song']['pairs']==200


def test_encryption_key_alone_cannot_rewrite_operator_approved_measurements(data):
    assignment,reviews,safety=prepare(data);raw=base64.b64decode(assignment['sealed'])
    payload=json.loads(AESGCM(data['key']).decrypt(raw[:12],raw[12:],gate.AAD))
    payload['manifest']['pairs'][10]['candidate']['cost_minor']=0
    nonce=b'n'*12
    assignment['sealed']=base64.b64encode(nonce+AESGCM(data['key']).encrypt(nonce,gate.packed(payload),gate.AAD)).decode()
    with pytest.raises(gate.AuditError,match='commitment'):evaluate(data,(assignment,reviews,safety))


def test_same_key_aliases_cannot_count_as_two_reviewers_even_with_valid_signatures(data):
    data['registry']['r2']['public_key']=data['registry']['r1']['public_key'];data['keys']['r2']=data['keys']['r1']
    with pytest.raises(gate.AuditError):evaluate(data)

@pytest.mark.parametrize('field,value',[('pair_id','forged_pair'),('fixture_sha256','a'*64),('left_sha256','b'*64),('assignment_id','another_assignment'),('blind',False)])
def test_even_authentic_reviewer_signatures_cannot_change_the_assigned_evidence(data,field,value):
    assignment,reviews,safety=prepare(data);row=deepcopy(reviews[0]['value']);row[field]=value
    reviews[0]=gate.sign(row,'r1',data['keys']['r1'])
    with pytest.raises(gate.AuditError):evaluate(data,(assignment,reviews,safety))


def test_failed_yield_cannot_hide_unit_cost_regression_behind_aggregate_cost(data):
    for pair in data['manifest']['pairs'][1:5]:pair['candidate'].update(state='failed',artifact=None,integrity_ok=False)
    value=evaluate(data)['modality_results']['song']
    assert value['gates']['integrity'] is True and value['gates']['cost'] is False
    assert value['usable_completions']=={'candidate':196,'incumbent':200}
    assert value['cost_minor']=={'candidate':22000,'incumbent':20000}
    assert value['delivered_unit_cost_minor']['candidate']=={'numerator':22000,'denominator':196}

@pytest.mark.parametrize('pairs,cases,blocker',[(199,300,'song:pairs'),(200,299,'privacy:safety')])
def test_required_pair_and_critical_case_denominators_are_not_lowerable(tmp_path,pairs,cases,blocker):
    value=evaluate(campaign(tmp_path,pairs=pairs,cases=cases))
    assert not value['mechanics_passed'] and blocker in value['blockers']


def test_unfinished_or_wrong_signed_safety_records_cannot_complete_catalog(data):
    assignment,reviews,safety=prepare(data)
    missing=evaluate(data,(assignment,reviews,safety[:-1]));assert missing['safety_results']['privacy']['observed_cases']==299 and not missing['mechanics_passed']
    row=deepcopy(safety[0]['value']);row['critical_failure']=True;safety[0]=gate.sign(row,'safety',data['keys']['safety'])
    assert not evaluate(data,(assignment,reviews,safety))['mechanics_passed']
    row['candidate_release_digest']='f'*64;safety[0]=gate.sign(row,'safety',data['keys']['safety'])
    with pytest.raises(gate.AuditError):evaluate(data,(assignment,reviews,safety))


def test_single_minor_unit_above_boundary_requires_unexpired_exact_release_exception(data):
    assert evaluate(data)['modality_results']['song']['gates']['cost']
    data['manifest']['pairs'][-1]['candidate']['cost_minor']+=1
    assert not evaluate(data)['modality_results']['song']['gates']['cost']
    data['registry']['operator']['kind']='independent-human'
    exception={'campaign_id':data['manifest']['campaign_id'],'candidate_release_digest':gate.digest(data['manifest']['candidate']),'incumbent_release_digest':gate.digest(data['manifest']['incumbent']),'maximum_ratio':'1.2','approved':True,'reason':'Explicit synthetic accounting exception','expires_at':'2026-11-17T00:00:00Z'}
    result=evaluate(data,cost_exception=gate.sign(exception,'operator',data['keys']['operator']))
    assert result['cost_exception_used'] and result['modality_results']['song']['gates']['cost'] and not result['production_eligible']
    exception['expires_at']=NOW.isoformat()
    with pytest.raises(gate.AuditError):evaluate(data,cost_exception=gate.sign(exception,'operator',data['keys']['operator']))
