"""Independent literal acceptance boundaries, separate from production registry."""
from copy import deepcopy
import hashlib
import pytest
from .fixtures import ANSWER,OUTLINE,SCHEMAS,HASHES,VALUES,configuration,digest,policy,native_profile,packed


def test_literal_schema_hashes_and_legacy_answer_defaults_are_unchanged():
    from services.workers import fixed_json as p
    assert digest(policy(ANSWER))=='ad22a630c7ce614aae77471562eee1db0d304faf8ad6649dcdfabb70d3808e3b'
    assert digest(policy(OUTLINE))=='f58e0d4e34ec63fde5adbce1ff9d8a330411273253bbf40db6df8f82ea781ad2'
    for preset in [ANSWER,OUTLINE]:
        assert digest(SCHEMAS[preset])==HASHES[preset]
        assert p.schema_definition(preset_id=preset)==SCHEMAS[preset]
        assert p.native_output_profile(configuration(),preset_id=preset)==native_profile(configuration(),preset)
    assert p.schema_definition()==SCHEMAS[ANSWER]
    assert p.native_output_profile(configuration())==native_profile(configuration(),ANSWER)
    expected={'version':1,'synthetic':True,'preset_id':ANSWER,'schema_sha256':HASHES[ANSWER],
        'parser_id':'fixed-json-fixture-v1','parser_profile_id':'synthetic_answer_json_v1',
        'parser_profile_sha256':digest({'fixture':'fixed-json-fixture-v1','schema':SCHEMAS[ANSWER]}),
        'runtime_settings_sha256':digest({'synthetic':True}),'tokenizer_protocol':'fixed-json-fixture-v1',
        'tokenizer_policy_sha256':digest({'fixture':'fixed-json-fixture-v1'}),
        'tokenizer_evidence_sha256':digest({'synthetic':True,'native_qualification':False}),
        'engine':'fixture-vllm','model_id':'text-standard','release_id':'fixture-text-v1',
        'checkpoint_digest':digest({'fixture':'checkpoint'}),'tokenizer_digest':digest({'fixture':'tokenizer'}),
        'template_digest':digest({'fixture':'template'}),'image_digest':'sha256:'+digest({'fixture':'runtime'}),
        'upstream_revision':hashlib.sha1(b'fixed-json-fixture-v1',usedforsecurity=False).hexdigest()}
    assert p.fixture_output_profile()==expected
    assert p.validate_value({'answer':''})=={'answer':''}


@pytest.mark.parametrize('value',[
    {'answer':'a','title':'t','bullets':['b']},
    {'answer':'a'*4096,'title':'t'*160,'bullets':['b'*512]*8},
    {'answer':'🙂'*4096,'title':'🙂'*160,'bullets':['🙂'*512]*8},
    VALUES[OUTLINE],
])
def test_outline_accepts_exact_independently_specified_unicode_boundaries(value):
    from services.workers import fixed_json as p
    assert p.validate_value(value,preset_id=OUTLINE)==value
    assert p.canonical_text(value,preset_id=OUTLINE)==packed(value)


@pytest.mark.parametrize('changes',[
    {'answer':''},{'answer':'a'*4097},{'answer':None},{'answer':False},
    {'title':''},{'title':'t'*161},{'title':[]},
    {'bullets':[]},{'bullets':['b']*9},{'bullets':['']},{'bullets':['b'*513]},
    {'bullets':[None]},{'bullets':[True]},{'bullets':[['b']]},{'bullets':'b'},
    {'extra':'unsupported'},
])
def test_outline_rejects_out_of_range_wrong_type_and_additional_fields(changes):
    from services.workers import fixed_json as p
    with pytest.raises(p.FixedJSONError):p.validate_value({**VALUES[OUTLINE],**changes},preset_id=OUTLINE)


@pytest.mark.parametrize('missing',['answer','title','bullets'])
def test_all_outline_fields_are_required(missing):
    from services.workers import fixed_json as p
    value=deepcopy(VALUES[OUTLINE]);del value[missing]
    with pytest.raises(p.FixedJSONError):p.validate_value(value,preset_id=OUTLINE)


def test_invalid_unicode_and_cross_preset_values_fail_without_registry_fallback():
    from services.workers import fixed_json as p
    for value,preset in [({'answer':'\ud800','title':'t','bullets':['b']},OUTLINE),(VALUES[OUTLINE],ANSWER),(VALUES[ANSWER],OUTLINE)]:
        with pytest.raises(p.FixedJSONError):p.validate_value(value,preset_id=preset)
    for preset in ['unknown-json',None,True,{},[]]:
        with pytest.raises((p.FixedJSONError,ValueError,TypeError)):p.schema_definition(preset_id=preset)


def test_registry_returns_detached_schema_and_policy_definitions():
    from services.workers import fixed_json as p
    schema=p.schema_definition(preset_id=OUTLINE);schema['properties']['title']['maxLength']=999
    assert p.schema_definition(preset_id=OUTLINE)==SCHEMAS[OUTLINE]
    for preset in [ANSWER,OUTLINE]:
        assert p.native_output_profile(configuration(),preset_id=preset)['tokenizer_policy_sha256']==digest(policy(preset))
