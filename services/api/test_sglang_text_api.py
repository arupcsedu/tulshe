"""Public SG text over disposable PostgreSQL and injected private HTTP only.

Qualification facts are synthetic, confined to memory, and never deployment
records. The actual TextClient/tokenizer/parser path runs without model calls.
"""
import asyncio
from copy import deepcopy
import json
from types import SimpleNamespace

import httpx
import pytest

from . import catalog, capacity, config, jobs, safety, worker
from .db import digest, jsonb, transaction, uid
from .test_publication_safety import actor
from services.workers import fixed_json, sglang_text as sg, text_registry
from services.workers.test_sglang_text import qualified_fixture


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
        if profile == 'research':return deepcopy(seen.cfg)
        # A ready-looking interactive decoy must never receive SG dispatch.
        return {**deepcopy(seen.cfg), 'engine':'vllm','base_url':'http://127.0.0.1:18999',
                'tokenizer_base_url':'http://127.0.0.1:18998','model_id':'decoy-interactive'}
    monkeypatch.setattr(text_registry, 'configuration', configuration)
    monkeypatch.setattr(text_registry, 'token', lambda profile='interactive':
        'synthetic-sg-service-token-'*3 if profile == 'research' else 'synthetic-interactive-decoy-'*3)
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
        if path == '/tokenize/fixed-json':
            fixed_json.validate_tokenizer_request(body['request'], seen.cfg, body['output_profile'])
            assert body['request']['messages'] == fixed_json.messages(body['request']['messages'][1]['content'])
        else:
            assert body['model'] == seen.cfg['model_id'] and len(body['messages']) == 1
        result={'tokens':list(range(seen.count)),'count':seen.count,'max_model_len':seen.cfg['context_window']}
        if path == '/tokenize/fixed-json':result.update(
            request_sha256=fixed_json.digest(body['request']), output_profile=body['output_profile'])
        if seen.hook:seen.hook('tokenizer')
        return httpx.Response(200,json=result)
    def engine(request):
        assert request.url.port == 18003 and request.url.path == '/v1/chat/completions'
        assert request.headers['authorization'] == 'Bearer '+'synthetic-sg-service-token-'*3
        body=json.loads(request.content);seen.engine.append(body)
        json_mode='response_format' in body
        text=json.dumps(seen.json_answer,ensure_ascii=False,separators=(',',':')) if json_mode else seen.plain_answer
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
    project=client.post('/v1/projects',json={'name':'Synthetic public SGLang'}).json()
    def quote(parameters=None, prompt='Public fixture'):
        return client.post('/v1/quotes',json={'project_id':project['id'],
            'capability_id':sg.CAPABILITY_ID,'input':{'prompt':prompt},
            'parameters':{'max_output_tokens':32} if parameters is None else parameters})
    def admit(quoted,key=None):
        return client.post('/v1/jobs',json={'quote_id':quoted['id']},
            headers={'Idempotency-Key':key or uid('sg_key')})
    seen.client=client;seen.login=login;seen.workspace=workspace;seen.quote=quote;seen.admit=admit
    return seen


def accepted(studio, *, json_mode=False):
    parameters={'max_output_tokens':32,**({'output_preset':fixed_json.PRESET_ID} if json_mode else {})}
    response=studio.quote(parameters);assert response.status_code == 201,response.text
    quoted=response.json();response=studio.admit(quoted);assert response.status_code == 202,response.text
    job=response.json();claimed=worker.claim(job_id=job['id']);assert claimed is not None
    return quoted,job,claimed


def invariant(studio, ident, *, state='failed', attempts=None, charge=0):
    public=studio.client.get('/v1/jobs/'+ident).json()
    assert public['state'] == state and public['charged_credits'] == charge
    assert public['released_credits'] == 20-charge
    if state in {'failed','cancelled'}:assert public['result'] is None and public['output_text'] == ''
    with transaction() as conn:
        assert conn.execute('SELECT sum(held) n FROM credit_lots WHERE workspace_id=%s',(studio.workspace,)).fetchone()['n'] == 0
        assert conn.execute('SELECT count(*) n FROM journals WHERE operation_id=%s',('settle:'+ident,)).fetchone()['n'] == 1
        if attempts is not None:assert conn.execute('SELECT count(*) n FROM inference_attempts WHERE job_id=%s',(ident,)).fetchone()['n'] == attempts
    return public


def test_catalog_is_explicit_only_and_plain_json_qualification_are_separate(studio,monkeypatch):
    caps=studio.client.get('/v1/capabilities').json()
    cap=next(cap for cap in caps['capabilities'] if cap['id'] == sg.CAPABILITY_ID)
    assert cap['available'] and not cap['qualified'] and cap['auto_eligible'] is False
    assert cap['text_profile_sha256'] == sg.digest(studio.cfg['public_text_profile'])
    assert cap['limits'] == sg.LIMITS and cap['price_credits'] == 20
    assert cap['output_presets'][0]['preset_id'] == fixed_json.PRESET_ID
    assert all(row.get('capability_id') != sg.CAPABILITY_ID for row in caps['routing']['auto_routes'])
    studio.cfg['fixed_json_profile']={}
    cap=next(cap for cap in studio.client.get('/v1/capabilities').json()['capabilities'] if cap['id'] == sg.CAPABILITY_ID)
    assert cap['available'] and 'output_presets' not in cap
    assert studio.quote().status_code == 201
    assert studio.quote({'output_preset':fixed_json.PRESET_ID}).status_code == 422
    monkeypatch.delenv(sg.ENABLE_FLAG)
    cap=next(cap for cap in studio.client.get('/v1/capabilities').json()['capabilities'] if cap['id'] == sg.CAPABILITY_ID)
    assert cap['available'] is False and 'text_profile_sha256' not in cap


@pytest.mark.parametrize('json_mode',[False,True])
def test_real_bridge_uses_only_research_config_and_one_profile_bound_attempt(studio,json_mode):
    quoted,job,claimed=accepted(studio,json_mode=json_mode)
    assert quoted['text_profile_sha256'] == job['text_profile_sha256']
    worker.execute(claimed)
    done=invariant(studio,job['id'],state='completed',charge=20,attempts=1)
    assert done['result']['provenance']['engine'] == 'sglang'
    assert done['result']['usage']['authoritative'] is True
    assert len(studio.engine) == 1 and studio.engine[0]['max_tokens'] == 32
    if json_mode:
        assert done['result']['structured_output']['output_profile'] == quoted['output_profile']
        assert done['output_text'] == fixed_json.canonical_text(studio.json_answer)
    else:assert done['output_text'] == studio.plain_answer and 'output_profile' not in done
    with transaction() as conn:
        request_hash=conn.execute('SELECT request_hash FROM inference_attempts WHERE job_id=%s',(job['id'],)).fetchone()['request_hash']
        lane=conn.execute('SELECT c.pool_id,o.task_queue FROM job_capacity c JOIN outbox o USING(job_id) WHERE c.job_id=%s',(job['id'],)).fetchone()
        assert lane == {'pool_id':'gpu-research','task_queue':'research'}
        assert request_hash == digest({'input_digest':claimed['payload']['input_digest'],
            'text_profile_sha256':quoted['text_profile_sha256'],
            **({'output_profile':quoted['output_profile']} if json_mode else {})})
        if json_mode:assert conn.execute("SELECT count(*) n FROM job_events WHERE job_id=%s AND type='token'",(job['id'],)).fetchone()['n'] == 0
    worker.execute(claimed)
    assert len(studio.engine) == 1
    invariant(studio,job['id'],state='completed',charge=20,attempts=1)


@pytest.mark.parametrize('field,value',[('enabled',1),('qualified',1),('version',True),('precision','fp8')])
def test_unqualified_operator_record_cannot_quote_or_reserve(studio,field,value):
    studio.cfg['public_text_profile'][field]=value
    assert studio.quote().status_code == 503 and not studio.engine
    with transaction() as conn:
        assert conn.execute('SELECT count(*) n FROM quotes').fetchone()['n'] == 0
        assert conn.execute('SELECT sum(held) n FROM credit_lots WHERE workspace_id=%s',(studio.workspace,)).fetchone()['n'] == 0


@pytest.mark.parametrize('json_mode',[False,True])
@pytest.mark.parametrize('phase',['tokenizer','admission','capacity','attempt'])
def test_profile_withdrawal_before_dispatch_cannot_create_usable_output(studio,monkeypatch,json_mode,phase):
    params={'max_output_tokens':32,**({'output_preset':fixed_json.PRESET_ID} if json_mode else {})}
    def withdraw():studio.cfg['public_text_profile']['enabled']=False
    if phase == 'tokenizer':
        studio.hook=lambda boundary:withdraw() if boundary == 'tokenizer' else None
        assert studio.quote(params).status_code in {409,422,503}
        return
    quoted=studio.quote(params).json()
    if phase == 'admission':
        withdraw();assert studio.admit(quoted).status_code == 409
    elif phase == 'capacity':
        original=capacity.check
        def check(*args):
            value=original(*args);withdraw();return value
        monkeypatch.setattr(capacity,'check',check)
        assert studio.admit(quoted).status_code == 409
    else:
        job=studio.admit(quoted).json();claimed=worker.claim(job_id=job['id'])
        withdraw();worker.execute(claimed)
        invariant(studio,job['id'],attempts=0)
    assert not studio.engine
    with transaction() as conn:assert conn.execute('SELECT sum(held) n FROM credit_lots WHERE workspace_id=%s',(studio.workspace,)).fetchone()['n'] == 0


@pytest.mark.parametrize('json_mode',[False,True])
@pytest.mark.parametrize('phase',['quote','admission','attempt'])
def test_full_accepted_input_limit_precedes_hold_and_inference(studio,json_mode,phase):
    params={'max_output_tokens':32,**({'output_preset':fixed_json.PRESET_ID} if json_mode else {})}
    if phase == 'quote':
        studio.count=8001;assert studio.quote(params).status_code == 422
    else:
        studio.count=8000;quoted=studio.quote(params);assert quoted.status_code == 201,quoted.text
        if phase == 'admission':
            studio.count=8001;assert studio.admit(quoted.json()).status_code in {409,422}
        else:
            admitted=studio.admit(quoted.json());assert admitted.status_code == 202,admitted.text
            job=admitted.json();claimed=worker.claim(job_id=job['id'])
            studio.count=8001;worker.execute(claimed);invariant(studio,job['id'],attempts=0)
    assert not studio.engine
    with transaction() as conn:assert conn.execute('SELECT sum(held) n FROM credit_lots WHERE workspace_id=%s',(studio.workspace,)).fetchone()['n'] == 0


@pytest.mark.parametrize('output',[2001,True,1.5])
@pytest.mark.parametrize('json_mode',[False,True])
def test_strict_selected_output_limit_rejects_before_hold(studio,output,json_mode):
    parameters={'max_output_tokens':output,**({'output_preset':fixed_json.PRESET_ID} if json_mode else {})}
    assert studio.quote(parameters).status_code == 422 and not studio.engine
    with transaction() as conn:assert conn.execute('SELECT count(*) n FROM quotes').fetchone()['n'] == 0


@pytest.mark.parametrize('json_mode',[False,True])
def test_cancel_discards_pending_prefix_and_restored_profile_cannot_replay_it(studio,json_mode):
    _q,job,claimed=accepted(studio,json_mode=json_mode)
    worker._token(job['id'],'discarded prefix',claimed)
    assert studio.client.post('/v1/jobs/'+job['id']+'/cancel').status_code == 200
    worker.execute(claimed)
    invariant(studio,job['id'],state='cancelled',attempts=0)
    events=studio.client.get('/v1/jobs/'+job['id']+'/events?follow=false').text
    assert 'discarded prefix' not in events and 'event: token' not in events


def test_plain_stop_saves_current_prefix_without_charge_and_safe_history_survives_withdrawal(studio):
    _q,job,claimed=accepted(studio)
    worker._token(job['id'],'A valid saved prefix.',claimed)
    stopped=studio.client.post('/v1/jobs/'+job['id']+'/stop')
    assert stopped.status_code == 200,stopped.text
    assert stopped.json()['state'] == 'partial' and stopped.json()['charged_credits'] == 0
    assert stopped.json()['result']['provenance']['synthetic'] is False
    studio.cfg['public_text_profile']['enabled']=False
    saved=studio.client.get('/v1/jobs/'+job['id']).json()
    assert saved['output_text'] == saved['result']['text'] == 'A valid saved prefix.'
    assert 'A valid saved prefix.' in studio.client.get('/v1/jobs/'+job['id']+'/events?follow=false').text


def test_pending_withdrawal_masks_polling_stop_and_replay_even_after_restore(studio):
    _q,job,claimed=accepted(studio)
    worker._token(job['id'],'withdrawn pending prefix',claimed)
    studio.cfg['public_text_profile']['enabled']=False
    pending=studio.client.get('/v1/jobs/'+job['id']).json()
    assert pending['output_text'] == '' and pending['result'] is None
    assert 'withdrawn pending prefix' not in studio.client.get('/v1/jobs/'+job['id']+'/events?follow=false').text
    stopped=studio.client.post('/v1/jobs/'+job['id']+'/stop')
    assert stopped.json()['state'] == 'failed'
    invariant(studio,job['id'],attempts=0)
    studio.cfg['public_text_profile']['enabled']=True
    assert 'withdrawn pending prefix' not in studio.client.get('/v1/jobs/'+job['id']+'/events?follow=false').text


@pytest.mark.parametrize('json_mode',[False,True])
@pytest.mark.parametrize('phase',['stream1','safety','result_event'])
def test_withdrawal_during_execution_or_publication_discards_result_atomically(studio,monkeypatch,json_mode,phase):
    _q,job,claimed=accepted(studio,json_mode=json_mode)
    def withdraw():studio.cfg['public_text_profile']['enabled']=False
    if phase == 'stream1':studio.hook=lambda boundary:withdraw() if boundary == phase else None
    elif phase == 'safety':
        def scan(*_a,phase,**_k):
            if phase == 'output':withdraw()
            return safety.Decision('allow','allowed','synthetic-policy','synthetic-scanner',True)
        monkeypatch.setattr(safety,'scan',scan)
    else:
        original=jobs.emit
        def emit(conn,ident,event,data):
            if event == 'result':withdraw()
            return original(conn,ident,event,data)
        monkeypatch.setattr(jobs,'emit',emit)
    worker.execute(claimed)
    invariant(studio,job['id'],attempts=1)
    studio.cfg['public_text_profile']['enabled']=True
    events=studio.client.get('/v1/jobs/'+job['id']+'/events?follow=false').text
    assert 'event: token' not in events and 'event: result' not in events
    if phase == 'result_event':
        with transaction() as conn:assert conn.execute("SELECT count(*) n FROM job_events WHERE job_id=%s AND type IN ('token','result')",(job['id'],)).fetchone()['n'] == 0


@pytest.mark.parametrize('json_mode',[False,True])
def test_completed_safe_history_and_tenant_scope_survive_health_or_profile_loss(studio,json_mode):
    _q,job,claimed=accepted(studio,json_mode=json_mode);worker.execute(claimed)
    original=invariant(studio,job['id'],state='completed',charge=20,attempts=1)
    studio.health=False;studio.cfg['public_text_profile']['enabled']=False
    after=studio.client.get('/v1/jobs/'+job['id']).json()
    assert after['result'] == original['result'] and after['output_text'] == original['output_text']
    assert 'event: result' in studio.client.get('/v1/jobs/'+job['id']+'/events?follow=false').text
    response=studio.client.get('/v1/jobs/'+job['id'],headers={'X-Workspace-ID':'foreign-workspace'})
    assert response.status_code in {403,404}


@pytest.mark.parametrize('json_mode',[False,True])
def test_safety_release_rechecks_public_profile_and_refunds_without_publication(studio,monkeypatch,json_mode):
    monkeypatch.setattr(safety,'scan',lambda *_a,phase,**_k:safety.Decision(
        'allow' if phase == 'input' else 'review','allowed' if phase == 'input' else 'manual_review',
        'synthetic-policy','synthetic-scanner',True))
    _q,job,claimed=accepted(studio,json_mode=json_mode);worker.execute(claimed)
    held=studio.client.get('/v1/jobs/'+job['id']).json()
    assert held['state'] == 'validating' and held['output_text'] == '' and held['result'] is None
    studio.cfg['public_text_profile']['enabled']=False
    response=studio.client.post('/internal/operations/safety/'+held['error']['details']['case_id']+'/resolve',
        json={'decision':'allow','reason':'Synthetic SG review decision.','evidence_id':'synthetic-sg-review'})
    assert response.status_code == 200,response.text
    invariant(studio,job['id'],attempts=1)


@pytest.mark.parametrize('change',['tokenizer','evidence','missing_digest'])
def test_pin_digest_or_absent_accepted_authority_rejects_admission_without_hold(studio,change):
    quoted=studio.quote();assert quoted.status_code == 201,quoted.text
    q=quoted.json()
    if change == 'tokenizer':studio.cfg['tokenizer_digest']='0'*64
    elif change == 'evidence':studio.cfg['public_text_profile']['evidence_sha256']='0'*64
    else:
        # Accepted quotes are append-only. A separate synthetic legacy/corrupt
        # record tests missing authority without disabling that protection.
        q=deepcopy(q);q['id']=uid('quote');q.pop('text_profile_sha256')
        with transaction() as conn:conn.execute(
            'INSERT INTO quotes(id,workspace_id,user_id,project_id,payload,expires_at) VALUES(%s,%s,%s,%s,%s,%s)',
            (q['id'],studio.workspace,studio.login['user']['id'],q['project_id'],jsonb(q),q['expires_at']))
    response=studio.admit(q)
    assert response.status_code == 409 and response.json()['error']['code'] == 'release_withdrawn'
    with transaction() as conn:
        assert conn.execute('SELECT count(*) n FROM jobs').fetchone()['n'] == 0
        assert conn.execute('SELECT sum(held) n FROM credit_lots WHERE workspace_id=%s',(studio.workspace,)).fetchone()['n'] == 0


@pytest.mark.parametrize('json_mode',[False,True])
def test_omitted_output_bound_uses_public_2000_in_preflight_and_dispatch(studio,json_mode):
    params={'output_preset':fixed_json.PRESET_ID} if json_mode else {}
    quoted=studio.quote(params);assert quoted.status_code == 201,quoted.text
    admitted=studio.admit(quoted.json());assert admitted.status_code == 202,admitted.text
    job=admitted.json();worker.execute(worker.claim(job_id=job['id']))
    assert studio.engine[0]['max_tokens'] == 2000
    if json_mode:
        requests=[body['request'] for path,body in studio.requests if path == '/tokenize/fixed-json']
        assert len(requests) == 4 and all(body == studio.engine[0] for body in requests)
    invariant(studio,job['id'],state='completed',charge=20,attempts=1)


@pytest.mark.parametrize('kind',['wrong_shape','truncated'])
def test_malformed_or_truncated_native_json_has_no_public_value_or_charge(studio,kind):
    _q,job,claimed=accepted(studio,json_mode=True)
    if kind == 'wrong_shape':studio.json_answer={'answer':'x','extra':'not allowed'}
    else:studio.finish='length'
    worker.execute(claimed);invariant(studio,job['id'],attempts=1)
    events=studio.client.get('/v1/jobs/'+job['id']+'/events?follow=false').text
    assert 'event: token' not in events and 'event: result' not in events


@pytest.mark.parametrize('json_mode',[False,True])
def test_running_cancel_discards_a_complete_late_engine_response(studio,json_mode):
    _q,job,claimed=accepted(studio,json_mode=json_mode)
    cancelled=[]
    def cancel(boundary):
        if boundary == 'stream1' and not cancelled:
            cancelled.append(studio.client.post('/v1/jobs/'+job['id']+'/cancel').status_code)
    studio.hook=cancel
    worker.execute(claimed)
    assert cancelled == [200]
    invariant(studio,job['id'],state='cancelled',attempts=1)
    events=studio.client.get('/v1/jobs/'+job['id']+'/events?follow=false').text
    assert 'event: token' not in events and 'event: result' not in events


@pytest.mark.parametrize('parameters',[
    {'tools':[]},{'response_format':{}},{'text_profile_sha256':'0'*64},
    {'output_preset':fixed_json.PRESET_ID,'reasoning':True},
])
def test_caller_cannot_supply_profile_tool_schema_or_reasoning_authority(studio,parameters):
    assert studio.quote(parameters).status_code == 422
    assert not studio.engine
    with transaction() as conn:assert conn.execute('SELECT count(*) n FROM quotes').fetchone()['n'] == 0


def test_an_uncertain_durable_intent_never_dispatches_another_engine_call(studio):
    _q,job,claimed=accepted(studio)
    with transaction() as conn:
        conn.execute('INSERT INTO inference_attempts(job_id,workspace_id,route,request_hash,lease_token) VALUES(%s,%s,%s,%s,%s)',
            (job['id'],studio.workspace,sg.ROUTE,'uncertain-prior-intent',uid('old_lease')))
    worker.execute(claimed)
    assert not studio.engine
    invariant(studio,job['id'],attempts=1)
