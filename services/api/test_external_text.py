"""Hosted model configuration/protocol guards; all supplier HTTP is synthetic."""
import copy
from datetime import datetime,timedelta,timezone
import json

import httpx
import pytest
from fastapi import HTTPException

from services.api import external_text as ext
from services.provider_gateway.gateway import ProviderError


def write_private(path,value):
    path.write_text(json.dumps(value));path.chmod(0o600)


def configure(folder,providers=('openai','anthropic','google')):
    folder.mkdir(mode=0o700,parents=True,exist_ok=True)
    key=folder/'provider.key';key.write_text('synthetic-key-no-vendor-network');key.chmod(0o600)
    expiry=(datetime.now(timezone.utc)+timedelta(hours=2)).isoformat()
    rows=[]
    for provider in providers:
        ident='hosted-'+provider
        rows.append({'id':ident,'provider_id':provider,'label':provider+' · synthetic test',
            'release_id':provider+'-test-v1','enabled':True,'price_credits':20,'price_approved':True,
            'policy_version':'synthetic-terms-v1','terms_approved':True,'processor_approved':True,
            'region_approved':True,'rates_approved':True,'rate_revision':'synthetic-rate-v1','rate_expires_at':expiry,
            'cost_ceiling_minor':1,'currency':'USD','authorization_id':'synthetic-test-only',
            'execution_expires_at':expiry,'max_spend_minor':3,'anthropic_workspace_id':None,
            'model_profile':{'id':ident,'label':provider+' synthetic text','model_id':provider+'-approved',
                'base_url':ext.PROVIDERS[provider][1],'api_key_file':str(key),'allow_loopback_http':False,
                'response_model_ids':[provider+'-approved'],'region':'operator-reviewed-test-region',
                'retention_policy':'Synthetic test only; no external supplier transfer',
                'max_input_chars':4000,'max_output_tokens':64,'max_calls':3,'max_total_output_tokens':192,
                'timeout_seconds':3,'response_retention_seconds':600,'expires_at':expiry,
                'output_token_parameter':'max_tokens','enable_thinking':None}})
    path=folder/'profiles.json';write_private(path,{'schema_version':'1.0.0','profiles':rows})
    return path,rows


@pytest.fixture
def configured(tmp_path,monkeypatch):
    path,rows=configure(tmp_path/'operator')
    monkeypatch.setattr(ext.config,'DATA_ROOT',tmp_path/'data')
    monkeypatch.setenv('TULSHE_EXTERNAL_TEXT_ENABLED','1')
    monkeypatch.setenv('TULSHE_EXTERNAL_TEXT_PROFILES_FILE',str(path))
    return path,rows


def invocation(profile,request='request-original'):
    return {'schema_version':'1.0.0','request_id':request,'workspace_id':'workspace-test',
        'profile_id':profile.id,'profile_sha256':profile.model.digest,'prompt':'Reply with exactly: test',
        'max_output_tokens':32,'consent':{'accepted':True,'profile_sha256':profile.model.digest}}


def quote_body(cap):
    details=cap['provider_details']
    return {'input':{'prompt':'Synthetic hosted prompt','asset_ids':[]},'parameters':{'max_output_tokens':32},
        'consent':{'accepted':True,'provider':cap['provider'],'region':details['region'],
            'policy_version':details['policy_version'],'retention_policy':details['retention_policy'],
            'accepted_at':datetime.now(timezone.utc).isoformat()}}


def test_default_disabled_publishes_no_live_caps_even_with_private_config(configured,monkeypatch):
    monkeypatch.delenv('TULSHE_EXTERNAL_TEXT_ENABLED')
    assert ext.capabilities('creator',30)==[]


def test_catalog_all_three_explicit_only_and_never_leaks_operator_material(configured):
    path,rows=configured;caps=ext.capabilities('creator',30)
    assert len(caps)==3 and {c['provider']for c in caps}==set(ext.PROVIDERS)
    assert all(c['mode']=='text' and c['external'] and not c['auto_eligible'] and c['available']for c in caps)
    public=json.dumps(caps)
    assert str(path.parent)not in public and 'synthetic-key-no-vendor-network'not in public
    assert all(origin not in public for _,origin,_ in ext.PROVIDERS.values())
    assert all(c['available']is False for c in ext.capabilities('free',7))
    assert all(c['inputs']==['text']and c['outputs']==['text']for c in caps)
    assert 'provider.key'not in repr(next(iter(ext.profiles().values())))


@pytest.mark.parametrize('field,value',[('terms_approved',False),('processor_approved',False),('region_approved',False),
    ('rates_approved',False),('price_approved',False),('price_credits',True),('price_credits',1),
    ('cost_ceiling_minor',0),('max_spend_minor',2),('currency','EUR'),('anthropic_workspace_id','header\nsecret')])
def test_invalid_policy_or_aggregate_spend_never_publishes(configured,field,value):
    path,rows=configured;rows[0][field]=value;write_private(path,{'schema_version':'1.0.0','profiles':rows})
    assert ext.profiles()=={}
    with pytest.raises(ProviderError):ext.profiles(strict=True)


@pytest.mark.parametrize('url',['https://evil.example/v1','http://127.0.0.1:8000/v1','https://api.openai.com@evil.example/v1',
    'https://api.openai.com/v1?key=secret','https://api.openai.com/v1/../v2'])
def test_provider_destinations_are_fixed_not_operator_arbitrary_urls(configured,url):
    path,rows=configured;rows[0]['model_profile']['base_url']=url;write_private(path,{'schema_version':'1.0.0','profiles':rows})
    assert ext.profiles()=={}


def test_eight_unique_models_supported_and_duplicate_ids_rejected(configured):
    path,rows=configured
    rows=[copy.deepcopy(rows[0])for _ in range(8)]
    for index,row in enumerate(rows):row['id']=row['model_profile']['id']='hosted-'+str(index)
    write_private(path,{'schema_version':'1.0.0','profiles':rows});assert len(ext.profiles())==8
    rows[-1]['id']=rows[-1]['model_profile']['id']=rows[0]['id']
    write_private(path,{'schema_version':'1.0.0','profiles':rows});assert ext.profiles()=={}


def test_missing_or_insecure_credentials_never_create_gateway_intent(configured):
    path,rows=configured;key=path.parent/'provider.key';key.chmod(0o644)
    assert ext.profiles()=={}
    key.unlink();assert ext.profiles()=={}
    assert not ext.root().exists()


def test_frozen_profile_and_consent_are_pinned_and_private(configured):
    cap=ext.capabilities('creator',30)[0];body=quote_body(cap);workspace={'plan':'creator','provider_allowlist':list(ext.PROVIDERS)}
    pins=ext.validate_quote(None,workspace,body,cap)
    quote={**cap,**pins,'capability_id':cap['id'],'input':body['input'],'parameters':body['parameters'],'consent':body['consent']}
    profile=ext.frozen(quote);assert profile.digest==cap['provider_profile_digest']
    assert ext.root().stat().st_mode&0o777==0o700
    frozen=ext.root()/'profiles'/(profile.digest+'.json');assert frozen.stat().st_mode&0o777==0o600
    body['consent']['retention_policy']='changed'
    with pytest.raises(HTTPException):ext.validate_quote(None,workspace,body,cap)
    with pytest.raises(HTTPException):ext.validate_quote(None,{'plan':'creator','provider_allowlist':[]},quote_body(cap),cap)


@pytest.mark.parametrize('input_,values',[({'prompt':'x','asset_ids':['private']},{}),({'prompt':'x','reference_asset_id':'a'},{}),
    ({'prompt':'x'},{'temperature':0}),({'prompt':'x'},{'max_output_tokens':True}),({'prompt':'x'},{'max_output_tokens':65}),
    ({'prompt':' '},{}),({'prompt':'x'*4001},{})])
def test_no_attachments_tools_unknown_options_or_out_of_envelope_requests(configured,input_,values):
    profile=next(iter(ext.profiles().values()))
    with pytest.raises(ProviderError):ext.parameters(profile,{'input':input_,'parameters':values})


@pytest.mark.parametrize('provider',['openai','anthropic'])
def test_provider_protocol_exact_usage_and_durable_duplicate_suppression(configured,tmp_path,provider):
    profile=next(p for p in ext.profiles().values()if p.provider==provider);posts=[]
    def upstream(request):
        posts.append(request);body=json.loads(request.content)
        assert body['model']==profile.model.model_id and body['messages'][0]['content']=='Reply with exactly: test'
        if provider=='openai':
            assert request.url.path=='/v1/chat/completions'and request.headers['authorization'].startswith('Bearer ')
            return httpx.Response(200,json={'model':profile.model.model_id,'choices':[{'finish_reason':'stop','message':{'role':'assistant','content':'test'}}],
                'usage':{'prompt_tokens':10,'completion_tokens':2,'total_tokens':12}})
        assert request.url.path=='/v1/messages'and request.headers['anthropic-version']=='2023-06-01'
        assert request.headers['x-api-key']=='synthetic-key-no-vendor-network'and 'authorization'not in request.headers
        return httpx.Response(200,json={'type':'message','role':'assistant','model':profile.model.model_id,'stop_reason':'end_turn',
            'content':[{'type':'text','text':'test'}],'usage':{'input_tokens':5,'cache_creation_input_tokens':2,'cache_read_input_tokens':3,'output_tokens':2}})
    directory=tmp_path/provider;gateway=ext.Gateway(profile,directory,transport=httpx.MockTransport(upstream))
    value=invocation(profile);first=gateway.generate(value)
    assert first['state']=='completed'and first['text']=='test'and first['usage']=={'prompt_tokens':10,'completion_tokens':2,'total_tokens':12}
    assert gateway.generate(value)==first
    second=ext.Gateway(profile,directory,transport=httpx.MockTransport(lambda _r:pytest.fail('No duplicate vendor request')))
    assert second.generate(value)==first and second.status(value['request_id'],value['workspace_id'])==first
    assert len(posts)==1


@pytest.mark.parametrize('scenario',['timeout','redirect','wrong-model','thinking-block','usage-bool'])
def test_claude_bad_or_uncertain_responses_never_resubmit(configured,tmp_path,scenario):
    profile=next(p for p in ext.profiles().values()if p.provider=='anthropic');calls=[]
    def upstream(request):
        calls.append(request)
        if scenario=='timeout':raise httpx.ReadTimeout('synthetic uncertain acceptance')
        if scenario=='redirect':return httpx.Response(307,headers={'location':'https://evil.example'})
        data={'type':'message','role':'assistant','model':profile.model.model_id,'stop_reason':'end_turn','content':[{'type':'text','text':'test'}],
            'usage':{'input_tokens':10,'output_tokens':2}}
        if scenario=='wrong-model':data['model']='different'
        if scenario=='thinking-block':data['content'].append({'type':'thinking','thinking':'private reasoning'})
        if scenario=='usage-bool':data['usage']['input_tokens']=True
        return httpx.Response(200,json=data)
    gateway=ext.Gateway(profile,tmp_path/'state',transport=httpx.MockTransport(upstream));body=invocation(profile)
    result=gateway.generate(body);assert result['state']=='unknown'and result['text']is None and result['usage']is None
    assert gateway.generate(body)==result and len(calls)==1
    with gateway.connect()as conn:assert conn.execute('SELECT output_tokens FROM profiles').fetchone()[0]==32
