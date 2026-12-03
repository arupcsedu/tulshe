"""Own-PostgreSQL API mechanics with synthetic HTTP, not native authority.
Run only through a root-owned disposable database environment before imports.
"""
import os
import asyncio
from copy import deepcopy
import json
from types import SimpleNamespace
import pytest
from psycopg.conninfo import conninfo_to_dict
_candidate_dsn=os.getenv('TULSHE_VERIFY_DATABASE_URL') or os.getenv('DATABASE_URL')
if not _candidate_dsn:pytest.skip('Explicit disposable PostgreSQL required',allow_module_level=True)
if any(os.getenv(k)for k in ('PGHOSTADDR','PGOPTIONS','PGSERVICE','PGSERVICEFILE')):raise RuntimeError('Alternate libpq routing is forbidden in these owned tests')
_info=conninfo_to_dict(_candidate_dsn)
_ALLOWED_DSN_KEYS={'host','port','dbname','user','password','connect_timeout','application_name','sslmode'}
if set(_info)-_ALLOWED_DSN_KEYS:raise RuntimeError('Unreviewed routing fields are forbidden in the owned test DSN')
if not(_info.get('host')in('127.0.0.1','localhost')and _info.get('port')not in(None,'55432')and _info.get('dbname')==_info.get('user')=='cpu_qa'):
    raise RuntimeError('These tests must not connect to the main/default database')
import httpx
from . import config
_actual=conninfo_to_dict(config.DATABASE_URL)
if set(_actual)-_ALLOWED_DSN_KEYS:raise RuntimeError('Imported API DSN contains unreviewed routing fields')
if any(_actual.get(k)!=_info.get(k)for k in ('host','port','dbname','user')):raise RuntimeError('Imported API config must match the explicit owned database')
from . import capacity,jobs,safety,worker
ORIGINAL_SCAN=safety.scan
from .db import transaction,uid
from .test_publication_safety import actor
from services.workers import sglang64k_text as sg,text_registry
from services.workers.test_sglang64k_text import qualified_fixture

@pytest.fixture
def studio(actor, tmp_path, monkeypatch):
    client, login, workspace = actor
    seen = SimpleNamespace(cfg=qualified_fixture(), requests=[], engine=[], count=19,
                           hook=None, health=True, json_answer={'answer':'Original synthetic SG answer.'},
                           plain_answer='Original synthetic SG answer.', finish='stop')
    monkeypatch.setenv('TULSHE_SAFETY_POLICY_VERSION', 'synthetic-policy')
    monkeypatch.setenv('TULSHE_SAFETY_SCANNER_RELEASE', 'synthetic-scanner')
    monkeypatch.setenv(sg.ENABLE_FLAG, '1')
    monkeypatch.setenv('TULSHE_RESEARCH_MODEL_ENABLED', '0')
    monkeypatch.setenv('TULSHE_TEXT_ATTEMPT_DB', str(tmp_path/'sg-attempts.sqlite'))
    monkeypatch.setattr(text_registry, 'status', lambda: {})
    monkeypatch.setattr(text_registry, 'dedicated_capabilities', lambda *_a: [])
    def configuration(profile='interactive'):
        if profile == sg.RUNTIME_PROFILE:return deepcopy(seen.cfg)
        # A ready-looking interactive decoy must never receive SG dispatch.
        return {**deepcopy(seen.cfg), 'engine':'vllm','base_url':'http://127.0.0.1:18999',
                'tokenizer_base_url':'http://127.0.0.1:18998','model_id':'decoy-interactive'}
    monkeypatch.setattr(text_registry, 'configuration', configuration)
    monkeypatch.setattr(text_registry, 'token', lambda profile='interactive':
        'synthetic-sg-service-token-'*3 if profile == sg.RUNTIME_PROFILE else 'synthetic-interactive-decoy-'*3)
    monkeypatch.setattr(safety, 'scan', lambda *_a, **_k:
        safety.Decision('allow','allowed','synthetic-policy','synthetic-scanner',True))
    original_sync = httpx.Client
    original_async = httpx.AsyncClient
    def private(request):
        assert request.url.port in {18003,18004}, 'Unexpected transport or interactive fallback'
        assert request.headers['authorization'] == 'Bearer '+'synthetic-sg-service-token-'*3
        path = request.url.path
        body = json.loads(request.content) if request.content else None
        seen.requests.append((path, body))
        if path == '/health':return httpx.Response(200 if seen.health else 503)
        if path == '/v1/models':return httpx.Response(200,json={'data':[{'id':seen.cfg['model_id']}]})
        assert request.url.port == 18004 and path in {'/tokenize','/tokenize/fixed-json'}
        assert path=='/tokenize'
        assert body['model'] == seen.cfg['model_id'] and len(body['messages']) == 1
        result={'tokens':list(range(seen.count)),'count':seen.count,'max_model_len':seen.cfg['context_window']}
        if seen.hook:seen.hook('tokenizer')
        return httpx.Response(200,json=result)
    def engine(request):
        assert request.url.port == 18003 and request.url.path == '/v1/chat/completions'
        assert request.headers['authorization'] == 'Bearer '+'synthetic-sg-service-token-'*3
        body=json.loads(request.content);seen.engine.append(body)
        assert 'response_format'not in body and 'tools'not in body
        text=seen.plain_answer
        rows=[{'choices':[{'delta':{'content':text},'finish_reason':None}]},
              {'choices':[{'delta':{},'finish_reason':seen.finish}]},
              {'choices':[],'usage':{'prompt_tokens':seen.count,'completion_tokens':5,'total_tokens':seen.count+5}}]
        class Stream(httpx.AsyncByteStream):
            async def __aiter__(self):
                for index,row in enumerate(rows):
                    if seen.hook:seen.hook('stream'+str(index))
                    yield ('data: '+json.dumps(row)+'\n\n').encode()
                    await asyncio.sleep(0)
                if seen.hook:seen.hook('done')
                yield b'data: [DONE]\n\n'
            async def aclose(self):pass
        return httpx.Response(200,stream=Stream(),headers={'content-type':'text/event-stream'})
    monkeypatch.setattr(httpx,'Client',lambda **kwargs: original_sync(
        **{**kwargs,'transport':kwargs.get('transport') or httpx.MockTransport(private)}))
    monkeypatch.setattr(httpx,'AsyncClient',lambda **kwargs: original_async(
        **kwargs,transport=httpx.MockTransport(engine)))
    project=client.post('/v1/projects',json={'name':'Synthetic public BF16 64K'}).json()
    def quote(parameters=None, prompt='Public fixture'):
        return client.post('/v1/quotes',json={'project_id':project['id'],
            'capability_id':sg.CAPABILITY_ID,'input':{'prompt':prompt},
            'parameters':{'max_output_tokens':32} if parameters is None else parameters})
    def admit(quoted,key=None):
        return client.post('/v1/jobs',json={'quote_id':quoted['id']},
            headers={'Idempotency-Key':key or uid('sg_key')})
    seen.client=client;seen.login=login;seen.workspace=workspace;seen.quote=quote;seen.admit=admit
    return seen


def submit(studio,prompt='Controlled synthetic long input',maximum=2048):
    response=studio.quote({'max_output_tokens':maximum},prompt);assert response.status_code==201,response.text
    quote=response.json();response=studio.admit(quote);assert response.status_code==202,response.text
    return quote,response.json()


def test_long_wire_reaches_exact_tokenization_and_one_worker_attempt(studio):
    studio.count=63486
    quote,job=submit(studio,prompt='a '*63400)
    assert len(quote['input']['prompt'])>32000
    assert quote['limits']==sg.LIMITS and quote['text_profile_sha256']
    claimed=worker.claim(job_id=job['id']);assert claimed is not None
    worker.execute(claimed)
    current=studio.client.get('/v1/jobs/'+job['id']).json()
    assert current['state']=='completed'and current['charged_credits']==20 and current['released_credits']==0
    assert current['result']['usage']['input_tokens']==63486 and current['result']['usage']['authoritative']is True
    assert current['result']['provenance']['environment_profile']==sg.ENVIRONMENT
    assert len(studio.engine)==1 and studio.engine[0]['max_tokens']==2048
    with transaction()as conn:
        row=conn.execute('SELECT * FROM job_capacity WHERE job_id=%s',(job['id'],)).fetchone()
        assert row['pool_id']=='gpu-research64k'and row['context_tokens']==65536 and row['released_at']
        lease=conn.execute('SELECT physical_device,closed_at FROM execution_leases WHERE job_id=%s',(job['id'],)).fetchone()
        assert lease['physical_device']==0 and lease['closed_at']
        assert conn.execute('SELECT count(*) n FROM inference_attempts WHERE job_id=%s',(job['id'],)).fetchone()['n']==1
        assert conn.execute('SELECT count(*) n FROM journals WHERE operation_id=%s',('settle:'+job['id'],)).fetchone()['n']==1


def test_one_token_overflow_has_no_hold_job_or_engine_request(studio):
    studio.count=63487
    response=studio.quote({'max_output_tokens':2048},'a '*63400)
    assert response.status_code==422 and response.json()['error']['details']['reason_code']=='TOKEN_LIMIT'
    assert not studio.engine
    with transaction()as conn:
        assert conn.execute('SELECT count(*) n FROM jobs WHERE workspace_id=%s',(studio.workspace,)).fetchone()['n']==0
        assert conn.execute('SELECT sum(held) n FROM credit_lots WHERE workspace_id=%s',(studio.workspace,)).fetchone()['n']==0


@pytest.mark.parametrize('capability',['auto','unknown','text-qwen38-27b','text-qwen38-27b-64k-fp8','text-qwen38-27b-64k-bf16-retired'])
def test_old_and_unknown_routes_reject_large_body_before_quote_or_admission(studio,capability):
    project=studio.client.post('/v1/projects',json={'name':'Legacy bound'}).json()
    before=len(studio.requests)
    response=studio.client.post('/v1/quotes',json={'project_id':project['id'],'capability_id':capability,'input':{'prompt':'x'*32001}})
    assert response.status_code==422 and response.json()['error']['code']=='input_limit_exceeded'
    assert len(studio.requests)==before
    assert not studio.engine
    with transaction()as conn:assert conn.execute('SELECT count(*) n FROM quotes WHERE project_id=%s',(project['id'],)).fetchone()['n']==0


def test_withdrawn_authority_does_not_break_accounting_or_queued_cancellation(studio,monkeypatch):
    quote,job=submit(studio)
    monkeypatch.setenv(sg.ENABLE_FLAG,'0')
    # Reporting/reservation math must use accepted terms without a live config.
    with transaction()as conn:
        row=jobs.internal_job(conn,studio.workspace,job['id'])
        assert capacity.requirements(row['payload'])['context_tokens']==65536
    response=studio.client.post('/v1/jobs/'+job['id']+'/cancel');assert response.status_code==200,response.text
    current=response.json();assert current['state']=='cancelled'and current['charged_credits']==0 and current['released_credits']==20
    assert not studio.engine
    with transaction()as conn:
        assert conn.execute('SELECT released_at FROM job_capacity WHERE job_id=%s',(job['id'],)).fetchone()['released_at']
        assert conn.execute('SELECT sum(held) n FROM credit_lots WHERE workspace_id=%s',(studio.workspace,)).fetchone()['n']==0


def test_export_quote_keeps_real_export_project_marker(actor,monkeypatch):
    monkeypatch.setenv('TULSHE_SAFETY_POLICY_VERSION','synthetic-export-policy')
    monkeypatch.setenv('TULSHE_SAFETY_SCANNER_RELEASE','synthetic-export-scanner')
    monkeypatch.setattr(safety,'scan',lambda *_a,**_k:
        safety.Decision('allow','allowed','synthetic-export-policy','synthetic-export-scanner',True))
    client,_login,_workspace=actor
    project=client.post('/v1/projects',json={'name':'Existing frozen report export'}).json()
    response=client.post('/v1/quotes',json={'project_id':project['id'],'capability_id':'research-brief','input':{'prompt':'Explain the frozen evidence'}})
    assert response.status_code==201,response.text
    response=client.post('/v1/jobs',json={'quote_id':response.json()['id']},headers={'Idempotency-Key':uid('export_test')})
    assert response.status_code==202,response.text
    ident=response.json()['id'];claimed=worker.claim(job_id=ident);assert claimed is not None;worker.execute(claimed)
    report=client.get('/v1/jobs/'+ident).json();assert report['state']in('completed','partial')and report['result']['report']
    response=client.post('/v1/projects/'+project['id']+'/exports/quote',json={'format':'md','report_job_id':ident})
    assert response.status_code==201,response.text
    assert response.json()['input']['prompt']=='Export project'and response.json()['max_credits']==5


def test_plain64k_does_not_inherit_unqualified_json_or_calculator(studio):
    for parameter,value in [('output_preset','answer-json-v1'),('tool_preset','calculator-v1')]:
        response=studio.quote({'max_output_tokens':32,parameter:value})
        assert response.status_code==422,response.text
    assert not studio.engine


def test_required_moderation_byte_limit_is_not_silently_expanded(studio,tmp_path,monkeypatch):
    token=tmp_path/'scan.token';token.write_text('synthetic-scan-token-'*4);token.chmod(0o600)
    for key,value in {'TULSHE_SAFETY_MODE':'required','TULSHE_SAFETY_SCANNER_RELEASE':'synthetic-scanner',
        'TULSHE_SAFETY_POLICY_VERSION':'synthetic-policy','TULSHE_SAFETY_TOKEN_FILE':str(token),
        'TULSHE_SAFETY_URL':'http://127.0.0.1:18009'}.items():monkeypatch.setenv(key,value)
    decision=ORIGINAL_SCAN('a'*64,workspace_id=studio.workspace,phase='input',text='x'*128001,
        _transport=httpx.MockTransport(lambda _:pytest.fail('Oversized required scan must not send HTTP')))
    assert decision.status!='allow'and not decision.qualified
