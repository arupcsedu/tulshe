"""CPU-only scripted tokenizer/engine protocol evidence, never native qualification."""
from copy import deepcopy
from datetime import datetime,timezone,timedelta
from fractions import Fraction
import json
import sqlite3
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient

from . import fixed_tools as tools,fixed_json,text_client,text_registry
from .text_adapter import RuntimeConfig,TextAdapterError,TextAdapter
from .text_parsing import ParserError,StructuredSession
from .text_tokenizer import build_app
from .test_fixed_json import native_fixture as json_fixture


def native_fixture(engine='vllm'):
    """In-memory synthetic operator assertions; never installed in a runtime."""
    cfg=json_fixture(engine)
    cfg['parser_settings']['tool_call_parser']='synthetic-tool-parser-only'
    parser=cfg['parser_profile'];parser['runtime_settings']=deepcopy(cfg['parser_settings'])
    parser['tool_schema_digests']={tools.TOOL_NAME:tools.TOOL_SCHEMA_SHA256}
    parser['json_schema_digests'].append(tools.FINAL_SCHEMA_SHA256)
    cfg['fixed_json_profile'].update(parser_profile_sha256=tools.digest(parser),runtime_settings_sha256=tools.digest(fixed_json.runtime_settings(cfg)))
    cfg['fixed_tool_profiles']={tools.PRESET_ID:{'version':1,'enabled':True,'qualified':True,'preset_id':tools.PRESET_ID,
        'pins':{name:cfg[name] for name in tools.PINS},'parser_profile_sha256':tools.digest(parser),
        'runtime_settings_sha256':tools.digest(fixed_json.runtime_settings(cfg)),'protocol':tools.PROTOCOL,
        'tool_schema_sha256':tools.TOOL_SCHEMA_SHA256,'final_schema_sha256':tools.FINAL_SCHEMA_SHA256,
        'budget_policy_sha256':tools.BUDGET_POLICY_SHA256,'tokenizer_protocol':tools.TOKENIZER_PROTOCOL,
        'tokenizer_policy_sha256':tools.TOKENIZER_POLICY_SHA256,'evidence_sha256':'d'*64}}
    return cfg

def count(body):
    # Exact scripted fixture envelope, not the model tokenizer or its estimate.
    return 5+len(json.dumps(body['messages'],ensure_ascii=False,separators=(',',':')).encode())+len(json.dumps(body.get('tools',[]),separators=(',',':')).encode())

def frames(body,state):
    call='tools' in body
    content={'tool_calls':[{'index':0,'id':'opaque_engine_id','type':'function','function':{
        'name':tools.TOOL_NAME,'arguments':json.dumps(state.args)}}]} if call else {'content':state.answer}
    if state.delta is not None:content=state.delta
    finish=state.finish or ('tool_calls' if call else 'stop')
    n=state.token_count(body) if state.token_count else count(body)
    output=state.output_count or (23 if call else 17)
    rows=[{'choices':[{'delta':content,'finish_reason':None}]},
        {'choices':[{'delta':{},'finish_reason':finish}]},
        {'choices':[],'usage':{'prompt_tokens':n,'completion_tokens':output,'total_tokens':n+output}}]
    return ''.join('data: '+json.dumps(row)+'\n\n' for row in rows)+'data: [DONE]\n\n'

@pytest.fixture(params=['vllm','sglang'])
def bridge(request,tmp_path,monkeypatch):
    cfg=native_fixture(request.param)
    state=SimpleNamespace(cfg=cfg,args={'operation':'divide','left':-42,'right':12},answer='{"answer":"The exact result is -7/2."}',
        finish=None,delta=None,token_count=None,output_count=None,tokenizer_change=None,engine_change=None,
        tokenizers=[],engines=[],stages={},journal=tmp_path/'journal.sqlite',deadline=datetime.now(timezone.utc)+timedelta(seconds=170))
    monkeypatch.setenv('TULSHE_CALCULATOR_ENABLED','1');monkeypatch.setenv('TULSHE_TEXT_ENABLED','1');monkeypatch.setenv('TULSHE_SGLANG_TEXT_ENABLED','1');monkeypatch.setenv('TULSHE_TEXT_ATTEMPT_DB',str(state.journal))
    monkeypatch.setattr(text_registry,'configuration',lambda profile='interactive':deepcopy(cfg))
    monkeypatch.setattr(text_registry,'token',lambda profile='interactive':'synthetic-private-key-'*3)
    original_client=httpx.Client;original_async=httpx.AsyncClient
    def tokenizer(request):
        assert request.url.path=='/tokenize/fixed-tool'
        data=json.loads(request.content);state.tokenizers.append(data)
        tools.validate_tokenizer_request(data['request'],cfg,data['tool_profile'],data['stage'])
        n=state.token_count(data['request']) if state.token_count else count(data['request'])
        response={'tokens':list(range(n)),'count':n,'max_model_len':cfg['context_window'],
            'tool_profile':data['tool_profile'],'stage':data['stage'],'request_sha256':tools.digest(data['request'])}
        if state.tokenizer_change:state.tokenizer_change(response)
        return httpx.Response(200,json=response)
    def engine(request):
        assert request.url.path=='/v1/chat/completions'
        body=json.loads(request.content);state.engines.append(body)
        response=frames(body,state)
        if state.engine_change:state.engine_change(body)
        return httpx.Response(200,text=response,headers={'content-type':'text/event-stream'})
    monkeypatch.setattr(httpx,'Client',lambda **kwargs:original_client(**kwargs,transport=httpx.MockTransport(tokenizer)))
    monkeypatch.setattr(httpx,'AsyncClient',lambda **kwargs:original_async(**kwargs,transport=httpx.MockTransport(engine)))
    state.profile=lambda:tools.native_tool_profile(cfg)
    def intent(stage,request_hash,pins):
        if stage in state.stages:
            old=state.stages[stage]
            assert old['hash']==request_hash and old['pins']==pins
            if old['state']!='completed':raise tools.FixedToolError('TOOL_STAGE_UNCERTAIN')
            return deepcopy(old)
        state.stages[stage]={'state':'dispatching','hash':request_hash,'pins':deepcopy(pins)}
        return {'state':'new'}
    def result(stage,request_hash,pins,value,usage):
        assert state.stages[stage]['hash']==request_hash
        state.stages[stage].update(state='completed',result=deepcopy(value),usage=deepcopy(usage))
    state.intent=intent;state.result=result
    return state

def generate(bridge,**kwargs):
    profile=kwargs.pop('tool_profile',bridge.profile())
    kwargs.setdefault('runtime_profile','research' if bridge.cfg['engine']=='sglang' else 'interactive')
    return text_client.generate_calculator('What is -42 divided by 12?',{'tool_preset':tools.PRESET_ID},
        job_id='calculator_job',workspace_id='workspace_fixture',tool_profile=profile,tool_profile_sha256=tools.digest(profile),
        deadline_at=bridge.deadline,model_intent=bridge.intent,model_result=bridge.result,**kwargs)

def test_literals_and_legacy_answer_are_unchanged():
    assert tools.TOOL_SCHEMA_SHA256=='cae1923eb8475938c1ace2485aae1871f74c65ecabb8e8928ab10c21882f4944'
    assert tools.FINAL_SCHEMA_SHA256=='832d3b25e0af27be2cc20b8ba8a24aede35ff9934b470b7cd608be3a260d2431'
    assert tools.BUDGET_POLICY_SHA256=='cb12e61db63e1bd9d7f006c69b1ad12149976b30c9de5297980ceb4139b69d88'
    assert fixed_json.validate_value({'answer':''})=={'answer':''}
    assert tools.parameters({'tool_preset':tools.PRESET_ID})['output_tokens']==512
    from .text_parsing import check_schema
    assert check_schema(tools.TOOL_SCHEMA)==tools.TOOL_SCHEMA
    with pytest.raises(ParserError):check_schema({'type':'object','properties':{'value':{'type':'string'}},'required':['value'],'additionalProperties':False})

@pytest.mark.parametrize('operation,a,b',[('add',10**9,10**9),('subtract',-10**9,10**9),('multiply',-10**9,10**9),('divide',-42,12),('divide',0,-999),('divide',1,-10**9)])
def test_exact_arithmetic(operation,a,b):
    expected=Fraction(a+b if operation=='add' else a-b if operation=='subtract' else a*b if operation=='multiply' else a,b if operation=='divide' else 1)
    assert tools.calculate({'operation':operation,'left':a,'right':b})=={'numerator':str(expected.numerator),'denominator':str(expected.denominator)}

@pytest.mark.parametrize('args',[{'operation':'eval','left':1,'right':1},{'operation':'add','left':True,'right':1},
    {'operation':'add','left':1.0,'right':1},{'operation':'add','left':10**9+1,'right':0},
    {'operation':'divide','left':1,'right':0},{'operation':'add','left':1,'right':2,'url':'https://example.com'}])
def test_invalid_arithmetic_never_executes_arbitrary_input(args):
    with pytest.raises(tools.FixedToolError):tools.calculate(args)

@pytest.mark.parametrize('change',['missing','json_only','parser','policy','evidence','bool_version','bool_parser_version','context','thinking','parallel'])
def test_native_tool_authority_is_independent_strict_and_default_off(change):
    cfg=native_fixture();record=cfg['fixed_tool_profiles'][tools.PRESET_ID]
    if change=='missing':cfg['fixed_tool_profiles']={}
    elif change=='json_only':cfg=json_fixture()
    elif change=='parser':cfg['parser_profile']['tool_schema_digests']={}
    elif change=='policy':record['budget_policy_sha256']='0'*64
    elif change=='evidence':record['evidence_sha256']='bad'
    elif change=='bool_version':record['version']=True
    elif change=='bool_parser_version':cfg['parser_profile']['version']=True
    elif change=='context':cfg['context_window']=9999
    elif change=='thinking':cfg['chat_template_kwargs']['enable_thinking']=0
    else:cfg['parser_profile']['parallel_tool_calls']=True
    with pytest.raises(tools.FixedToolError):tools.native_tool_profile(cfg)

def test_profile_wire_descriptor_and_old_modes_independence():
    cfg=native_fixture();profile=tools.native_tool_profile(cfg)
    assert profile==tools.native_tool_profile(RuntimeConfig(**cfg))
    descriptor=tools.tool_descriptor(profile)
    assert len(descriptor)==10 and descriptor['tool_profile_sha256']==tools.digest(profile)
    old=fixed_json.native_output_profile(cfg);cfg['fixed_tool_profiles']={}
    assert fixed_json.native_output_profile(cfg)==old
    fixture=tools.fixture_tool_profile();assert fixture['synthetic'] is True
    with pytest.raises(tools.FixedToolError):tools.assert_tool_profile(native_fixture(),fixture)
    descriptor['budget_policy']['max_input_tokens']=99
    assert tools.BUDGET_POLICY['max_input_tokens']==8000

@pytest.mark.parametrize('options',[{'tool_preset':tools.PRESET_ID,'max_output_tokens':511},
    {'tool_preset':tools.PRESET_ID,'max_output_tokens':True},{'tool_preset':tools.PRESET_ID,'max_output_tokens':2001},
    {'tool_preset':tools.PRESET_ID,'tools':[]},{'tool_preset':tools.PRESET_ID,'output_preset':'answer-json-v1'}])
def test_parameters_reject_unsupported_or_too_small_explicit_caps(options):
    with pytest.raises(tools.FixedToolError):tools.parameters(options)

def test_two_actual_adapter_phases_match_tokenizer_requests_and_checkpoint_receipts(bridge):
    result=generate(bridge)
    assert result['text']=='The exact result is -7/2.'
    assert result['tool_result']['result']=={'numerator':'-7','denominator':'2'}
    assert len(bridge.engines)==len(bridge.tokenizers)==2
    assert bridge.engines==[item['request'] for item in bridge.tokenizers]
    assert bridge.engines[0]['max_tokens']==bridge.engines[1]['max_tokens']==256
    assert bridge.engines[1]['messages'][2]['tool_calls'][0]['id']==tools.CALL_ID
    assert bridge.engines[1]['messages'][3]['role']=='tool'
    assert result['usage']['input_tokens']==sum(count(body) for body in bridge.engines)
    assert result['usage']['output_tokens']==40 and result['provenance']['qualified'] is False
    assert all(row['state']=='completed' for row in bridge.stages.values())
    with sqlite3.connect(bridge.journal) as db:assert db.execute("SELECT count(*) FROM attempts WHERE state='completed'").fetchone()[0]==2

def test_exact_preflight_has_no_intents_journal_or_engine(bridge):
    value=text_client.preflight_calculator('Original question',{'tool_preset':tools.PRESET_ID},workspace_id='fixture_workspace',tool_profile=bridge.profile())
    assert value['input_tokens']>len('Original question') and value['output_tokens']==512
    assert len(bridge.tokenizers)==1 and not bridge.engines and not bridge.journal.exists() and not bridge.stages

@pytest.mark.parametrize('counted',[3500,3501,7000])
def test_initial_full_tool_overhead_and_repeated_prompt_reserve_prehold(bridge,counted):
    bridge.token_count=lambda body:counted
    if counted==3500:
        assert text_client.preflight_calculator('Tiny prompt',{'tool_preset':tools.PRESET_ID},workspace_id='fixture_workspace',tool_profile=bridge.profile())['input_tokens']==3500
    else:
        with pytest.raises(TextAdapterError):text_client.preflight_calculator('Tiny prompt',{'tool_preset':tools.PRESET_ID},workspace_id='fixture_workspace',tool_profile=bridge.profile())
    assert not bridge.engines and not bridge.journal.exists()

def test_final_actual_input_remainder_is_checked_before_its_intent(bridge):
    bridge.token_count=lambda body:3500 if 'tools' in body else 4501
    with pytest.raises(TextAdapterError):generate(bridge)
    assert len(bridge.engines)==1 and set(bridge.stages)=={tools.CALL_STAGE}

def test_final_input_can_borrow_unused_initial_budget(bridge):
    bridge.token_count=lambda body:2000 if 'tools' in body else 6000
    result=generate(bridge);assert result['usage']['input_tokens']==8000

def test_completed_phase_recovery_never_reinfers(bridge):
    first=generate(bridge);second=generate(bridge)
    assert first==second and len(bridge.engines)==2

def test_ambiguous_stage_and_missing_pg_checkpoint_never_reinfer(bridge):
    generate(bridge);bridge.stages[tools.CALL_STAGE]['state']='dispatching'
    with pytest.raises(tools.FixedToolError) as error:generate(bridge)
    assert error.value.code=='TOOL_STAGE_UNCERTAIN' and len(bridge.engines)==2
    bridge.stages.clear()
    with pytest.raises(TextAdapterError) as error:generate(bridge)
    assert error.value.code=='ATTEMPT_REPLAY' and len(bridge.engines)==2

@pytest.mark.parametrize('delta,finish',[
    ({'content':'unapproved prose'},'stop'),({'reasoning_content':'hidden'},'tool_calls'),
    ({'tool_calls':[{'index':0,'id':'call1','function':{'name':'unknown','arguments':'{}'}}]},'tool_calls'),
    ({'tool_calls':[{'index':0,'id':'call1','function':{'name':tools.TOOL_NAME,'arguments':'{"operation":"add"'}}]},'length')])
def test_bad_or_truncated_call_never_dispatches_final(bridge,delta,finish):
    bridge.delta=delta;bridge.finish=finish
    with pytest.raises((TextAdapterError,tools.FixedToolError)):generate(bridge)
    assert len(bridge.engines)==1 and tools.FINAL_STAGE not in bridge.stages

def test_division_zero_no_final_or_partial_receipt(bridge):
    bridge.args['right']=0
    with pytest.raises(tools.FixedToolError) as error:generate(bridge)
    assert error.value.code=='TOOL_DIVISION_BY_ZERO' and len(bridge.engines)==1

@pytest.mark.parametrize('answer',['{"answer":""}','{"answer":"   "}','{"answer":"x","extra":1}','{"answer":"partial','not json'])
def test_bad_final_never_returns_partial(bridge,answer):
    bridge.answer=answer
    with pytest.raises((TextAdapterError,tools.FixedToolError)):generate(bridge)
    assert len(bridge.engines)==2

def test_profile_withdrawal_during_tokenization_prevents_first_intent(bridge):
    bridge.tokenizer_change=lambda _value:bridge.cfg['fixed_tool_profiles'][tools.PRESET_ID].update(enabled=False)
    with pytest.raises(tools.FixedToolError):generate(bridge)
    assert not bridge.engines and not bridge.stages

def test_profile_withdrawal_during_stream_never_checkpoints_or_dispatches_final(bridge):
    bridge.engine_change=lambda _body:bridge.cfg['fixed_tool_profiles'][tools.PRESET_ID].update(enabled=False)
    with pytest.raises(tools.FixedToolError):generate(bridge)
    assert len(bridge.engines)==1 and bridge.stages[tools.CALL_STAGE]['state']=='dispatching'

def test_base_route_flag_withdrawal_during_stream_aborts_before_checkpoint(bridge,monkeypatch):
    flag='TULSHE_SGLANG_TEXT_ENABLED' if bridge.cfg['engine']=='sglang' else 'TULSHE_TEXT_ENABLED'
    bridge.engine_change=lambda _body:monkeypatch.setenv(flag,'0')
    with pytest.raises(tools.FixedToolError):generate(bridge)
    assert len(bridge.engines)==1 and bridge.stages[tools.CALL_STAGE]['state']=='dispatching'

def test_precancel_and_expired_shared_deadline_never_tokenize(bridge):
    with pytest.raises(InterruptedError):generate(bridge,cancelled=lambda:True)
    assert not bridge.tokenizers
    bridge.deadline=datetime.now(timezone.utc)-timedelta(seconds=1)
    with pytest.raises(tools.FixedToolError) as error:generate(bridge)
    assert error.value.code=='DEADLINE_EXCEEDED' and not bridge.tokenizers

def test_native_flag_default_off_and_redundant_profile_digest(bridge,monkeypatch):
    monkeypatch.delenv('TULSHE_CALCULATOR_ENABLED')
    with pytest.raises(tools.FixedToolError):generate(bridge)
    monkeypatch.setenv('TULSHE_CALCULATOR_ENABLED','1')
    with pytest.raises(tools.FixedToolError):text_client.preflight_calculator('Question',{'tool_preset':tools.PRESET_ID},workspace_id='fixture_workspace',tool_profile=bridge.profile(),tool_profile_sha256='0'*64)
    assert not bridge.tokenizers

def test_cancel_after_first_checkpoint_never_prepares_final(bridge):
    original=bridge.result;stopped=[False]
    def complete(*args):original(*args);stopped[0]=True
    bridge.result=complete
    with pytest.raises(InterruptedError):generate(bridge,cancelled=lambda:stopped[0])
    assert len(bridge.engines)==1 and len(bridge.tokenizers)==1 and set(bridge.stages)=={tools.CALL_STAGE}

def test_one_absolute_deadline_expiry_after_first_stage_blocks_final(bridge,monkeypatch):
    original=bridge.result
    def complete(*args):
        original(*args)
        monkeypatch.setattr(tools.time,'time',lambda:bridge.deadline.timestamp()+1)
    bridge.result=complete
    with pytest.raises(tools.FixedToolError) as error:generate(bridge)
    assert error.value.code=='DEADLINE_EXCEEDED' and len(bridge.engines)==1 and len(bridge.tokenizers)==1

def test_actual_usage_must_equal_prepared_tokenizer_count(bridge):
    bridge.engine_change=lambda _body:None
    # Tokenization sees3500, then the engine reports a different actual count.
    bridge.token_count=lambda body:3500 if not bridge.engines else 3499
    with pytest.raises(TextAdapterError) as error:generate(bridge)
    assert error.value.code=='USAGE_MISMATCH' and len(bridge.engines)==1

def test_actual_call_output_limit_is_measured_not_assumed(bridge):
    bridge.output_count=257
    with pytest.raises(TextAdapterError) as error:generate(bridge)
    assert error.value.code=='USAGE_MISMATCH' and len(bridge.engines)==1 and tools.FINAL_STAGE not in bridge.stages

def test_changed_qualified_profile_conflicts_with_same_phase_journal(bridge):
    generate(bridge);bridge.stages.clear()
    bridge.cfg['fixed_tool_profiles'][tools.PRESET_ID]['evidence_sha256']='a'*64
    with pytest.raises(TextAdapterError) as error:generate(bridge)
    assert error.value.code=='IDEMPOTENCY_CONFLICT' and len(bridge.engines)==2

@pytest.mark.parametrize('field,value',[('stage','unknown'),('request_sha256','0'*64),('max_model_len',9999),('count',True)])
def test_tokenizer_receipt_splicing_never_creates_intent(bridge,field,value):
    bridge.tokenizer_change=lambda response:response.update({field:value})
    with pytest.raises(TextAdapterError):generate(bridge)
    assert not bridge.engines and not bridge.stages and not bridge.journal.exists()

def test_tool_receipt_forgery_and_final_replay_digest_rejected():
    profile=tools.fixture_tool_profile();receipt=tools.tool_result({'operation':'multiply','left':7,'right':8},profile)
    receipt['result']['numerator']='55'
    with pytest.raises(tools.FixedToolError):tools.validate_tool_result(receipt,profile)

def test_private_tokenizer_auth_full_tool_render_and_matched_final_history():
    cfg=native_fixture();profile=tools.native_tool_profile(cfg);calls=[]
    class Tokenizer:
        def apply_chat_template(self,rows,**kwargs):calls.append((deepcopy(rows),kwargs));return [1,2,3]
    client=TestClient(build_app(Tokenizer(),'private-token',model_id=cfg['model_id'],fixed_tool_configuration=lambda:deepcopy(cfg)))
    runtime=RuntimeConfig(**cfg)
    receipt=tools.tool_result({'operation':'add','left':1,'right':2},profile)
    for stage in [tools.CALL_STAGE,tools.FINAL_STAGE]:
        rows=tools.messages(stage,'Original question',receipt,profile)
        envelope=text_client._calculator_envelope('Original question',{'tool_preset':tools.PRESET_ID},cfg,profile,stage,rows,{'input_tokens':3500,'output_tokens':256},'fixture_workspace','fixture_request',datetime.now(timezone.utc)+timedelta(seconds=170))
        adapter=TextAdapter(runtime,lambda _rows:[],service_token='private-token',tokenize_request=lambda _body:[1,2,3])
        body=adapter._normalize(envelope)[0]
        import asyncio
        asyncio.run(adapter.close())
        payload={'request':body,'tool_profile':profile,'stage':stage}
        assert client.post('/tokenize/fixed-tool',json=payload).status_code==401
        response=client.post('/tokenize/fixed-tool',headers={'Authorization':'Bearer private-token'},json=payload)
        assert response.status_code==200 and response.json()['request_sha256']==tools.digest(body)
        if stage==tools.CALL_STAGE:assert calls[-1][1]['tools']==body['tools']
        else:
            assert 'tools' not in calls[-1][1]
            body['messages'][3]['tool_call_id']='orphan'
            assert client.post('/tokenize/fixed-tool',headers={'Authorization':'Bearer private-token'},json=payload).status_code==422
    assert client.post('/tokenize/fixed-tool',headers={'Authorization':'Bearer private-token'},content=b'x'*262145).status_code==413
