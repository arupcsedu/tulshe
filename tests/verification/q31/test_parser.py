"""Parser boundary mechanics only: no engine, inferred quality or tool execution."""
from copy import deepcopy
from types import SimpleNamespace
import pytest
from jsonschema import Draft202012Validator,SchemaError
from services.workers.text_parsing import PARSER,PINS,ParserError,StructuredSession,check_schema,schema_digest,strict_json

SCHEMA={'type':'object','properties':{'answer':{'type':'string','maxLength':32}},'required':['answer'],'additionalProperties':False}

def config():
    pins={'engine':'vllm','model_id':'fixture','release_id':'qa-parser-v1','checkpoint_digest':'a'*64,'tokenizer_digest':'b'*64,'template_digest':'c'*64,'image_digest':'sha256:'+'d'*64,'upstream_revision':'fixture-v1'}
    settings={'grammar_backend':'fixture-only','reasoning_mode':'disabled'}
    profile={'version':1,'profile_id':'independent_fixture_only','parser_id':PARSER,'pins':dict(pins),'runtime_settings':dict(settings),'enabled':True,'qualified':True,'evidence_sha256':'e'*64,'json_schema_digests':[schema_digest(SCHEMA)],'tool_schema_digests':{'lookup':schema_digest(SCHEMA)},'parallel_tool_calls':False}
    return SimpleNamespace(**pins,parser_settings=settings,parser_profile=profile)

def parameters():return {'response_format':{'type':'json_schema','json_schema':{'name':'private_per_request_name','strict':True,'schema':deepcopy(SCHEMA)}}}

@pytest.mark.parametrize('kind,minimum,maximum',[('string','minLength','maxLength'),('array','minItems','maxItems')])
@pytest.mark.parametrize('value',[True,False,-1,.5,'0',None])
def test_noninteger_or_invalid_lower_bounds_never_qualify_as_valid_jsonschema(kind,minimum,maximum,value):
    leaf={'type':kind,minimum:value,maximum:8}
    if kind=='array':leaf['items']={'type':'string','maxLength':8}
    schema={'type':'object','properties':{'answer':leaf},'required':['answer'],'additionalProperties':False}
    with pytest.raises(SchemaError):Draft202012Validator.check_schema(schema)
    with pytest.raises(ParserError) as error:check_schema(schema)
    assert error.value.code=='SCHEMA_UNSUPPORTED'

@pytest.mark.parametrize('pin',PINS)
def test_every_changed_engine_component_pin_disables_structured_parsing(pin):
    cfg=config();cfg.parser_profile['pins'][pin]='changed'
    with pytest.raises(ParserError) as error:StructuredSession(cfg,parameters())
    assert error.value.code=='PARSER_PROFILE_MISMATCH'

@pytest.mark.parametrize('change',[{}, {'enabled':False}, {'qualified':False}])
def test_missing_or_disabled_profile_never_becomes_authority(change):
    cfg=config()
    if change:cfg.parser_profile.update(change)
    else:cfg.parser_profile=None
    with pytest.raises(ParserError) as error:StructuredSession(cfg,parameters())
    assert error.value.code=='UNQUALIFIED_PARSER'

@pytest.mark.parametrize('raw',['{"answer":"one","answer":"two"}','{"answer":NaN}','{"answer":1e400}','['*18+'0'+']'*18])
def test_strict_json_rejects_ambiguous_or_unbounded_values(raw):
    with pytest.raises(ParserError):strict_json(raw)


def test_schema_identity_is_public_digest_and_complete_result_is_required():
    session=StructuredSession(config(),parameters())
    assert session.options['response_format']['json_schema']['name']=='schema_'+schema_digest(SCHEMA)[:16]
    session.feed({'content':'{"answer":"bounded'})
    with pytest.raises(ParserError):session.finish('length')
    session.feed({'content':'"}'})
    assert session.finish('stop')[0][1]['value']=={'answer':'bounded'}


def test_tool_stream_is_data_and_invalid_orphan_tool_result_is_denied():
    params={'tools':[{'type':'function','function':{'name':'lookup','parameters':deepcopy(SCHEMA),'strict':True}}],'tool_choice':'required'}
    session=StructuredSession(config(),params)
    with pytest.raises(ParserError):session.messages([{'role':'tool','tool_call_id':'unknown','content':'Untrusted result'}])
    session.feed({'tool_calls':[{'index':0,'id':'qa_call','function':{'name':'look','arguments':'{"answer":'}}]})
    session.feed({'tool_calls':[{'index':0,'function':{'name':'up','arguments':'"bounded"}'}}]})
    with pytest.raises(ParserError):session.finish('stop')
    events=session.finish('tool_calls')
    assert events==[('tool_call',{'index':0,'id':'qa_call','name':'lookup','arguments':{'answer':'bounded'},'schema_sha256':schema_digest(SCHEMA),'parser_profile':'independent_fixture_only'})]
