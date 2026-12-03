"""Owned PostgreSQL cache-publication mechanics; synthetic result and authorizer.

No model or scanner qualification is supplied. Actual GPU/native coverage must be
captured separately. The DSN guard executes before importing application code.
"""
import os
from copy import deepcopy
from types import SimpleNamespace
import pytest
from psycopg.conninfo import conninfo_to_dict

_candidate_dsn=os.getenv('TULSHE_VERIFY_DATABASE_URL') or os.getenv('DATABASE_URL')
if not _candidate_dsn:pytest.skip('Explicit disposable PostgreSQL required',allow_module_level=True)
if any(os.getenv(k)for k in ('PGHOSTADDR','PGOPTIONS','PGSERVICE','PGSERVICEFILE')):
    raise RuntimeError('Alternate libpq routing is forbidden in owned cache tests')
_ALLOWED_DSN_KEYS={'host','port','dbname','user','password','connect_timeout','application_name','sslmode'}
_info=conninfo_to_dict(_candidate_dsn)
if set(_info)-_ALLOWED_DSN_KEYS or not(_info.get('host')in('127.0.0.1','localhost')and _info.get('port')not in(None,'55432')and _info.get('dbname')==_info.get('user')=='cpu_qa'):
    raise RuntimeError('Owned cache tests must not connect to the main/default database')

from . import config
_actual=conninfo_to_dict(config.DATABASE_URL)
if set(_actual)-_ALLOWED_DSN_KEYS or any(_actual.get(k)!=_info.get(k)for k in('host','port','dbname','user')):
    raise RuntimeError('Imported application DSN must match the explicit owned database')
from . import billing,jobs,safety,worker
from .db import transaction,uid
from .test_publication_safety import actor
from services.workers import text_preflight,text_registry
from services.workers.text_adapter import TextAdapterError

TEXT='Original synthetic cached text retained for independent review.'
RESULT={'text':TEXT,'usage':{'input_tokens':11,'output_tokens':8,'cached_tokens':0,'authoritative':True},
        'finish_reason':'stop','provenance':{'synthetic':True,'environment_profile':'gpu-dedicated-cache'}}

@pytest.fixture
def cache_studio(actor,monkeypatch):
    client,login,workspace=actor
    state=SimpleNamespace(available=True,code='CACHE_CELL_UNAVAILABLE',lookups=[],scans=[],output_status='review',scan_hook=None,native_calls=[])
    for feature in ('TEXT','MEDIA','IMAGE','MUSIC','VIDEO','EFFECTS','SGLANG_TEXT','SGLANG_TEXT_64K_BF16','RESEARCH','RESEARCH_MODEL','RESEARCH_WEB','RESEARCH_FROZEN_REASONING','RESEARCH_WEB_REASONING','PROVIDER','PRETRAINED','PRIVATE_ADAPTER_FIXTURE','CALCULATOR','CALCULATOR_FIXTURE','FIXED_JSON_FIXTURE'):
        monkeypatch.setenv('TULSHE_'+feature+'_ENABLED','0')
    monkeypatch.setenv('TULSHE_SAFETY_MODE','required')
    monkeypatch.setenv('TULSHE_SAFETY_POLICY_VERSION','synthetic-cache-policy')
    monkeypatch.setenv('TULSHE_SAFETY_SCANNER_RELEASE','synthetic-cache-scanner')
    cap={'id':'text-dedicated-cache','name':'Synthetic dedicated cache','label':'Synthetic dedicated cache',
         'mode':'text','model_id':'Qwen/Qwen3.5-9B','route':'native-dedicated-text',
         'release_id':'synthetic-dedicated-cache-release','price_credits':20,'readiness':'dev_ready',
         'qualified':False,'cache_qualified':True,'available':True,'auto_eligible':False,
         'environment_profile':'gpu-dedicated-cache','languages':['en'],'inputs':['text'],'outputs':['text'],
         'external':False,'paid_only':False,'retention_days':7,'provider':None,'provider_details':{},
         'limits':{'max_input_tokens':1792,'max_output_tokens':128},
         'parameters':{'max_output_tokens':{'type':'integer','minimum':1,'maximum':128,'default':8}},
         'checkpoint_digest':'a'*64,'runtime_image_digest':'sha256:'+'b'*64,
         'tokenizer_digest':'c'*64,'template_digest':'d'*64,'upstream_revision':'e'*40,
         'cache_profile_id':'synthetic-cache-profile','cache_profile_digest':'f'*64,
         'deployment_cell_id':'cache-synthetic-publication'}
    monkeypatch.setattr(text_registry,'status',lambda:{})
    monkeypatch.setattr(text_registry,'dedicated_capabilities',lambda _days,ws:[deepcopy(cap)]if ws==workspace and state.available else[])
    def resolve(ws,profile,*,cache_profile_digest=None,deployment_cell_id=None):
        state.lookups.append((ws,profile,cache_profile_digest,deployment_cell_id))
        assert (ws,profile,cache_profile_digest,deployment_cell_id)==(workspace,cap['cache_profile_id'],cap['cache_profile_digest'],cap['deployment_cell_id'])
        if not state.available:raise TextAdapterError(state.code,'Synthetic expired or retired cache authority')
        return {'fixture_only':True}
    monkeypatch.setattr(text_registry,'dedicated_configuration',resolve)
    monkeypatch.setattr(text_preflight,'input_tokens',lambda *_a,**_k:11)
    def scan(*_a,phase,**_k):
        state.scans.append(phase)
        if phase=='output'and state.scan_hook:state.scan_hook()
        status='allow'if phase=='input'else state.output_status
        return safety.Decision(status,'allowed'if status=='allow'else'manual_review','synthetic-cache-policy','synthetic-cache-scanner',True)
    monkeypatch.setattr(safety,'scan',scan)
    def forbidden_generate(*_a,**_k):
        state.native_calls.append(True)
        raise AssertionError('Publication/recovery must never invoke another generation')
    from services.workers import text_client
    monkeypatch.setattr(text_client,'generate_text',forbidden_generate)
    project=client.post('/v1/projects',json={'name':'Synthetic cache publication recovery'}).json()
    quoted=client.post('/v1/quotes',json={'project_id':project['id'],'capability_id':cap['id'],
        'input':{'prompt':'Original controlled cache publication fixture.'},'parameters':{'max_output_tokens':8}})
    assert quoted.status_code==201,quoted.text
    admitted=client.post('/v1/jobs',json={'quote_id':quoted.json()['id']},headers={'Idempotency-Key':uid('cache-recovery-key')})
    assert admitted.status_code==202,admitted.text
    job=worker.claim(job_id=admitted.json()['id']);assert job is not None
    job['_hold_text']=True
    state.client=client;state.workspace=workspace;state.job=job
    return state


def finish(studio):
    with transaction()as conn:worker._finish(conn,studio.job,deepcopy(RESULT))


def snapshot(studio):return studio.client.get('/v1/jobs/'+studio.job['id']).json()


def approve(studio,case):
    return studio.client.post('/internal/operations/safety/'+case+'/resolve',json={
        'decision':'allow','reason':'Independent synthetic review of exactly the held cached bytes.',
        'evidence_id':'synthetic-cache-recovery-review'})


def held(studio):
    finish(studio);current=snapshot(studio)
    assert current['state']=='validating'and current['charge_state']=='reserved'
    assert current['output_text']==''and current['result']is None
    case=current['error']['details']['case_id']
    with transaction()as conn:
        lease=conn.execute('SELECT closed_at FROM execution_leases WHERE job_id=%s',(studio.job['id'],)).fetchone()
        assert lease and lease['closed_at']is not None
        assert conn.execute('SELECT done FROM outbox WHERE job_id=%s',(studio.job['id'],)).fetchone()['done']is True
        assert conn.execute('SELECT count(*) n FROM quarantined_results WHERE job_id=%s',(studio.job['id'],)).fetchone()['n']==1
    return case


def assert_refunded(studio,*,state='failed',code='text_profile_withdrawn'):
    current=snapshot(studio)
    assert current['state']==state and current['charged_credits']==0 and current['released_credits']==20
    assert current['output_text']==''and current['result']is None
    if code is not None:assert current['error']['code']==code
    with transaction()as conn:
        assert conn.execute('SELECT count(*) n FROM journals WHERE operation_id=%s',('settle:'+studio.job['id'],)).fetchone()['n']==1
        assert conn.execute('SELECT count(*) n FROM quarantined_results WHERE job_id=%s',(studio.job['id'],)).fetchone()['n']==0
        assert not conn.execute("SELECT 1 FROM job_events WHERE job_id=%s AND type IN ('token','result')",(studio.job['id'],)).fetchone()
        assert not conn.execute('SELECT 1 FROM execution_leases WHERE job_id=%s AND closed_at IS NULL',(studio.job['id'],)).fetchone()
        assert not conn.execute('SELECT 1 FROM job_capacity WHERE job_id=%s AND released_at IS NULL',(studio.job['id'],)).fetchone()
    assert not studio.native_calls


def test_required_safety_approval_reuses_original_bytes_with_closed_execution_lease(cache_studio):
    studio=cache_studio;case=held(studio)
    with transaction()as conn:closed_before=conn.execute('SELECT closed_at FROM execution_leases WHERE job_id=%s',(studio.job['id'],)).fetchone()['closed_at']
    response=approve(studio,case);assert response.status_code==200,response.text
    assert approve(studio,case).status_code==200
    current=snapshot(studio)
    assert current['state']=='completed'and current['charged_credits']==20 and current['released_credits']==0
    assert current['output_text']==current['result']['text']==TEXT
    assert studio.scans==['input','input','output']and not studio.native_calls
    with transaction()as conn:
        assert conn.execute('SELECT count(*) n FROM journals WHERE operation_id=%s',('settle:'+studio.job['id'],)).fetchone()['n']==1
        leases=conn.execute('SELECT closed_at FROM execution_leases WHERE job_id=%s',(studio.job['id'],)).fetchall()
        assert len(leases)==1 and leases[0]['closed_at']==closed_before
        assert conn.execute('SELECT count(*) n FROM quarantined_results WHERE job_id=%s',(studio.job['id'],)).fetchone()['n']==0


@pytest.mark.parametrize('code',['CACHE_CELL_UNAVAILABLE','CACHE_PROFILE_MISMATCH','CACHE_EXPIRED_OR_UNQUALIFIED'])
def test_required_safety_held_cache_withdrawal_refunds_once_without_regeneration(cache_studio,code):
    studio=cache_studio;case=held(studio);studio.available=False;studio.code=code
    response=approve(studio,case);assert response.status_code==200,response.text
    assert approve(studio,case).status_code==200
    assert_refunded(studio)


def test_cache_retirement_during_output_scan_cannot_publish(cache_studio):
    studio=cache_studio;studio.output_status='allow'
    studio.scan_hook=lambda:setattr(studio,'available',False)
    finish(studio)
    assert studio.scans==['input','input','output']
    assert_refunded(studio)


def test_cache_withdrawal_after_billing_rolls_back_result_and_positive_charge(cache_studio,monkeypatch):
    studio=cache_studio;studio.output_status='allow';original=billing.settle;calls=[]
    def settle(conn,job,charged):
        calls.append(charged);original(conn,job,charged)
        if charged:studio.available=False
    monkeypatch.setattr(billing,'settle',settle)
    finish(studio)
    assert calls==[20,0]
    assert_refunded(studio)


def test_cancelled_held_cache_never_reopens_even_after_profile_retirement(cache_studio):
    studio=cache_studio;case=held(studio)
    response=studio.client.post('/v1/jobs/'+studio.job['id']+'/cancel');assert response.status_code==200,response.text
    studio.available=False
    response=approve(studio,case);assert response.status_code==410,response.text
    assert response.json()['error']['code']=='safety_case_expired'
    assert_refunded(studio,state='cancelled',code=None)


def test_cache_retired_before_finish_refunds_without_safety_or_publication(cache_studio):
    studio=cache_studio;studio.available=False
    finish(studio)
    assert studio.scans==['input','input']
    assert_refunded(studio)
