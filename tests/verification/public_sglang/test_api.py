"""Independent public SG authority, budget, ledger and recovery acceptance."""
from copy import deepcopy
import json
import threading
import time
from uuid import uuid4
from fastapi.testclient import TestClient
import pytest
from .fixtures import CAPABILITY,ROUTE,ANSWER


def quote(h,parameters=None,prompt='An original independent SGLang question.',**extra):
    return h.client.post('/v1/quotes',json={'project_id':h.project,'capability_id':CAPABILITY,
        'input':{'prompt':prompt},'parameters':{} if parameters is None else parameters,**extra})


def admit(h,q,key=None):
    return h.client.post('/v1/jobs',json={'quote_id':q['id']},headers={'Idempotency-Key':key or uuid4().hex})


def read(h,ident):
    response=h.client.get('/v1/jobs/'+ident);assert response.status_code==200,response.text
    return response.json()


def counts(h):
    with h.db.transaction() as conn:
        return {key:conn.execute(query).fetchone()['n'] for key,query in {
            'quotes':'SELECT count(*) n FROM quotes','jobs':'SELECT count(*) n FROM jobs',
            'reservations':'SELECT count(*) n FROM reservations','attempts':'SELECT count(*) n FROM inference_attempts',
            'held':'SELECT COALESCE(sum(held),0) n FROM credit_lots',
            'settlements':"SELECT count(*) n FROM journals WHERE operation_id LIKE 'settle:%'"}.items()}


def events(h,ident):
    response=h.client.get('/v1/jobs/'+ident+'/events',params={'follow':False})
    assert response.status_code==200,response.text
    return [json.loads(line[5:]) for line in response.text.splitlines() if line.startswith('data:')]


def execute(h,ident,*,background=False):
    from services.api import worker
    job=worker.claim('research',ident)
    if job is None:return None
    if not background:worker.execute(job);return read(h,ident)
    thread=threading.Thread(target=worker.execute,args=(job,),daemon=True);h.threads.append(thread);thread.start()
    return thread


def wait_for(predicate):
    deadline=time.monotonic()+10
    while not predicate():
        if time.monotonic()>deadline:raise AssertionError('Independent SG fixture did not reach its bounded state.')
        time.sleep(.02)


def release(h,thread):
    h.release.set();thread.join(timeout=10);assert not thread.is_alive()


def assert_empty_hold(h,ident,state):
    value=read(h,ident)
    assert value['state']==state and value['charged_credits']==0
    assert value['released_credits']==value['max_credits'] and value['result'] is None
    assert value.get('output_text','')=='' and counts(h)['held']==0
    assert not any(event['type'] in {'token','result'} for event in events(h,ident))


@pytest.mark.parametrize('flag',[None,'0','','true','01'])
def test_public_sg_flag_is_explicit_and_never_self_enables(studio,monkeypatch,flag):
    if flag is None:monkeypatch.delenv('TULSHE_SGLANG_TEXT_ENABLED')
    else:monkeypatch.setenv('TULSHE_SGLANG_TEXT_ENABLED',flag)
    h=studio;response=quote(h)
    assert response.status_code in {422,503},response.text
    assert counts(h)=={'quotes':0,'jobs':0,'reservations':0,'attempts':0,'held':0,'settlements':0}
    assert not h.calls['engine'] and not h.calls['tokenizer'] and not h.calls['forbidden']


@pytest.mark.parametrize('field,value',[
    ('enabled',1),('qualified',1),('version',True),('precision','fp8'),
    ('evidence_sha256','invalid'),('tokenizer_policy_sha256','0'*64),
    ('unexpected_tool_authority',True),
])
def test_typed_operator_record_cannot_be_replaced_by_aliases(studio,field,value):
    h=studio;h.cfg['public_text_profile'][field]=value
    response=quote(h);assert response.status_code in {422,503},response.text
    assert counts(h)['held']==counts(h)['jobs']==counts(h)['quotes']==0
    assert not h.calls['tokenizer'] and not h.calls['engine']


def test_catalog_is_explicit_text_only_clamped_and_hides_private_authority(studio):
    h=studio;catalog=h.client.get('/v1/capabilities').json()
    cap=next(row for row in catalog['capabilities'] if row['id']==CAPABILITY)
    assert cap['mode']=='text' and cap['route']==ROUTE and cap['available'] is True and cap['qualified'] is False
    assert cap['limits']=={'max_input_tokens':8000,'max_output_tokens':2000}
    assert cap['auto_eligible'] is False and cap['external'] is False
    assert len(cap['text_profile_sha256'])==64 and 'public_text_profile' not in cap
    assert not any(row['capability_id']==CAPABILITY for row in catalog['routing']['auto_routes'])
    assert h.calls['config'] and set(h.calls['config'])=={'research'} and set(h.calls['token'])=={'research'}
    assert not h.calls['forbidden']


def test_plain_sg_does_not_imply_fixed_json_qualification(studio):
    h=studio;h.cfg.pop('fixed_json_profile');h.cfg.pop('parser_profile')
    cap=next(row for row in h.client.get('/v1/capabilities').json()['capabilities'] if row['id']==CAPABILITY)
    assert cap['available'] is True and not cap.get('output_presets') and 'json' not in cap['outputs']
    response=quote(h,{'output_preset':'answer-json-v1'});assert response.status_code==422,response.text
    assert counts(h)['held']==counts(h)['jobs']==0


@pytest.mark.parametrize('parameters',[
    {'tools':[{'name':'retrieve'}]}, {'response_format':{'type':'json_object'}},
    {'output_preset':'caller-schema'}, {'output_preset':'answer-json-v1','json_schema':{'type':'object'}},
])
def test_no_arbitrary_tools_schema_or_retrieval_authority(studio,parameters):
    h=studio;response=quote(h,parameters)
    assert response.status_code==422,response.text
    assert counts(h)['quotes']==counts(h)['jobs']==counts(h)['held']==0
    assert not h.calls['engine'] and not h.calls['forbidden']


def test_caller_cannot_supply_text_profile_authority(studio):
    response=quote(studio,text_profile_sha256='a'*64)
    assert response.status_code==422,response.text
    assert counts(studio)['quotes']==counts(studio)['held']==0


def test_plain_real_worker_stream_freezes_research_profile_and_replays_one_charge(studio):
    h=studio;q=quote(h).json();assert q['text_profile_sha256']
    key=uuid4().hex;first=admit(h,q,key);assert first.status_code==202,first.text
    ident=first.json()['id'];assert admit(h,q,key).json()['id']==ident
    done=execute(h,ident);assert done['state']=='completed' and done['result']['text']==ANSWER
    assert done['charged_credits']==done['max_credits']==20 and done['released_credits']==0
    assert done['text_profile_sha256']==q['text_profile_sha256']
    assert len(h.calls['engine'])==1 and h.calls['engine'][0]['max_tokens']==2000
    replay=events(h,ident);assert any(row['type']=='token' for row in replay)
    assert sum(row['type']=='result' for row in replay)==1
    assert admit(h,q,key).json()['id']==ident and len(h.calls['engine'])==1
    assert counts(h)['jobs']==counts(h)['attempts']==counts(h)['settlements']==1 and counts(h)['held']==0
    assert set(h.calls['config'])==set(h.calls['token'])=={'research'} and not h.calls['forbidden']


def test_complete_sg_json_is_full_only_and_pins_both_profiles(studio):
    h=studio;q=quote(h,{'output_preset':'answer-json-v1'}).json();ident=admit(h,q).json()['id']
    done=execute(h,ident)
    assert done['state']=='completed' and done['charged_credits']==20
    assert done['text_profile_sha256']==q['text_profile_sha256']
    assert done['output_profile']==done['result']['structured_output']['output_profile']==q['output_profile']
    assert done['result']['structured_output']['value']=={'answer':ANSWER}
    assert json.loads(done['result']['text'])=={'answer':ANSWER}
    replay=events(h,ident);assert not any(row['type']=='token' for row in replay)
    assert sum(row['type']=='result' for row in replay)==1 and counts(h)['held']==0
    assert len(h.calls['engine'])==1 and h.calls['engine'][0]['max_tokens']==2000


@pytest.mark.parametrize('structured',[False,True])
def test_full_request_accepted_8k_cap_precedes_quote_and_credit_hold(studio,structured):
    h=studio;parameters={'output_preset':'answer-json-v1'} if structured else {}
    h.override=8000;accepted=quote(h,parameters);assert accepted.status_code==201,accepted.text
    h.override=8001
    rejected=quote(h,parameters);assert rejected.status_code==422,rejected.text
    response=admit(h,accepted.json());assert response.status_code in {409,422},response.text
    assert counts(h)=={'quotes':1,'jobs':0,'reservations':0,'attempts':0,'held':0,'settlements':0}
    assert not h.calls['engine'] and not h.calls['forbidden']
    if structured:assert all(row['request']['max_tokens']==2000 for row in h.calls['tokenizer'])


@pytest.mark.parametrize('value',[2001,True,2.5])
def test_output_limit_and_types_reject_before_tokenizer_or_hold(studio,value):
    h=studio;response=quote(h,{'max_output_tokens':value})
    assert response.status_code==422,response.text
    assert not h.calls['tokenizer'] and not h.calls['engine'] and counts(h)['held']==0


def test_profile_withdrawal_between_quote_and_admission_creates_no_hold(studio):
    h=studio;q=quote(h).json();h.cfg['public_text_profile']['enabled']=False
    response=admit(h,q);assert response.status_code==409,response.text
    assert response.json()['error']['code']=='release_withdrawn'
    assert counts(h)['jobs']==counts(h)['held']==counts(h)['attempts']==0


def test_queued_withdrawal_precedes_inference_intent(studio):
    h=studio;accepted=admit(h,quote(h).json());assert accepted.status_code==202,accepted.text
    ident=accepted.json()['id'];h.cfg['public_text_profile']['enabled']=False
    execute(h,ident);assert_empty_hold(h,ident,'failed')
    assert not h.calls['engine'] and counts(h)['attempts']==0


def test_completed_safe_history_is_not_retrospectively_withdrawn_by_health_or_profile(studio):
    h=studio;q=quote(h).json();key=uuid4().hex;ident=admit(h,q,key).json()['id'];done=execute(h,ident)
    for health,enabled in [(False,True),(True,False)]:
        h.health=health;h.cfg['public_text_profile']['enabled']=enabled
        current=read(h,ident);assert current['state']=='completed' and current['result']==done['result']
        assert any(row['type']=='result' for row in events(h,ident))
        assert admit(h,q,key).json()['id']==ident and counts(h)['settlements']==1
    assert len(h.calls['engine'])==1 and counts(h)['held']==0


@pytest.mark.parametrize('endpoint,expected',[('stop','partial'),('cancel','cancelled')])
def test_plain_running_stop_or_cancel_has_explicit_zero_charge_policy(studio,endpoint,expected):
    h=studio;h.release.clear();ident=admit(h,quote(h).json()).json()['id'];thread=execute(h,ident,background=True)
    assert thread is not None;wait_for(lambda:bool(read(h,ident).get('output_text')))
    response=h.client.post('/v1/jobs/'+ident+'/'+endpoint);assert response.status_code==200,response.text
    release(h,thread);value=read(h,ident)
    assert value['state']==expected and value['charged_credits']==0 and value['released_credits']==20
    if endpoint=='stop':assert value['result']['text'] and value['result']['text'] in ANSWER
    else:
        assert value['result'] is None and value.get('output_text','')==''
        assert not any(row['type'] in {'token','result'} for row in events(h,ident))
    assert counts(h)['held']==0 and len(h.calls['engine'])==1


@pytest.mark.parametrize('endpoint',['cancel','stop'])
def test_json_running_cancel_and_legacy_stop_never_deliver_a_prefix(studio,endpoint):
    h=studio;h.release.clear();q=quote(h,{'output_preset':'answer-json-v1'}).json();ident=admit(h,q).json()['id']
    thread=execute(h,ident,background=True);assert thread is not None
    wait_for(lambda:len(h.calls['engine'])==1)
    assert not read(h,ident).get('output_text') and not any(row['type']=='token' for row in events(h,ident))
    assert h.client.post('/v1/jobs/'+ident+'/'+endpoint).status_code==200
    release(h,thread);assert_empty_hold(h,ident,'cancelled')


def test_active_plain_withdrawal_discards_prefix_and_stays_masked_after_restore(studio):
    h=studio;h.release.clear();ident=admit(h,quote(h).json()).json()['id'];thread=execute(h,ident,background=True)
    assert thread is not None;wait_for(lambda:bool(read(h,ident).get('output_text')))
    h.cfg['public_text_profile']['enabled']=False
    assert not any(row['type'] in {'token','result'} for row in events(h,ident))
    release(h,thread);assert_empty_hold(h,ident,'failed')
    assert read(h,ident)['error']['code']=='text_profile_withdrawn'
    h.cfg['public_text_profile']['enabled']=True
    assert_empty_hold(h,ident,'failed');assert len(h.calls['engine'])==1


def test_withdrawal_during_output_check_cannot_publish_or_charge(studio,monkeypatch):
    from services.api import safety
    h=studio;original=safety.check_output
    def withdraw(*args,**kwargs):
        value=original(*args,**kwargs);h.cfg['public_text_profile']['enabled']=False;return value
    monkeypatch.setattr(safety,'check_output',withdraw)
    ident=admit(h,quote(h).json()).json()['id'];execute(h,ident)
    assert_empty_hold(h,ident,'failed')


@pytest.mark.parametrize('mode',['invalid','truncated'])
def test_malformed_native_json_is_never_a_usable_partial(studio,mode):
    h=studio;h.mode=mode;q=quote(h,{'output_preset':'answer-json-v1'}).json();ident=admit(h,q).json()['id']
    execute(h,ident);assert_empty_hold(h,ident,'failed')


def test_foreign_workspace_cannot_read_replay_cancel_or_stop(studio):
    h=studio;q=quote(h).json();ident=admit(h,q).json()['id'];execute(h,ident)
    foreign=TestClient(h.app)
    try:
        login=foreign.post('/v1/auth/dev-session',json={'user_id':'sg_foreign'})
        foreign.headers.update({'Authorization':'Bearer '+login.json()['token'],'X-Workspace-ID':'sg_beta'})
        for path in ['/v1/jobs/'+ident,'/v1/jobs/'+ident+'/events']:
            assert foreign.get(path,params={'follow':False}).status_code==404
        for endpoint in ['cancel','stop']:assert foreign.post('/v1/jobs/'+ident+'/'+endpoint).status_code==404
        assert foreign.post('/v1/jobs',json={'quote_id':q['id']},headers={'Idempotency-Key':uuid4().hex}).status_code==404
    finally:foreign.close()


def test_gpu0_maintenance_and_model_pause_fence_admission_without_hold(studio):
    from services.api import capacity
    h=studio;q=quote(h).json();marker=capacity.maintenance_path(0);marker.parent.mkdir(parents=True);marker.write_text('{}')
    response=admit(h,q);assert response.status_code==503,response.text
    marker.unlink()
    with h.db.transaction() as conn:
        conn.execute("INSERT INTO operations_controls(scope,resource_id,paused,unsafe,reason_code,operator_id) VALUES('model',%s,true,false,'independent_fixture','sg_owner')",(h.cfg['model_id'],))
    response=admit(h,q);assert response.status_code==503,response.text
    assert counts(h)['jobs']==counts(h)['held']==0 and not h.calls['engine']


def test_sg_admission_reserves_research_pool_and_full_public_context(studio):
    from services.workers.gpu_policy import physical_device
    from services.api import capacity
    h=studio;q=quote(h).json();assert physical_device(q)==0
    required=capacity.requirements(q)
    assert required['pool_id']=='gpu-research' and required['task_queue']=='research' and required['context_tokens']==10000
    with h.db.transaction() as conn:conn.execute("UPDATE resource_pools SET max_admitted_tokens=10000 WHERE id='gpu-research'")
    first=admit(h,q);assert first.status_code==202,first.text
    second=admit(h,quote(h).json());assert second.status_code==429,second.text
    assert second.json()['error']['code']=='overloaded' and counts(h)['jobs']==1
    assert h.client.post('/v1/jobs/'+first.json()['id']+'/cancel').status_code==200
    assert counts(h)['held']==0


def test_running_sg_and_legacy_interactive_gpu_jobs_share_physical_zero(studio):
    """A retained accepted vLLM envelope is an owned DB fixture, never executed."""
    from services.api import worker
    from services.api.db import jsonb
    h=studio;first=admit(h,quote(h).json()).json()['id']
    claimed=worker.claim('research',first);assert claimed is not None
    fixture=h.client.post('/v1/quotes',json={'project_id':h.project,'capability_id':'text-standard',
        'input':{'prompt':'A retained legacy interactive admission.'},'parameters':{}})
    assert fixture.status_code==201,fixture.text
    second=admit(h,fixture.json()).json()['id']
    with h.db.transaction() as conn:
        payload=conn.execute('SELECT payload FROM jobs WHERE id=%s',(second,)).fetchone()['payload']
        payload.update(route='native-vllm-text',capability_id='text-qwen35-9b',environment_profile='gpu-staging')
        conn.execute('UPDATE jobs SET payload=%s WHERE id=%s',(jsonb(payload),second))
        conn.execute("UPDATE job_capacity SET pool_id='gpu-text',task_queue='interactive',context_tokens=10000,estimated_gpu_millis=180000,work_units=180000 WHERE job_id=%s",(second,))
        conn.execute("UPDATE outbox SET task_queue='interactive' WHERE job_id=%s",(second,))
    assert worker.claim('interactive',second) is None
    assert h.client.post('/v1/jobs/'+first+'/cancel').status_code==200
    assert worker.claim('interactive',second) is not None
    assert h.client.post('/v1/jobs/'+second+'/cancel').status_code==200
    assert counts(h)['held']==0 and not h.calls['engine']
