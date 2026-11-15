"""Independent provider policy admission tests; synthetic files and no transport."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import datetime,timedelta,timezone
import json
import threading

import httpx
import pytest

from services.api import config,provider_runtime as runtime
from services.provider_gateway.gateway import ProviderError


@pytest.fixture
def provider_profile(tmp_path,monkeypatch):
    monkeypatch.setattr(config,'DATA_ROOT',tmp_path/'data')
    credential=tmp_path/'credential';credential.write_text('synthetic-supplier-key-never-used-over-network');credential.chmod(0o600)
    token=tmp_path/'mcp-token';token.write_text('synthetic-private-mcp-key-never-used-over-network');token.chmod(0o600)
    expiry=(datetime.now(timezone.utc)+timedelta(hours=2)).isoformat()
    raw={'id':'independent-runway','enabled':True,'provider_id':'runway','model_id':'gen4.5','release_id':'independent-runway-r1','label':'Independent mocked video','price_credits':124,'price_approved':True,'deadline_seconds':300,'service_token_file':str(token),'output_egress_approved':True,
         'policy':{'account_id':'private-account-not-for-browser','region':'us','project_id':'','terms_version':'synthetic-approved-v1','retention_policy':'Synthetic output retention only','rate_revision':'synthetic-rate-v1','rate_expires_at':expiry,'cost_ceiling_minor':65,'max_provider_credits':100,'output_hosts':['outputs.vendor.test'],'terms_approved':True,'processor_approved':True,'region_approved':True,'rates_approved':True,'credential_file':str(credential)},
         'execution':{'enabled':True,'authorization_id':'synthetic-operator-authorization','qualification_sha256':'a'*64,'expires_at':expiry,'max_calls':10,'max_spend_minor':650,'provider_ids':['runway']}}
    profile_file=tmp_path/'profiles.json';profile_file.write_text(json.dumps({'schema_version':'1.0.0','profiles':[raw]}));profile_file.chmod(0o600)
    monkeypatch.setenv('TULSHE_PROVIDER_PROFILES_FILE',str(profile_file));monkeypatch.delenv('TULSHE_PROVIDER_ENABLED',raising=False)
    def forbidden(*args,**kwargs):pytest.fail('Provider discovery/admission attempted network transport')
    monkeypatch.setattr(httpx.HTTPTransport,'handle_request',forbidden)
    return raw,profile_file,credential


def test_unconfigured_execution_stays_absent_and_discovery_never_sends_secrets(provider_profile,monkeypatch):
    raw,path,credential=provider_profile
    assert runtime.profiles()=={} and runtime.capabilities('creator',30)==[]
    monkeypatch.setenv('TULSHE_PROVIDER_ENABLED','1')
    caps=runtime.capabilities('creator',30);assert len(caps)==1
    cap=caps[0];assert cap['external']is True and cap['auto_eligible']is False and cap['qualified']is False
    assert cap['price_credits']==124 and cap['provider']=='runway'
    serialized=json.dumps(cap)
    for secret in [credential.read_text(),str(credential),str(path),raw['policy']['account_id']]:assert secret not in serialized
    assert runtime.capabilities('free',7)[0]['available']is False


@pytest.mark.parametrize('field,value',[('price_credits',123),('price_approved',1),('enabled',1),('deadline_seconds',True)])
def test_underpriced_or_noncanonical_approvals_never_produce_a_profile(provider_profile,field,value):
    raw,_,_=provider_profile;changed=deepcopy(raw);changed[field]=value
    with pytest.raises(ProviderError):runtime.parse(changed)


def test_expired_policy_and_publicly_readable_credentials_fail_closed(provider_profile):
    raw,_,credential=provider_profile;changed=deepcopy(raw)
    changed['policy']['rate_expires_at']=(datetime.now(timezone.utc)-timedelta(seconds=1)).isoformat()
    with pytest.raises(ProviderError):runtime.parse(changed)
    credential.chmod(0o644)
    with pytest.raises(ProviderError):runtime.parse(raw)


def test_identical_concurrent_policy_snapshots_publish_complete_bytes_once(provider_profile):
    raw,_,_=provider_profile;profile=runtime.parse(raw);barrier=threading.Barrier(16)
    def publish(_):barrier.wait();runtime.freeze(profile)
    with ThreadPoolExecutor(max_workers=16) as pool:list(pool.map(publish,range(16)))
    saved=runtime.frozen({'provider_profile_id':profile.id,'provider_profile_digest':profile.digest})
    assert saved.digest==profile.digest and saved.raw==raw


def test_web_timestamped_consent_is_accepted_but_wrong_transfer_facts_are_rejected(provider_profile,monkeypatch):
    raw,_,_=provider_profile;monkeypatch.setenv('TULSHE_PROVIDER_ENABLED','1')
    cap=runtime.capabilities('creator',30)[0]
    consent={'accepted':True,'provider':'runway','region':'us','policy_version':raw['policy']['terms_version'],'retention_policy':raw['policy']['retention_policy'],'accepted_at':datetime.now(timezone.utc).isoformat()}
    body={'input':{'prompt':'Original public synthetic provider prompt.','asset_ids':[]},'parameters':{'duration_seconds':5,'aspect_ratio':'16:9','seed':42},'consent':consent}
    pins=runtime.validate_quote(None,{'plan':'creator'},body,cap);assert pins['provider_profile_digest']==cap['provider_profile_digest']
    body['consent']={**consent,'region':'unapproved-region'}
    with pytest.raises(Exception) as denied:runtime.validate_quote(None,{'plan':'creator'},body,cap)
    assert getattr(denied.value,'status_code',None)==422
