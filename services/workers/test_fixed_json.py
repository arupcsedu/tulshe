"""Fixed JSON mechanics with injected CPU tokenizer/engine; no native qualification."""
import asyncio
from copy import deepcopy
from dataclasses import asdict
import json
from pathlib import Path
import sqlite3
from types import SimpleNamespace
from unittest.mock import Mock

from fastapi.testclient import TestClient
import httpx
import pytest

from . import fixed_json as fixed, text_client, text_registry
from .text_adapter import RuntimeConfig, TextAdapterError
from .text_parsing import PARSER, PINS
from .text_tokenizer import build_app, _fixed_configuration
from .test_text_adapter import config as adapter_config


def native_fixture(engine='vllm'):
    """Only in-memory fake qualification facts; never deployment configuration."""
    value=asdict(adapter_config(engine,chat_template_kwargs={'enable_thinking':False},
        parser_settings={'grammar_backend':'synthetic-only','reasoning_mode':'disabled'}))
    parser={'version':1,'profile_id':'synthetic_parser_only','parser_id':PARSER,
        'pins':{name:value[name] for name in PINS},'runtime_settings':value['parser_settings'],
        'enabled':True,'qualified':True,'evidence_sha256':'f'*64,
        'json_schema_digests':[fixed.SCHEMA_SHA256],'tool_schema_digests':{},'parallel_tool_calls':False}
    value['parser_profile']=parser
    value['fixed_json_profile']={'version':1,'enabled':True,'qualified':True,'preset_id':fixed.PRESET_ID,
        'pins':{name:value[name] for name in PINS},'parser_profile_sha256':fixed.digest(parser),
        'runtime_settings_sha256':fixed.digest(fixed.runtime_settings(value)),
        'tokenizer_protocol':fixed.TOKENIZER_PROTOCOL,'tokenizer_policy_sha256':fixed.TOKENIZER_POLICY_SHA256,
        'grammar_only_response_format':True,'evidence_sha256':'e'*64}
    value['base_url']='http://127.0.0.1:18000';value['tokenizer_base_url']='http://127.0.0.1:18002'
    return value


def request_body(config,prompt='Original public question'):
    return {'model':config['model_id'],'messages':fixed.messages(prompt),'stream':True,
        'stream_options':{'include_usage':True},'max_tokens':32,'temperature':0.7,'top_p':0.8,
        'chat_template_kwargs':{'enable_thinking':False},**fixed.parser_parameters()}


def tokens(body):
    # Deterministic injected tokenizer counts the actual rendered fixture text.
    # This is explicitly not a model-token approximation or qualification claim.
    return list(range(5+sum(len(row['content'].encode()) for row in body['messages'])))


def frames(body,answer='{"answer":"Original synthetic answer"}',finish='stop'):
    rows=[{'choices':[{'delta':{'content':answer},'finish_reason':None}]},
          {'choices':[{'delta':{},'finish_reason':finish}]},
          {'choices':[],'usage':{'prompt_tokens':len(tokens(body)),'completion_tokens':5,
                               'total_tokens':len(tokens(body))+5}}]
    return ''.join('data: '+json.dumps(row)+'\n\n' for row in rows)+'data: [DONE]\n\n'


@pytest.fixture
def bridge(tmp_path,monkeypatch):
    cfg=native_fixture();observed=SimpleNamespace(cfg=cfg,tokenizer_requests=[],engine_requests=[],answer='{"answer":"Original synthetic answer"}',finish='stop',stream=None,tokenizer_change=None)
    monkeypatch.setattr(text_registry,'configuration',lambda profile='interactive':deepcopy(cfg))
    monkeypatch.setattr(text_registry,'token',lambda profile='interactive':'synthetic-private-token-'*3)
    journal=tmp_path/'attempts.sqlite';monkeypatch.setenv('TULSHE_TEXT_ATTEMPT_DB',str(journal));observed.journal=journal
    original_client=httpx.Client;original_async=httpx.AsyncClient
    def tokenize(request):
        assert request.url.path=='/tokenize/fixed-json'
        value=json.loads(request.content);observed.tokenizer_requests.append(value)
        fixed.validate_tokenizer_request(value['request'],cfg,value['output_profile'])
        response={'tokens':tokens(value['request']),'count':len(tokens(value['request'])),
            'max_model_len':cfg['context_window'],'request_sha256':fixed.digest(value['request']),
            'output_profile':value['output_profile']}
        if observed.tokenizer_change:observed.tokenizer_change(response)
        return httpx.Response(200,json=response)
    def engine(request):
        assert request.url.path=='/v1/chat/completions'
        body=json.loads(request.content);observed.engine_requests.append(body)
        if observed.stream:return httpx.Response(200,stream=observed.stream,headers={'content-type':'text/event-stream'})
        return httpx.Response(200,text=frames(body,observed.answer,observed.finish),headers={'content-type':'text/event-stream'})
    monkeypatch.setattr(httpx,'Client',lambda **kwargs:original_client(**kwargs,transport=httpx.MockTransport(tokenize)))
    monkeypatch.setattr(httpx,'AsyncClient',lambda **kwargs:original_async(**kwargs,transport=httpx.MockTransport(engine)))
    observed.profile=lambda:fixed.native_output_profile(cfg)
    return observed


def generate(bridge,**kwargs):
    return text_client.generate_text('Original public question',{'output_preset':fixed.PRESET_ID,'max_output_tokens':32},
        job_id='json_fixture_job',workspace_id='fixture_workspace',output_profile=bridge.profile(),**kwargs)


def test_native_profiles_remain_absent_without_both_exact_qualifications():
    cfg=native_fixture();profile=fixed.native_output_profile(RuntimeConfig(**cfg))
    assert profile['synthetic'] is False and profile['schema_sha256']==fixed.SCHEMA_SHA256
    for field in ['parser_profile','fixed_json_profile']:
        changed=deepcopy(cfg);changed[field]={}
        with pytest.raises(fixed.FixedJSONError):fixed.native_output_profile(changed)
    for pin in PINS:
        changed=deepcopy(cfg);changed[pin]='changed'
        with pytest.raises(fixed.FixedJSONError):fixed.assert_output_profile(changed,profile)
    changed=deepcopy(cfg);changed['fixed_json_profile']['grammar_only_response_format']=False
    with pytest.raises(fixed.FixedJSONError):fixed.native_output_profile(changed)


@pytest.mark.parametrize('name,replacement',[
    ('max_input_tokens',7999),('max_output_tokens',1999),('context_window',10001),
    ('reserved_context_tokens',1),('concurrency',2),
])
def test_native_runtime_envelope_drift_invalidates_qualification_and_accepted_profile(name,replacement):
    config=native_fixture();accepted=fixed.native_output_profile(config)
    config[name]=replacement
    with pytest.raises(fixed.FixedJSONError) as error:fixed.native_output_profile(config)
    assert error.value.code=='OUTPUT_PROFILE_MISMATCH'
    config['fixed_json_profile']['runtime_settings_sha256']=fixed.digest(fixed.runtime_settings(config))
    assert fixed.native_output_profile(config)['runtime_settings_sha256']!=accepted['runtime_settings_sha256']
    with pytest.raises(fixed.FixedJSONError):fixed.assert_output_profile(config,accepted)


def test_runtime_settings_are_detached_and_include_template_and_parser_options():
    config=native_fixture();settings=fixed.runtime_settings(RuntimeConfig(**config))
    assert settings=={name:config[name] for name in ['max_input_tokens','max_output_tokens','context_window',
        'reserved_context_tokens','concurrency','parser_settings','chat_template_kwargs']}
    settings['parser_settings']['grammar_backend']='changed'
    settings['chat_template_kwargs']['enable_thinking']=True
    assert config['parser_settings']['grammar_backend']=='synthetic-only'
    assert config['chat_template_kwargs']=={'enable_thinking':False}


def test_raw_native_configuration_and_runtime_config_resolve_identical_optional_defaults():
    raw=native_fixture();expected=fixed.native_output_profile(raw)
    for name in ['max_input_tokens','max_output_tokens','context_window','reserved_context_tokens','concurrency']:
        raw.pop(name)
    assert fixed.runtime_settings(raw)==fixed.runtime_settings(RuntimeConfig(**raw))
    assert fixed.native_output_profile(raw)==fixed.native_output_profile(RuntimeConfig(**raw))==expected


def test_native_profile_requires_explicit_false_for_the_thinking_option():
    config=native_fixture();config['chat_template_kwargs']={'enable_thinking':0}
    config['fixed_json_profile']['runtime_settings_sha256']=fixed.digest(fixed.runtime_settings(config))
    with pytest.raises(fixed.FixedJSONError):fixed.native_output_profile(config)


@pytest.mark.parametrize('mutate',[
    lambda body:body.update(chat_template_kwargs={'enable_thinking':0}),
    lambda body:body.update(stream_options={'include_usage':1}),
    lambda body:body['response_format']['json_schema'].update(strict=1),
    lambda body:body['response_format']['json_schema']['schema']['properties']['answer'].update(maxLength=4096.0),
])
def test_fixed_tokenizer_policy_rejects_numeric_aliases_for_exact_typed_options(mutate):
    config=native_fixture();body=request_body(config);mutate(body)
    with pytest.raises(fixed.FixedJSONError):fixed.validate_tokenizer_request(body,config,fixed.native_output_profile(config))


@pytest.mark.parametrize('field,value', [('max_input_tokens',True),('max_output_tokens',2.0),
    ('context_window',0),('reserved_context_tokens',True),('reserved_context_tokens',10000),('concurrency',0)])
def test_native_runtime_settings_reject_invalid_numeric_envelopes(field,value):
    config=native_fixture();config[field]=value
    with pytest.raises(fixed.FixedJSONError):fixed.runtime_settings(config)


def test_fixture_identity_is_explicit_and_never_native_qualification():
    profile=fixed.fixture_output_profile()
    assert profile['synthetic'] is True and profile['tokenizer_protocol']=='fixed-json-fixture-v1'
    assert (profile['model_id'],profile['release_id'],profile['engine'])==('text-standard','fixture-text-v1','fixture-vllm')
    with pytest.raises(fixed.FixedJSONError):fixed.assert_output_profile(native_fixture(),profile)
    assert fixed.canonical_text(fixed.validate_result({'value':{'answer':'হ্যাঁ'},'output_profile':profile},profile))=='{"answer":"হ্যাঁ"}'
    for field,wrong in [('synthetic',1),('version',True),('engine','vllm')]:
        changed=deepcopy(profile);changed[field]=wrong
        with pytest.raises(fixed.FixedJSONError):fixed.validate_result({'value':{'answer':'yes'},'output_profile':changed},changed)


@pytest.mark.parametrize('value',[{}, {'answer':7}, {'answer':True}, {'answer':'x','extra':0}, {'answer':'x'*4097}, {'answer':'\ud800'}])
def test_fixed_value_rejects_wrong_types_extra_fields_and_invalid_unicode(value):
    with pytest.raises(fixed.FixedJSONError):fixed.validate_value(value)


def test_complete_native_fixture_returns_only_canonical_valid_json_and_exact_actual_usage(bridge):
    pieces=[];result=generate(bridge,on_token=pieces.append)
    assert pieces==[] and result['text']=='{"answer":"Original synthetic answer"}'
    assert fixed.validate_result(result['structured_output'],bridge.profile())=={'answer':'Original synthetic answer'}
    assert len(bridge.engine_requests)==1 and len(bridge.tokenizer_requests)==1
    assert bridge.engine_requests[0]==bridge.tokenizer_requests[0]['request']
    assert bridge.engine_requests[0]['messages'][0]['content']==fixed.SYSTEM_INSTRUCTION
    assert result['usage']['input_tokens']==len(tokens(bridge.engine_requests[0]))
    assert result['usage']['output_tokens']==5 and result['usage']['authoritative'] is True
    with sqlite3.connect(bridge.journal) as db:
        state,usage=db.execute('SELECT state,usage_json FROM attempts').fetchone()
        assert state=='completed' and json.loads(usage)==result['usage']


def test_exact_preflight_counts_schema_messages_without_attempt_or_engine_call(bridge):
    value=text_client.preflight_fixed_json('Original public question',{'output_preset':fixed.PRESET_ID,'max_output_tokens':32},
        workspace_id='fixture_workspace',output_profile=bridge.profile())
    assert value['input_tokens']>len('Original public question')
    assert value['request_sha256']==fixed.digest(bridge.tokenizer_requests[0]['request'])
    assert not bridge.engine_requests and not bridge.journal.exists()


@pytest.mark.parametrize('full_tokens,accepted',[(8000,True),(8001,False)])
def test_preflight_counts_schema_overhead_against_accepted_input_limit(bridge,full_tokens,accepted):
    # The qualified synthetic runtime permits9000 input tokens, but the public
    # accepted envelope permits8000. The user prompt alone fits both limits.
    bridge.cfg['max_input_tokens']=9000
    bridge.cfg['fixed_json_profile']['runtime_settings_sha256']=fixed.digest(fixed.runtime_settings(bridge.cfg))
    prompt='x'*(full_tokens-5-len(fixed.SYSTEM_INSTRUCTION.encode()))
    assert len(prompt.encode())<8000
    options={'output_preset':fixed.PRESET_ID,'max_output_tokens':512}
    limits={'input_tokens':8000,'output_tokens':512}
    if accepted:
        value=text_client.preflight_fixed_json(prompt,options,workspace_id='fixture_workspace',
            output_profile=bridge.profile(),limits=limits)
        assert value['input_tokens']==8000 and value['output_tokens']==512
    else:
        with pytest.raises(TextAdapterError) as error:
            text_client.preflight_fixed_json(prompt,options,workspace_id='fixture_workspace',
                output_profile=bridge.profile(),limits=limits)
        assert error.value.code=='TOKEN_LIMIT'
    assert len(bridge.tokenizer_requests)==1
    assert len(tokens(bridge.tokenizer_requests[0]['request']))==full_tokens
    assert not bridge.engine_requests and not bridge.journal.exists()


def test_preflight_rejects_output_exceeding_accepted_limit_before_tokenization(bridge):
    with pytest.raises(TextAdapterError) as error:
        text_client.preflight_fixed_json('Original public question',
            {'output_preset':fixed.PRESET_ID,'max_output_tokens':513},
            workspace_id='fixture_workspace',output_profile=bridge.profile(),
            limits={'input_tokens':8000,'output_tokens':512})
    assert error.value.code=='TOKEN_LIMIT'
    assert not bridge.tokenizer_requests and not bridge.engine_requests and not bridge.journal.exists()


def test_preflight_and_dispatch_share_stricter_accepted_default_output_limit(bridge):
    parameters={'output_preset':fixed.PRESET_ID}
    limits={'input_tokens':8000,'output_tokens':17}
    preflight=text_client.preflight_fixed_json('Original public question',parameters,
        workspace_id='fixture_workspace',output_profile=bridge.profile(),limits=limits)
    assert preflight['output_tokens']==17
    assert not bridge.journal.exists() and not bridge.engine_requests
    result=text_client.generate_text('Original public question',parameters,job_id='json_accepted_limit_job',
        workspace_id='fixture_workspace',output_profile=bridge.profile(),limits=limits)
    assert len(bridge.engine_requests)==1 and len(bridge.tokenizer_requests)==2
    assert bridge.engine_requests[0]==bridge.tokenizer_requests[0]['request']==bridge.tokenizer_requests[1]['request']
    assert bridge.engine_requests[0]['max_tokens']==17
    assert result['usage']['input_tokens']==preflight['input_tokens'] and result['usage']['output_tokens']==5


def test_schema_overhead_and_changed_tokenizer_receipt_reject_before_model_dispatch(bridge):
    with pytest.raises(TextAdapterError) as error:generate(bridge,limits={'input_tokens':30,'output_tokens':32})
    assert error.value.code=='TOKEN_LIMIT' and not bridge.engine_requests
    bridge.tokenizer_change=lambda data:data.update(request_sha256='0'*64)
    with pytest.raises(TextAdapterError) as error:
        text_client.generate_text('Another question',{'output_preset':fixed.PRESET_ID},job_id='json_other',workspace_id='fixture_workspace',output_profile=bridge.profile())
    assert error.value.code=='TOKENIZER_FAILED' and not bridge.engine_requests


@pytest.mark.parametrize('answer,finish',[('not json','stop'),('{"answer":"a","answer":"b"}','stop'),
    ('{"answer":false}','stop'),('{"answer":"partial','length'),('{"answer":"complete"}','length')])
def test_malformed_truncated_and_wrong_shape_results_never_publish_json_fragments(bridge,answer,finish):
    bridge.answer=answer;bridge.finish=finish;pieces=[]
    with pytest.raises(TextAdapterError):generate(bridge,on_token=pieces.append)
    assert pieces==[] and len(bridge.engine_requests)==1
    with sqlite3.connect(bridge.journal) as db:assert db.execute('SELECT state FROM attempts').fetchone()[0]=='failed'


def test_replay_and_changed_profile_attempt_identity_never_repeat_inference(bridge):
    generate(bridge)
    with pytest.raises(TextAdapterError) as error:generate(bridge)
    assert error.value.code=='ATTEMPT_REPLAY'
    bridge.cfg['fixed_json_profile']['evidence_sha256']='d'*64
    with pytest.raises(TextAdapterError) as error:generate(bridge)
    assert error.value.code=='IDEMPOTENCY_CONFLICT' and len(bridge.engine_requests)==1


def test_profile_withdrawal_before_dispatch_or_during_stream_exposes_no_json(bridge):
    original=bridge.profile();bridge.cfg['fixed_json_profile']['enabled']=False
    with pytest.raises(TextAdapterError):
        text_client.generate_text('Question',{'output_preset':fixed.PRESET_ID},job_id='withdrawn',workspace_id='fixture_workspace',output_profile=original)
    assert not bridge.engine_requests and not bridge.journal.exists()
    bridge.cfg['fixed_json_profile']['enabled']=True
    class Withdraw(httpx.AsyncByteStream):
        closed=False
        async def __aiter__(self):
            yield b'data: {"choices":[{"delta":{"content":"{\\"answer\\":\\"partial"}}]}\n\n'
            bridge.cfg['fixed_json_profile']['enabled']=False
            await asyncio.sleep(.02)
        async def aclose(self):self.closed=True
    source=Withdraw();bridge.stream=source;pieces=[]
    with pytest.raises(TextAdapterError):generate(bridge,on_token=pieces.append)
    assert pieces==[] and source.closed and len(bridge.engine_requests)==1


def test_cancel_during_partial_json_closes_transport_without_partial_result(bridge):
    cancelled=[False]
    class Partial(httpx.AsyncByteStream):
        closed=False
        async def __aiter__(self):
            yield b'data: {"choices":[{"delta":{"content":"{\\"answer\\":\\"partial"}}]}\n\n'
            cancelled[0]=True
            await asyncio.sleep(1)
        async def aclose(self):self.closed=True
    source=Partial();bridge.stream=source;pieces=[]
    with pytest.raises(InterruptedError):generate(bridge,on_token=pieces.append,cancelled=lambda:cancelled[0])
    assert pieces==[] and source.closed
    with sqlite3.connect(bridge.journal) as db:assert db.execute('SELECT state FROM attempts').fetchone()[0]=='cancelled'


def test_precancelled_json_never_tokenizes_or_dispatches_a_model(bridge):
    with pytest.raises(InterruptedError):generate(bridge,cancelled=lambda:True)
    assert not bridge.tokenizer_requests and not bridge.engine_requests


def test_profile_withdrawal_during_tokenization_blocks_model_open(bridge):
    bridge.tokenizer_change=lambda response:bridge.cfg['fixed_json_profile'].update(enabled=False)
    with pytest.raises(TextAdapterError):generate(bridge)
    assert len(bridge.tokenizer_requests)==1 and not bridge.engine_requests


@pytest.mark.parametrize('parameters',[{'tools':[]},{'response_format':{}},{'tool_choice':'required'},
    {'reasoning':True},{'output_preset':'unknown'},{'output_preset':None}])
def test_unknown_public_modes_reject_before_configuration_or_transport(monkeypatch,parameters):
    monkeypatch.setattr(text_registry,'configuration',lambda *args:pytest.fail('Unsupported public mode read runtime configuration'))
    with pytest.raises(TextAdapterError):text_client.generate_text('Question',parameters,job_id='unknown',workspace_id='fixture_workspace')


class Tokenizer:
    def __init__(self):self.calls=[];self.on_render=None
    def apply_chat_template(self,messages,**kwargs):
        self.calls.append((deepcopy(messages),kwargs))
        if self.on_render:self.on_render()
        return tokens({'messages':messages})


def test_tokenizer_auth_policy_and_identical_schema_messages_are_enforced():
    cfg=native_fixture();profile=fixed.native_output_profile(cfg);tokenizer=Tokenizer()
    app=build_app(tokenizer,'synthetic-private-service',model_id=cfg['model_id'],context_window=cfg['context_window'],fixed_json_configuration=lambda:deepcopy(cfg))
    client=TestClient(app);body={'request':request_body(cfg),'output_profile':profile}
    assert client.post('/tokenize/fixed-json',json=body).status_code==401
    response=client.post('/tokenize/fixed-json',json=body,headers={'Authorization':'Bearer synthetic-private-service'})
    assert response.status_code==200,response.text
    assert response.json()['request_sha256']==fixed.digest(body['request'])
    assert tokenizer.calls[0][0]==body['request']['messages']
    assert set(tokenizer.calls[0][1])=={'tokenize','add_generation_prompt','enable_thinking','return_dict'}
    changed=deepcopy(body);changed['request']['messages'].pop(0)
    assert client.post('/tokenize/fixed-json',json=changed,headers={'Authorization':'Bearer synthetic-private-service'}).status_code==422
    assert len(tokenizer.calls)==1


def test_tokenizer_default_off_bounds_full_request_and_rechecks_withdrawal():
    cfg=native_fixture();tokenizer=Tokenizer();headers={'Authorization':'Bearer synthetic-private-service'}
    value={'request':request_body(cfg),'output_profile':fixed.native_output_profile(cfg)}
    disabled=TestClient(build_app(tokenizer,'synthetic-private-service',model_id=cfg['model_id']))
    assert disabled.post('/tokenize/fixed-json',json=value,headers=headers).status_code==503
    assert disabled.post('/tokenize/fixed-json',content=b'x'*262145,headers={**headers,'Content-Type':'application/json'}).status_code==413
    assert not tokenizer.calls
    enabled=TestClient(build_app(tokenizer,'synthetic-private-service',model_id=cfg['model_id'],context_window=cfg['context_window'],fixed_json_configuration=lambda:deepcopy(cfg)))
    tokenizer.on_render=lambda:cfg['fixed_json_profile'].update(enabled=False)
    rejected=enabled.post('/tokenize/fixed-json',json=value,headers=headers)
    assert rejected.status_code==503 and 'tokens' not in rejected.json()


def test_plain_tokenizer_endpoint_keeps_its_existing_contract():
    tokenizer=Tokenizer();client=TestClient(build_app(tokenizer,'synthetic-private-service',model_id='pinned-model'))
    response=client.post('/tokenize',json={'model':'pinned-model','messages':[{'role':'user','content':'Original fixture'}],
        'chat_template_kwargs':{'enable_thinking':False}},headers={'Authorization':'Bearer synthetic-private-service'})
    assert response.status_code==200 and response.json()['count']==len(tokens({'messages':[{'content':'Original fixture'}]}))


@pytest.mark.parametrize('kind',['symlink','world-readable','duplicate','oversized','non-object'])
def test_explicit_tokenizer_profile_file_is_private_bounded_and_unambiguous(tmp_path,kind):
    path=tmp_path/'tokenizer-profile.json';path.write_text(json.dumps(native_fixture()));path.chmod(0o600)
    assert _fixed_configuration(path)()['model_id']=='pinned-model'
    if kind=='symlink':
        link=tmp_path/'alias';link.symlink_to(path);path=link
    elif kind=='world-readable':path.chmod(0o644)
    elif kind=='duplicate':path.write_text('{"fixed_json_profile":{},"fixed_json_profile":{}}')
    elif kind=='oversized':path.write_bytes(b' '*65537)
    else:path.write_text('[]')
    with pytest.raises((OSError,ValueError)):_fixed_configuration(path)()
