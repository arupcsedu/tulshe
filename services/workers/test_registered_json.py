"""General registered-format mechanics with injected CPU transports only."""
from copy import deepcopy
import json
import os
import sqlite3

import pytest

from . import fixed_json as fixed, json_presets, text_client, text_registry
from .test_fixed_json import bridge, native_fixture
from .test_outline_json_workers import dual_preset_fixture
from .text_adapter import TextAdapterError


ENTRY = {'label':'Action records','instruction':'Extract bounded action records.',
    'schema':{'type':'object','properties':{
        'actions':{'type':'array','maxItems':4,'items':{'type':'object','properties':{
            'task':{'type':'string','minLength':1,'maxLength':80},
            'priority':{'type':'integer','minimum':1.0,'maximum':3},
            'review':{'type':'boolean'}},'required':['task','priority','review'],'additionalProperties':False}},
        'category':{'type':'string','enum':['work','personal']}},
        'required':['actions','category'],'additionalProperties':False},
    'fixture_value':{'actions':[{'task':'Read the original note 🌙','priority':2,'review':False}],
                     'category':'work'}}


@pytest.fixture
def registered(tmp_path,monkeypatch):
    path=tmp_path/'formats.json'
    path.write_text(json.dumps({'version':1,'formats':[ENTRY]},ensure_ascii=False));path.chmod(0o600)
    monkeypatch.setenv(json_presets.REGISTRY_ENV,str(path))
    ident='registered-json-'+fixed.digest({'version':1,**ENTRY})
    return path,ident


def configured(ident,engine='vllm'):
    cfg=native_fixture(engine);definition=json_presets.get_preset(ident)
    cfg['parser_profile']['json_schema_digests'].append(definition['schema_sha256'])
    cfg['fixed_json_profile']['parser_profile_sha256']=fixed.digest(cfg['parser_profile'])
    record=deepcopy(cfg['fixed_json_profile'])
    record.update(preset_id=ident,tokenizer_policy_sha256=definition['tokenizer_policy_sha256'])
    cfg['fixed_json_profiles']={ident:record}
    return cfg


def test_definition_identity_and_canonical_schema_are_exact_and_detached(registered):
    _path,ident=registered;definition=json_presets.get_preset(ident)
    assert ident=='registered-json-'+fixed.digest({'version':1,**ENTRY})
    assert json_presets.PRESET_IDS==('answer-json-v1','outline-json-v1')
    assert json_presets.preset_ids()==(*json_presets.PRESET_IDS,ident)
    assert definition['version']==2 and definition['format_sha256']==ident.removeprefix('registered-json-')
    assert definition['schema_json']==json.dumps(ENTRY['schema'],ensure_ascii=False,sort_keys=True,separators=(',',':'))
    assert '1.0' in definition['schema_json']
    assert definition['schema_sha256']==fixed.digest(ENTRY['schema'])
    definition['fixture_value']['category']='personal'
    assert json_presets.get_preset(ident)['fixture_value']==ENTRY['fixture_value']


@pytest.mark.parametrize('field,replacement',[
    ('label','Another label'),('instruction','Another bounded extraction instruction.'),
    ('fixture_value',{'actions':[],'category':'personal'}),
])
def test_every_definition_field_is_part_of_immutable_identity(registered,field,replacement):
    path,old=registered;entry=deepcopy(ENTRY);entry[field]=replacement
    path.write_text(json.dumps({'version':1,'formats':[entry]}))
    new='registered-json-'+fixed.digest({'version':1,**entry})
    assert new!=old and json_presets.get_preset(new)['preset_id']==new
    with pytest.raises(ValueError):json_presets.get_preset(old)
    assert json_presets.get_preset()['preset_id']=='answer-json-v1'


@pytest.mark.parametrize('problem',[
    'extra-root','bool-version','non-list','duplicate-entry','too-many','duplicate-key',
    'nested-duplicate','nan','surrogate','invalid-utf8','oversized','public-mode','symlink','fifo',
    'remote-ref','array-root','bad-fixture','long-label','long-instruction',
])
def test_bad_optional_registry_grants_no_custom_authority_and_keeps_builtins(registered,problem):
    path,ident=registered;data={'version':1,'formats':[deepcopy(ENTRY)]};entry=data['formats'][0]
    if problem=='extra-root':data['extra']=True
    elif problem=='bool-version':data['version']=True
    elif problem=='non-list':data['formats']={}
    elif problem=='duplicate-entry':data['formats']*=2
    elif problem=='too-many':data['formats']=[{**ENTRY,'label':str(i)} for i in range(17)]
    elif problem=='remote-ref':entry['schema']={'$ref':'https://example.invalid/schema'}
    elif problem=='array-root':entry['schema']={'type':'array','maxItems':1,'items':{'type':'boolean'}}
    elif problem=='bad-fixture':entry['fixture_value']['actions'][0]['priority']=True
    elif problem=='long-label':entry['label']='x'*97
    elif problem=='long-instruction':entry['instruction']='x'*4097
    if problem=='duplicate-key':path.write_text('{"version":1,"version":1,"formats":[]}')
    elif problem=='nested-duplicate':path.write_text('{"version":1,"formats":[{"label":"a","label":"b"}]}')
    elif problem=='nan':path.write_text('{"version":1,"formats":[NaN]}')
    elif problem=='surrogate':path.write_text('{"version":1,"formats":[{"label":"\\ud800","instruction":"x","schema":{},"fixture_value":{}}]}')
    elif problem=='invalid-utf8':path.write_bytes(b'\xff')
    elif problem=='oversized':path.write_bytes(b' '*(json_presets.MAX_REGISTRY_BYTES+1))
    elif problem=='public-mode':path.chmod(0o644)
    elif problem=='symlink':
        target=path.with_suffix('.real');path.rename(target);path.symlink_to(target)
    elif problem=='fifo':path.unlink();os.mkfifo(path,0o600)
    else:path.write_text(json.dumps(data))
    assert json_presets.preset_ids()==json_presets.PRESET_IDS
    with pytest.raises(ValueError):json_presets.get_preset(ident)
    assert fixed.fixture_output_profile()['version']==1
    assert fixed.fixture_output_profile(preset_id='outline-json-v1')['version']==1


def test_registry_maximum_custom_count_and_public_label_bound(registered):
    path,_ident=registered
    entries=[{**ENTRY,'label':'x'*94+str(i).zfill(2)} for i in range(16)]
    path.write_text(json.dumps({'version':1,'formats':entries}))
    ids=json_presets.preset_ids();assert len(ids)==18
    assert all(len(fixed.preset_descriptor(preset_id=i,synthetic=True)['label'])<=128 for i in ids)


def test_fixture_json_bytes_have_a_separate_bound(registered):
    path,_ident=registered;entry=deepcopy(ENTRY)
    entry['schema']={'type':'object','properties':{'rows':{'type':'array','maxItems':64,
        'items':{'type':'string','maxLength':4096}}},'required':['rows'],'additionalProperties':False}
    entry['fixture_value']={'rows':['x'*4096]*8}
    path.write_text(json.dumps({'version':1,'formats':[entry]}))
    assert len(json.dumps(entry['fixture_value']).encode())>32768
    assert json_presets.preset_ids()==json_presets.PRESET_IDS


@pytest.mark.parametrize('numeric_schema',[
    {'type':'integer'}, {'type':'integer','minimum':0},
    {'type':['integer','null'],'maximum':10},
    {'type':'integer','minimum':0,'maximum':9007199254740992},
    {'type':'number','maximum':9007199254740992.0},
])
def test_registered_numeric_schema_literals_and_integer_bounds_are_interoperable(registered,numeric_schema):
    path,_ident=registered;entry=deepcopy(ENTRY)
    entry['schema']={'type':'object','properties':{'value':numeric_schema},'required':['value'],'additionalProperties':False}
    entry['fixture_value']={'value':1}
    path.write_text(json.dumps({'version':1,'formats':[entry]}))
    assert json_presets.preset_ids()==json_presets.PRESET_IDS


@pytest.mark.parametrize('unsafe',[9007199254740992,-9007199254740992,9007199254740992.0,10**127])
def test_unsafe_integer_valued_numbers_reject_in_fixture_and_every_output(registered,unsafe):
    path,_ident=registered;entry=deepcopy(ENTRY)
    entry['schema']={'type':'object','properties':{'values':{'type':'array','maxItems':2,
        'items':{'type':'number'}}},'required':['values'],'additionalProperties':False}
    entry['fixture_value']={'values':[0.125,9007199254740991]}
    path.write_text(json.dumps({'version':1,'formats':[entry]}))
    ident='registered-json-'+fixed.digest({'version':1,**entry})
    assert fixed.validate_value(entry['fixture_value'],preset_id=ident)==entry['fixture_value']
    with pytest.raises(fixed.FixedJSONError):fixed.validate_value({'values':[unsafe]},preset_id=ident)
    entry['fixture_value']={'values':[unsafe]}
    path.write_text(json.dumps({'version':1,'formats':[entry]}))
    assert json_presets.preset_ids()==json_presets.PRESET_IDS


def test_root_canonical_examples_load_as_two_general_formats(tmp_path,monkeypatch):
    from pathlib import Path
    examples=Path(__file__).resolve().parents[2]/'contracts/fixtures/registered-json-formats.json'
    path=tmp_path/'examples.json';path.write_bytes(examples.read_bytes());path.chmod(0o600)
    monkeypatch.setenv(json_presets.REGISTRY_ENV,str(path))
    data=json.loads(examples.read_text())
    assert len(json_presets.preset_ids())==4
    for entry in data['formats']:
        ident='registered-json-'+fixed.digest({'version':1,**entry})
        preset=json_presets.get_preset(ident)
        assert preset['fixture_value']==fixed.validate_value(entry['fixture_value'],preset_id=ident)
        assert 'answer' not in preset['fixture_value']


@pytest.mark.parametrize('engine',['vllm','sglang'])
def test_native_custom_profile_needs_exact_per_format_attestation(registered,engine):
    _path,ident=registered;cfg=configured(ident,engine);profile=fixed.native_output_profile(cfg,preset_id=ident)
    assert profile['version']==2 and profile['synthetic'] is False
    assert set(profile)==set(fixed.native_output_profile(cfg))|{'format_sha256','schema_json'}
    assert fixed.assert_output_profile(cfg,profile)==profile
    assert profile['preset_id']=='registered-json-'+profile['format_sha256']
    cfg['fixed_json_profiles']={}
    with pytest.raises(fixed.FixedJSONError):fixed.native_output_profile(cfg,preset_id=ident)
    assert fixed.native_output_profile(cfg)['version']==1


@pytest.mark.parametrize('field,replacement',[
    ('version',1),('format_sha256','0'*64),('schema_json','{}'),
    ('schema_sha256','0'*64),('tokenizer_policy_sha256','0'*64),
])
def test_profile_splicing_rejects(registered,field,replacement):
    _path,ident=registered;cfg=configured(ident);profile=fixed.native_output_profile(cfg,preset_id=ident)
    profile[field]=replacement
    with pytest.raises(fixed.FixedJSONError):fixed.assert_output_profile(cfg,profile)


def test_custom_withdrawal_never_poison_builtin_profiles(registered):
    path,ident=registered;cfg=configured(ident);answer=fixed.native_output_profile(cfg)
    accepted=fixed.native_output_profile(cfg,preset_id=ident);path.unlink()
    assert fixed.native_output_profile(cfg)==answer
    assert json_presets.preset_ids()==json_presets.PRESET_IDS
    with pytest.raises(fixed.FixedJSONError):fixed.assert_output_profile(cfg,accepted)


def test_stale_registered_attestation_does_not_disable_outline(registered):
    path,ident=registered;cfg=dual_preset_fixture()
    outline=fixed.native_output_profile(cfg,preset_id='outline-json-v1')
    cfg['fixed_json_profiles'][ident]={};path.unlink()
    assert fixed.native_output_profile(cfg,preset_id='outline-json-v1')==outline


def test_native_discovery_withdrawal_between_profile_and_descriptor_keeps_answer(registered,monkeypatch):
    path,ident=registered;cfg=configured(ident);resolve=fixed.native_output_profile
    def withdraw_after_resolving(value,*,preset_id=fixed.PRESET_ID):
        profile=resolve(value,preset_id=preset_id)
        if preset_id==ident:path.unlink()
        return profile
    monkeypatch.setattr(text_registry,'status',lambda:deepcopy(cfg))
    monkeypatch.setattr(fixed,'native_output_profile',withdraw_after_resolving)
    assert [p['preset_id'] for p in text_registry.capability(7)['output_presets']]==[fixed.PRESET_ID]


def test_registered_stream_preflight_and_publication_share_exact_request(registered,bridge):
    _path,ident=registered;cfg=configured(ident);bridge.cfg.clear();bridge.cfg.update(cfg)
    bridge.answer=json.dumps(ENTRY['fixture_value'],ensure_ascii=False)
    profile=fixed.native_output_profile(cfg,preset_id=ident)
    params={'output_preset':ident,'max_output_tokens':512}
    preflight=text_client.preflight_fixed_json('Extract original actions',params,workspace_id='fixture_workspace',output_profile=profile)
    result=text_client.generate_text('Extract original actions',params,job_id='registered_job',workspace_id='fixture_workspace',output_profile=profile)
    assert result['structured_output']=={'value':ENTRY['fixture_value'],'output_profile':profile}
    assert bridge.engine_requests[0]==bridge.tokenizer_requests[0]['request']==bridge.tokenizer_requests[1]['request']
    assert result['usage']['input_tokens']==preflight['input_tokens']
    with sqlite3.connect(bridge.journal) as conn:assert conn.execute('SELECT state FROM attempts').fetchone()[0]=='completed'


def test_registry_withdrawal_during_tokenization_prevents_inference(registered,bridge):
    path,ident=registered;cfg=configured(ident);bridge.cfg.clear();bridge.cfg.update(cfg)
    profile=fixed.native_output_profile(cfg,preset_id=ident);bridge.tokenizer_change=lambda _value:path.unlink()
    with pytest.raises(TextAdapterError):
        text_client.generate_text('Extract original actions',{'output_preset':ident},job_id='withdrawn_registry',workspace_id='fixture_workspace',output_profile=profile)
    assert not bridge.engine_requests

