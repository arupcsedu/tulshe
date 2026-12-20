"""PREPARED owned065 SQL controls: root alone may execute this module.

Use tests.verification.owned_postgres with its fresh nonce-owned database. Native
source/adapter/case approval is an explicitly synthetic metadata seam. Actual
campaign/head/staff/session, transaction visibility, credit checks, local test
crypto, SQL constraints and in-process required HTTP scanner parsing remain.
No real provider, adapter/media read, GPU, review or scientific record is used.
"""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import timedelta
import hashlib
import json
from types import SimpleNamespace

import httpx
import psycopg
import pytest
from fastapi import HTTPException

from . import billing, crypto, db, model_lab_critical_bootstrap as critical, model_lab_scanner_bootstrap as approved, safety
from .test_operations import environment
from .test_model_lab_curriculum_owned import owned, owned_boundary, create


@pytest.fixture
def world(owned,monkeypatch,request):
    env=owned;created=create(env);assert created.status_code==201,created.text
    with db.transaction()as conn:
        # Actual disposable wallet/journal path; never weaken affordability or
        # change a real account. Parameterization keeps the insufficient case.
        amount=getattr(request,'param',{}).get('funding_credits',critical.CREDITS)
        billing.grant(conn,'workspaceA','allowance',amount,'owned-critical-bootstrap-synthetic-sql-funding')
        campaign=conn.execute('SELECT * FROM model_lab_campaigns WHERE id=%s',(created.json()['id'],)).fetchone()
        session=conn.execute("SELECT token_hash FROM sessions WHERE user_id='operator'").fetchone()['token_hash']
    profile={'schema_version':critical.SCHEMA+'-profile','action_id':'synthetic-whole-critical','scope':{
        'workspace_id':'workspaceA','operator_id':'operator','campaign_id':campaign['id'],'head_epoch':campaign['head_epoch'],
        'campaign_config_sha256':campaign['config_sha256'],'dataset_digest':'a'*64,'budget_scope_digest':'b'*64,
        'source_pair_id':'synthetic-approved-retained-pair','candidate_digest':'c'*64},
        'approval':{k:'d'*64 if k!='case_id'else'synthetic-critical-case'for k in approved.APPROVAL_FIELDS},
        'session_hash':session,'source_sha256':critical.source_digest(),'scanner_binding':approved.scanner_binding(),
        'boot_sha256':critical.process_identity()['boot_sha256'],'expires_at':(db.now()+timedelta(hours=2)).isoformat(),
        'budgets':{'max_wall_seconds':3600,'max_credits':405,'max_storage_bytes':512*1024**2,
            'pair_storage_bytes':64*1024**2,'retention_days':1}}
    body={'project_id':'synthetic-engineering-project','capability_id':'video-ltx25','input':{
        'prompt':'Original synthetic studio geometry moves left. No scientific output evidence.','asset_ids':[]},
        'parameters':{'duration_seconds':5,'resolution':'480p','aspect_ratio':'16:9','seed':42},'consent':None}
    pair={'runtime':{'physical_device':0},'parameters':body['parameters'],'budgets':profile['budgets']}
    doc={'runtime':pair['runtime']}
    # Only external approved source/adapter inventory boundaries are synthetic.
    # Preserve the real original operator/head/session check in both phases.
    def preflight(conn,p):
        _,user=critical._operator(conn,p,admitting=True)
        return {'profile':deepcopy(p),'body':deepcopy(body),'source_pair':deepcopy(pair),
            'serving_authority_sha256':'e'*64,'license_sha256':'f'*64,
            'authorization_stepup_expires_at':user['stepup_expiry'].isoformat()}
    monkeypatch.setattr(critical,'preflight',preflight)
    monkeypatch.setattr(approved,'_approval',lambda _:deepcopy(body))
    monkeypatch.setattr(critical.serving,'_document',lambda:(deepcopy(doc),'e'*64,'f'*64))
    monkeypatch.setattr(critical.serving,'_registered_pair',lambda *a:None)
    path=env['tmp']/'synthetic-critical-profile.json';raw=json.dumps(profile).encode();path.write_bytes(raw);path.chmod(0o600)
    pin=hashlib.sha256(raw).hexdigest();calls=[];visibility=[];mode={'status':'allow','qualified':True}
    def handle(request):
        if request.method=='GET':return httpx.Response(200,json={'ready':True,'qualified':True,'policy_version':'policy-v1','scanner_release':'scanner-v1'})
        envelope=json.loads(request.read());calls.append(envelope['phase'])
        with db.transaction()as observer:
            actual=observer.execute('SELECT * FROM '+critical.SCAN_INTENTS+' WHERE case_id=%s AND phase=%s',
                (profile['action_id'],envelope['phase'])).fetchone()
            observer.execute("SELECT id FROM workspaces WHERE id='workspaceA'FOR UPDATE NOWAIT")
            visibility.append(bool(actual and actual['status']=='started'and actual['intent_sha256']==db.digest(actual['intent'])))
        return httpx.Response(200,json={'subject_digest':envelope['subject_digest'],'status':mode['status'],
            'reason_code':'allowed'if mode['status']=='allow'else'safety_block'if mode['status']=='block'else'scanner_unavailable',
            'qualified':mode['qualified'],'policy_version':'policy-v1','scanner_release':'scanner-v1'})
    transport=httpx.MockTransport(handle);real_ready=safety.readiness;real_scan=safety.scan
    monkeypatch.setattr(safety,'readiness',lambda:real_ready(_transport=transport))
    monkeypatch.setattr(safety,'scan',lambda *a,**k:real_scan(*a,**k,_transport=transport))
    return SimpleNamespace(env=env,profile=profile,path=path,pin=pin,calls=calls,visibility=visibility,mode=mode,
        admit=lambda:critical.admit(path,pin,request_id='synthetic-original-request'))


def read(world):
    with db.transaction()as conn:return conn.execute('SELECT * FROM '+critical.TABLE+' WHERE id=%s',(world.profile['action_id'],)).fetchone()


def test_owned_admission_is_private_committed_and_does_not_create_science_or_jobs(world):
    row=world.admit();assert row['status']=='pending'and world.calls==[]
    with db.transaction()as conn:
        public=critical.status(conn,'workspaceA','operator',collection_id=row['id'])
        assert public['scientific_training_admitted']is False and public['quality_qualified']is False
        assert 'session_hash'not in public and 'profile'not in public and 'lease_token'not in public
        for table in ['jobs','model_lab_experiments','model_lab_campaign_runs','model_lab_scientific_records',critical.SCAN_INTENTS]:
            assert conn.execute('SELECT count(*)n FROM '+table).fetchone()['n']==0
    actual=read(world);assert actual['config_sha256']==db.digest(actual['config'])
    assert crypto.open_json(actual['attestation'],context='critical-bootstrap:'+row['id'])['profile_sha256']==world.pin
    with pytest.raises(crypto.EncryptionError):crypto.open_json(actual['attestation'],context='critical-bootstrap:foreign')


@pytest.mark.parametrize('world',[{'funding_credits':critical.CREDITS-1}],indirect=True)
def test_owned_underfunded_wallet_cannot_admit_or_hold_the_whole_case(world):
    with db.transaction()as conn:
        before=billing.credits(conn,'workspaceA','creator')['available_credits']
        journals=conn.execute('SELECT count(*)n FROM journals').fetchone()['n']
    with pytest.raises(HTTPException)as error:world.admit()
    assert error.value.status_code==402 and error.value.detail['code']=='insufficient_credits'
    assert world.calls==[]
    with db.transaction()as conn:
        assert billing.credits(conn,'workspaceA','creator')['available_credits']==before==critical.CREDITS-1
        assert conn.execute('SELECT count(*)n FROM journals').fetchone()['n']==journals
        for table in[critical.TABLE,critical.SCAN_INTENTS,'model_lab_experiments','model_lab_tasks','jobs','quotes','reservations']:
            assert conn.execute('SELECT count(*)n FROM '+table).fetchone()['n']==0


def test_owned_concurrent_admit_and_claim_have_one_immutable_original(world):
    with ThreadPoolExecutor(max_workers=4)as pool:rows=list(pool.map(lambda _:world.admit(),range(4)))
    assert len({r['id']for r in rows})==1
    with ThreadPoolExecutor(max_workers=4)as pool:claims=list(pool.map(lambda n:critical.claim('synthetic-worker-'+str(n),rows[0]['id']),range(4)))
    assert sum(r is not None for r in claims)==1 and read(world)['status']=='claimed'
    original=next(r for r in claims if r is not None)
    assert critical.claim('synthetic-next-worker',original['id'])is None
    assert world.admit()['lease_token']==original['lease_token']


@pytest.mark.parametrize('state,qualified,expected',[('allow',True,'input_allowed'),('block',True,'input_blocked'),('review',False,'unknown')])
def test_owned_original_input_intent_is_visible_before_http_and_is_never_replayed(world,state,qualified,expected):
    row=world.admit();row=critical.claim('synthetic-worker',row['id']);world.mode.update(status=state,qualified=qualified)
    assert critical.scan_input(row)==expected and world.calls==['input']and world.visibility==[True]
    actual=read(world);assert actual['status']==expected and actual['experiment_id']is None
    with pytest.raises(ValueError):critical.scan_input(row)
    assert world.calls==['input']and critical.claim('synthetic-retry-worker',row['id'])is None
    with db.transaction()as conn:
        intent=conn.execute('SELECT * FROM '+critical.SCAN_INTENTS+' WHERE case_id=%s',(row['id'],)).fetchone()
        receipt=crypto.open_json(intent['receipt'],context='critical-scan:'+row['id']+':input')
        assert db.digest(receipt)==intent['receipt_sha256']and receipt['raw_return']['status']==state
        if state=='block':
            result=critical.status(conn,'workspaceA','operator',collection_id=row['id'])
            assert result['observed_coverage']=={'whole_case_budget_coverage':False,'generation_performed':False}


@pytest.mark.parametrize('mutation',[
    "UPDATE model_lab_critical_bootstrap_collections SET config='{}'::jsonb",
    "DELETE FROM model_lab_critical_bootstrap_collections",
    "UPDATE model_lab_critical_bootstrap_collections SET receipt_sha256=repeat('0',64)",
    "UPDATE model_lab_critical_bootstrap_scan_intents SET intent='{}'::jsonb",
    "DELETE FROM model_lab_critical_bootstrap_scan_intents",
    "UPDATE model_lab_critical_bootstrap_scan_intents SET receipt_sha256=repeat('0',64)"])
def test_owned_terminal_original_and_encrypted_scan_receipt_cannot_be_rewritten(world,mutation):
    row=world.admit();row=critical.claim('synthetic-worker',row['id']);world.mode['status']='block';critical.scan_input(row)
    before=read(world)
    with pytest.raises(psycopg.Error),db.transaction()as conn:conn.execute(mutation)
    assert read(world)==before


def test_owned_cancel_pending_is_terminal_and_creates_no_worker_or_scan(world):
    row=world.admit()
    with db.transaction()as conn:result=critical.cancel(conn,'workspaceA','operator',row['id'])
    assert result['status']=='failed'and result['cancel_requested']is True
    assert critical.claim('synthetic-worker',row['id'])is None and world.calls==[]
    with db.transaction()as conn:
        assert critical.cancel(conn,'workspaceA','operator',row['id'])==result
        with pytest.raises(ValueError):critical.status(conn,'workspaceB','other',collection_id=row['id'])


def test_owned_changed_authority_pending_original_becomes_terminal_without_starving_queue(world,monkeypatch):
    row=world.admit()
    # A source/head/approval revocation is an explicit injected metadata seam;
    # the actual terminal write and authenticated status remain real065 SQL.
    monkeypatch.setattr(critical,'current',lambda *a,**k:(_ for _ in()).throw(ValueError('synthetic revoked authority')))
    assert critical.claim('synthetic-worker',row['id'])is None
    actual=read(world);assert actual['status']=='unknown'and actual['error_code']=='UNSTARTED_AUTHORITY_CHANGED'
    assert critical.claim('synthetic-worker-next',row['id'])is None and world.calls==[]
    receipt=crypto.open_json(actual['receipt'],context='critical-bootstrap-result:'+row['id'])
    assert receipt['started']is False and receipt['whole_case_budget_coverage']is False


def test_owned_no_active_state_can_requeue_or_replace_original_claim(world):
    row=world.admit();row=critical.claim('synthetic-worker',row['id'])
    for query in["UPDATE model_lab_critical_bootstrap_collections SET status='pending'",
        "UPDATE model_lab_critical_bootstrap_collections SET worker_id='foreign'",
        "UPDATE model_lab_critical_bootstrap_collections SET lease_token='replacement'"]:
        with pytest.raises(psycopg.Error),db.transaction()as conn:conn.execute(query)
    assert read(world)['lease_token']==row['lease_token']
