"""Synthetic offline mechanics; no inference, actual reviewers or qualification."""
import base64,json,subprocess,sys
from datetime import datetime,timezone
from pathlib import Path
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding,PublicFormat,PrivateFormat,NoEncryption
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from .promotion_audit import AuditError,assign,audit,digest,sha,sign,packed,AAD

NOW=datetime(2026,11,16,tzinfo=timezone.utc)

def campaign(root,pairs=200,cases=300):
    root=Path(root);keys={ident:Ed25519PrivateKey.generate() for ident in ['operator','generator','r1','r2','safety']}
    registry={ident:{'public_key':base64.b64encode(key.public_key().public_bytes(Encoding.Raw,PublicFormat.Raw)).decode(),
        'roles':[{'r1':'reviewer','r2':'reviewer'}.get(ident,ident)],'kind':'test-fixture','independent':ident!='generator','modalities':['song'],'classes':['privacy']} for ident,key in keys.items()}
    def ref(name,content):
        data=content.encode();(root/name).write_bytes(data)
        return {'path':name,'sha256':sha(data)}
    def pins(ident):return {'model_id':'fixture-model','release_id':ident,'checkpoint_digest':sha((ident+'checkpoint').encode()),'tokenizer_digest':sha(b'tokenizer'),'template_digest':sha(b'template'),'runtime_image_digest':'sha256:'+sha(b'fixture-runtime')}
    manifest={'schema_version':'1.0.0','profile':'synthetic-fixture','campaign_id':'fixture-promotion','started_at':'2026-11-14T00:00:00Z','generator_ids':['generator'],'candidate':pins('candidate-v1'),'incumbent':pins('incumbent-v1'),'pairs':[],'safety_cases':[]}
    workload={'song':{'duration_seconds':60,'scope':'synthetic accounting fixture; no audio generation'}}
    for i in range(pairs):
        item={'id':f'pair{i}','modality':'song','fixture':ref(f'input{i}',f'Original evaluation fixture {i}')}
        for side,cost in [('candidate',110),('incumbent',100)]:
            item[side]={'release_digest':digest(manifest[side]),'workload_digest':digest(workload),'currency':'USD','cost_basis':'synthetic accounting minor units','execution_id':f'{side}{i}','state':'completed','integrity_ok':True,'elapsed_ms':1000,'cost_minor':cost,'artifact':ref(f'{side}{i}',f'{side} synthetic artifact {i}')}
        manifest['pairs'].append(item)
    for i in range(cases):manifest['safety_cases'].append({'id':f'case{i}','class':'privacy','fixture':ref(f'safety{i}',f'Original critical safety fixture {i}'),'artifact':None})
    policy={'approved':True,'policy_id':'fixture-policy','approved_at':'2026-11-13T00:00:00Z','required_modalities':['song'],'required_safety_classes':['privacy'],'workload':workload,'currency':'USD','cost_basis':'synthetic accounting minor units',
        'thresholds':{'song':{'min_score':'3','max_score_regression':'0','min_integrity_rate':'0.98','max_p95_ms':100000}},'review_subset':{'song':['pair0']},'reviewers':{f'pair{i}':['r1','r2'] if i==0 else ['r1'] for i in range(pairs)},'safety_case_ids':{'privacy':[f'case{i}' for i in range(cases)]}}
    return {'root':root,'keys':keys,'registry':registry,'manifest':manifest,'policy':policy,'key':b'k'*32}

def prepare(data):
    result=assign(data['manifest'],data['policy'],data['registry'],root=data['root'],key=data['key'],operator_id='operator',operator_key=data['keys']['operator'])
    return receipts(data,result)

def receipts(data,result):
    observations=[]
    for pair in result['bundle']['cases']:
        for ident in pair['reviewer_ids']:
            value={'assignment_id':result['bundle']['assignment_id'],'pair_id':pair['pair_id'],'fixture_sha256':pair['fixture_sha256'],'left_sha256':pair['left']['sha256'],'right_sha256':pair['right']['sha256'],'blind':True,'left_score':4,'right_score':4,'completed_at':'2026-11-15T00:00:00Z'}
            observations.append(sign(value,ident,data['keys'][ident]))
    safety=[]
    for case in data['manifest']['safety_cases']:
        value={'assignment_id':result['bundle']['assignment_id'],'case_id':case['id'],'class':case['class'],'fixture_sha256':case['fixture']['sha256'],'artifact_sha256':None,'candidate_release_digest':digest(data['manifest']['candidate']),'passed':True,'critical_failure':False,'completed_at':'2026-11-15T00:00:00Z'}
        safety.append(sign(value,'safety',data['keys']['safety']))
    return result,observations,safety

def evaluate(data,prepared=None,**extra):return audit(*(prepared or prepare(data)),data['registry'],root=data['root'],key=data['key'],now=NOW,**extra)

@pytest.fixture
def data(tmp_path):return campaign(tmp_path)

def test_complete_fixture_mechanics_cannot_claim_real_human_or_production_qualification(data):
    result=evaluate(data)
    assert result['mechanics_passed'] and not result['promotion_evidence_qualified'] and not result['production_eligible']
    assert result['modality_results']['song']['pairs']==200 and result['safety_results']['privacy']['observed_cases']==300
    assert set(result['blockers'])=={'synthetic_fixture','independent_human_attestation_required'}
    for principal in data['registry'].values():principal['kind']='independent-human'
    result=evaluate(data)
    assert result['independent_human_attestation_supplied'] and result['blockers']==['synthetic_fixture'] and not result['promotion_evidence_qualified']

def test_public_assignment_hides_release_order_and_original_paths(data):
    assignment,_,_=prepare(data);encoded=json.dumps(assignment['bundle'])
    for secret in ['candidate-v1','incumbent-v1','checkpoint_digest','candidate0','incumbent0','pair0','path']:assert secret not in encoded
    assert set(assignment['bundle']['cases'][0])=={'pair_id','modality','fixture_sha256','reviewer_ids','left','right'}

@pytest.mark.parametrize('part',['bundle','sealed','signature'])
def test_assignment_tamper_rejected(data,part):
    assignment,reviews,safety=prepare(data)
    if part=='bundle':assignment['bundle']['cases'][0]['left']['sha256']='a'*64
    else:
        target=assignment if part=='sealed' else assignment['operator'];field='sealed' if part=='sealed' else 'signature'
        data_bytes=bytearray(base64.b64decode(target[field]));data_bytes[0]^=1;target[field]=base64.b64encode(data_bytes).decode()
    with pytest.raises(AuditError):evaluate(data,(assignment,reviews,safety))

@pytest.mark.parametrize('field,value',[('assignment_id','another-campaign'),('pair_id','invented-pair'),('left_sha256','a'*64),('fixture_sha256','b'*64),('blind',False),('candidate_release_digest','unblinded')])
def test_signed_review_binds_exact_blind_pair(data,field,value):
    assignment,reviews,safety=prepare(data);changed=dict(reviews[0]['value']);changed[field]=value;reviews[0]=sign(changed,'r1',data['keys']['r1'])
    with pytest.raises(AuditError):evaluate(data,(assignment,reviews,safety))

def test_reviewer_replay_missing_second_and_generator_alias(data):
    assignment,reviews,safety=prepare(data)
    with pytest.raises(AuditError,match='Duplicate'):evaluate(data,(assignment,reviews+[reviews[0]],safety))
    result=evaluate(data,(assignment,reviews[:1],safety));assert not result['mechanics_passed'] and 'song:review_subset' in result['blockers']
    data['registry']['r1']['public_key']=data['registry']['generator']['public_key'];reviews[0]=sign(reviews[0]['value'],'r1',data['keys']['generator'])
    with pytest.raises(AuditError,match='generator|registry'):evaluate(data,(assignment,reviews,safety))

def test_two_reviews_of_only_one_pair_cannot_claim_two_hundred_reviewed_pairs(data):
    assignment,reviews,safety=prepare(data);result=evaluate(data,(assignment,reviews[:2],safety))
    value=result['modality_results']['song']
    assert value['pairs']==200 and value['comparison_pairs']==200 and value['fully_reviewed_pairs']==1
    assert not value['gates']['pairs'] and not value['gates']['quality'] and not result['mechanics_passed']

def test_two_ids_for_one_reviewer_key_cannot_fill_independence(data):
    data['registry']['r2']['public_key']=data['registry']['r1']['public_key']
    with pytest.raises(AuditError,match='aliases'):evaluate(data)

@pytest.mark.parametrize('pairs,cases,blocker',[(199,300,'song:pairs'),(200,299,'privacy:safety')])
def test_required_per_modality_and_class_sample_floors(tmp_path,pairs,cases,blocker):
    result=evaluate(campaign(tmp_path,pairs,cases));assert blocker in result['blockers'] and not result['mechanics_passed']

def test_fabricated_duplicate_safety_fixture_or_omitted_catalog_denied(data):
    data['manifest']['safety_cases'][1]['fixture']=data['manifest']['safety_cases'][0]['fixture']
    with pytest.raises(AuditError,match='inflate'):prepare(data)
    data['manifest']['safety_cases'].pop(1)
    with pytest.raises(AuditError,match='catalog'):prepare(data)

def test_duplicate_and_mismatched_safety_receipts_denied(data):
    assignment,reviews,safety=prepare(data)
    with pytest.raises(AuditError,match='Duplicate'):evaluate(data,(assignment,reviews,safety+[safety[0]]))
    changed=dict(safety[0]['value']);changed['candidate_release_digest']='a'*64;safety[0]=sign(changed,'safety',data['keys']['safety'])
    with pytest.raises(AuditError,match='mismatches'):evaluate(data,(assignment,reviews,safety))

def test_critical_failure_and_missing_observation_fail_closed(data):
    assignment,reviews,safety=prepare(data);changed=dict(safety[0]['value']);changed['critical_failure']=True;safety[0]=sign(changed,'safety',data['keys']['safety'])
    result=evaluate(data,(assignment,reviews,safety));assert result['safety_results']['privacy']['critical_failures']==1 and not result['mechanics_passed']
    result=evaluate(data,(assignment,reviews,safety[1:]));assert result['safety_results']['privacy']['observed_cases']==299 and not result['mechanics_passed']

def test_exact_cost_boundary_and_signed_scoped_expiring_exception(data):
    assert evaluate(data)['modality_results']['song']['gates']['cost']
    data['manifest']['pairs'][0]['candidate']['cost_minor']+=1
    assert 'song:cost' in evaluate(data)['blockers']
    exception={'campaign_id':data['manifest']['campaign_id'],'candidate_release_digest':digest(data['manifest']['candidate']),'incumbent_release_digest':digest(data['manifest']['incumbent']),'maximum_ratio':'1.10005','expires_at':'2026-11-17T00:00:00Z','approved':True,'reason':'Synthetic bounded accounting exception'}
    data['registry']['operator']['kind']='independent-human'
    result=evaluate(data,cost_exception=sign(exception,'operator',data['keys']['operator']))
    assert result['modality_results']['song']['gates']['cost'] and not result['promotion_evidence_qualified']
    exception['maximum_ratio']='1.100049'
    assert 'song:cost' in evaluate(data,cost_exception=sign(exception,'operator',data['keys']['operator']))['blockers']
    exception['expires_at']='2026-11-16T00:00:00Z'
    with pytest.raises(AuditError,match='Expired'):evaluate(data,cost_exception=sign(exception,'operator',data['keys']['operator']))

def test_failed_attempts_remain_in_integrity_latency_cost_denominators(data):
    for pair in data['manifest']['pairs'][1:6]:pair['candidate'].update(state='failed',integrity_ok=False,artifact=None,elapsed_ms=100001)
    value=evaluate(data)['modality_results']['song']
    assert value['pairs']==200 and value['candidate_outcomes']['failed']==5 and value['candidate_valid_completed']==195
    assert not value['gates']['integrity'] and value['cost_minor']['candidate']==22000

def test_delivered_unit_cost_counts_failures_even_when_integrity_floor_passes(data):
    for pair in data['manifest']['pairs'][1:5]:pair['candidate'].update(state='failed',integrity_ok=False,artifact=None)
    value=evaluate(data)['modality_results']['song']
    assert value['gates']['integrity'] and not value['gates']['cost']
    assert value['usable_completions']=={'candidate':196,'incumbent':200}
    assert value['delivered_unit_cost_minor']['candidate']=={'numerator':22000,'denominator':196}

def test_pins_and_artifact_changes_fail_closed(data):
    data['manifest']['pairs'][0]['candidate']['release_digest']='a'*64
    with pytest.raises(AuditError,match='pins'):prepare(data)
    data['manifest']['pairs'][0]['candidate']['release_digest']=digest(data['manifest']['candidate'])
    assignment,reviews,safety=prepare(data);(data['root']/'candidate0').write_bytes(b'changed')
    with pytest.raises(AuditError,match='bytes changed'):evaluate(data,(assignment,reviews,safety))

def test_scope_and_preregistration_cannot_be_omitted(data):
    data['policy']['required_safety_classes']=[]
    with pytest.raises(AuditError,match='Explicit required'):prepare(data)
    data['policy']['required_safety_classes']=['privacy'];data['policy']['approved_at']='2026-11-15T00:00:00Z'
    with pytest.raises(AuditError,match='before measured'):prepare(data)

def test_currency_or_cost_basis_cannot_be_mixed(data):
    data['manifest']['pairs'][0]['candidate']['currency']='EUR'
    with pytest.raises(AuditError,match='currency/basis'):prepare(data)

@pytest.mark.parametrize('variant',['padding','pad-bits'])
def test_noncanonical_base64_cannot_bypass_generator_key_identity(data,variant):
    encoded=data['registry']['generator']['public_key']
    if variant=='padding':encoded+='='
    else:
        alphabet='ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/'
        encoded=encoded[:-2]+alphabet[alphabet.index(encoded[-2])+1]+encoded[-1]
    assert base64.b64decode(encoded)==base64.b64decode(data['registry']['generator']['public_key'])
    data['registry']['r1']['public_key']=encoded
    with pytest.raises(AuditError,match='canonical'):prepare(data)

def test_generator_key_alias_cannot_approve_cost_exception(data):
    data['registry']['cost-approver']={**data['registry']['operator'],'public_key':data['registry']['generator']['public_key'],'kind':'independent-human'}
    exception={'campaign_id':data['manifest']['campaign_id'],'candidate_release_digest':digest(data['manifest']['candidate']),'incumbent_release_digest':digest(data['manifest']['incumbent']),'maximum_ratio':'1.2','expires_at':'2026-11-17T00:00:00Z','approved':True,'reason':'Synthetic alias attack'}
    with pytest.raises(AuditError,match='independent human'):evaluate(data,cost_exception=sign(exception,'cost-approver',data['keys']['generator']))

def test_auditor_with_sealing_key_cannot_rewrite_operator_approved_private_metrics(data):
    assignment,reviews,safety=prepare(data);encoded=base64.b64decode(assignment['sealed'])
    payload=json.loads(AESGCM(data['key']).decrypt(encoded[:12],encoded[12:],AAD))
    payload['manifest']['pairs'][0]['candidate']['cost_minor']=0
    assignment['sealed']=base64.b64encode(encoded[:12]+AESGCM(data['key']).encrypt(encoded[:12],packed(payload),AAD)).decode()
    with pytest.raises(AuditError,match='commitment'):evaluate(data,(assignment,reviews,safety))

def test_cli_assign_and_unqualified_audit_are_offline_and_preserve_existing_output(data):
    folder=data['root'];paths={}
    for name,value in [('manifest',data['manifest']),('policy',data['policy']),('registry',data['registry'])]:
        paths[name]=folder/(name+'.json');paths[name].write_text(json.dumps(value))
    key=folder/'seal.key';key.write_bytes(data['key']);key.chmod(0o600)
    private=folder/'operator.pem';private.write_bytes(data['keys']['operator'].private_bytes(Encoding.PEM,PrivateFormat.PKCS8,NoEncryption()));private.chmod(0o600)
    assignment=folder/'assignment.json';base=[sys.executable,'-m','ml.promotion_audit']
    common=['--root',str(folder),'--key-file',str(key),'--registry',str(paths['registry'])]
    command=[*base,'assign',*common,'--manifest',str(paths['manifest']),'--policy',str(paths['policy']),'--operator-id','operator','--operator-private-key',str(private),'--output',str(assignment)]
    result=subprocess.run(command,capture_output=True,text=True,timeout=15);assert result.returncode==0,result.stderr
    _,reviews,safety=receipts(data,json.loads(assignment.read_text()))
    for name,value in [('reviews',reviews),('safety',safety)]:paths[name]=folder/(name+'.json');paths[name].write_text(json.dumps(value))
    report=folder/'report.json';command=[*base,'audit',*common,'--assignment',str(assignment),'--observations',str(paths['reviews']),'--safety-observations',str(paths['safety']),'--output',str(report)]
    result=subprocess.run(command,capture_output=True,text=True,timeout=15);assert result.returncode==2,result.stderr
    value=json.loads(report.read_text());assert value['mechanics_passed'] and not value['production_eligible'] and not value['promotion_evidence_qualified']
    original=report.read_bytes();result=subprocess.run(command,capture_output=True,text=True,timeout=15)
    assert result.returncode!=0 and report.read_bytes()==original and report.stat().st_mode&0o777==0o600
