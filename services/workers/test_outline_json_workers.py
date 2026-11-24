"""Server preset registry and exact CPU-injected engine/tokenizer mechanics."""
from copy import deepcopy
import json
import sqlite3

from fastapi.testclient import TestClient
import httpx
import pytest

from . import fixed_json as fixed, json_presets, text_client, text_registry, sglang_text
from .text_adapter import RuntimeConfig, TextAdapterError
from .text_tokenizer import build_app
from .test_fixed_json import native_fixture, bridge, frames

OUTLINE='outline-json-v1'
OUTLINE_SHA='52b229b960cf21b2a30f709e2ba437e3ccf83715980d6fd6b37319e548d9302a'
OUTLINE_POLICY='f58e0d4e34ec63fde5adbce1ff9d8a330411273253bbf40db6df8f82ea781ad2'
VALUE={'answer':'একটি ছোট উত্তর 🌙','title':'A public outline','bullets':['First point','Second point']}


def dual_preset_fixture(engine='vllm'):
    """In-memory synthetic qualification facts only; never a deployed profile."""
    cfg=native_fixture(engine)
    cfg['parser_profile']['json_schema_digests'].append(OUTLINE_SHA)
    cfg['fixed_json_profile']['parser_profile_sha256']=fixed.digest(cfg['parser_profile'])
    record=deepcopy(cfg['fixed_json_profile'])
    record.update(preset_id=OUTLINE,tokenizer_policy_sha256=OUTLINE_POLICY,evidence_sha256='d'*64)
    cfg['fixed_json_profiles']={OUTLINE:record}
    return cfg


@pytest.fixture(params=['vllm','sglang'])
def outline_bridge(bridge,request):
    bridge.cfg.clear();bridge.cfg.update(dual_preset_fixture(request.param))
    bridge.answer=json.dumps(VALUE,ensure_ascii=False)
    bridge.profile=lambda:fixed.native_output_profile(bridge.cfg,preset_id=OUTLINE)
    return bridge


def generate(bridge,*,preset=OUTLINE,profile=None,job_id='outline_fixture',cancelled=lambda:False,on_token=lambda _piece:True):
    return text_client.generate_text('Original public question',{'output_preset':preset,'max_output_tokens':32},
        job_id=job_id,workspace_id='fixture_workspace',runtime_profile='research' if bridge.cfg['engine']=='sglang' else 'interactive',
        output_profile=profile or fixed.native_output_profile(bridge.cfg,preset_id=preset),
        limits={'input_tokens':8000,'output_tokens':32},cancelled=cancelled,on_token=on_token)


def test_legacy_answer_literals_and_cpu_fixture_profiles_are_byte_compatible():
    assert fixed.SCHEMA_SHA256=='3d2d881ceee329e1ebde091027eb7aecd874f2446b5fc7e3bc822d21377d15cc'
    assert fixed.TOKENIZER_POLICY_SHA256=='ad22a630c7ce614aae77471562eee1db0d304faf8ad6649dcdfabb70d3808e3b'
    assert fixed.digest(fixed.fixture_output_profile())=='8b28ce8523d78a49abd999a9d230b3897d4c0faf6fe439c68e7854eb68bba74d'
    expected={'vllm':'48ef969f397bbd2192c928dfec38ed9c579358381eb9372312579147fc69bc99',
              'sglang':'f124b33c81c0144e916983ff543c760e900a68946db9833f139ae7c1df385a6c'}
    for engine,fingerprint in expected.items():
        assert fixed.digest(fixed.native_output_profile(native_fixture(engine)))==fingerprint
    assert fixed.canonical_text({'answer':''})=='{"answer":""}'
    preset=json_presets.get_preset()
    assert preset['schema']==fixed.SCHEMA and preset['system_instruction']==fixed.SYSTEM_INSTRUCTION
    assert preset['tokenizer_policy_sha256']==fixed.TOKENIZER_POLICY_SHA256


def test_outline_literal_hashes_and_registry_mutation_are_bounded():
    assert json_presets.PRESET_IDS==(fixed.PRESET_ID,OUTLINE)
    preset=json_presets.get_preset(OUTLINE)
    assert set(preset)=={'preset_id','label','schema','schema_sha256','system_instruction','tokenizer_policy_sha256'}
    assert preset['schema_sha256']==OUTLINE_SHA and preset['tokenizer_policy_sha256']==OUTLINE_POLICY
    assert fixed.digest(preset['schema'])==OUTLINE_SHA
    preset['schema']['properties']['answer']['maxLength']=1000000
    assert fixed.schema_definition(preset_id=OUTLINE)['properties']['answer']['maxLength']==4096
    assert fixed.preset_descriptor(preset_id=OUTLINE,synthetic=True)['label']=='Outline JSON · synthetic fixture'
    for unknown in ('other',None,[],{'type':'object'}):
        with pytest.raises(ValueError):json_presets.get_preset(unknown)


@pytest.mark.parametrize('value',[
    {'answer':'x'}, {**VALUE,'extra':'x'}, {**VALUE,'answer':''}, {**VALUE,'title':''},
    {**VALUE,'title':'x'*161}, {**VALUE,'answer':'x'*4097}, {**VALUE,'bullets':[]},
    {**VALUE,'bullets':['x']*9}, {**VALUE,'bullets':['']}, {**VALUE,'bullets':['x'*513]},
    {**VALUE,'bullets':[1]}, {**VALUE,'bullets':'wrong'}, {**VALUE,'answer':'\ud800'},
])
def test_outline_value_schema_is_strict(value):
    with pytest.raises(fixed.FixedJSONError):fixed.validate_value(value,preset_id=OUTLINE)


def test_outline_result_selection_is_bound_to_accepted_profile():
    profile=fixed.fixture_output_profile(preset_id=OUTLINE)
    result={'value':VALUE,'output_profile':profile}
    assert fixed.validate_result(result,profile)==VALUE
    assert fixed.canonical_text(VALUE,preset_id=OUTLINE)==json.dumps(VALUE,sort_keys=True,separators=(',',':'),ensure_ascii=False)
    with pytest.raises(fixed.FixedJSONError):fixed.validate_result(result,fixed.fixture_output_profile())
    with pytest.raises(fixed.FixedJSONError):fixed.validate_value(VALUE)
    with pytest.raises(fixed.FixedJSONError):fixed.assert_output_profile(dual_preset_fixture(),profile)


def test_legacy_record_never_approves_outline_even_with_parser_schema_allowlist():
    cfg=dual_preset_fixture();cfg['fixed_json_profiles']={}
    with pytest.raises(fixed.FixedJSONError):fixed.native_output_profile(cfg,preset_id=OUTLINE)
    cfg['fixed_json_profile']['preset_id']=OUTLINE
    with pytest.raises(fixed.FixedJSONError):fixed.native_output_profile(cfg,preset_id=OUTLINE)
    with pytest.raises(fixed.FixedJSONError):fixed.native_output_profile(cfg)


@pytest.mark.parametrize('field,value',[
    ('version',True),('enabled',1),('qualified',1),('preset_id',fixed.PRESET_ID),
    ('tokenizer_policy_sha256',fixed.TOKENIZER_POLICY_SHA256),('evidence_sha256','invalid'),
    ('parser_profile_sha256','0'*64),('runtime_settings_sha256','0'*64),('extra',1),
])
def test_outline_native_attestation_is_independent_and_exact(field,value):
    cfg=dual_preset_fixture();answer=fixed.native_output_profile(cfg)
    cfg['fixed_json_profiles'][OUTLINE][field]=value
    with pytest.raises(fixed.FixedJSONError):fixed.native_output_profile(cfg,preset_id=OUTLINE)
    assert fixed.native_output_profile(cfg)==answer


def test_outline_map_withdrawal_does_not_change_answer_or_plain_runtime_settings():
    cfg=dual_preset_fixture();answer=fixed.native_output_profile(cfg)
    settings=fixed.runtime_settings(cfg);plain_settings=sglang_text.runtime_settings(cfg)
    cfg['fixed_json_profiles'][OUTLINE]['enabled']=False
    assert fixed.native_output_profile(cfg)==answer
    assert fixed.runtime_settings(cfg)==settings and sglang_text.runtime_settings(cfg)==plain_settings
    assert fixed.runtime_settings(RuntimeConfig(**cfg))==settings
    assert fixed.native_output_profile(RuntimeConfig(**cfg))==answer
    with pytest.raises(fixed.FixedJSONError):fixed.native_output_profile(cfg,preset_id=OUTLINE)


@pytest.mark.parametrize('engine',['vllm','sglang'])
def test_outline_runtime_config_and_raw_configuration_select_the_same_attestation(engine):
    cfg=dual_preset_fixture(engine)
    profile=fixed.native_output_profile(cfg,preset_id=OUTLINE)
    assert fixed.native_output_profile(RuntimeConfig(**cfg),preset_id=OUTLINE)==profile
    assert fixed.assert_output_profile(cfg,profile)==profile


@pytest.mark.parametrize('mapping',[None,[],{'unknown':{}},{fixed.PRESET_ID:{}}])
def test_unregistered_or_invalid_map_never_grants_outline_or_changes_answer(mapping):
    cfg=dual_preset_fixture();answer=fixed.native_output_profile(cfg)
    cfg['fixed_json_profiles']=mapping
    with pytest.raises(fixed.FixedJSONError):fixed.native_output_profile(cfg,preset_id=OUTLINE)
    assert fixed.native_output_profile(cfg)==answer


def test_outline_preflight_and_dispatch_use_identical_full_requests(outline_bridge):
    b=outline_bridge;profile=b.profile()
    params={'output_preset':OUTLINE,'max_output_tokens':32};limits={'input_tokens':8000,'output_tokens':32}
    preflight=text_client.preflight_fixed_json('Original public question',params,workspace_id='fixture_workspace',
        output_profile=profile,runtime_profile='research' if b.cfg['engine']=='sglang' else 'interactive',limits=limits)
    assert not b.journal.exists() and not b.engine_requests
    result=generate(b)
    assert result['structured_output']=={'value':VALUE,'output_profile':profile}
    assert result['text']==fixed.canonical_text(VALUE,preset_id=OUTLINE)
    assert len(b.engine_requests)==1 and len(b.tokenizer_requests)==2
    body=b.engine_requests[0]
    assert body==b.tokenizer_requests[0]['request']==b.tokenizer_requests[1]['request']
    assert body['messages']==fixed.messages('Original public question',preset_id=OUTLINE)
    assert body['response_format']==fixed.parser_parameters(preset_id=OUTLINE)['response_format']
    assert result['usage']['input_tokens']==preflight['input_tokens'] and result['usage']['authoritative'] is True


def test_outline_schema_overhead_rejects_before_inference_or_attempt(outline_bridge):
    b=outline_bridge
    with pytest.raises(TextAdapterError) as error:
        text_client.preflight_fixed_json('Original public question',{'output_preset':OUTLINE,'max_output_tokens':32},
            workspace_id='fixture_workspace',output_profile=b.profile(),limits={'input_tokens':30,'output_tokens':32})
    assert error.value.code=='TOKEN_LIMIT' and not b.engine_requests and not b.journal.exists()


def test_wrong_selected_preset_fails_before_private_transport_or_journal(outline_bridge):
    b=outline_bridge
    with pytest.raises(TextAdapterError) as error:generate(b,profile=fixed.native_output_profile(b.cfg))
    assert error.value.code=='OUTPUT_PROFILE_MISMATCH'
    assert not b.tokenizer_requests and not b.engine_requests and not b.journal.exists()


def test_outline_replay_and_preset_switch_never_repeat_inference(outline_bridge):
    b=outline_bridge;generate(b)
    with pytest.raises(TextAdapterError) as error:generate(b)
    assert error.value.code=='ATTEMPT_REPLAY'
    with pytest.raises(TextAdapterError) as error:generate(b,preset=fixed.PRESET_ID)
    assert error.value.code=='IDEMPOTENCY_CONFLICT' and len(b.engine_requests)==1


@pytest.mark.parametrize('answer,finish',[
    ('{"answer":"wrong shape"}','stop'),(json.dumps({**VALUE,'bullets':[]}), 'stop'),
    (json.dumps(VALUE),'length'),('{"answer":"unfinished','length'),
])
def test_invalid_or_truncated_outline_never_publishes_a_value(outline_bridge,answer,finish):
    b=outline_bridge;b.answer=answer;b.finish=finish
    with pytest.raises(TextAdapterError):generate(b)
    assert len(b.engine_requests)==1
    with sqlite3.connect(b.journal) as conn:assert conn.execute('SELECT state FROM attempts').fetchone()[0]=='failed'


def test_outline_preflight_rechecks_selected_map_withdrawal(outline_bridge):
    b=outline_bridge;profile=b.profile()
    b.tokenizer_change=lambda _response:b.cfg['fixed_json_profiles'][OUTLINE].update(enabled=False)
    with pytest.raises(TextAdapterError):
        text_client.preflight_fixed_json('Original public question',{'output_preset':OUTLINE},
            workspace_id='fixture_workspace',output_profile=profile)
    assert not b.engine_requests and not b.journal.exists()


def test_outline_precancel_has_no_private_requests(outline_bridge):
    b=outline_bridge
    with pytest.raises(InterruptedError):generate(b,cancelled=lambda:True)
    assert not b.tokenizer_requests and not b.engine_requests


@pytest.mark.parametrize('boundary',['tokenizer','during','done'])
def test_outline_withdrawal_during_dispatch_never_returns_or_emits_prefix(outline_bridge,boundary):
    b=outline_bridge;pieces=[]
    def withdraw():b.cfg['fixed_json_profiles'][OUTLINE]['enabled']=False
    if boundary=='tokenizer':b.tokenizer_change=lambda _data:withdraw()
    else:
        class Stream(httpx.AsyncByteStream):
            async def __aiter__(self):
                chunks=frames(b.engine_requests[-1],answer=b.answer).split('\n\n')
                for index,chunk in enumerate(chunks):
                    if index==(1 if boundary=='during' else 3):withdraw()
                    if chunk:yield (chunk+'\n\n').encode()
            async def aclose(self):b.closed=True
        b.stream=Stream()
    with pytest.raises(TextAdapterError):generate(b,on_token=pieces.append)
    assert pieces==[] and len(b.engine_requests)<=(0 if boundary=='tokenizer' else 1)
    if b.engine_requests:assert b.closed
    with sqlite3.connect(b.journal) as conn:assert conn.execute('SELECT state FROM attempts').fetchone()[0]=='failed'


def test_outline_late_cancel_discards_complete_buffer(outline_bridge):
    b=outline_bridge;pieces=[];cancelled=False
    class Stream(httpx.AsyncByteStream):
        async def __aiter__(self):
            nonlocal cancelled
            for index,chunk in enumerate(frames(b.engine_requests[-1],answer=b.answer).split('\n\n')):
                if index==1:cancelled=True
                if chunk:yield (chunk+'\n\n').encode()
        async def aclose(self):b.closed=True
    b.stream=Stream()
    with pytest.raises(InterruptedError):generate(b,cancelled=lambda:cancelled,on_token=pieces.append)
    assert pieces==[] and b.closed and len(b.engine_requests)==1
    with sqlite3.connect(b.journal) as conn:assert conn.execute('SELECT state FROM attempts').fetchone()[0]=='cancelled'


def test_discovery_lists_only_independently_attested_presets(monkeypatch):
    cfg=dual_preset_fixture();monkeypatch.setattr(text_registry,'status',lambda:deepcopy(cfg))
    cap=text_registry.capability(7)
    assert [p['preset_id'] for p in cap['output_presets']]==list(json_presets.PRESET_IDS)
    cfg['fixed_json_profiles'][OUTLINE]['enabled']=False
    assert [p['preset_id'] for p in text_registry.capability(7)['output_presets']]==[fixed.PRESET_ID]


def test_private_tokenizer_selects_outline_policy_and_rejects_profile_splices():
    cfg=dual_preset_fixture();calls=[]
    class Tokenizer:
        def apply_chat_template(self,messages,**kwargs):
            calls.append((messages,kwargs));return [1,2,3]
    client=TestClient(build_app(Tokenizer(),'synthetic-token-'*4,model_id=cfg['model_id'],
        fixed_json_configuration=lambda:deepcopy(cfg)))
    profile=fixed.native_output_profile(cfg,preset_id=OUTLINE)
    body={'model':cfg['model_id'],'messages':fixed.messages('Public fixture',preset_id=OUTLINE),
          'stream':True,'stream_options':{'include_usage':True},'max_tokens':32,'temperature':0.7,'top_p':0.8,
          'chat_template_kwargs':{'enable_thinking':False},**fixed.parser_parameters(preset_id=OUTLINE)}
    headers={'Authorization':'Bearer '+'synthetic-token-'*4}
    with client:
        assert client.post('/tokenize/fixed-json',json={'request':body,'output_profile':profile}).status_code==401
        response=client.post('/tokenize/fixed-json',headers=headers,json={'request':body,'output_profile':profile})
        assert response.status_code==200 and response.json()['request_sha256']==fixed.digest(body)
        assert calls[0][0]==body['messages'] and len(calls)==1
        wrong=deepcopy(body);wrong.update(fixed.parser_parameters())
        assert client.post('/tokenize/fixed-json',headers=headers,json={'request':wrong,'output_profile':profile}).status_code==422
        cfg['fixed_json_profiles'][OUTLINE]['enabled']=False
        assert client.post('/tokenize/fixed-json',headers=headers,json={'request':body,'output_profile':profile}).status_code==503
        assert len(calls)==1
