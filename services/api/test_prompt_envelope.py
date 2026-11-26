"""Pure transport/unit guards. No DB/model fixture or native authority."""
import pytest
from .prompt_envelope import validate,PromptEnvelopeError,LONG_CAPABILITY,LONG_ROUTE,LONG_ENVIRONMENT

def body(capability,prompt):return {'capability_id':capability,'input':{'prompt':prompt}}

@pytest.mark.parametrize('capability',['auto','text-qwen38-27b','unknown','text-qwen38-27b-64k-fp8','text-qwen38-27b-64k-bf16-retired','export-mp4'])
def test_every_legacy_unknown_and_disabled_alias_keeps_legacy_character_guard(capability):
    with pytest.raises(PromptEnvelopeError):validate(body(capability,'a'*32001))

def test_resolved_alias_cannot_gain_long_envelope():
    candidate=body(LONG_CAPABILITY,'a'*127000)
    validate(candidate)
    with pytest.raises(PromptEnvelopeError):validate(candidate,resolved={'id':'old','route':'fixture-vllm','environment_profile':'cpu-dev'})
    validate(candidate,resolved={'id':LONG_CAPABILITY,'route':LONG_ROUTE,'environment_profile':LONG_ENVIRONMENT})

def test_server_uses_codepoints_and_real_utf8_not_browser_utf16_units():
    emoji='🙂'*32000
    assert len(emoji)==32000 and len(emoji.encode('utf-16-le'))//2==64000
    validate(body('text-standard',emoji)) # Transport only; model-token limits still apply.
    with pytest.raises(PromptEnvelopeError):validate(body('text-standard',emoji+'a'))
    validate(body(LONG_CAPABILITY,'🙂'*65536))
    with pytest.raises(PromptEnvelopeError):validate(body(LONG_CAPABILITY,'🙂'*65537))
    with pytest.raises(PromptEnvelopeError):validate(body(LONG_CAPABILITY,'\ud800'))

def test_export_project_marker_remains_valid():validate(body('export-mp4','Export project'))


def test_public_wire_has_same_capability_aware_legacy_guard():
    import jsonschema
    from tools.contracts import schemas
    schema={'$ref':'#/components/schemas/QuoteRequest','components':{'schemas':schemas}}
    request={'project_id':'project','capability_id':'unknown','input':{'prompt':'a'*32001}}
    with pytest.raises(jsonschema.ValidationError):jsonschema.validate(request,schema)
    request['capability_id']=LONG_CAPABILITY
    jsonschema.validate(request,schema) # Wire parsing permits it, not runtime authority.
