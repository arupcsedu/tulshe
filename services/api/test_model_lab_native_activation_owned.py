"""Synthetic signed activation fixtures in disposable PostgreSQL; no native work."""
import base64
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import pytest
from fastapi import HTTPException
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives import serialization

from .test_operations import environment
from .test_model_lab_curriculum_owned import owned_boundary, owned, create, imported_fixture, import_request
from . import db, model_lab_curriculum as api
from services.model_lab import curriculum as domain


def raw(value):return json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False).encode()
def write(path,value):
    encoded=raw(value);path.write_bytes(encoded);path.chmod(0o600)
    return hashlib.sha256(encoded).hexdigest()
def signed(key,claims):return {'algorithm':'Ed25519','manifest':claims,'signature':base64.b64encode(key.sign(raw(claims))).decode()}


def insert(conn,campaign,kind,source,content,slot=None):
    conn.execute('INSERT INTO model_lab_curriculum_receipts(id,campaign_id,kind,slot,source,content,content_sha256) VALUES(%s,%s,%s,%s,%s,%s,%s)',
        (db.uid('fixture'),campaign,kind,slot or kind,source,db.jsonb(content),db.digest(content)))


@pytest.fixture
def activation(owned):
    env=owned;imported_fixture(env);ident=create(env).json()['id'];assert import_request(env,ident).status_code==200
    proof_root=env['tmp']/'activation-proofs';proof_root.mkdir(mode=0o700)
    runtime={'runtime_image_digest':'sha256:'+'d'*64,'executor_digest':'e'*64,
        'engine_digest':hashlib.sha256((Path(api.__file__).resolve().parents[2]/'ml/ltx_lab/campaign_engine.py').read_bytes()).hexdigest(),
        'source_digest':api.native_activation_source_digest(),'base_revision':domain.POLICY['base_revision'],
        'native_source_revision':domain.POLICY['source_revision']}
    envelope={'max_steps':8,'max_wall_seconds':60,'max_storage_bytes':1024**2,
              'max_peak_vram_bytes':1024**3,'physical_devices':[4]}
    recipe='9'*64;matrix={'status':'verified','dataset_digest':'b'*64,'matrix_digest':'c'*64,
        'comparisons':[{'id':ident,'techniques':[ident],'recipe_digest':recipe}for ident,_ in domain.TECHNIQUES],
        'execution_envelope':envelope}
    with db.transaction()as conn:
        for kind,source in [('split_audit','verifier'),('baseline','native_controller'),('metric_qualification','verifier')]:
            insert(conn,ident,kind,source,{'status':'verified','dataset_digest':'b'*64})
        insert(conn,ident,'resource_profile','native_controller',{'status':'verified','dataset_digest':'b'*64,
            'device':4,
            'image_digest':runtime['runtime_image_digest'],'executor_digest':runtime['executor_digest'],'engine_digest':runtime['engine_digest'],
            'production_qualified':False,'matrix_completed':False},slot='probe-only-fixture')
        insert(conn,ident,'matrix_freeze','verifier',matrix)
    key=Ed25519PrivateKey.generate()
    authority={'schema_version':'ltx-campaign-activation-authority-v1','allowed':True,
        'public_key':base64.b64encode(key.public_key().public_bytes(serialization.Encoding.Raw,serialization.PublicFormat.Raw)).decode(),
        'runtime':runtime,'proof_root':str(proof_root)}
    authority_path=env['tmp']/'activation-authority.json';write(authority_path,authority)
    env['monkeypatch'].setenv('TULSHE_MODEL_LAB_CURRICULUM_AUTHORITY_FILE',str(authority_path))
    evidence={'schema_version':'ltx-campaign-full-execution-evidence-v1','operation':'full_recipe_envelope_qualification',
        'physical_device':4,'native_action_id':'synthetic-full-envelope-fixture',
        'state':'completed','qualification_only':False,'runtime':runtime,'dataset_digest':'b'*64,'matrix_digest':'c'*64,
        'recipe_digest':recipe,'resource_envelope_digest':db.digest(envelope),
        'execution':{'updates':8,'grad_norms':[.01]*8,'adapter_delta_l2':.1,'adapter_sha256':'a'*64,
            'elapsed_seconds':1.,'peak_vram_bytes':1024,'output_bytes':4096},
        'custody':{name:True for name in ['mutex_held_through_cuda_drain','drain_confirmed','prior_profile_restored','bounded_cancellation_verified','recovery_fence_verified']}}
    evidence_sha=hashlib.sha256(raw(evidence)).hexdigest();write(proof_root/(evidence_sha+'.json'),evidence)
    coverage={recipe:evidence_sha}
    qualified={'schema_version':'ltx-campaign-qualified-execution-profile-v1','decision':'approve','qualification_only':False,
        'runtime':runtime,'dataset_digest':'b'*64,'matrix_digest':'c'*64,'resource_envelope':envelope,
        'resource_envelope_digest':db.digest(envelope),'recipe_qualifications':coverage,'recipe_coverage_digest':db.digest(coverage)}
    qualification=signed(key,qualified);qualification_sha=hashlib.sha256(raw(qualification)).hexdigest()
    write(proof_root/(qualification_sha+'.json'),qualification)
    with db.transaction()as conn:
        row=api._find(conn,ident,'workspaceA');receipts=api._receipts(conn,ident)
        claims=domain.activation_snapshot(receipts,campaign_id=ident,workspace_id='workspaceA',
            campaign_config_sha256=row['config_sha256'],runtime=runtime,recipe_digests=[recipe])
    claims.update(allowed=True,epoch=1,qualified_execution_profile_sha256=qualification_sha,recipe_coverage_digest=db.digest(coverage))
    activation_path=env['tmp']/'activation.json';write(activation_path,signed(key,claims))
    return {'env':env,'id':ident,'key':key,'claims':claims,'path':activation_path,'authority':authority,
        'authority_path':authority_path,'runtime':runtime,'recipe':recipe,'proof_root':proof_root,
        'profile':qualified,'evidence':evidence}


def register(fixture):
    with db.transaction()as conn:return api.register_native_activation_from_file(conn,fixture['id'],fixture['path'],workspace_id='workspaceA',operator_id='operator')


def ready(fixture,**changes):
    arguments={'workspace_id':'workspaceA','comparison_id':'T0','dataset_digest':'b'*64,'matrix_digest':'c'*64,'recipe_digest':fixture['recipe']}
    arguments.update(changes)
    with db.transaction()as conn:return api.require_training_ready(conn,fixture['id'],**arguments)


def test_initial_false_stays_closed_without_trusted_activation_even_with_six_prerequisites(activation):
    with pytest.raises(HTTPException)as failure:ready(activation)
    assert failure.value.detail['code']=='model_lab_campaign_unqualified'


def test_valid_local_signed_activation_opens_exact_ready_check_without_mutating_policy(activation):
    first=register(activation);second=register(activation)
    result=ready(activation)
    assert result['runtime']==activation['runtime']and result['recipe_digest']==activation['recipe']
    assert first['id']==second['id']and not first['matrix_complete']and not first['release_qualified']
    with db.transaction()as conn:
        row=api._find(conn,activation['id'],'workspaceA')
        assert row['policy']['native_training_admitted']is False
        assert conn.execute("SELECT count(*) n FROM model_lab_curriculum_receipts WHERE kind='native_activation'AND campaign_id=%s",(row['id'],)).fetchone()['n']==1
        assert conn.execute('SELECT count(*) n FROM jobs').fetchone()['n']==0


@pytest.mark.parametrize('change',['dataset','matrix','source','runtime','prerequisites','recipe','unsigned','probe_only'])
def test_wrong_stale_or_unsigned_activation_cannot_open(activation,change):
    claims=deepcopy(activation['claims'])
    if change=='dataset':claims['dataset_digest']='0'*64
    if change=='matrix':claims['matrix_digest']='0'*64
    if change=='source':claims['runtime']['source_digest']='0'*64
    if change=='runtime':claims['runtime']['runtime_image_digest']='sha256:'+'0'*64
    if change=='prerequisites':claims['prerequisite_receipts']['baseline']=['0'*64]
    if change=='recipe':claims['recipe_digests']=['0'*64]
    if change=='probe_only':
        probe={'schema_version':'tulshe-ltx-campaign-probe-receipt-v1','status':'completed','qualification_only':True,'techniques_completed':False}
        sha=hashlib.sha256(raw(probe)).hexdigest();write(activation['proof_root']/(sha+'.json'),probe)
        claims['qualified_execution_profile_sha256']=sha
    envelope=signed(activation['key'],claims)
    if change=='unsigned':envelope['signature']=base64.b64encode(b'0'*64).decode()
    write(activation['path'],envelope)
    with pytest.raises(HTTPException):register(activation)
    with pytest.raises(HTTPException):ready(activation)


def test_changed_authority_or_source_after_activation_closes_admission(activation):
    register(activation);ready(activation)
    authority=deepcopy(activation['authority']);authority['runtime']['runtime_image_digest']='sha256:'+'0'*64
    write(activation['authority_path'],authority)
    with pytest.raises(HTTPException):ready(activation)


def test_probe_prerequisite_is_not_a_full_execution_profile(activation):
    # All six prerequisites, including a registered resource probe, are present.
    # Missing signed full-envelope proof still refuses the activation.
    profile_sha=activation['claims']['qualified_execution_profile_sha256']
    (activation['proof_root']/(profile_sha+'.json')).unlink()
    with pytest.raises(HTTPException):register(activation)
    with pytest.raises(HTTPException):ready(activation)


def test_missing_recipe_execution_file_or_changed_bytes_rejected(activation):
    evidence_sha=next(iter(activation['profile']['recipe_qualifications'].values()))
    write(activation['proof_root']/(evidence_sha+'.json'),{'status':'passed'})
    with pytest.raises(HTTPException):register(activation)


@pytest.mark.parametrize('change',['probe_schema','qualification_only','partial_updates','wrong_device','missing_drain','wrong_engine'])
def test_signed_profile_cannot_promote_probe_partial_or_unqualified_execution_evidence(activation,change):
    evidence=deepcopy(activation['evidence'])
    if change=='probe_schema':evidence['schema_version']='tulshe-ltx-campaign-probe-receipt-v1'
    if change=='qualification_only':evidence['qualification_only']=True
    if change=='partial_updates':evidence['execution']['updates']=2;evidence['execution']['grad_norms']=[.01,.02]
    if change=='wrong_device':evidence['physical_device']=0
    if change=='missing_drain':evidence['custody']['drain_confirmed']=False
    if change=='wrong_engine':evidence['runtime']['engine_digest']='0'*64
    evidence_sha=hashlib.sha256(raw(evidence)).hexdigest();write(activation['proof_root']/(evidence_sha+'.json'),evidence)
    profile=deepcopy(activation['profile']);coverage={activation['recipe']:evidence_sha}
    profile.update(recipe_qualifications=coverage,recipe_coverage_digest=db.digest(coverage))
    authorization=signed(activation['key'],profile);profile_sha=hashlib.sha256(raw(authorization)).hexdigest()
    write(activation['proof_root']/(profile_sha+'.json'),authorization)
    claims={**activation['claims'],'qualified_execution_profile_sha256':profile_sha,'recipe_coverage_digest':db.digest(coverage)}
    write(activation['path'],signed(activation['key'],claims))
    with pytest.raises(HTTPException):register(activation)


def test_rejection_epoch_overrides_prior_activation_without_rewriting_campaign(activation):
    register(activation);ready(activation)
    rejected={**activation['claims'],'allowed':False,'epoch':2};write(activation['path'],signed(activation['key'],rejected))
    register(activation)
    with pytest.raises(HTTPException):ready(activation)
    write(activation['path'],signed(activation['key'],activation['claims']))
    register(activation)  # Exact old replay cannot move its immutable ordering.
    with pytest.raises(HTTPException):ready(activation)
    renewed={**activation['claims'],'epoch':3};write(activation['path'],signed(activation['key'],renewed))
    register(activation);ready(activation)


def distinct_later_profile(activation,*,allowed):
    """P2/E2 remain distinct from the older still-valid allow's P1/E1."""
    evidence=deepcopy(activation['evidence']);evidence['native_action_id']='synthetic-second-full-envelope-fixture'
    evidence_sha=hashlib.sha256(raw(evidence)).hexdigest()
    write(activation['proof_root']/(evidence_sha+'.json'),evidence)
    profile=deepcopy(activation['profile']);coverage={activation['recipe']:evidence_sha}
    profile.update(recipe_qualifications=coverage,recipe_coverage_digest=db.digest(coverage))
    profile_authorization=signed(activation['key'],profile)
    profile_sha=hashlib.sha256(raw(profile_authorization)).hexdigest()
    write(activation['proof_root']/(profile_sha+'.json'),profile_authorization)
    claims={**activation['claims'],'epoch':2,'allowed':allowed,
        'qualified_execution_profile_sha256':profile_sha,'recipe_coverage_digest':db.digest(coverage)}
    write(activation['path'],signed(activation['key'],claims))
    return {'profile':activation['proof_root']/(profile_sha+'.json'),
            'evidence':activation['proof_root']/(evidence_sha+'.json')}


@pytest.mark.parametrize('allowed',[False,True],ids=['newer-deny','newer-allow'])
@pytest.mark.parametrize('dependency',['profile','evidence'])
@pytest.mark.parametrize('damage',['missing','corrupt'])
def test_newest_authenticated_decision_never_falls_back_when_its_dependencies_break(activation,allowed,dependency,damage):
    register(activation);ready(activation)
    later=distinct_later_profile(activation,allowed=allowed);register(activation)
    if allowed:ready(activation)
    target=later[dependency]
    if damage=='missing':target.unlink()
    else:write(target,{'broken':'newest decision dependency'})
    # Older P1/E1 are intact and valid. They must never regain admission.
    with pytest.raises(HTTPException)as closed:ready(activation)
    assert closed.value.detail['code']=='model_lab_campaign_unqualified'


def test_signed_denial_can_be_registered_after_positive_qualification_dependencies_disappear(activation):
    register(activation);ready(activation)
    later=distinct_later_profile(activation,allowed=False)
    later['profile'].unlink();later['evidence'].unlink()
    register(activation)
    with pytest.raises(HTTPException):ready(activation)


@pytest.mark.parametrize('source',['verifier','native_controller'])
def test_wrong_source_and_naked_manual_pass_do_not_open(activation,source):
    authority_sha=hashlib.sha256(activation['authority_path'].read_bytes()).hexdigest()
    content={'status':'verified','authority_sha256':authority_sha,'epoch':1}
    if source=='verifier':content['authorization']=signed(activation['key'],activation['claims'])
    with db.transaction()as conn:insert(conn,activation['id'],'native_activation',source,content,slot='fake')
    with pytest.raises(HTTPException):ready(activation)


def test_valid_activation_does_not_open_another_recipe_or_forged_http_route(activation):
    register(activation)
    with pytest.raises(HTTPException):ready(activation,recipe_digest='0'*64)
    env=activation['env']
    response=env['client'].post('/v1/model-lab/curriculum/campaigns/'+activation['id']+'/native-activation',headers=env['headers']('operator'),json=signed(activation['key'],activation['claims']))
    assert response.status_code==404
