"""Independent fixed-preset public API/ledger checks with real isolated PG schemas.

Synthetic fixture results exercise publication boundaries; no native engine,
tokenizer, provider, Docker or model qualification is implied.
"""
from copy import deepcopy
import json
import os
from pathlib import Path
from uuid import uuid4

from fastapi.testclient import TestClient
import psycopg
from psycopg import sql
from psycopg.conninfo import make_conninfo
import pytest

PRESET='answer-json-v1'
SCHEMA_DIGEST='3d2d881ceee329e1ebde091027eb7aecd874f2446b5fc7e3bc822d21377d15cc'


@pytest.fixture
def owner(tmp_path,monkeypatch,request):
    base=os.getenv('TULSHE_VERIFY_DATABASE_URL')
    if not base:pytest.skip('An explicit disposable-schema PostgreSQL verification DSN is required.')
    schema='qa_fixed_json_'+uuid4().hex
    with psycopg.connect(base,autocommit=True) as conn:conn.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(schema)))
    def cleanup():
        with psycopg.connect(base,autocommit=True) as conn:conn.execute(sql.SQL('DROP SCHEMA {} CASCADE').format(sql.Identifier(schema)))
    request.addfinalizer(cleanup)
    from services.api import config,db,billing
    assert config.ROOT==Path(__file__).resolve().parents[3]
    monkeypatch.setattr(config,'DATABASE_URL',make_conninfo(base,options='-csearch_path='+schema))
    monkeypatch.setattr(config,'DATA_ROOT',tmp_path)
    monkeypatch.setattr(config,'PROFILE','cpu-dev')
    for name,value in {'TULSHE_FIXED_JSON_FIXTURE_ENABLED':'1','TULSHE_TEXT_ENABLED':'0',
        'TULSHE_IMAGE_ENABLED':'0','TULSHE_MEDIA_ENABLED':'0','TULSHE_RESEARCH_ENABLED':'0',
        'TULSHE_PROVIDER_ENABLED':'0','TULSHE_OBJECT_ENCRYPTION':'0','TULSHE_SAFETY_MODE':'development',
        'TULSHE_WRITER_FENCE_REQUIRED':'0','CUDA_VISIBLE_DEVICES':'','NVIDIA_VISIBLE_DEVICES':'void'}.items():monkeypatch.setenv(name,value)
    db.migrate()
    with db.transaction() as conn:
        for user,workspace,role in [('json_owner','json_workspace','owner'),('json_foreign','json_other','owner')]:
            conn.execute("INSERT INTO users(id,email,name,allowance_issued) VALUES(%s,%s,'JSON fixture',true)",(user,user+'@example.test'))
            conn.execute("INSERT INTO workspaces(id,name,plan) VALUES(%s,'JSON fixture','creator')",(workspace,))
            conn.execute('INSERT INTO memberships(workspace_id,user_id,role) VALUES(%s,%s,%s)',(workspace,user,role))
            billing.grant(conn,workspace,'allowance',1000,'json-qa-'+workspace)
    from services.api.main import app
    client=TestClient(app);request.addfinalizer(client.close)
    login=client.post('/v1/auth/dev-session',json={'user_id':'json_owner'});assert login.status_code==200
    client.headers.update({'Authorization':'Bearer '+login.json()['token'],'X-Workspace-ID':'json_workspace'})
    project=client.post('/v1/projects',json={'name':'Fixed JSON verification'}).json()['id']
    return {'client':client,'db':db,'project':project,'app':app,'monkeypatch':monkeypatch,'schema':schema}


def quote(owner,*,parameters=None,prompt='A public synthetic JSON test question.'):
    return owner['client'].post('/v1/quotes',json={'project_id':owner['project'],'capability_id':'text-standard',
        'input':{'prompt':prompt},'parameters':{'output_preset':PRESET} if parameters is None else parameters})


def submit(owner,value,key=None):
    return owner['client'].post('/v1/jobs',json={'quote_id':value['id']},headers={'Idempotency-Key':key or uuid4().hex})


def canonical(owner,ident):return owner['client'].get('/v1/jobs/'+ident).json()


def counts(owner):
    with owner['db'].transaction() as conn:
        return {name:conn.execute(query).fetchone()['n'] for name,query in {
            'quotes':'SELECT count(*) n FROM quotes','jobs':'SELECT count(*) n FROM jobs',
            'reservations':'SELECT count(*) n FROM reservations','attempts':'SELECT count(*) n FROM inference_attempts',
            'held':"SELECT COALESCE(sum(held),0) n FROM credit_lots WHERE workspace_id='json_workspace'"}.items()}


def execute(owner,ident):
    from services.api import worker
    job=worker.claim('interactive',ident);assert job is not None
    worker.execute(job)
    return canonical(owner,ident)


def events(owner,ident):
    with owner['db'].transaction() as conn:return conn.execute('SELECT type,data FROM job_events WHERE job_id=%s ORDER BY sequence',(ident,)).fetchall()


def assert_no_public_json(owner,ident,state='failed'):
    job=canonical(owner,ident)
    assert job['state']==state and job['result'] is None and not job.get('output_text')
    assert job['charged_credits']==0 and job['released_credits']==job['max_credits']==20
    assert counts(owner)['held']==0
    for event in events(owner,ident):
        assert event['type'] not in {'token','result','structured_output'}
        assert 'structured_output' not in event['data']
    feed=owner['client'].get('/v1/jobs/'+ident+'/events',params={'follow':False})
    assert feed.status_code==200
    assert not any(json.loads(line[5:])['type'] in {'token','result','structured_output'}
        for line in feed.text.splitlines() if line.startswith('data:'))


def test_default_off_preset_cannot_quote_or_reserve(owner,monkeypatch):
    monkeypatch.delenv('TULSHE_FIXED_JSON_FIXTURE_ENABLED')
    catalog=owner['client'].get('/v1/capabilities').json()['capabilities']
    assert all(not value.get('output_presets') for value in catalog)
    response=quote(owner);assert response.status_code==422,response.text
    assert response.json()['error']['code']=='output_preset_unavailable'
    assert counts(owner)=={'quotes':0,'jobs':0,'reservations':0,'attempts':0,'held':0}


def test_only_registered_fixture_advertises_fixed_preset(owner):
    catalog=owner['client'].get('/v1/capabilities').json()['capabilities']
    supported=[value for value in catalog if value.get('output_presets')]
    assert [value['id'] for value in supported]==['text-standard']
    assert supported[0]['output_presets'][0]['preset_id']==PRESET
    assert supported[0]['output_presets'][0]['schema_sha256']==SCHEMA_DIGEST
    assert 'synthetic' in supported[0]['output_presets'][0]['label'].lower()


def test_client_cannot_supply_native_or_synthetic_profile_authority(owner):
    response=owner['client'].post('/v1/quotes',json={'project_id':owner['project'],
        'capability_id':'text-standard','input':{'prompt':'No caller-supplied runtime authority.'},
        'parameters':{'output_preset':PRESET},
        'output_profile':{'synthetic':False,'preset_id':PRESET,'schema_sha256':SCHEMA_DIGEST}})
    assert response.status_code==422,response.text
    assert counts(owner)=={'quotes':0,'jobs':0,'reservations':0,'attempts':0,'held':0}


@pytest.mark.parametrize('parameters',[
    {'output_preset':'arbitrary-json'}, {'output_preset':PRESET,'json_schema':{'type':'object'}},
    {'output_preset':PRESET,'tools':[{'name':'read_tenant_files'}]},
    {'output_preset':PRESET,'tool_choice':'auto'},
    {'output_preset':PRESET,'response_format':{'type':'json_object'}},
])
def test_unapproved_schema_and_tool_authority_never_reaches_admission(owner,parameters):
    response=quote(owner,parameters=parameters);assert response.status_code==422,response.text
    assert counts(owner)=={'quotes':0,'jobs':0,'reservations':0,'attempts':0,'held':0}


def test_schema_system_overhead_is_bounded_before_quote_or_hold(owner):
    catalog=owner['client'].get('/v1/capabilities').json()['capabilities']
    cap=next(value for value in catalog if value['id']=='text-standard')
    prompt='x'*(cap['limits']['max_input_tokens']-128)
    plain=quote(owner,prompt=prompt,parameters={});assert plain.status_code in {200,201},plain.text
    response=quote(owner,prompt=prompt);assert response.status_code==422,response.text
    assert counts(owner)=={'quotes':1,'jobs':0,'reservations':0,'attempts':0,'held':0}


def test_native_full_request_count_uses_public_accepted_cap_before_quote_or_hold(owner,monkeypatch):
    """Real preflight/normalizer, injected tokenizer; no model/engine requests."""
    from types import SimpleNamespace
    import httpx
    from services.api import catalog,jobs,fixed_json
    from services.workers import text_registry,text_client
    from services.workers.test_fixed_json import native_fixture
    cfg=native_fixture();cfg['max_input_tokens']=9000
    cfg['fixed_json_profile']['runtime_settings_sha256']=fixed_json.protocol.digest(fixed_json.protocol.runtime_settings(cfg))
    cap=deepcopy(next(c for c in catalog.capabilities('creator')['capabilities'] if c['id']=='text-standard'))
    cap.update(model_id=cfg['model_id'],release_id=cfg['release_id'],route='native-vllm-text',
        environment_profile='gpu-staging',checkpoint_digest=cfg['checkpoint_digest'],runtime_image_digest=cfg['image_digest'],
        tokenizer_digest=cfg['tokenizer_digest'],template_digest=cfg['template_digest'],upstream_revision=cfg['upstream_revision'])
    cap['limits'].update(max_input_tokens=8000,max_output_tokens=512)
    monkeypatch.setenv('TULSHE_TEXT_ENABLED','1')
    monkeypatch.setattr(text_registry,'configuration',lambda profile='interactive':deepcopy(cfg))
    monkeypatch.setattr(text_registry,'token',lambda profile='interactive':'synthetic-only-test-token-'*3)
    monkeypatch.setattr(jobs,'capabilities',lambda *args,**kwargs:{'capabilities':[fixed_json.decorate(cap)]})
    token_count=[8000];requests=[];engine=[]
    def tokenize(request):
        assert request.url.path=='/tokenize/fixed-json'
        value=json.loads(request.content);requests.append(value)
        fixed_json.protocol.validate_tokenizer_request(value['request'],cfg,value['output_profile'])
        return httpx.Response(200,json={'tokens':[7]*token_count[0],'count':token_count[0],
            'max_model_len':10000,'request_sha256':fixed_json.protocol.digest(value['request']),
            'output_profile':value['output_profile']})
    monkeypatch.setattr(text_client,'httpx',SimpleNamespace(Client=lambda **kwargs:httpx.Client(**kwargs,transport=httpx.MockTransport(tokenize))))
    def forbidden(*args,**kwargs):engine.append(True);raise AssertionError('No inference is permitted in preflight.')
    monkeypatch.setattr(text_client,'generate_text',forbidden)
    accepted=quote(owner,prompt='A short prompt with injected full request tokenization.')
    assert accepted.status_code==201,accepted.text
    with owner['db'].transaction() as conn:ledger_before=conn.execute('SELECT count(*) n FROM journals').fetchone()['n']
    token_count[0]=8001
    admission=submit(owner,accepted.json())
    assert admission.status_code==409,admission.text
    assert admission.json()['error']['code']=='release_withdrawn'
    response=quote(owner,prompt='A short prompt with injected full request tokenization.')
    assert response.status_code==422,response.text
    assert response.json()['error']['code']=='output_preset_unavailable'
    assert response.json()['error']['details']['reason_code']=='TOKEN_LIMIT'
    assert len(requests)==3 and not engine
    assert all(row['request']['max_tokens']==512 for row in requests)
    assert counts(owner)=={'quotes':1,'jobs':0,'reservations':0,'attempts':0,'held':0}
    with owner['db'].transaction() as conn:
        assert conn.execute('SELECT count(*) n FROM journals').fetchone()['n']==ledger_before
        assert conn.execute("SELECT sum(available) n FROM credit_lots WHERE workspace_id='json_workspace'").fetchone()['n']==1000


def test_profile_drift_rejects_admission_before_any_hold_or_attempt(owner,monkeypatch):
    value=quote(owner).json();assert value['output_profile']['schema_sha256']==SCHEMA_DIGEST
    from services.api import fixed_json
    original=fixed_json.resolve
    def changed(cap):
        profile=deepcopy(original(cap));profile['parser_profile_sha256']='0'*64;return profile
    monkeypatch.setattr(fixed_json,'resolve',changed)
    response=submit(owner,value);assert response.status_code==409,response.text
    assert response.json()['error']['code']=='release_withdrawn'
    assert counts(owner)=={'quotes':1,'jobs':0,'reservations':0,'attempts':0,'held':0}


def test_profile_withdrawal_while_capacity_check_blocks_cannot_create_a_hold(owner,monkeypatch):
    from services.api import capacity
    value=quote(owner).json()
    with owner['db'].transaction() as conn:
        before=conn.execute('SELECT count(*) n FROM journals').fetchone()['n']
    original=capacity.check;checks=[]
    def withdraw_after_check(*args,**kwargs):
        resource=original(*args,**kwargs);checks.append(True)
        monkeypatch.setenv('TULSHE_FIXED_JSON_FIXTURE_ENABLED','0')
        return resource
    monkeypatch.setattr(capacity,'check',withdraw_after_check)
    response=submit(owner,value)
    assert checks==[True] and response.status_code==409,response.text
    assert response.json()['error']['code']=='release_withdrawn'
    assert counts(owner)=={'quotes':1,'jobs':0,'reservations':0,'attempts':0,'held':0}
    with owner['db'].transaction() as conn:
        assert conn.execute('SELECT count(*) n FROM journals').fetchone()['n']==before
        assert conn.execute("SELECT sum(available) n FROM credit_lots WHERE workspace_id='json_workspace'").fetchone()['n']==1000


def test_flag_withdrawal_during_preflight_cannot_mint_a_quote(owner,monkeypatch):
    from services.api import fixed_json
    original=fixed_json.preflight
    def withdraw(*args,**kwargs):
        value=original(*args,**kwargs);monkeypatch.setenv('TULSHE_FIXED_JSON_FIXTURE_ENABLED','0');return value
    monkeypatch.setattr(fixed_json,'preflight',withdraw)
    assert quote(owner).status_code==422
    assert counts(owner)=={'quotes':0,'jobs':0,'reservations':0,'attempts':0,'held':0}


def test_withdrawn_queued_profile_fails_before_fixture_execution_or_inference_intent(owner,monkeypatch):
    from services.api import fixed_json
    accepted=submit(owner,quote(owner).json()).json();calls=[]
    def forbidden(payload):calls.append(payload);raise AssertionError('Withdrawn JSON must not execute.')
    monkeypatch.setattr(fixed_json,'fixture_result',forbidden)
    monkeypatch.setenv('TULSHE_FIXED_JSON_FIXTURE_ENABLED','0')
    execute(owner,accepted['id']);assert_no_public_json(owner,accepted['id'])
    assert not calls and counts(owner)['attempts']==0


def test_complete_json_pins_profile_replays_one_charge_and_enforces_workspace(owner):
    value=quote(owner).json();profile=value['output_profile'];assert profile['synthetic'] is True
    assert (profile['engine'],profile['model_id'],profile['release_id'])==('fixture-vllm','text-standard','fixture-text-v1')
    assert profile['tokenizer_protocol']=='fixed-json-fixture-v1'
    for name in ['checkpoint_digest','tokenizer_digest','template_digest','parser_profile_sha256',
            'runtime_settings_sha256','tokenizer_policy_sha256','tokenizer_evidence_sha256']:
        assert len(profile[name])==64 and set(profile[name])<=set('0123456789abcdef')
    assert profile['image_digest'].startswith('sha256:') and len(profile['upstream_revision'])==40
    key=uuid4().hex;first=submit(owner,value,key);assert first.status_code==202,first.text
    ident=first.json()['id'];assert submit(owner,value,key).json()['id']==ident
    done=execute(owner,ident);structured=done['result']['structured_output']
    assert done['state']=='completed' and done['charged_credits']==20 and done['released_credits']==0
    assert done['output_profile']==structured['output_profile']==profile
    assert set(structured['value'])=={'answer'} and isinstance(structured['value']['answer'],str)
    assert done['result']['text']==json.dumps(structured['value'],ensure_ascii=False,sort_keys=True,separators=(',',':'))
    assert submit(owner,value,key).json()['id']==ident and canonical(owner,ident)==done
    history=owner['client'].get('/v1/jobs').json()['items'];assert next(job for job in history if job['id']==ident)['result']==done['result']
    assert not any(event['type']=='token' for event in events(owner,ident))
    assert sum(event['type']=='result' for event in events(owner,ident))==1
    feed=owner['client'].get('/v1/jobs/'+ident+'/events',params={'follow':False});assert feed.status_code==200
    replay=[json.loads(line[5:]) for line in feed.text.splitlines() if line.startswith('data:')]
    assert [event['data']['structured_output'] for event in replay if event['type']=='result']==[structured]
    assert not any(event['type']=='token' for event in replay)
    caught_up=owner['client'].get('/v1/jobs/'+ident+'/events',params={'follow':False},headers={'Last-Event-ID':replay[-1]['id']})
    assert caught_up.status_code==200 and 'data:' not in caught_up.text
    with owner['db'].transaction() as conn:assert conn.execute('SELECT count(*) n FROM journals WHERE operation_id=%s',('settle:'+ident,)).fetchone()['n']==1
    foreign=TestClient(owner['app'])
    try:
        login=foreign.post('/v1/auth/dev-session',json={'user_id':'json_foreign'})
        foreign.headers.update({'Authorization':'Bearer '+login.json()['token'],'X-Workspace-ID':'json_other'})
        assert foreign.get('/v1/jobs/'+ident).status_code==404
        assert foreign.get('/v1/jobs/'+ident+'/events').status_code==404
        assert foreign.post('/v1/jobs',json={'quote_id':value['id']},headers={'Idempotency-Key':uuid4().hex}).status_code==404
    finally:foreign.close()
    assert counts(owner)['jobs']==1 and counts(owner)['held']==0


@pytest.mark.parametrize('failure',['extra-field','wrong-type','text-mismatch','profile-mismatch','truncated'])
def test_invalid_or_truncated_result_publishes_no_json_and_releases_every_credit(owner,monkeypatch,failure):
    from services.api import fixed_json
    def invalid(accepted):
        if failure=='truncated':raise fixed_json.protocol.FixedJSONError('STRUCTURED_INCOMPLETE')
        value={'answer':42} if failure=='wrong-type' else {'answer':'Synthetic invalid-output test'}
        if failure=='extra-field':value['tool']={'name':'unauthorized_operation'}
        profile=deepcopy(accepted['output_profile'])
        if failure=='profile-mismatch':profile['tokenizer_policy_sha256']='0'*64
        text='{"answer":' if failure=='text-mismatch' else json.dumps(value,sort_keys=True,separators=(',',':'))
        return {'text':text,'structured_output':{'value':value,'output_profile':profile}}
    monkeypatch.setattr(fixed_json,'fixture_result',invalid)
    accepted=submit(owner,quote(owner).json()).json();execute(owner,accepted['id'])
    assert_no_public_json(owner,accepted['id'])


def test_real_fixture_output_ceiling_can_only_fail_not_publish_a_truncated_object(owner):
    value=quote(owner,parameters={'output_preset':PRESET,'max_output_tokens':1})
    assert value.status_code==201,value.text
    accepted=submit(owner,value.json()).json();execute(owner,accepted['id'])
    assert_no_public_json(owner,accepted['id'])


@pytest.mark.parametrize('endpoint',['cancel','stop'])
def test_json_cancellation_never_turns_into_an_incomplete_partial(owner,endpoint):
    accepted=submit(owner,quote(owner).json()).json()
    response=owner['client'].post('/v1/jobs/'+accepted['id']+'/'+endpoint,json={});assert response.status_code==200,response.text
    assert_no_public_json(owner,accepted['id'],'cancelled')


def test_cancellation_during_fixture_generation_discards_a_valid_late_result(owner,monkeypatch):
    from services.api import fixed_json
    original=fixed_json.fixture_result
    value=quote(owner).json();accepted=submit(owner,value).json();ident=accepted['id']
    def cancel_then_return(payload):
        response=owner['client'].post('/v1/jobs/'+ident+'/cancel',json={});assert response.status_code==200
        return original(payload)
    monkeypatch.setattr(fixed_json,'fixture_result',cancel_then_return)
    execute(owner,ident);assert_no_public_json(owner,ident,'cancelled')


def test_unicode_and_html_are_data_in_the_complete_canonical_json(owner,monkeypatch):
    from services.api import fixed_json
    answer='বাংলা e\u0301 🙂 <script>globalThis.__qaXss=1</script>'
    def unicode_result(payload):
        value={'answer':answer}
        return {'text':json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=False),
            'structured_output':{'value':value,'output_profile':deepcopy(payload['output_profile'])}}
    monkeypatch.setattr(fixed_json,'fixture_result',unicode_result)
    accepted=submit(owner,quote(owner).json()).json();done=execute(owner,accepted['id'])
    assert done['state']=='completed' and done['result']['structured_output']['value']=={'answer':answer}
    assert json.loads(done['result']['text'])=={'answer':answer}
    assert not any(event['type']=='token' for event in events(owner,accepted['id']))
