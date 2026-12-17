"""Native Gemini protocol fixtures through MockTransport; no supplier API calls."""
import asyncio
from copy import deepcopy
import json
import sqlite3

import httpx
import pytest

from . import gemini_text
from .text_models import TextInvocation, TextModelGateway, TextProfile

KEY = 'synthetic-google-key-never-real'
MODEL = 'gemini-fixture'
VERSION = 'gemini-fixture-001'


def profile(tmp_path, **changes):
    key = tmp_path / 'key';key.write_text(KEY);key.chmod(0o600)
    return TextProfile.model_validate({'id':'gemini-test','label':'Gemini fixture','model_id':MODEL,
        'base_url':gemini_text.ORIGIN,'api_key_file':str(key),'response_model_ids':[VERSION],
        'region':'fixture-region','retention_policy':'Fixture policy only; no live provider verification.',
        'max_input_chars':200,'max_output_tokens':32,'max_calls':10,'max_total_output_tokens':320,
        'timeout_seconds':2,'response_retention_seconds':60,'expires_at':'2099-01-01T00:00:00Z',**changes})


def invocation(value, **changes):
    return TextInvocation.model_validate({'schema_version':'1.0.0','request_id':'original_request','workspace_id':'workspace_test',
        'profile_id':value.id,'profile_sha256':value.digest,'prompt':'Return exactly 4 for 2 + 2.','max_output_tokens':20,
        'consent':{'accepted':True,'profile_sha256':value.digest},**changes})


def response(**changes):
    return {'modelVersion':VERSION,'responseId':'provider-response-fixture',
        'candidates':[{'index':0,'content':{'role':'model','parts':[{'text':'4'}]},'finishReason':'STOP'}],
        'usageMetadata':{'promptTokenCount':7,'candidatesTokenCount':1,'thoughtsTokenCount':8,
                         'cachedContentTokenCount':3,'totalTokenCount':16},**changes}


class Gateway(TextModelGateway):
    async def _perform(self, configured, requested, key):
        return await gemini_text.perform(configured, requested, key, transport=self.transport)


def call(tmp_path, payload=None, *, status=200, updates=None):
    p=profile(tmp_path,**(updates or {}));i=invocation(p);requests=[]
    def supplier(request):
        requests.append(request)
        return httpx.Response(status,json=response() if payload is None else payload)
    gateway=Gateway({p.id:p},tmp_path/'state',transport=httpx.MockTransport(supplier))
    result=gateway.generate(i.model_dump())
    return result,gateway,p,i,requests


def test_native_request_has_one_text_candidate_and_preserves_inclusive_reasoning_and_cache_usage(tmp_path):
    result,gateway,p,i,requests=call(tmp_path)
    assert result['state']=='completed' and result['text']=='4' and result['model_id']==VERSION
    assert result['usage']=={'prompt_tokens':7,'completion_tokens':9,'total_tokens':16}
    assert result['provider_usage']=={'provider':'google','prompt_tokens':7,'visible_output_tokens':1,'thinking_tokens':8,
        'cached_input_tokens':3,'tool_use_prompt_tokens':0,'total_tokens':16}
    assert len(requests)==1
    request=requests[0]
    assert request.method=='POST' and str(request.url)==gemini_text.ORIGIN+'/models/'+MODEL+':generateContent'
    assert request.headers['x-goog-api-key']==KEY and 'authorization'not in request.headers
    assert json.loads(request.content)=={'contents':[{'role':'user','parts':[{'text':i.prompt}]}],
        'generationConfig':{'candidateCount':1,'maxOutputTokens':20,'responseMimeType':'text/plain'}}
    assert KEY not in request.content.decode() and KEY not in json.dumps(result)
    assert gateway.generate(i.model_dump())==result
    replacement=Gateway({p.id:p},tmp_path/'state',transport=httpx.MockTransport(lambda _r:pytest.fail('must not retry')))
    assert replacement.generate(i.model_dump())==result and len(requests)==1
    with sqlite3.connect(gateway.path)as db:
        calls,tokens=db.execute('SELECT calls,output_tokens FROM profiles').fetchone()
    assert(calls,tokens)==(1,9)


def test_hidden_thoughts_and_signatures_never_enter_returned_text_or_receipts(tmp_path):
    payload=response();payload['candidates'][0]['content']['parts']=[
        {'text':'private thought text never publish','thought':True,'thoughtSignature':'private-signature'},
        {'text':'4','thought':False,'thoughtSignature':'opaque-signature'}]
    result,*_=call(tmp_path,payload)
    assert result['state']=='completed' and result['text']=='4'
    assert 'private thought'not in json.dumps(result) and 'signature'not in json.dumps(result)


def test_non_thinking_responses_allow_omitted_zero_counts_without_inventing_input_or_output(tmp_path):
    payload=response(usageMetadata={'promptTokenCount':7,'candidatesTokenCount':1,'totalTokenCount':8})
    result,*_=call(tmp_path,payload)
    assert result['state']=='completed' and result['usage']['completion_tokens']==1
    assert result['provider_usage']['thinking_tokens']==result['provider_usage']['cached_input_tokens']==0


def test_token_limit_finish_returns_nonempty_visible_partial_text_with_actual_usage(tmp_path):
    payload=response();payload['candidates'][0]['finishReason']='MAX_TOKENS'
    payload['usageMetadata'].update(candidatesTokenCount=12,totalTokenCount=27)
    result,*_=call(tmp_path,payload)
    assert result['state']=='completed' and result['finish_reason']=='length'
    assert result['usage']['completion_tokens']==20


@pytest.mark.parametrize('field,value',[
    ('promptTokenCount',True),('promptTokenCount',-1),('promptTokenCount',1.5),
    ('candidatesTokenCount',0),('candidatesTokenCount',None),('thoughtsTokenCount','8'),
    ('thoughtsTokenCount',21),('thoughtsTokenCount',True),('cachedContentTokenCount',8),
    ('cachedContentTokenCount',-1),('toolUsePromptTokenCount',1),('totalTokenCount',19),
    ('totalTokenCount',None),('totalTokenCount',2147483648),
])
def test_invalid_usage_retains_unknown_intent_and_full_reservation_without_retry(tmp_path,field,value):
    payload=response();payload['usageMetadata'][field]=value
    result,gateway,p,i,requests=call(tmp_path,payload)
    assert result['state']=='unknown' and result['error_code']=='UPSTREAM_USAGE_INVALID'
    assert result['text'] is None and result['usage'] is None and 'provider_usage'not in result
    assert gateway.generate(i.model_dump())==result and len(requests)==1
    with sqlite3.connect(gateway.path)as db:
        assert db.execute('SELECT calls,output_tokens FROM profiles').fetchone()==(1,20)


@pytest.mark.parametrize('fault', ['model','missing_model','no_candidates','two_candidates','role','tool','media','empty',
                                  'only_thoughts','bad_thought_type','safety','prompt_block','grounding','wrong_index','nul'])
def test_unrequested_or_unsafe_response_shapes_never_publish_text(tmp_path,fault):
    payload=response();candidate=payload['candidates'][0]
    if fault=='model':payload['modelVersion']='unapproved-model'
    elif fault=='missing_model':payload.pop('modelVersion')
    elif fault=='no_candidates':payload['candidates']=[]
    elif fault=='two_candidates':payload['candidates'].append(deepcopy(candidate))
    elif fault=='role':candidate['content']['role']='user'
    elif fault=='tool':candidate['content']['parts']=[{'functionCall':{'name':'arbitrary_tool','args':{}}}]
    elif fault=='media':candidate['content']['parts']=[{'inlineData':{'mimeType':'image/png','data':'AA=='}}]
    elif fault=='empty':candidate['content']['parts']=[{'text':' '}]
    elif fault=='only_thoughts':candidate['content']['parts']=[{'text':'private','thought':True}]
    elif fault=='bad_thought_type':candidate['content']['parts']=[{'text':'4','thought':'false'}]
    elif fault=='safety':candidate['finishReason']='SAFETY'
    elif fault=='prompt_block':payload['promptFeedback']={'blockReason':'SAFETY'}
    elif fault=='grounding':candidate['groundingMetadata']={'webSearchQueries':['unrequested']}
    elif fault=='wrong_index':candidate['index']=1
    else:candidate['content']['parts']=[{'text':'4\x00'}]
    result,gateway,p,i,requests=call(tmp_path,payload)
    assert result['state']=='unknown' and result['text'] is None
    assert gateway.generate(i.model_dump())==result and len(requests)==1


@pytest.mark.parametrize('finish',['STOP','MAX_TOKENS'])
def test_blocked_safety_rating_is_never_a_normal_or_truncated_answer(tmp_path,finish):
    payload=response();payload['candidates'][0].update(finishReason=finish,safetyRatings=[{'category':'HARM_CATEGORY_DANGEROUS_CONTENT','blocked':True}])
    result,*_=call(tmp_path,payload)
    assert result['state']=='unknown' and result['text'] is None


@pytest.mark.parametrize('model',['../admin','gemini/../../x','https://evil.test/model','gemini?key=x','gemini:generateContent',
                                  '%2e%2e',' gemini','gemini\n','.gemini','gemini#fragment'])
def test_model_id_cannot_select_other_paths_or_origins(tmp_path,model):
    result,_g,_p,_i,requests=call(tmp_path,updates={'model_id':model})
    assert result['state']=='unknown' and result['error_code']=='TEXT_PROFILE_INVALID' and requests==[]


@pytest.mark.parametrize('updates',[{'base_url':'https://evil.example/v1beta'},
    {'base_url':gemini_text.ORIGIN+'/openai'},{'enable_thinking':False}])
def test_wrong_protocol_or_origin_is_rejected_before_transport(tmp_path,updates):
    result,_g,_p,_i,requests=call(tmp_path,updates=updates)
    assert result['state']=='unknown' and result['error_code']=='TEXT_PROFILE_INVALID' and requests==[]


@pytest.mark.parametrize('status',[301,302,307,400,401,429,500,503])
def test_http_errors_are_durable_and_never_redirect_or_retry(tmp_path,status):
    result,gateway,p,i,requests=call(tmp_path,status=status)
    assert result['state']=='unknown' and result['error_code']=='UPSTREAM_REJECTED'
    assert gateway.generate(i.model_dump())==result and len(requests)==1


def test_oversized_response_and_duplicate_keys_are_never_accepted(tmp_path):
    p=profile(tmp_path);i=invocation(p)
    for index,raw in enumerate([b'x'*(gemini_text.MAX_RESPONSE_BYTES+1),
        b'{"modelVersion":"evil","modelVersion":"'+VERSION.encode()+b'"}']):
        requests=[]
        def supplier(request):requests.append(request);return httpx.Response(200,content=raw)
        g=Gateway({p.id:p},tmp_path/('state'+str(index)),transport=httpx.MockTransport(supplier))
        result=g.generate(i.model_dump());assert result['state']=='unknown'
        assert g.generate(i.model_dump())==result and len(requests)==1


def test_total_deadline_survives_a_stalled_response_and_restart_never_reposts(tmp_path):
    p=profile(tmp_path,timeout_seconds=1);i=invocation(p);requests=[]
    class Stalled(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield b'{'
            await asyncio.sleep(3)
            yield b'}'
    def supplier(request):requests.append(request);return httpx.Response(200,stream=Stalled())
    g=Gateway({p.id:p},tmp_path/'state',transport=httpx.MockTransport(supplier))
    result=g.generate(i.model_dump())
    assert result['state']=='unknown' and result['error_code']=='UPSTREAM_ACCEPTANCE_UNKNOWN'
    restarted=Gateway({p.id:p},tmp_path/'state',transport=httpx.MockTransport(lambda _r:pytest.fail('no retry')))
    assert restarted.generate(i.model_dump())==result and len(requests)==1


def test_transport_error_never_exposes_credentials_or_exception_messages(tmp_path):
    p=profile(tmp_path);i=invocation(p);requests=[]
    def supplier(request):requests.append(request);raise httpx.ReadTimeout('private diagnostic '+KEY,request=request)
    g=Gateway({p.id:p},tmp_path/'state',transport=httpx.MockTransport(supplier))
    result=g.generate(i.model_dump())
    assert result['state']=='unknown' and KEY not in json.dumps(result) and 'diagnostic'not in json.dumps(result)
    assert g.generate(i.model_dump())==result and len(requests)==1


def test_http_client_disables_environment_proxies_and_redirects(tmp_path,monkeypatch):
    original=httpx.AsyncClient;settings=[]
    def checked(**kwargs):
        settings.append(kwargs)
        assert kwargs['trust_env']is False and kwargs['follow_redirects']is False
        return original(**kwargs)
    monkeypatch.setattr(gemini_text.httpx,'AsyncClient',checked)
    result,*_=call(tmp_path)
    assert result['state']=='completed' and len(settings)==1


@pytest.mark.parametrize('role',[None,''])
def test_documented_optional_candidate_role_can_be_omitted_or_blank(tmp_path,role):
    payload=response()
    if role is None:payload['candidates'][0]['content'].pop('role')
    else:payload['candidates'][0]['content']['role']=role
    result,*_=call(tmp_path,payload)
    assert result['state']=='completed' and result['text']=='4'


def test_non_boolean_safety_flag_is_not_coerced_to_false(tmp_path):
    payload=response();payload['candidates'][0]['safetyRatings']=[{'blocked':0}]
    result,*_=call(tmp_path,payload)
    assert result['state']=='unknown' and result['text']is None
