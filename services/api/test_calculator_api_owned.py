"""Calculator mechanics in disposable PG; fixture phases, no native qualification."""
from copy import deepcopy
from datetime import timedelta
from unittest.mock import Mock
import pytest

from . import catalog, config, fixed_tools, calculator_checkpoints as checkpoints, jobs, safety, worker
from .db import transaction, uid, digest
from .test_publication_safety import actor
from services.workers import text_registry


@pytest.fixture
def studio(actor, monkeypatch):
    client, login, workspace = actor
    monkeypatch.setenv('TULSHE_CALCULATOR_FIXTURE_ENABLED','1')
    monkeypatch.setattr(text_registry,'status',lambda:{})
    monkeypatch.setenv('TULSHE_SAFETY_POLICY_VERSION','synthetic-calculator')
    monkeypatch.setenv('TULSHE_SAFETY_SCANNER_RELEASE','synthetic-scanner')
    monkeypatch.setattr(safety,'scan',lambda *_a,**_k:safety.Decision('allow','allowed','synthetic-calculator','synthetic-scanner',True))
    project=client.post('/v1/projects',json={'name':'Synthetic calculator'}).json()
    def quote(parameters=None,prompt='Add seven and five.',**extra):
        return client.post('/v1/quotes',json={'project_id':project['id'],'capability_id':'text-standard',
            'input':{'prompt':prompt,**extra},'parameters':{'tool_preset':'calculator-v1'} if parameters is None else parameters})
    def admit(q,key=None):return client.post('/v1/jobs',json={'quote_id':q['id']},headers={'Idempotency-Key':key or uid('calculator_key')})
    return client,workspace,quote,admit,login


def accepted(studio,key=None):
    response=studio[2]();assert response.status_code==201,response.text
    quote=response.json();response=studio[3](quote,key);assert response.status_code==202,response.text
    job=response.json();claimed=worker.claim(job_id=job['id']);assert claimed is not None
    return quote,job,claimed


def assert_closed(studio,job,*,state='failed',intents=1):
    public=studio[0].get('/v1/jobs/'+job['id']).json()
    assert public['state']==state and public['result'] is None and public['output_text']==''
    assert public['charged_credits']==0 and public['released_credits']==20
    with transaction() as conn:
        assert conn.execute('SELECT count(*) n FROM inference_attempts WHERE job_id=%s',(job['id'],)).fetchone()['n']==intents
        assert conn.execute("SELECT count(*) n FROM job_events WHERE job_id=%s AND type IN ('token','result')",(job['id'],)).fetchone()['n']==0
        assert conn.execute('SELECT sum(held) n FROM credit_lots WHERE workspace_id=%s',(studio[1],)).fetchone()['n']==0
        assert conn.execute('SELECT count(*) n FROM journals WHERE operation_id=%s',('settle:'+job['id'],)).fetchone()['n']==1


def test_calculator_opt_in_descriptor_profile_hash_and_plain_default(studio,monkeypatch):
    client,_ws,quote,_admit,_login=studio
    cap=next(c for c in client.get('/v1/capabilities').json()['capabilities'] if c['id']=='text-standard')
    descriptor=cap['tool_presets'][0]
    assert len(descriptor)==10 and descriptor['budget_policy']['default_output_tokens']==512
    assert descriptor['tool_profile_sha256']==digest(fixed_tools.resolve(cap))
    assert 'default' not in cap['parameters']['tool_preset']
    plain=quote({});assert plain.status_code==201 and 'tool_profile' not in plain.json()
    monkeypatch.delenv('TULSHE_CALCULATOR_FIXTURE_ENABLED')
    assert quote().status_code==422
    cap=next(c for c in client.get('/v1/capabilities').json()['capabilities'] if c['id']=='text-standard')
    assert 'tool_presets' not in cap


@pytest.mark.parametrize('parameters',[{'tool_preset':None},{'tool_preset':True},{'tool_preset':'other'},
    {'tool_preset':'calculator-v1','output_preset':None},{'tool_preset':'calculator-v1','tools':[]},
    {'tool_preset':'calculator-v1','tool_profile':{}},{'tool_preset':'calculator-v1','max_output_tokens':511},
    {'tool_preset':'calculator-v1','max_output_tokens':True},{'tool_preset':'calculator-v1','max_output_tokens':2001}])
def test_invalid_selection_never_quotes_or_holds(studio,parameters):
    assert studio[2](parameters).status_code==422
    with transaction() as conn:
        assert conn.execute('SELECT count(*) n FROM quotes').fetchone()['n']==0
        assert conn.execute('SELECT count(*) n FROM jobs').fetchone()['n']==0


@pytest.mark.parametrize('extra',[{'asset_ids':['asset_missing']},{'master_asset_id':'asset_missing'},{'lyrics':'text'},{'style':'text'},{'reference_asset_id':'asset_missing'}])
def test_no_attachments_or_other_conditioning(studio,extra):
    assert studio[2](**extra).status_code==422


def test_impossible_repeated_prompt_budget_rejects_before_hold(studio):
    response=studio[2](prompt='x'*7000)
    assert response.status_code==422 and response.json()['error']['details']['reason_code']=='TOKEN_LIMIT'
    with transaction() as conn:assert conn.execute('SELECT count(*) n FROM quotes').fetchone()['n']==0


def test_two_phase_success_one_intent_charge_and_no_intermediate_events(studio,monkeypatch):
    original=fixed_tools.fixture_dispatch;calls=[]
    def dispatch(*args,**kwargs):calls.append(args[0]);return original(*args,**kwargs)
    monkeypatch.setattr(fixed_tools,'fixture_dispatch',dispatch)
    quote,job,claimed=accepted(studio,key='calculator-stable')
    assert quote['tool_profile']==job['tool_profile'] and quote['tool_profile_sha256']==job['tool_profile_sha256']
    assert quote['max_credits']==20 and quote['partial_terms']==fixed_tools.protocol.PARTIAL_TERMS
    worker.execute(claimed)
    public=studio[0].get('/v1/jobs/'+job['id']).json()
    assert public['state']=='completed' and public['charged_credits']==20,public
    assert public['result']['tool_result']['result']=={'numerator':'12','denominator':'1'}
    assert public['result']['text']==public['output_text'] and '12' in public['output_text']
    assert calls==list(checkpoints.STAGES)
    assert studio[3](quote,'calculator-stable').json()['id']==job['id']
    worker.execute(claimed);assert calls==list(checkpoints.STAGES)
    with transaction() as conn:
        rows=conn.execute('SELECT * FROM research_stages WHERE job_id=%s ORDER BY stage_id',(job['id'],)).fetchall()
        assert len(rows)==2 and all(r['state']=='completed' for r in rows)
        assert 'Synthetic calculator result' not in str([r['result_ciphertext'] for r in rows])
        assert conn.execute('SELECT count(*) n FROM inference_attempts WHERE job_id=%s',(job['id'],)).fetchone()['n']==1
        assert conn.execute("SELECT count(*) n FROM job_events WHERE job_id=%s AND type='token'",(job['id'],)).fetchone()['n']==0
        assert conn.execute("SELECT count(*) n FROM job_events WHERE job_id=%s AND type='result'",(job['id'],)).fetchone()['n']==1
        assert conn.execute('SELECT count(*) n FROM journals WHERE operation_id=%s',('settle:'+job['id'],)).fetchone()['n']==1


@pytest.mark.parametrize('endpoint',['cancel','stop'])
def test_cancel_and_stop_discard_injected_prefix_and_refund(studio,endpoint):
    _q,job,claimed=accepted(studio)
    with transaction() as conn:conn.execute('UPDATE jobs SET output_text=%s WHERE id=%s',('intermediate calculator output',job['id']))
    pending=studio[0].get('/v1/jobs/'+job['id']).json();assert pending['output_text']==''
    assert studio[0].post('/v1/jobs/'+job['id']+'/'+endpoint).status_code==200
    worker.execute(claimed);assert_closed(studio,job,state='cancelled',intents=0)


@pytest.mark.parametrize('change',['role','profile','cancel'])
def test_authority_loss_after_call_proof_prevents_second_model(studio,monkeypatch,change):
    original=checkpoints.open_session;calls=[];dispatch=fixed_tools.fixture_dispatch
    def tracked(*args,**kwargs):calls.append(args[0]);return dispatch(*args,**kwargs)
    monkeypatch.setattr(fixed_tools,'fixture_dispatch',tracked)
    def session(job):
        deadline,intent,result=original(job)
        def persist(stage,*args):
            result(stage,*args)
            if stage==checkpoints.CALL:
                if change=='profile':monkeypatch.delenv('TULSHE_CALCULATOR_FIXTURE_ENABLED')
                else:
                    with transaction() as conn:
                        if change=='role':conn.execute("UPDATE memberships SET role='viewer' WHERE workspace_id=%s",(job['workspace_id'],))
                        else:conn.execute('UPDATE jobs SET cancel_requested=true WHERE id=%s',(job['id'],))
        return deadline,intent,persist
    monkeypatch.setattr(checkpoints,'open_session',session)
    _q,job,claimed=accepted(studio);worker.execute(claimed)
    assert calls==[checkpoints.CALL]
    assert_closed(studio,job,state='cancelled' if change=='cancel' else 'failed')


def test_completed_call_replays_after_real_lease_reclaim_without_resetting_origin(studio,monkeypatch):
    original=checkpoints.open_session;dispatch=fixed_tools.fixture_dispatch;calls=[];once=[True]
    def tracked(*args,**kwargs):calls.append(args[0]);return dispatch(*args,**kwargs)
    monkeypatch.setattr(fixed_tools,'fixture_dispatch',tracked)
    def session(job):
        deadline,intent,result=original(job)
        def persist(stage,*args):
            result(stage,*args)
            if stage==checkpoints.CALL and once[0]:
                once[0]=False
                with transaction() as conn:conn.execute("UPDATE outbox SET lease_until=clock_timestamp()-interval '1 millisecond' WHERE job_id=%s",(job['id'],))
                raise worker.LeaseLost('Synthetic handoff after durable checkpoint')
        return deadline,intent,persist
    monkeypatch.setattr(checkpoints,'open_session',session)
    _q,job,claimed=accepted(studio);worker.execute(claimed)
    with transaction() as conn:origin=conn.execute('SELECT created_at FROM inference_attempts WHERE job_id=%s',(job['id'],)).fetchone()['created_at']
    newer=worker.claim(job_id=job['id']);assert newer and newer['_lease_token']!=claimed['_lease_token']
    worker.execute(newer)
    public=studio[0].get('/v1/jobs/'+job['id']).json();assert public['state']=='completed',public
    assert calls==list(checkpoints.STAGES)
    with transaction() as conn:assert conn.execute('SELECT created_at FROM inference_attempts WHERE job_id=%s',(job['id'],)).fetchone()['created_at']==origin


def test_uncertain_call_never_dispatches_again(studio,monkeypatch):
    calls=[]
    def dispatch(stage,*args,job,**kwargs):
        calls.append(stage)
        with transaction() as conn:conn.execute("UPDATE outbox SET lease_until=clock_timestamp()-interval '1 millisecond' WHERE job_id=%s",(job['id'],))
        raise worker.LeaseLost('Synthetic unknown original acceptance')
    monkeypatch.setattr(fixed_tools,'fixture_dispatch',dispatch)
    _q,job,claimed=accepted(studio);worker.execute(claimed)
    newer=worker.claim(job_id=job['id']);assert newer
    worker.execute(newer);assert calls==[checkpoints.CALL]
    assert_closed(studio,job)


def test_deadline_is_persisted_once_and_not_extended_by_reopening(studio,monkeypatch):
    _q,job,claimed=accepted(studio)
    deadline,_intent,_result=checkpoints.open_session(claimed)
    assert checkpoints.open_session(claimed)[0]==deadline
    monkeypatch.setattr(checkpoints,'_clock',lambda conn:deadline+timedelta(milliseconds=1))
    with pytest.raises(fixed_tools.protocol.FixedToolError) as error:checkpoints.open_session(claimed)
    assert error.value.code=='TOOL_DEADLINE_EXCEEDED'


@pytest.mark.parametrize('stage',['safety','result_event'])
def test_withdrawal_during_publication_rolls_back_all_output(studio,monkeypatch,stage):
    _q,job,claimed=accepted(studio)
    if stage=='safety':
        def scan(*_a,phase,**_k):
            if phase=='output':monkeypatch.delenv('TULSHE_CALCULATOR_FIXTURE_ENABLED')
            return safety.Decision('allow','allowed','synthetic-calculator','synthetic-scanner',True)
        monkeypatch.setattr(safety,'scan',scan)
    else:
        original=jobs.emit
        def emit(conn,ident,kind,data):
            if kind=='result':monkeypatch.delenv('TULSHE_CALCULATOR_FIXTURE_ENABLED')
            return original(conn,ident,kind,data)
        monkeypatch.setattr(jobs,'emit',emit)
    worker.execute(claimed);assert_closed(studio,job)


def test_completed_safe_history_survives_later_profile_withdrawal(studio,monkeypatch):
    _q,job,claimed=accepted(studio);worker.execute(claimed)
    before=studio[0].get('/v1/jobs/'+job['id']).json();assert before['state']=='completed'
    monkeypatch.delenv('TULSHE_CALCULATOR_FIXTURE_ENABLED')
    after=studio[0].get('/v1/jobs/'+job['id']).json();assert after['result']==before['result']
    events=studio[0].get('/v1/jobs/'+job['id']+'/events?follow=false').text
    assert events.count('event: result\n')==1 and 'event: token\n' not in events


@pytest.mark.parametrize('extra',[{'messages':[]},{'tools':{}},{'endpoint':''},{'response_format':{}},{'asset_ids':None}])
def test_empty_unregistered_input_fields_are_not_authority(studio,extra):
    assert studio[2](**extra).status_code==422
    with transaction() as conn:assert conn.execute('SELECT count(*) n FROM quotes').fetchone()['n']==0


def test_empty_asset_list_ui_and_default_language_are_compatible(studio):
    response=studio[2](asset_ids=[])
    assert response.status_code==201,response.text
    profile=response.json()['tool_profile']
    fixed_tools.protocol.parameters({'tool_preset':'calculator-v1','language':'en'})
    assert profile['preset_id']=='calculator-v1'


def test_fixture_counts_the_full_tool_schema_and_template_envelope(studio):
    import json
    prompt='Original fixture calculator prompt.'
    response=studio[2](prompt=prompt);assert response.status_code==201,response.text
    profile=response.json()['tool_profile'];p={'tool_preset':'calculator-v1'}
    messages=fixed_tools.protocol.messages(checkpoints.CALL,prompt)
    body=fixed_tools.fixture_body(checkpoints.CALL,messages,{'input_tokens':3500,'output_tokens':256},profile=profile,parameters=p)
    assert 'tools' in body and body['chat_template_kwargs']=={'enable_thinking':False}
    assert fixed_tools.fixture_input_count(prompt,parameters=p,profile=profile)==len(json.dumps(body,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode())


@pytest.fixture
def native(studio,monkeypatch,tmp_path):
    """Actual private HTTP protocol, in-memory fake operator record, no model."""
    import httpx,json
    from services.workers.test_calculator_workers import native_fixture,count,frames
    from types import SimpleNamespace
    cfg=native_fixture('vllm')
    cap=deepcopy(catalog.capabilities('creator')['capabilities'][0])
    cap.update(id='text-qwen35-9b',route='native-vllm-text',environment_profile='gpu-staging',
        model_id=cfg['model_id'],release_id=cfg['release_id'],checkpoint_digest=cfg['checkpoint_digest'],
        runtime_image_digest=cfg['image_digest'],tokenizer_digest=cfg['tokenizer_digest'],template_digest=cfg['template_digest'],
        upstream_revision=cfg['upstream_revision'])
    monkeypatch.setenv('TULSHE_TEXT_ENABLED','1');monkeypatch.setenv('TULSHE_CALCULATOR_ENABLED','1')
    monkeypatch.setenv('TULSHE_TEXT_ATTEMPT_DB',str(tmp_path/'native-calculator.sqlite'))
    monkeypatch.setattr(text_registry,'configuration',lambda profile='interactive':deepcopy(cfg))
    monkeypatch.setattr(text_registry,'token',lambda profile='interactive':'synthetic-calculator-private-token-'*2)
    monkeypatch.setattr(jobs,'capabilities',lambda *_a,**_k:{'capabilities':[fixed_tools.decorate(cap)]})
    state=SimpleNamespace(args={'operation':'divide','left':7,'right':2},answer='{"answer":"Seven divided by two is 7/2."}',
        delta=None,finish=None,token_count=None,output_count=None,tokenizers=[],engines=[],extra=0)
    original=httpx.Client;original_async=httpx.AsyncClient
    def tokenizer(request):
        assert request.url.path=='/tokenize/fixed-tool'
        body=json.loads(request.content);state.tokenizers.append(body)
        fixed_tools.protocol.validate_tokenizer_request(body['request'],cfg,body['tool_profile'],body['stage'])
        n=count(body['request'])+state.extra
        return httpx.Response(200,json={'tokens':list(range(n)),'count':n,'max_model_len':cfg['context_window'],
            'tool_profile':body['tool_profile'],'stage':body['stage'],'request_sha256':digest(body['request'])})
    def engine(request):
        assert request.url.path=='/v1/chat/completions'
        body=json.loads(request.content);state.engines.append(body)
        return httpx.Response(200,text=frames(body,state),headers={'content-type':'text/event-stream'})
    monkeypatch.setattr(httpx,'Client',lambda **kwargs:original(**kwargs,transport=httpx.MockTransport(tokenizer)))
    monkeypatch.setattr(httpx,'AsyncClient',lambda **kwargs:original_async(**kwargs,transport=httpx.MockTransport(engine)))
    # Reuse the existing project directly; no extra plaintext quote/preflight.
    with transaction() as conn:project=conn.execute('SELECT id FROM projects WHERE workspace_id=%s',(studio[1],)).fetchone()['id']
    def quote(parameters=None,prompt='Divide seven by two.'):
        return studio[0].post('/v1/quotes',json={'project_id':project,'capability_id':cap['id'],
            'input':{'prompt':prompt},'parameters':{'tool_preset':'calculator-v1'} if parameters is None else parameters})
    current=(studio[0],studio[1],quote,studio[3],studio[4])
    return current,cfg,cap,state


def test_native_api_uses_full_tool_tokenizer_and_two_real_adapter_http_phases(native):
    studio,_cfg,_cap,state=native
    _q,job,claimed=accepted(studio);worker.execute(claimed)
    public=studio[0].get('/v1/jobs/'+job['id']).json()
    assert public['state']=='completed',public
    assert public['result']['tool_result']['result']=={'numerator':'7','denominator':'2'}
    assert public['tool_profile']['synthetic'] is False and len(state.engines)==2
    assert all(r['tool_profile']==public['tool_profile'] for r in state.tokenizers)
    assert public['result']['usage']['input_tokens']<=8000 and public['result']['usage']['output_tokens']<=512


@pytest.mark.parametrize('change',['absent','disabled','schema','evidence','flag'])
def test_native_qualification_missing_or_changed_cannot_quote_or_hold(native,monkeypatch,change):
    studio,cfg,cap,state=native
    record=cfg['fixed_tool_profiles']['calculator-v1']
    if change=='absent':cfg['fixed_tool_profiles']={}
    elif change=='disabled':record['enabled']=False
    elif change=='schema':record['tool_schema_sha256']='0'*64
    elif change=='evidence':record['evidence_sha256']='bad'
    else:monkeypatch.delenv('TULSHE_CALCULATOR_ENABLED')
    assert 'tool_presets' not in fixed_tools.decorate(cap)
    response=studio[2]();assert response.status_code==422,response.text
    assert not state.engines and not state.tokenizers


def test_native_first_phase_budget_rejects_before_quote_or_hold(native):
    studio,_cfg,_cap,state=native;state.extra=3500
    response=studio[2]();assert response.status_code==422,response.text
    assert response.json()['error']['details']['reason_code']=='TOKEN_LIMIT' and not state.engines
    with transaction() as conn:assert conn.execute('SELECT count(*) n FROM quotes').fetchone()['n']==0


def test_native_profile_withdrawal_during_capacity_wait_prevents_hold(native,monkeypatch):
    from . import capacity
    studio,cfg,_cap,_state=native;quote=studio[2]().json();original=capacity.check
    def check(*args,**kwargs):
        result=original(*args,**kwargs);cfg['fixed_tool_profiles']['calculator-v1']['enabled']=False;return result
    monkeypatch.setattr(capacity,'check',check)
    response=studio[3](quote);assert response.status_code==409,response.text
    with transaction() as conn:
        assert conn.execute('SELECT count(*) n FROM jobs').fetchone()['n']==0
        assert conn.execute('SELECT sum(held) n FROM credit_lots WHERE workspace_id=%s',(studio[1],)).fetchone()['n']==0


def _wait_for_block(conn,pid,owner):
    import time
    until=time.monotonic()+3
    while time.monotonic()<until:
        if owner in conn.execute('SELECT pg_blocking_pids(%s) AS pids',(pid,)).fetchone()['pids']:return
        time.sleep(.01)
    raise AssertionError('Expected owned row lock did not block the worker')


def test_membership_wait_cannot_commit_global_intent_after_lease_expiry(studio,monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event
    _q,job,claimed=accepted(studio);original=checkpoints._principal;entered=Event();pid=[]
    def principal(conn,current):pid.append(conn.info.backend_pid);entered.set();return original(conn,current)
    monkeypatch.setattr(checkpoints,'_principal',principal)
    with ThreadPoolExecutor(max_workers=1) as pool:
        with transaction() as blocker:
            blocker.execute('SELECT user_id FROM memberships WHERE workspace_id=%s FOR UPDATE',(studio[1],))
            future=pool.submit(checkpoints.open_session,claimed)
            assert entered.wait(3)
            _wait_for_block(blocker,pid[0],blocker.info.backend_pid)
            blocker.execute("UPDATE outbox SET lease_until=clock_timestamp()-interval '1 millisecond' WHERE job_id=%s",(job['id'],))
        with pytest.raises(worker.LeaseLost):future.result(timeout=5)
    with transaction() as conn:assert conn.execute('SELECT count(*) n FROM inference_attempts WHERE job_id=%s',(job['id'],)).fetchone()['n']==0


def test_stage_result_wait_cannot_persist_after_lease_expiry(studio,monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event
    _q,job,claimed=accepted(studio);_deadline,intent,result=checkpoints.open_session(claimed)
    profile=claimed['payload']['tool_profile'];request_hash='a'*64
    assert intent(checkpoints.CALL,request_hash,profile)=={'state':'new'}
    messages=fixed_tools.protocol.messages(checkpoints.CALL,claimed['payload']['input']['prompt'])
    completed=fixed_tools.fixture_dispatch(checkpoints.CALL,messages,{'input_tokens':3500,'output_tokens':256},job=claimed)
    original=checkpoints._locked;entered=Event();pid=[]
    def locked(conn,*args,**kwargs):
        value=original(conn,*args,**kwargs);pid.append(conn.info.backend_pid);entered.set();return value
    monkeypatch.setattr(checkpoints,'_locked',locked)
    with ThreadPoolExecutor(max_workers=1) as pool:
        with transaction() as blocker:
            blocker.execute('SELECT stage_id FROM research_stages WHERE job_id=%s FOR UPDATE',(job['id'],))
            future=pool.submit(result,checkpoints.CALL,request_hash,profile,completed['value'],completed['usage'])
            assert entered.wait(3);_wait_for_block(blocker,pid[0],blocker.info.backend_pid)
            blocker.execute("UPDATE outbox SET lease_until=clock_timestamp()-interval '1 millisecond' WHERE job_id=%s",(job['id'],))
        with pytest.raises(worker.LeaseLost):future.result(timeout=5)
    with transaction() as conn:
        row=conn.execute('SELECT state,result_ciphertext FROM research_stages WHERE job_id=%s',(job['id'],)).fetchone()
        assert row=={'state':'dispatching','result_ciphertext':None}


def test_publication_stage_wait_rechecks_persistent_deadline_and_refunds(studio,monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event
    captured=[];real_finish=worker._finish
    monkeypatch.setattr(worker,'_finish',lambda conn,job,result:captured.append(deepcopy(result)))
    _q,job,claimed=accepted(studio);worker.execute(claimed);assert len(captured)==1
    monkeypatch.setattr(worker,'_finish',real_finish)
    real_clock=checkpoints._clock;clock=[None];entered=Event();pid=[];original=checkpoints._read_completed
    with transaction() as conn:origin=conn.execute('SELECT created_at FROM inference_attempts WHERE job_id=%s',(job['id'],)).fetchone()['created_at']
    monkeypatch.setattr(checkpoints,'_clock',lambda conn:clock[0] if clock[0] is not None else real_clock(conn))
    def read(conn,*args,**kwargs):pid.append(conn.info.backend_pid);entered.set();return original(conn,*args,**kwargs)
    monkeypatch.setattr(checkpoints,'_read_completed',read)
    def publish():
        with transaction() as conn:real_finish(conn,claimed,captured[0])
    with ThreadPoolExecutor(max_workers=1) as pool:
        with transaction() as blocker:
            blocker.execute('SELECT stage_id FROM research_stages WHERE job_id=%s AND stage_id=%s FOR UPDATE',(job['id'],checkpoints.CALL))
            future=pool.submit(publish)
            assert entered.wait(3);_wait_for_block(blocker,pid[0],blocker.info.backend_pid)
            clock[0]=origin+timedelta(seconds=181) # Explicit injected DB-clock observation after a real row wait.
        future.result(timeout=5)
    assert_closed(studio,job)


@pytest.mark.parametrize('held',[False,True])
def test_reserved_lot_wait_rechecks_deadline_and_rolls_back_charge_and_output(studio,monkeypatch,held):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event
    from . import billing
    captured=[];real_finish=worker._finish
    if held:
        monkeypatch.setattr(safety,'scan',lambda *_a,phase,**_k:safety.Decision('allow' if phase=='input' else 'review',
            'allowed' if phase=='input' else 'manual_review','synthetic-calculator','synthetic-scanner',True))
    else:monkeypatch.setattr(worker,'_finish',lambda conn,job,result:captured.append(deepcopy(result)))
    _q,job,claimed=accepted(studio);worker.execute(claimed)
    monkeypatch.setattr(worker,'_finish',real_finish)
    public=studio[0].get('/v1/jobs/'+job['id']).json()
    if held:assert public['state']=='validating' and not public['result']
    else:assert len(captured)==1
    with transaction() as conn:
        origin=conn.execute('SELECT created_at FROM inference_attempts WHERE job_id=%s',(job['id'],)).fetchone()['created_at']
    real_clock=checkpoints._clock;clock=[None];entered=Event();pid=[];real_settle=billing.settle
    monkeypatch.setattr(checkpoints,'_clock',lambda conn:clock[0] if clock[0] is not None else real_clock(conn))
    def settle(conn,current,charged):
        if current['id']==job['id'] and charged>0:pid.append(conn.info.backend_pid);entered.set()
        return real_settle(conn,current,charged)
    monkeypatch.setattr(billing,'settle',settle)
    def publish():
        if held:
            response=studio[0].post('/internal/operations/safety/'+public['error']['details']['case_id']+'/resolve',
                json={'decision':'allow','reason':'Synthetic calculator review after a real lot lock.','evidence_id':'synthetic-calculator-lot-lock'})
            assert response.status_code==200,response.text
        else:
            with transaction() as conn:real_finish(conn,claimed,captured[0])
    with ThreadPoolExecutor(max_workers=1) as pool:
        with transaction() as blocker:
            blocker.execute('SELECT l.id FROM credit_lots l JOIN reservations r ON r.lot_id=l.id WHERE r.job_id=%s FOR UPDATE OF l',(job['id'],))
            future=pool.submit(publish)
            assert entered.wait(3);_wait_for_block(blocker,pid[0],blocker.info.backend_pid)
            clock[0]=origin+timedelta(seconds=181) # Explicit injected DB-clock observation after the proven real lot wait.
        future.result(timeout=5)
    assert_closed(studio,job)
    with transaction() as conn:
        row=conn.execute('SELECT kind FROM journals WHERE operation_id=%s',('settle:'+job['id'],)).fetchone()
        assert row['kind']=='release' # The earlier attempted charge journal was rolled back.


@pytest.mark.parametrize('cancel',[False,True])
def test_worker_refund_wait_cannot_settle_from_expired_token(studio,monkeypatch,cancel):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event
    from . import billing
    import time
    def invalid_phase(*args,**kwargs):
        if cancel:raise InterruptedError('Synthetic model-phase cancellation')
        raise fixed_tools.protocol.FixedToolError('TOOL_RESULT_INVALID')
    monkeypatch.setattr(fixed_tools,'fixture_dispatch',invalid_phase)
    _q,job,claimed=accepted(studio)
    with transaction() as conn:
        conn.execute("UPDATE outbox SET lease_until=clock_timestamp()+interval '2 seconds' WHERE job_id=%s",(job['id'],))
    entered=Event();pid=[];original=billing.settle
    def settle(conn,current,charged):
        if current['id']==job['id']:pid.append(conn.info.backend_pid);entered.set()
        return original(conn,current,charged)
    monkeypatch.setattr(billing,'settle',settle)
    with ThreadPoolExecutor(max_workers=1) as pool:
        with transaction() as blocker:
            blocker.execute('SELECT l.id FROM credit_lots l JOIN reservations r ON r.lot_id=l.id WHERE r.job_id=%s FOR UPDATE OF l',(job['id'],))
            future=pool.submit(worker.execute,claimed)
            assert entered.wait(3);_wait_for_block(blocker,pid[0],blocker.info.backend_pid)
            until=time.monotonic()+4
            while time.monotonic()<until:
                if blocker.execute('SELECT lease_until<=clock_timestamp() AS expired FROM outbox WHERE job_id=%s',(job['id'],)).fetchone()['expired']:break
                time.sleep(.02)
            else:raise AssertionError('Owned outbox lease did not expire')
        future.result(timeout=5)
    public=studio[0].get('/v1/jobs/'+job['id']).json()
    assert public['state']=='processing' and public['charge_state']=='reserved'
    assert public['charged_credits']==public['released_credits']==0 and not public['result']
    with transaction() as conn:
        assert conn.execute('SELECT count(*) n FROM journals WHERE operation_id=%s',('settle:'+job['id'],)).fetchone()['n']==0
    # An explicitly authorized user cancellation can release the hold exactly once.
    assert studio[0].post('/v1/jobs/'+job['id']+'/cancel').status_code==200
    assert_closed(studio,job,state='cancelled')


@pytest.mark.parametrize('optin',[False,True])
def test_forced_named_stop_profile_requires_explicit_attestation_through_api_checkpoints(native,optin):
    """Owned PostgreSQL and scripted transport only; not native qualification."""
    from services.workers import fixed_json as json_protocol
    studio,cfg,_cap,state=native
    cfg['parser_settings']['tool_call_parser']='qwen3_coder'
    parser=cfg['parser_profile'];parser['runtime_settings']=deepcopy(cfg['parser_settings'])
    parser['parallel_tool_calls']=False
    if optin:parser['forced_named_tool_finish_reason']='stop'
    record=cfg['fixed_tool_profiles']['calculator-v1']
    record.update(parser_profile_sha256=digest(parser),runtime_settings_sha256=digest(json_protocol.runtime_settings(cfg)))
    # The actual named-provider policy is stop for CALL; FINAL already uses stop.
    state.finish='stop'
    q,job,claimed=accepted(studio);worker.execute(claimed)
    public=studio[0].get('/v1/jobs/'+job['id']).json()
    if not optin:
        assert_closed(studio,job);assert len(state.engines)==1
        return
    assert public['state']=='completed' and public['charge_state']=='settled'
    assert public['charged_credits']==20 and public['released_credits']==0 and len(state.engines)==2
    assert public['tool_profile_sha256']==q['tool_profile_sha256']==digest(public['tool_profile'])
    assert public['result']['tool_result']['result']=={'numerator':'7','denominator':'2'}
    assert public['result']['text']==public['output_text']=='Seven divided by two is 7/2.'
    assert public['result']['usage']['authoritative'] is True
    with transaction() as conn:
        stages=conn.execute('SELECT stage_id,state,result_ciphertext,pins FROM research_stages WHERE job_id=%s',(job['id'],)).fetchall()
        assert len(stages)==2 and {row['stage_id'] for row in stages}==set(checkpoints.STAGES)
        assert all(row['state']=='completed' and row['result_ciphertext'] and row['pins']==q['tool_profile'] for row in stages)
        assert conn.execute('SELECT count(*) n FROM inference_attempts WHERE job_id=%s',(job['id'],)).fetchone()['n']==1
        assert conn.execute("SELECT count(*) n FROM job_events WHERE job_id=%s AND type='token'",(job['id'],)).fetchone()['n']==0
        assert conn.execute("SELECT count(*) n FROM journals WHERE operation_id=%s",('settle:'+job['id'],)).fetchone()['n']==1
        assert conn.execute('SELECT sum(held) n FROM credit_lots WHERE workspace_id=%s',(studio[1],)).fetchone()['n']==0
    worker.execute(claimed);assert len(state.engines)==2
