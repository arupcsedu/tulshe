"""PREPARED disposable owned066 tests: root alone executes this module.

Real PostgreSQL clocks/constraints/locks, application plan functions and local
test encryption remain. External typed metric/profile/protocol approval is an
explicit synthetic seam. Ephemeral issuer keys sign original test request
material; no person, real approval, model work or scientific record is created.
"""
import base64
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import timedelta
import hashlib
import json
from threading import Event
from types import SimpleNamespace

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding,PublicFormat
import psycopg
import pytest

from . import db,crypto,model_lab as lab,model_lab_perceived_plans as plans
from . import model_lab_campaign_evidence as evidence
from .test_operations import environment
from .test_model_lab_curriculum_owned import owned,owned_boundary,create
from ml.ltx_lab.spec import packed


@pytest.fixture
def world(owned,monkeypatch):
    result=create(owned);assert result.status_code==201,result.text
    with db.transaction()as conn:
        row=conn.execute('SELECT * FROM model_lab_campaigns WHERE id=%s',(result.json()['id'],)).fetchone()
        session=conn.execute("SELECT token_hash FROM sessions WHERE user_id='operator'").fetchone()['token_hash']
    selected={'schema_version':plans.ep.SELECTION,'primary_endpoint':plans.ep.PERCEIVED,
        'statistical_protocol_sha256':'b'*64}
    prompt='Original synthetic character crosses a plaza under an apparent left pan. No actual media.'
    pair={'campaign_id':row['id'],'workspace_id':row['workspace_id'],'head_epoch':row['head_epoch'],
        'prompt':prompt,'prompt_digest':hashlib.sha256(prompt.encode()).hexdigest(),'settings_digest':'e'*64,
        'parameters':{'duration_seconds':5,'resolution':'480p','aspect_ratio':'16:9','seed':42}}
    cfg={'production':pair,'dataset':{'digest':'a'*64},'campaign_pair':{'run_id':'synthetic-unexecuted-run'},
        'perceived_plan_required':True,'endpoint_protocol':selected}
    with db.transaction()as conn:
        parent=conn.execute('''INSERT INTO model_lab_experiments
            (id,workspace_id,owner_id,operator_id,session_hash,request_id,idempotency_key,request_hash,config,config_sha256,operation)
            VALUES ('synthetic-plan-parent','workspaceA','owner','operator',%s,'synthetic-plan-request','synthetic-plan-idempotency',
            %s,%s,%s,'production_evaluation')RETURNING *''',
            (session,db.digest(cfg),db.jsonb(cfg),db.digest(cfg))).fetchone()
    key=Ed25519PrivateKey.generate()
    public=base64.b64encode(key.public_key().public_bytes(Encoding.Raw,PublicFormat.Raw)).decode()
    issuer={'issuer_id':'owner','issuer_public_key':public,'dataset_digest':'a'*64,
        'runtime':{'synthetic':'owned-sql-only'},'statistical_protocol_sha256':'b'*64}
    certificate={'schema_version':plans.q.SCHEMA,'primary_endpoint':plans.ep.PERCEIVED,
        'statistical_protocol_sha256':'b'*64,'dataset_digest':'a'*64,
        'issuer_profile_sha256':'d'*64,'source_sha256':plans.q.source_digest(),
        'expires_at':(db.now()+timedelta(minutes=10)).isoformat(),
        'supported_input_shapes':['canonical_private_pair'],'supported_settings':['e'*64],
        'qualification':{'qualified':True,'scope':'perceived-camera-adherence','blockers':[]}}
    metric={'id':'synthetic-external-metric-seam','content':certificate,'content_sha256':db.digest(certificate)}
    proof_root=owned['tmp']/'synthetic-plan-proofs';proof_root.mkdir(mode=0o700)
    authority={'proof_root':str(proof_root)}
    # Only external method/profile approvals are substituted; SQL, membership,
    # source-byte hashes, real issuer signatures and original time guards stay.
    monkeypatch.setattr(plans.q,'issuer_profile',lambda *_:(deepcopy(issuer),'d'*64))
    monkeypatch.setattr(plans.q,'approved_protocols',lambda *_:({'synthetic':'not-a-real-study-approval'},{}))
    monkeypatch.setattr(evidence,'_authority',lambda:(deepcopy(authority),'f'*64))
    def typed(_conn,_row,reference,*,kinds):
        assert kinds=={'metric_qualification'}
        assert reference=={'evidence_id':metric['id'],'digest':metric['content_sha256']}
        return deepcopy(metric)
    monkeypatch.setattr(evidence,'_ref',typed)
    def proof(value):
        raw=packed(value);pin=hashlib.sha256(raw).hexdigest();path=proof_root/(pin+'.json')
        if not path.exists():
            with path.open('xb')as stream:stream.write(raw)
            path.chmod(0o600)
        else:assert path.read_bytes()==raw
        return pin
    phase={'id':'phase','start':0,'stop':120,'effects':['apparent_pan_left'],
        'reference_frame':'viewer_upright','subject_id':None}
    atom={'id':'hero','kind':'exists','subject':'id:hero','target':None,'value':None,'start':0,'stop':120}
    material={'schema_version':plans.SCHEMA+'-original-material','experiment_id':parent['id'],
        'experiment_config_sha256':parent['config_sha256'],'native_prompt':prompt,
        'request_plans':{v:{'schema_version':'ltx-perceived-camera-observation-v1-prompt-plan',
            'prompt_sha256':pair['prompt_digest'],'camera_plan':[deepcopy(phase)],'content_constraints':[deepcopy(atom)]}
            for v in ['baseline','candidate']}}
    binding=plans._binding(row,parent,metric,issuer,material);material_pin=proof(material)
    claims={**binding,'original_material_sha256':material_pin,'issued_at':db.now().isoformat(),
        'expires_at':(db.now()+timedelta(minutes=5)).isoformat()}
    envelope={'algorithm':'Ed25519','claims':claims,'signature':base64.b64encode(key.sign(packed(claims))).decode()}
    payload={'action_id':'synthetic-plan-action','experiment_id':parent['id'],'experiment_config_sha256':parent['config_sha256'],
        'metric_reference':{'evidence_id':metric['id'],'digest':metric['content_sha256']},
        'plan_approval_sha256':proof(envelope),'original_material_sha256':material_pin}
    return SimpleNamespace(env=owned,row=row,parent=parent,metric=metric,issuer=issuer,authority=authority,payload=payload,
        binding=binding,prompt=prompt,session=session,proof=proof,approval=envelope,
        record=lambda conn:plans.record(conn,row,payload,authority))


def test_owned_real_plan_record_uses_protected066_server_custody_without_any_work(world):
    f=world
    with db.transaction()as conn:result=f.record(conn)
    with db.transaction()as conn:
        stored=conn.execute('SELECT * FROM model_lab_metric_executions WHERE id=%s',(result['execution_id'],)).fetchone()
        assert stored['status']=='completed'and stored['intent_sha256']==db.digest(stored['intent'])
        assert stored['created_at']<=stored['finished_at'] and stored['receipt_sha256']==db.digest(stored['receipt'])
        assert plans.authenticate(conn,f.row,result['receipt'],f.metric,f.issuer,f.authority)==f.binding
        assert f.prompt not in json.dumps(stored['intent']) and f.prompt not in json.dumps(stored['receipt'])
        with pytest.raises(crypto.EncryptionError):crypto.open_json(stored['receipt'],context='foreign-plan-context')
        for table in ['jobs','model_lab_agent_calls','model_lab_native_actions','model_lab_scientific_records']:
            assert conn.execute('SELECT count(*) AS n FROM '+table).fetchone()['n']==0
        assert conn.execute('SELECT count(*) AS n FROM model_lab_metric_executions').fetchone()['n']==1
    from infra.key_lifecycle import ENCRYPTED_DB_FIELDS
    assert ('model_lab_metric_executions','receipt',None)in ENCRYPTED_DB_FIELDS
    assert result['qualified']is False and result['native_operations_started']==0


@pytest.mark.parametrize('mutation',[
    "UPDATE model_lab_metric_executions SET created_at=now()-interval '1 year'",
    "UPDATE model_lab_metric_executions SET intent='{}'::jsonb",
    "UPDATE model_lab_metric_executions SET receipt='{}'::jsonb",
    "UPDATE model_lab_metric_executions SET status='started',finished_at=NULL",
    "DELETE FROM model_lab_metric_executions"])
def test_owned_completed_plan_cannot_rewrite_original_clock_scope_receipt_or_restart(world,mutation):
    with db.transaction()as conn:world.record(conn)
    with pytest.raises(psycopg.errors.RaiseException,match='immutable'):
        with db.transaction()as conn:conn.execute(mutation)


def test_owned_different_action_cannot_replace_same_parent_original_custody(world):
    with db.transaction()as conn:world.record(conn)
    world.payload['action_id']='synthetic-different-action-alias'
    with pytest.raises(psycopg.errors.UniqueViolation):
        with db.transaction()as conn:world.record(conn)
    with db.transaction()as conn:
        assert conn.execute('SELECT count(*) AS n FROM model_lab_metric_executions').fetchone()['n']==1
        assert conn.execute('SELECT count(*) AS n FROM jobs').fetchone()['n']==0


@pytest.mark.parametrize('prior',['agent_intent','native_intent'])
def test_owned_any_prior_agent_or_native_intent_rejects_retrospective_plan_admission(world,prior):
    f=world
    with db.transaction()as conn:
        if prior=='agent_intent':
            conn.execute('''INSERT INTO model_lab_agent_calls(id,experiment_id,slot,role,round,body_hash)
                VALUES ('synthetic-prior-agent',%s,'prior','master',0,%s)''',(f.parent['id'],'1'*64))
        else:
            conn.execute('''INSERT INTO model_lab_native_actions(action_id,experiment_id,attempt_id,workspace_id,device,lease_token)
                VALUES ('synthetic-prior-native',%s,'synthetic-no-native-execution','workspaceA',0,'synthetic-no-worker-lease')''',(f.parent['id'],))
    with pytest.raises(ValueError,match='ZERO_PRIOR_AGENT_OR_NATIVE_WORK'):
        with db.transaction()as conn:f.record(conn)
    with db.transaction()as conn:
        assert conn.execute('SELECT count(*) AS n FROM model_lab_metric_executions').fetchone()['n']==0
        assert conn.execute('SELECT count(*) AS n FROM jobs').fetchone()['n']==0


def test_owned_caller_timestamp_cannot_replace_the_actual_prework_server_boundary(world):
    f=world
    with db.transaction()as conn:result=f.record(conn)
    with db.transaction()as conn:
        stored=conn.execute('SELECT * FROM model_lab_metric_executions WHERE id=%s',(result['execution_id'],)).fetchone()
        with pytest.raises(ValueError,match='ORIGINAL_SERVER_CUSTODY_BEFORE_WORK'):
            plans.authenticate(conn,f.row,result['receipt'],f.metric,f.issuer,f.authority,first_job_at=stored['created_at']-timedelta(seconds=1))


def test_owned_workspace_lock_precedes_profile_proof_reads_or_new_custody(world,monkeypatch):
    f=world;entered=Event();finished=Event();checkpoint=Event()
    class SyntheticStop(Exception):pass
    def stop(*_):checkpoint.set();raise SyntheticStop('owned SQL pre-proof boundary only')
    monkeypatch.setattr(plans,'_metric',stop)
    def contender():
        entered.set()
        try:
            with db.transaction()as conn:f.record(conn)
        except SyntheticStop:return 'stopped-before-proof'
        finally:finished.set()
    with ThreadPoolExecutor(max_workers=1)as pool:
        with db.transaction()as conn:
            conn.execute("SELECT id FROM workspaces WHERE id='workspaceA' FOR UPDATE")
            future=pool.submit(contender);assert entered.wait(2)
            assert not finished.wait(.1) and not checkpoint.is_set()
        assert future.result(timeout=5)=='stopped-before-proof'
    with db.transaction()as conn:assert conn.execute('SELECT count(*) AS n FROM model_lab_metric_executions').fetchone()['n']==0


def queue_seams(f,monkeypatch,*,approved=False):
    assert hasattr(lab,'PLAN_CLAIM_READY'),'Root preclaim gate must be integrated before owned execution'
    observed=[]
    monkeypatch.setattr(lab,'authority',lambda _conn,row,**_kw:row)  # Unrelated model/runtime delegation seam.
    def gate(conn,parent):
        assert parent['id']==f.parent['id']
        observed.append((parent['status'],parent['attempt']))
        stored=conn.execute("SELECT * FROM model_lab_metric_executions WHERE intent->>'experiment_id'=%s",(parent['id'],)).fetchone()
        assert stored is not None
        return plans.authenticate(conn,f.row,stored['receipt'],f.metric,f.issuer,f.authority)
    # Preserve real claim SQL/locks/coarse eligibility; replace only its typed
    # full scientific-matrix/profile lookup with the same actual custody proof.
    monkeypatch.setattr(plans,'require_before_work',gate)
    if approved:
        with db.transaction()as conn:f.record(conn)
    return observed


def test_owned_waiting_plan_keeps_attempt_zero_and_does_not_starve_unrelated_work(world,monkeypatch):
    f=world;observed=queue_seams(f,monkeypatch)
    cfg={'synthetic':'ordinary unrelated pending experiment'}
    with db.transaction()as conn:
        conn.execute('''INSERT INTO model_lab_experiments
            (id,workspace_id,owner_id,operator_id,session_hash,request_id,idempotency_key,request_hash,config,config_sha256,operation)
            VALUES ('synthetic-ordinary-parent','workspaceA','owner','operator',%s,'ordinary-request','ordinary-idempotency',
            %s,%s,%s,'train_evaluate')''',(f.session,db.digest(cfg),db.jsonb(cfg),db.digest(cfg)))
    claimed=lab.claim('synthetic-queue-worker')
    assert claimed['id']=='synthetic-ordinary-parent'and claimed['attempt']==1
    with db.transaction()as conn:
        waiting=conn.execute('SELECT * FROM model_lab_experiments WHERE id=%s',(f.parent['id'],)).fetchone()
        assert waiting['status']=='queued'and waiting['attempt']==0 and waiting['lease_token']is None
        assert conn.execute('SELECT count(*) AS n FROM jobs').fetchone()['n']==0
    assert observed==[]


def test_owned_valid_plan_guard_runs_under_original_queued_attempt_zero_before_claim(world,monkeypatch):
    observed=queue_seams(world,monkeypatch,approved=True)
    claimed=lab.claim('synthetic-approved-worker')
    assert observed==[('queued',0)]and claimed['id']==world.parent['id']and claimed['attempt']==1
    with db.transaction()as conn:assert conn.execute('SELECT count(*) AS n FROM jobs').fetchone()['n']==0


def test_owned_cancel_of_unapproved_pending_original_bypasses_new_work_gate(world,monkeypatch):
    observed=queue_seams(world,monkeypatch)
    with db.transaction()as conn:conn.execute('UPDATE model_lab_experiments SET cancel_requested=true WHERE id=%s',(world.parent['id'],))
    claimed=lab.claim('synthetic-cancel-worker')
    assert claimed['id']==world.parent['id']and claimed['status']=='cancel_requested'and observed==[]
    with db.transaction()as conn:assert conn.execute('SELECT count(*) AS n FROM jobs').fetchone()['n']==0


def test_owned_revoked_completed_receipt_blocks_before_attempt_or_compute(world,monkeypatch):
    observed=queue_seams(world,monkeypatch,approved=True)
    with db.transaction()as conn:conn.execute("DELETE FROM memberships WHERE workspace_id='workspaceA' AND user_id='owner'")
    assert lab.claim('synthetic-revoked-worker')is None
    with db.transaction()as conn:
        row=conn.execute('SELECT * FROM model_lab_experiments WHERE id=%s',(world.parent['id'],)).fetchone()
        assert row['status']=='blocked'and row['attempt']==0 and row['error_code']=='model_lab_prospective_plan_invalid'
        assert conn.execute('SELECT count(*) AS n FROM jobs').fetchone()['n']==0
        assert conn.execute('SELECT count(*) AS n FROM model_lab_native_actions').fetchone()['n']==0
    assert observed==[('queued',0)]
