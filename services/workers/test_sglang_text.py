"""Public SGLang mechanics with CPU-only injected transports, not qualification."""
import ast
from copy import deepcopy
import json
from pathlib import Path
import sqlite3
from types import SimpleNamespace

import httpx
import pytest

from . import fixed_json, sglang_text as sg, text_client, text_preflight, text_registry
from .text_adapter import TextAdapterError
from .test_fixed_json import native_fixture


def qualified_fixture():
    """Explicit synthetic facts, never written to a deployment configuration."""
    cfg=native_fixture('sglang')
    cfg.update(sg.PINS)
    cfg.update(base_url='http://127.0.0.1:18003',tokenizer_base_url='http://127.0.0.1:18004',
               max_input_tokens=30000,max_output_tokens=6000,context_window=32768)
    cfg['parser_profile']['pins']={key:cfg[key] for key in fixed_json.PINS}
    cfg['fixed_json_profile'].update(pins={key:cfg[key] for key in fixed_json.PINS},
        parser_profile_sha256=fixed_json.digest(cfg['parser_profile']),
        runtime_settings_sha256=fixed_json.digest(fixed_json.runtime_settings(cfg)))
    cfg['public_text_profile']={
        'version':1,'enabled':True,'qualified':True,'route':sg.ROUTE,
        'capability_id':sg.CAPABILITY_ID,'precision':'bfloat16','pins':deepcopy(sg.PINS),
        'runtime_settings_sha256':sg.digest(sg.runtime_settings(cfg)),
        'limits':deepcopy(sg.LIMITS),'tokenizer_policy_sha256':sg.TOKENIZER_POLICY_SHA256,
        'tokenizer_evidence_sha256':'e'*64,'evidence_sha256':'f'*64,
    }
    return cfg


@pytest.fixture
def delayed_sg_discovery(monkeypatch):
    """Real CPU loopback HTTP with synthetic authority; never native proof.

    The installed native SGLang health handler polls at one-second intervals.
    A 550ms response distinguishes the old 350ms deadline without a GPU/model.
    """
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    import threading
    import time
    cfg=qualified_fixture()
    state=SimpleNamespace(cfg=cfg,paths=[],authorizations=[],client_options=[],
                          delay=.55,health_status=200,model=cfg['model_id'])
    secret='synthetic-sg-delayed-private-token-'*3
    class Handler(BaseHTTPRequestHandler):
        protocol_version='HTTP/1.1'
        def do_GET(self):
            state.paths.append(self.path)
            state.authorizations.append(self.headers.get('Authorization'))
            if self.path=='/health':
                time.sleep(state.delay);status=state.health_status;body=b''
            elif self.path=='/v1/models':
                status=200;body=json.dumps({'data':[{'id':state.model}]}).encode()
            else:
                status=404;body=b''
            self.send_response(status)
            self.send_header('Content-Length',str(len(body)))
            self.send_header('Content-Type','application/json')
            self.end_headers()
            try:self.wfile.write(body)
            except (BrokenPipeError,ConnectionResetError):pass
        def log_message(self,*args):pass
    server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
    thread=threading.Thread(target=lambda:server.serve_forever(poll_interval=.01),daemon=True)
    cfg['base_url']='http://127.0.0.1:'+str(server.server_port)
    cfg['public_text_profile']['runtime_settings_sha256']=sg.digest(sg.runtime_settings(cfg))
    monkeypatch.setenv(sg.ENABLE_FLAG,'1')
    def configuration(profile='interactive'):
        assert profile=='research'
        return deepcopy(cfg)
    monkeypatch.setattr(text_registry,'configuration',configuration)
    monkeypatch.setattr(text_registry,'token',lambda profile='interactive':secret if profile=='research' else '')
    original=httpx.Client
    def client(**options):
        state.client_options.append(options)
        return original(**options)
    monkeypatch.setattr(httpx,'Client',client)
    state.secret=secret
    thread.start()
    try:yield state
    finally:
        server.shutdown();server.server_close();thread.join(timeout=2)
        assert not thread.is_alive()


def test_discovery_accepts_delayed_health_without_relaxing_connect_or_pool(delayed_sg_discovery):
    import time
    state=delayed_sg_discovery
    started=time.monotonic();cap=sg.capability(30);elapsed=time.monotonic()-started
    assert elapsed>=.5 and cap['available'] is True
    assert cap['text_profile_sha256']==sg.digest(state.cfg['public_text_profile'])
    assert state.paths==['/health','/v1/models']
    assert state.authorizations==['Bearer '+state.secret]*2
    assert len(state.client_options)==1
    timeout=state.client_options[0]['timeout']
    assert (timeout.connect,timeout.pool,timeout.write)==(.35,.35,.35)
    assert timeout.read==3.0
    assert state.client_options[0]['follow_redirects'] is False
    assert state.client_options[0]['trust_env'] is False


@pytest.mark.parametrize('failure',['wrong_model','health_http_error','invalid_profile'])
def test_delayed_discovery_preserves_model_http_and_authority_guards(delayed_sg_discovery,failure):
    state=delayed_sg_discovery
    if failure=='wrong_model':state.model='wrong-model'
    elif failure=='health_http_error':state.health_status=503
    else:state.cfg['public_text_profile']['qualified']=False
    cap=sg.capability(30)
    assert cap['available'] is False and 'text_profile_sha256' not in cap
    if failure=='invalid_profile':
        assert state.paths==[] and state.client_options==[]
    else:
        assert state.paths==(['/health'] if failure=='health_http_error' else ['/health','/v1/models'])
        assert all(value=='Bearer '+state.secret for value in state.authorizations)


def accepted(cfg):
    return {'capability_id':sg.CAPABILITY_ID,'route':sg.ROUTE,**sg.MODEL_PIN,
            'limits':deepcopy(sg.LIMITS),'text_profile_sha256':sg.digest(cfg['public_text_profile'])}


@pytest.fixture
def sg_bridge(tmp_path,monkeypatch):
    cfg=qualified_fixture()
    seen=SimpleNamespace(cfg=cfg,requests=[],engine=[],token_count=19,withdraw=None,
                         health_ok=True,answer='Synthetic SGLang answer',finish='stop',
                         health_body=b'',models_body=None,models=None)
    monkeypatch.setenv(sg.ENABLE_FLAG,'1')
    def configuration(profile='interactive'):
        assert profile=='research'
        return deepcopy(cfg)
    monkeypatch.setattr(text_registry,'configuration',configuration)
    monkeypatch.setattr(text_registry,'token',lambda profile='interactive':'synthetic-sg-private-token-'*3 if profile=='research' else '')
    seen.journal=tmp_path/'attempts.sqlite'
    monkeypatch.setenv('TULSHE_TEXT_ATTEMPT_DB',str(seen.journal))
    original_sync=httpx.Client;original_async=httpx.AsyncClient
    def private(request):
        assert request.headers['authorization']=='Bearer '+'synthetic-sg-private-token-'*3
        seen.requests.append((request.url.path,json.loads(request.content) if request.content else None))
        if request.url.path=='/health':return httpx.Response(200 if seen.health_ok else 503,content=seen.health_body)
        if request.url.path=='/v1/models':
            if seen.models_body is not None:return httpx.Response(200,content=seen.models_body)
            return httpx.Response(200,json={'data':seen.models if seen.models is not None else [{'id':cfg['model_id']}]})
        body=json.loads(request.content)
        assert request.url.path in {'/tokenize','/tokenize/fixed-json'}
        if request.url.path=='/tokenize/fixed-json':
            fixed_json.validate_tokenizer_request(body['request'],cfg,body['output_profile'])
        else:
            assert body=={'model':cfg['model_id'],'messages':[{'role':'user','content':'Public fixture'}],
                'add_generation_prompt':True,'add_special_tokens':False,
                'chat_template_kwargs':{'enable_thinking':False}}
        result={'tokens':list(range(seen.token_count)),'count':seen.token_count,
                'max_model_len':cfg['context_window']}
        if request.url.path=='/tokenize/fixed-json':
            result.update(request_sha256=fixed_json.digest(body['request']),output_profile=body['output_profile'])
        if seen.withdraw:seen.withdraw('tokenizer')
        return httpx.Response(200,json=result)
    def engine(request):
        assert request.url.path=='/v1/chat/completions'
        body=json.loads(request.content);seen.engine.append(body)
        rows=[{'choices':[{'delta':{'content':seen.answer},'finish_reason':None}]},
              {'choices':[{'delta':{},'finish_reason':seen.finish}]},
              {'choices':[],'usage':{'prompt_tokens':seen.token_count,'completion_tokens':5,
                                    'total_tokens':seen.token_count+5}}]
        class Stream(httpx.AsyncByteStream):
            async def __aiter__(self):
                for index,row in enumerate(rows):
                    if seen.withdraw:seen.withdraw('stream'+str(index))
                    yield ('data: '+json.dumps(row)+'\n\n').encode()
                if seen.withdraw:seen.withdraw('done')
                yield b'data: [DONE]\n\n'
            async def aclose(self):seen.closed=True
        return httpx.Response(200,stream=Stream(),headers={'content-type':'text/event-stream'})
    monkeypatch.setattr(httpx,'Client',lambda **kwargs:original_sync(**{**kwargs,'transport':kwargs.get('transport') or httpx.MockTransport(private)}))
    monkeypatch.setattr(httpx,'AsyncClient',lambda **kwargs:original_async(**kwargs,transport=httpx.MockTransport(engine)))
    seen.profile=lambda:sg.digest(cfg['public_text_profile'])
    return seen


def generate(bridge,**kwargs):
    return text_client.generate_text('Public fixture',{'max_output_tokens':32},
        job_id='sg_fixture_job',workspace_id='sg_fixture_workspace',runtime_profile='research',
        text_profile_sha256=bridge.profile(),limits={'input_tokens':8000,'output_tokens':32},**kwargs)


def test_exact_bf16_pins_match_research_source_without_importing_retrieval():
    source=Path(__file__).resolve().parents[1]/'research'/'model.py'
    assignments=[node for node in ast.parse(source.read_text()).body if isinstance(node,ast.Assign)
                 and any(isinstance(target,ast.Name) and target.id=='MODEL_PIN' for target in node.targets)]
    assert len(assignments)==1 and ast.literal_eval(assignments[0].value)==sg.MODEL_PIN


def test_missing_flag_or_operator_record_never_discovers_or_calls_health(sg_bridge,monkeypatch):
    profile=sg_bridge.profile()
    monkeypatch.delenv(sg.ENABLE_FLAG)
    cap=sg.capability(7)
    assert cap['available'] is False and 'text_profile_sha256' not in cap and not sg_bridge.requests
    monkeypatch.setenv(sg.ENABLE_FLAG,'1');sg_bridge.cfg.pop('public_text_profile')
    assert sg.capability(7)['available'] is False and not sg_bridge.requests
    with pytest.raises(TextAdapterError):
        text_client.generate_text('Public fixture',job_id='missing_sg_profile',workspace_id='sg_fixture_workspace',
            runtime_profile='research',text_profile_sha256=profile)
    assert not sg_bridge.engine and not sg_bridge.journal.exists()


@pytest.mark.parametrize('field,value',[
    ('version',True),('enabled',1),('qualified',1),('precision','fp8'),
    ('tokenizer_evidence_sha256','invalid'),('evidence_sha256','invalid'),
    ('limits',{'max_input_tokens':8000.0,'max_output_tokens':2000}),
    ('tokenizer_policy_sha256','0'*64),('unknown','not allowed'),
])
def test_operator_attestation_is_strict(sg_bridge,field,value):
    sg_bridge.cfg['public_text_profile'][field]=value
    with pytest.raises(TextAdapterError):sg.configuration()


@pytest.mark.parametrize('field,value',[
    ('engine','vllm'),('image_digest','sha256:'+'0'*64),('max_input_tokens',7999),
    ('max_output_tokens',1999),('context_window',9999),('concurrency',True),
    ('chat_template_kwargs',{'enable_thinking':0}),('cache_mode','shared'),
    ('parser_settings',{'changed':True}),('base_url','https://example.test'),
])
def test_pin_or_runtime_drift_requires_new_explicit_attestation(sg_bridge,field,value):
    sg_bridge.cfg[field]=value
    with pytest.raises(TextAdapterError):sg.configuration()


@pytest.mark.parametrize('context,reserved,valid',[(10000,0,True),(10001,1,True),
    (9999,0,False),(10000,1,False),(10000.0,0,False)])
def test_operator_profile_must_fit_the_entire_public_sku(sg_bridge,context,reserved,valid):
    sg_bridge.cfg.update(context_window=context,reserved_context_tokens=reserved)
    if type(context) is int:
        sg_bridge.cfg['public_text_profile']['runtime_settings_sha256']=sg.digest(sg.runtime_settings(sg_bridge.cfg))
    if valid:
        assert sg.configuration()['text_profile_sha256']==sg_bridge.profile()
    else:
        with pytest.raises(TextAdapterError):sg.configuration()


def test_runtime_settings_resolve_identical_raw_and_runtime_defaults():
    from .text_adapter import RuntimeConfig
    cfg=qualified_fixture()
    for name in ('max_input_tokens','max_output_tokens','context_window',
                 'reserved_context_tokens','concurrency','cache_tiers','health_path','idle_timeout_seconds'):
        cfg.pop(name,None)
    runtime=RuntimeConfig(**{key:value for key,value in cfg.items() if key in RuntimeConfig.__dataclass_fields__})
    assert sg.runtime_settings(cfg)==sg.runtime_settings(runtime)
    detached=sg.runtime_settings(cfg);detached['chat_template_kwargs']['enable_thinking']=True
    assert cfg['chat_template_kwargs']['enable_thinking'] is False


def test_available_discovery_has_no_search_dependency_and_is_explicit_only(sg_bridge):
    cap=sg.capability(30)
    assert cap['available'] is True and cap['qualified'] is False and cap['auto_eligible'] is False
    assert cap['limits']==sg.LIMITS and cap['price_credits']==20 and cap['retention_days']==30
    assert [path for path,_ in sg_bridge.requests]==['/health','/v1/models']
    assert sg.assert_current(cap)['text_profile_sha256']==cap['text_profile_sha256']
    sg_bridge.health_ok=False
    assert sg.capability(30)['available'] is False


@pytest.mark.parametrize('field,value',[
    ('health_body',b'x'*1048577),('models_body',b'x'*1048577),
    ('models_body',b'not-json'),('models',[{'id':'synthetic'}]*129),
    ('models',[None]),('models',[{'id':1}]),('models',[{'id':'x'*513}]),
])
def test_discovery_rejects_oversize_or_malformed_private_responses(sg_bridge,field,value):
    setattr(sg_bridge,field,value)
    cap=sg.capability(30)
    assert cap['available'] is False and 'text_profile_sha256' not in cap


@pytest.mark.parametrize('mutate',[
    lambda cap:cap.update(text_profile_sha256='0'*64),
    lambda cap:cap.update(route='native-vllm-text'),
    lambda cap:cap.update(capability_id='other'),
    lambda cap:cap.update(release_id='changed'),
    lambda cap:cap.update(limits={'max_input_tokens':32000,'max_output_tokens':2000}),
    lambda cap:cap.pop('text_profile_sha256'),
])
def test_accepted_public_identity_cannot_change(sg_bridge,mutate):
    cap=accepted(sg_bridge.cfg);mutate(cap)
    with pytest.raises(TextAdapterError):sg.assert_current(cap)
    assert not sg_bridge.requests


def test_plain_preflight_uses_authenticated_research_tokenizer_and_accepted_limits(sg_bridge):
    cap=accepted(sg_bridge.cfg)
    assert text_preflight.input_tokens('Public fixture',cap,{},workspace_id='sg_fixture_workspace')==19
    sg_bridge.token_count=8001
    with pytest.raises(TextAdapterError) as error:text_preflight.input_tokens('Public fixture',cap,{})
    assert error.value.code=='TOKEN_LIMIT' and not sg_bridge.engine and not sg_bridge.journal.exists()
    calls=len(sg_bridge.requests)
    with pytest.raises(TextAdapterError):text_preflight.input_tokens('Public fixture',cap,{'max_output_tokens':2001})
    assert len(sg_bridge.requests)==calls


def test_plain_preflight_rechecks_withdrawal_after_exact_tokenization(sg_bridge):
    cap=accepted(sg_bridge.cfg)
    sg_bridge.withdraw=lambda stage:sg_bridge.cfg['public_text_profile'].update(enabled=False)
    with pytest.raises(TextAdapterError):text_preflight.input_tokens('Public fixture',cap,{})
    assert len(sg_bridge.requests)==1 and not sg_bridge.engine


def test_plain_bridge_binds_profile_and_limits_and_never_retries(sg_bridge):
    pieces=[];result=generate(sg_bridge,on_token=pieces.append)
    assert pieces==['Synthetic SGLang answer'] and len(sg_bridge.engine)==1
    assert result['usage']['authoritative'] is True and result['usage']['input_tokens']==19
    assert result['provenance']['engine']=='sglang'
    assert result['provenance']['text_profile_sha256']==sg_bridge.profile()
    with pytest.raises(TextAdapterError) as error:generate(sg_bridge)
    assert error.value.code=='ATTEMPT_REPLAY'
    sg_bridge.cfg['public_text_profile']['evidence_sha256']='d'*64
    with pytest.raises(TextAdapterError) as error:generate(sg_bridge)
    assert error.value.code=='IDEMPOTENCY_CONFLICT' and len(sg_bridge.engine)==1


@pytest.mark.parametrize('boundary',['tokenizer','stream0','stream1','done'])
def test_plain_withdrawal_propagates_from_stream_guard_and_cannot_return_result(sg_bridge,boundary):
    sg_bridge.withdraw=lambda stage:sg_bridge.cfg['public_text_profile'].update(enabled=False) if stage==boundary else None
    with pytest.raises(TextAdapterError):generate(sg_bridge)
    assert len(sg_bridge.engine)<=1
    with sqlite3.connect(sg_bridge.journal) as db:
        assert db.execute('SELECT state FROM attempts').fetchone()[0]=='failed'


def test_precancel_never_calls_tokenizer_or_engine_and_profile_runtime_cannot_switch(sg_bridge):
    with pytest.raises(InterruptedError):generate(sg_bridge,cancelled=lambda:True)
    assert not sg_bridge.requests and not sg_bridge.engine
    with pytest.raises(TextAdapterError):
        text_client.generate_text('Public fixture',job_id='wrong_runtime',workspace_id='sg_fixture_workspace',
            text_profile_sha256=sg_bridge.profile(),runtime_profile='interactive')


def test_existing_research_call_without_public_digest_does_not_require_new_flag(sg_bridge,monkeypatch):
    monkeypatch.delenv(sg.ENABLE_FLAG)
    result=text_client.generate_text('Public fixture',{'max_output_tokens':32},
        job_id='legacy_research_job',workspace_id='sg_fixture_workspace',runtime_profile='research')
    assert result['text']=='Synthetic SGLang answer' and len(sg_bridge.engine)==1


def test_json_needs_both_profiles_and_keeps_full_request_body_identical(sg_bridge):
    output=fixed_json.native_output_profile(sg_bridge.cfg)
    params={'output_preset':fixed_json.PRESET_ID,'max_output_tokens':32}
    limits={'input_tokens':8000,'output_tokens':32}
    preflight=text_client.preflight_fixed_json('Public fixture',params,workspace_id='sg_fixture_workspace',
        output_profile=output,runtime_profile='research',limits=limits,text_profile_sha256=sg_bridge.profile())
    assert preflight['input_tokens']==19 and not sg_bridge.journal.exists()
    sg_bridge.answer='{"answer":"Synthetic SG JSON"}'
    result=text_client.generate_text('Public fixture',params,job_id='sg_json_job',workspace_id='sg_fixture_workspace',
        output_profile=output,runtime_profile='research',limits=limits,text_profile_sha256=sg_bridge.profile())
    requests=[body['request'] for path,body in sg_bridge.requests if path=='/tokenize/fixed-json']
    assert requests[0]==requests[1]==sg_bridge.engine[0]
    assert result['structured_output']['value']=={'answer':'Synthetic SG JSON'}
    sg_bridge.cfg['public_text_profile']['enabled']=False
    with pytest.raises(TextAdapterError):
        text_client.preflight_fixed_json('Public fixture',params,workspace_id='sg_fixture_workspace',
            output_profile=output,runtime_profile='research',limits=limits,text_profile_sha256=sg_bridge.profile())


@pytest.mark.parametrize('boundary',['tokenizer','stream1','done'])
def test_json_public_profile_withdrawal_never_returns_or_emits_fragments(sg_bridge,boundary):
    sg_bridge.answer='{"answer":"Synthetic SG JSON"}'
    params={'output_preset':fixed_json.PRESET_ID,'max_output_tokens':32}
    output=fixed_json.native_output_profile(sg_bridge.cfg);pieces=[]
    sg_bridge.withdraw=lambda stage:sg_bridge.cfg['public_text_profile'].update(enabled=False) if stage==boundary else None
    with pytest.raises(TextAdapterError):
        text_client.generate_text('Public fixture',params,job_id='sg_json_withdraw',
            workspace_id='sg_fixture_workspace',output_profile=output,runtime_profile='research',
            limits={'input_tokens':8000,'output_tokens':32},text_profile_sha256=sg_bridge.profile(),
            on_token=pieces.append)
    assert pieces==[] and len(sg_bridge.engine)<=1
