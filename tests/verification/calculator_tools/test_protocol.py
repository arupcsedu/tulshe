"""Independent exact-arithmetic and typed calculator protocol boundaries."""
from copy import deepcopy
from random import Random
import pytest
from .fixtures import *


def test_independent_literal_fingerprints_match_frozen_contract():
    from services.workers import fixed_tools as p
    from services.workers import fixed_json
    assert p.TOOL_SCHEMA==ARGUMENTS_SCHEMA and p.FINAL_SCHEMA==FINAL_SCHEMA
    assert digest(ARGUMENTS_SCHEMA)==TOOL_SHA==p.TOOL_SCHEMA_SHA256
    assert digest(FINAL_SCHEMA)==FINAL_SHA==p.FINAL_SCHEMA_SHA256
    assert digest(BUDGET)==BUDGET_SHA==p.BUDGET_POLICY_SHA256
    assert p.TOKENIZER_POLICY==POLICY and p.TOKENIZER_POLICY_SHA256==POLICY_SHA
    assert fixed_json.validate_value({'answer':''},preset_id='answer-json-v1')=={'answer':''}
    for engine in ['vllm','sglang']:assert p.native_tool_profile(configuration(engine))==native_profile(configuration(engine))


@pytest.mark.parametrize('operation',['add','subtract','multiply','divide'])
def test_fraction_reference_including_extremes_signs_zero_and_large_products(operation):
    from services.workers import fixed_tools as p
    rng=Random(928631)
    pairs=[(-1000000000,1000000000),(1000000000,-1000000000),(0,1),(1,3),(-7,3),(7,-3),(999999937,999999929)]
    pairs.extend((rng.randint(-1000000000,1000000000),rng.randint(-1000000000,1000000000) or 1) for _ in range(32))
    for left,right in pairs:
        arguments={'operation':operation,'left':left,'right':right};before=deepcopy(arguments)
        assert p.calculate(arguments)==reference(arguments)
        assert arguments==before


@pytest.mark.parametrize('patch',[{'left':True},{'left':1.0},{'left':'1'},{'left':None},{'left':1000000001},{'left':-1000000001},
    {'right':False},{'right':1000000001},{'operation':'pow'},{'operation':[]},{'extra':'forbidden'}])
def test_invalid_integer_arguments_never_execute_or_coerce(patch):
    from services.workers import fixed_tools as p
    with pytest.raises(p.FixedToolError):p.calculate({**ARGUMENTS,**patch})


def test_division_by_zero_and_missing_arguments_are_explicit_failures():
    from services.workers import fixed_tools as p
    with pytest.raises(p.FixedToolError) as error:p.calculate({'operation':'divide','left':1,'right':0})
    assert error.value.code=='TOOL_DIVISION_BY_ZERO'
    for key in ARGUMENTS:
        value=deepcopy(ARGUMENTS);del value[key]
        with pytest.raises(p.FixedToolError):p.calculate(value)


@pytest.mark.parametrize('selected',[511,2001,True,512.0,'512'])
def test_output_selection_rejects_below_minimum_above_maximum_and_wrong_types(selected):
    from services.workers import fixed_tools as p
    with pytest.raises(p.FixedToolError):p.parameters({'tool_preset':PRESET,'max_output_tokens':selected})


def test_output_default_split_and_profile_receipt_binding_are_exact():
    from services.workers import fixed_tools as p
    assert p.parameters({'tool_preset':PRESET})=={'input_tokens':8000,'output_tokens':512}
    for selected in [512,2000]:assert p.parameters({'tool_preset':PRESET,'max_output_tokens':selected})['output_tokens']==selected
    profile=native_profile(configuration());expected=receipt(ARGUMENTS,profile)
    assert p.tool_result(ARGUMENTS,profile)==expected
    assert p.validate_tool_result(expected,profile)==expected
    for field in ['tool_profile_sha256','tool_schema_sha256']:
        damaged=deepcopy(expected);damaged[field]='0'*64
        with pytest.raises(p.FixedToolError):p.validate_tool_result(damaged,profile)
    for value in [{'numerator':'14','denominator':'6'},{'numerator':7,'denominator':'3'},{'numerator':'07','denominator':'3'},
        {'numerator':'7','denominator':'-3'},{'numerator':'-0','denominator':'1'}]:
        damaged=deepcopy(expected);damaged['result']=value
        with pytest.raises(p.FixedToolError):p.validate_tool_result(damaged,profile)


def test_selected_tool_and_json_presets_are_mutually_exclusive():
    from services.workers import fixed_tools as p
    for patch in [{'output_preset':'answer-json-v1'},{'tools':[]},{'tool_choice':'auto'},{'response_format':{'type':'json_object'}}]:
        with pytest.raises(p.FixedToolError):p.parameters({'tool_preset':PRESET,**patch})
