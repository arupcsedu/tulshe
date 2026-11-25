"""Pure public authority binding; no application import, database or service."""
from copy import deepcopy
import json

import pytest

from . import fixed_json as api
from services.workers import fixed_json, json_presets
from services.workers.test_registered_json import ENTRY


@pytest.fixture
def formats(tmp_path,monkeypatch):
    path=tmp_path/'formats.json';path.write_text(json.dumps({'version':1,'formats':[ENTRY]}));path.chmod(0o600)
    monkeypatch.setenv(json_presets.REGISTRY_ENV,str(path));monkeypatch.setenv('TULSHE_FIXED_JSON_FIXTURE_ENABLED','1')
    monkeypatch.setattr(api.config,'PROFILE','cpu-dev')
    ident='registered-json-'+fixed_json.digest({'version':1,**ENTRY})
    cap={'id':'text-standard','capability_id':'text-standard','model_id':'text-standard',
        'route':'fixture-vllm','release_id':'fixture-text-v1','environment_profile':'cpu-dev',
        'mode':'text','available':True,'outputs':['text'],'parameters':{'max_output_tokens':{'type':'integer'}},
        'limits':{'max_input_tokens':8000,'max_output_tokens':2000}}
    return path,ident,cap


def test_catalog_is_dynamic_and_reveals_only_public_descriptor(formats):
    _path,ident,cap=formats;decorated=api.decorate(cap)
    assert [p['preset_id'] for p in decorated['output_presets']]==[*json_presets.PRESET_IDS,ident]
    assert all(set(p)=={'preset_id','label','schema_sha256','cancel_terms','partial_terms'} for p in decorated['output_presets'])
    assert 'instruction' not in json.dumps(decorated) and 'fixture_value' not in json.dumps(decorated)
    assert cap['outputs']==['text'] and 'output_presets' not in cap


def test_catalog_withdrawal_between_profile_and_descriptor_keeps_builtins(formats,monkeypatch):
    path,ident,cap=formats;resolve=api.resolve
    def withdraw_after_resolving(value,*,preset_id=fixed_json.PRESET_ID):
        profile=resolve(value,preset_id=preset_id)
        if preset_id==ident:path.unlink()
        return profile
    monkeypatch.setattr(api,'resolve',withdraw_after_resolving)
    assert [p['preset_id'] for p in api.decorate(cap)['output_presets']]==list(json_presets.PRESET_IDS)


def test_custom_fixture_publishes_explicit_non_answer_value_with_v2_binding(formats):
    _path,ident,cap=formats;params={'output_preset':ident,'max_output_tokens':512}
    accepted=api.bind(cap,'Extract the original note',params,workspace_id='fixture_workspace')
    accepted['parameters']=params
    result=api.fixture_result(accepted)
    assert result['structured_output']['value']==ENTRY['fixture_value']
    assert 'answer' not in result['structured_output']['value']
    assert result['structured_output']['output_profile']['version']==2
    assert result['structured_output']['output_profile']['synthetic'] is True
    assert api.validate_publication(accepted,result)==ENTRY['fixture_value']


def test_custom_registry_withdrawal_rejects_accepted_publication_without_affecting_builtin(formats):
    path,ident,cap=formats;params={'output_preset':ident}
    accepted=api.bind(cap,'Original note',params,workspace_id='fixture_workspace');accepted['parameters']=params
    result=api.fixture_result(accepted);path.unlink()
    with pytest.raises(fixed_json.FixedJSONError):api.validate_publication(accepted,result)
    assert [p['preset_id'] for p in api.decorate(cap)['output_presets']]==list(json_presets.PRESET_IDS)


def test_unknown_format_rejects_before_preflight_or_native_configuration(formats,monkeypatch):
    _path,_ident,cap=formats
    monkeypatch.setattr(api,'preflight',lambda *_a,**_k:pytest.fail('Unknown format reached tokenization'))
    with pytest.raises(fixed_json.FixedJSONError):
        api.bind(cap,'Original note',{'output_preset':'registered-json-'+'0'*64},workspace_id='fixture_workspace')


def test_unapproved_caller_schema_is_not_accepted(formats):
    _path,ident,cap=formats
    with pytest.raises(fixed_json.FixedJSONError):
        api.bind(cap,'Original note',{'output_preset':ident,'schema':ENTRY['schema']},workspace_id='fixture_workspace')


def test_invalid_optional_file_keeps_exact_legacy_profiles_and_unknown_custom_unavailable(formats):
    path,ident,cap=formats;answer=fixed_json.fixture_output_profile();outline=fixed_json.fixture_output_profile(preset_id='outline-json-v1')
    path.write_text('{broken')
    assert len(api.decorate(cap)['output_presets'])==2
    assert fixed_json.fixture_output_profile()==answer
    assert fixed_json.fixture_output_profile(preset_id='outline-json-v1')==outline
    with pytest.raises(fixed_json.FixedJSONError):api.resolve(cap,preset_id=ident)


def test_custom_schema_profile_cannot_be_replaced_before_publication(formats):
    _path,ident,cap=formats;params={'output_preset':ident}
    accepted=api.bind(cap,'Original note',params,workspace_id='fixture_workspace');accepted['parameters']=params
    result=api.fixture_result(accepted);changed=deepcopy(result)
    changed['structured_output']['output_profile']['schema_json']='{}'
    with pytest.raises(fixed_json.FixedJSONError):api.validate_publication(accepted,changed)

