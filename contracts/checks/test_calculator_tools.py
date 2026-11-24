"""Public tool contracts bind one fixed protocol without changing old JSON."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path

import jsonschema
import pytest

ROOT=Path(__file__).resolve().parents[2]
DOCUMENT=json.loads((ROOT/'contracts/openapi.json').read_text())
VECTORS=json.loads((ROOT/'contracts/fixtures/contract-vectors.json').read_text())


def sample(ident):
    return deepcopy(next(row['value'] for row in VECTORS['snapshots'] if row['id']==ident))


def valid(schema,value):
    resolver=jsonschema.RefResolver.from_schema(DOCUMENT)
    return jsonschema.Draft202012Validator({'$ref':'#/components/schemas/'+schema},resolver=resolver).is_valid(value)


def test_public_profile_and_exact_schemas_have_independent_literal_hashes():
    profile=sample('calculator-profile');preset=sample('calculator-preset')
    encode=lambda value:json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=False).encode()
    assert preset['tool_profile_sha256']==hashlib.sha256(encode(profile)).hexdigest()
    assert profile['tool_schema_sha256']=='cae1923eb8475938c1ace2485aae1871f74c65ecabb8e8928ab10c21882f4944'
    assert profile['final_schema_sha256']=='832d3b25e0af27be2cc20b8ba8a24aede35ff9934b470b7cd608be3a260d2431'
    assert hashlib.sha256(encode(sample('calculator-budget-policy'))).hexdigest()=='cb12e61db63e1bd9d7f006c69b1ad12149976b30c9de5297980ceb4139b69d88'
    assert valid('CalculatorToolProfile',profile) and valid('CalculatorToolPreset',preset)


@pytest.mark.parametrize('field,value',[
    ('tool_name','execute'),('preset_id','unknown'),('version',2),
    ('tool_schema_sha256','a'*64),('final_schema_sha256','b'*64),('budget_policy_sha256','c'*64),
    ('protocol','fixed-calculator-roundtrip-v1'),('tokenizer_protocol','fixed-calculator-request-v1'),
    ('parser_profile_sha256','malformed'),('unexpected','extra'),
])
def test_public_profile_rejects_schema_and_fixture_protocol_confusion(field,value):
    profile=sample('calculator-profile');profile[field]=value
    assert not valid('CalculatorToolProfile',profile)


@pytest.mark.parametrize('change',['missing_hash','missing_profile','both_formats'])
@pytest.mark.parametrize('schema,ident',[('Quote','quote-calculator'),('Job','job-calculator')])
def test_accepted_tool_fields_are_paired_and_exclusive_with_json(schema,ident,change):
    value=sample(ident)
    if change=='missing_hash':del value['tool_profile_sha256']
    elif change=='missing_profile':del value['tool_profile']
    else:value['output_profile']=sample('fixed-json-profile')
    assert not valid(schema,value)


@pytest.mark.parametrize('arguments',[
    {'operation':'add','left':True,'right':2},{'operation':'add','left':1.5,'right':2},
    {'operation':'add','left':1000000001,'right':2},{'operation':'add','left':-1000000001,'right':2},
    {'operation':'execute','left':1,'right':2},{'operation':'add','left':1,'right':2,'expression':'x'},
])
def test_calculator_arguments_are_strict_typed_and_bounded(arguments):
    assert not valid('CalculatorArguments',arguments)


@pytest.mark.parametrize('value',[
    {'numerator':'-0','denominator':'1'},{'numerator':'01','denominator':'1'},
    {'numerator':'1','denominator':'0'},{'numerator':'1','denominator':'-1'},
    {'numerator':'1','denominator':'1','extra':True},{'numerator':1,'denominator':'1'},
])
def test_exact_rational_wire_shape_preserves_decimal_strings(value):
    assert not valid('ExactRational',value)


def test_legacy_json_value_and_known_empty_answer_stay_valid():
    assert valid('FixedJSONValue',{'answer':''})
    assert valid('Job',sample('job-fixed-json'))
    assert valid('Job',sample('job-outline-json'))
    assert valid('Job',sample('job-calculator'))
