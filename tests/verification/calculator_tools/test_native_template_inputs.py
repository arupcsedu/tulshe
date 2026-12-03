"""Regression controls for native tool-template input normalization.

No model/GPU qualification: a separate real native/CPU vector campaign proves
the installed model template. These tests check protocol order, strict mapping
conversion, isolation, authority withdrawal and the actual private HTTP callsite.
"""
from copy import deepcopy
import json
import pytest
from fastapi.testclient import TestClient
from . import fixtures as f


def call_inputs():
    # Native receives this JSON order after a canonical HTTP serializer. Its
    # Pydantic models restore envelope/function order but leave schema maps alone.
    return f.messages(f.CALL,'Original café বাংলা 👩🏽‍🚀 calculator label.'),json.loads(f.packed(f.parser_parameters(f.CALL)['tools']))


def final_inputs():
    profile=f.native_profile(f.configuration())
    return f.messages(f.FINAL,'Original café বাংলা result.',f.receipt(f.ARGUMENTS,profile))


def test_native_tool_envelope_order_changes_without_reordering_nested_schema_or_input():
    from services.workers import fixed_tools as p
    rows,tools=call_inputs();before=deepcopy((rows,tools));schema=deepcopy(tools[0]['function']['parameters'])
    rendered,rendered_tools=p.native_template_inputs(f.CALL,rows,tools)
    assert list(tools[0])==['function','type']
    assert list(tools[0]['function'])==['description','name','parameters','strict']
    assert list(rendered_tools[0])==['type','function']
    assert list(rendered_tools[0]['function'])==['name','description','parameters','strict']
    assert json.dumps(rendered_tools[0]['function']['parameters'])==json.dumps(schema)
    assert list(rendered_tools[0]['function']['parameters']['properties'])==['left','operation','right']
    assert rendered==rows and rendered_tools==tools and (rows,tools)==before
    # Equal data and equal token count alone do not establish template identity.
    assert json.dumps(rendered_tools)!=json.dumps(tools)
    rendered_tools[0]['function']['parameters']['properties']['left']['minimum']=-1
    assert (rows,tools)==before


def test_final_assistant_arguments_become_mapping_with_exact_json_inner_order():
    from services.workers import fixed_tools as p
    rows=final_inputs();before=deepcopy(rows)
    rendered,tools=p.native_template_inputs(f.FINAL,rows)
    assert tools is None and rows==before
    assert isinstance(rows[2]['tool_calls'][0]['function']['arguments'],str)
    actual=rendered[2]['tool_calls'][0]['function']['arguments']
    assert actual=={'left':7,'operation':'divide','right':3}
    assert list(actual)==['left','operation','right']
    assert rendered[3]['content']=='{"denominator":"3","numerator":"7"}'
    assert rendered[1]['content']==rows[1]['content']
    actual['left']=9;assert rows==before


@pytest.mark.parametrize('damage',['function','schema','strict','extra','parallel'])
def test_normalizer_does_not_admit_other_tools_or_changed_tool_definitions(damage):
    from services.workers import fixed_tools as p
    rows,tools=call_inputs()
    if damage=='function':tools[0]['function']['name']='fetch_url'
    elif damage=='schema':tools[0]['function']['parameters']['properties']['left']['maximum']=2000000000
    elif damage=='strict':tools[0]['function']['strict']=False
    elif damage=='extra':tools[0]['function']['arbitrary']='forbidden'
    else:tools.append(deepcopy(tools[0]))
    with pytest.raises(p.FixedToolError):p.native_template_inputs(f.CALL,rows,tools)


@pytest.mark.parametrize('arguments',[
    '{"left":7,"left":8,"operation":"divide","right":3}',
    '{"left":1000000001,"operation":"divide","right":3}',
    '{"left":true,"operation":"divide","right":3}',
    '{"left":7,"operation":"divide","right":0}',
    '[7,3]',
])
def test_final_mapping_conversion_is_strict_and_keeps_calculator_bounds(arguments):
    from services.workers import fixed_tools as p
    rows=final_inputs();rows[2]['tool_calls'][0]['function']['arguments']=arguments
    with pytest.raises(p.FixedToolError):p.native_template_inputs(f.FINAL,rows)


@pytest.mark.parametrize('damage',['name','call_id','tool_result','extra_assistant','tools'])
def test_final_normalizer_preserves_matched_known_history(damage):
    from services.workers import fixed_tools as p
    rows=final_inputs();tools=None
    if damage=='name':rows[2]['tool_calls'][0]['function']['name']='fetch_url'
    elif damage=='call_id':rows[3]['tool_call_id']='other_call'
    elif damage=='tool_result':rows[3]['content']='{"denominator":"1","numerator":"999"}'
    elif damage=='extra_assistant':rows[2]['reasoning']='forbidden'
    else:tools=f.parser_parameters(f.CALL)['tools']
    with pytest.raises(p.FixedToolError):p.native_template_inputs(f.FINAL,rows,tools)


def test_old_tokenizer_policy_record_loses_authority():
    from services.workers import fixed_tools as p
    cfg=f.configuration();old=deepcopy(f.POLICY);old['version']=1;old.pop('native_template_normalization')
    assert f.digest(old)!=p.TOKENIZER_POLICY_SHA256
    cfg['fixed_tool_profiles'][f.PRESET]['tokenizer_policy_sha256']=f.digest(old)
    with pytest.raises(p.FixedToolError):p.native_tool_profile(cfg)


@pytest.mark.parametrize('stage',[f.CALL,f.FINAL])
def test_private_http_endpoint_renders_normalized_inputs_only_after_current_profile_validation(stage):
    from services.workers import fixed_tools as p
    from services.workers.text_tokenizer import build_app
    cfg=f.configuration();profile=f.native_profile(cfg);seen=[]
    class CaptureTokenizer:
        def apply_chat_template(self,messages,**kwargs):
            seen.append((deepcopy(messages),deepcopy(kwargs)))
            return [11,12,13]
    rows,tools=call_inputs()if stage==f.CALL else(final_inputs(),None)
    options=f.parser_parameters(stage);body={'model':cfg['model_id'],'messages':rows,'stream':True,'stream_options':{'include_usage':True},
      'max_tokens':256,'temperature':0.7,'top_p':0.8,'chat_template_kwargs':{'enable_thinking':False},**options}
    if stage==f.CALL:body['tools']=tools
    app=build_app(CaptureTokenizer(),f.SECRET,model_id=cfg['model_id'],context_window=cfg['context_window'],fixed_tool_configuration=lambda:deepcopy(cfg))
    with TestClient(app)as client:
        headers={'Authorization':'Bearer '+f.SECRET};value={'request':body,'tool_profile':profile,'stage':stage}
        response=client.post('/tokenize/fixed-tool',headers=headers,json=value)
        assert response.status_code==200,response.text
        assert response.json()['tokens']==[11,12,13]and len(seen)==1
        actual,kwargs=seen[0]
        assert kwargs['enable_thinking']is False and kwargs['add_generation_prompt']is True
        if stage==f.CALL:assert list(kwargs['tools'][0])==['type','function']and list(kwargs['tools'][0]['function'])==['name','description','parameters','strict']
        else:assert isinstance(actual[2]['tool_calls'][0]['function']['arguments'],dict)and 'tools'not in kwargs
        cfg['fixed_tool_profiles'][f.PRESET]['enabled']=False
        assert client.post('/tokenize/fixed-tool',headers=headers,json=value).status_code==503
        assert len(seen)==1
        # The plain tokenizer stays closed to tool messages and definitions.
        assert client.post('/tokenize',headers=headers,json={'model':cfg['model_id'],'messages':rows,'tools':tools,'chat_template_kwargs':{'enable_thinking':False}}).status_code==422
        assert len(seen)==1
