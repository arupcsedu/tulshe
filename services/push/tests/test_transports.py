from dataclasses import replace
import json
import time
import uuid
import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec,rsa
from cryptography.hazmat.primitives import serialization
from services.push.config import PushPolicy
from services.push.crypto import TokenVault
from services.push.models import DeliveryTarget
from services.push.providers import APNs,FCM,GoogleAccessToken

@pytest.fixture
def target():return DeliveryTarget(str(uuid.uuid4()),str(uuid.uuid4()),str(uuid.uuid4()),1,'ios','com.tulshe.app','encrypted','hash','job_alpha','workspace_alpha','completed',1,str(uuid.uuid4()))

def test_apns_official_path_headers_jwt_and_minimal_payload(target):
    key=ec.generate_private_key(ec.SECP256R1());captured=[]
    def response(request):captured.append(request);return httpx.Response(200,headers={'apns-id':target.event_id})
    adapter=APNs(team_id='TEAM123456',key_id='KEY1234567',topic=target.app_id,private_key=key,client=httpx.Client(transport=httpx.MockTransport(response)))
    assert adapter.send(target,'ab'*32,3600).kind=='sent'
    request=captured[0];assert str(request.url)=='https://api.sandbox.push.apple.com/3/device/'+'ab'*32
    assert request.headers['apns-topic']=='com.tulshe.app' and request.headers['apns-push-type']=='alert'
    claims=jwt.decode(request.headers['authorization'].removeprefix('bearer '),key.public_key(),algorithms=['ES256']);assert claims['iss']=='TEAM123456'
    body=json.loads(request.content);assert body['tulshe']==target.payload()
    assert body['aps']['alert']=={'title':'Your creation has an update','body':'Open Tulshe to view it.'}
    assert all(word not in request.content.decode() for word in ['prompt','download','session_alice'])

@pytest.mark.parametrize('status,reason,kind',[(410,'Unregistered','invalid_token'),(400,'BadDeviceToken','invalid_token'),(429,'TooManyRequests','retry'),(503,'ServiceUnavailable','retry'),(403,'InvalidProviderToken','permanent')])
def test_apns_response_classification(target,status,reason,kind):
    adapter=APNs(team_id='TEAM123456',key_id='KEY1234567',topic=target.app_id,private_key=ec.generate_private_key(ec.SECP256R1()),client=httpx.Client(transport=httpx.MockTransport(lambda request:httpx.Response(status,json={'reason':reason},headers={'Retry-After':'61'}))))
    result=adapter.send(target,'ab'*32,3600);assert result.kind==kind
    if kind=='retry':assert result.retry_after==61

def test_fcm_v1_is_data_only_and_quota_honors_retry_after(target):
    requests=[]
    def response(request):requests.append(request);return httpx.Response(429,json={'error':{'status':'RESOURCE_EXHAUSTED','details':[{'@type':'type.googleapis.com/google.firebase.fcm.v1.FcmError','errorCode':'QUOTA_EXCEEDED'}]}},headers={'Retry-After':'120'})
    adapter=FCM('tulshe-push-test',lambda:'mock-oauth-token',client=httpx.Client(transport=httpx.MockTransport(response)))
    result=adapter.send(replace(target,platform='android'),'opaque-fcm-token',3600)
    assert result.kind=='retry' and result.retry_after==120
    request=requests[0];assert str(request.url)=='https://fcm.googleapis.com/v1/projects/tulshe-push-test/messages:send'
    assert request.headers['authorization']=='Bearer mock-oauth-token'
    message=json.loads(request.content)['message'];assert 'notification' not in message and message['data']==target.payload()
    assert message['android']['restricted_package_name']=='com.tulshe.app'

def test_fcm_invalid_argument_does_not_revoke_token_but_unregistered_does(target):
    for status,code,expected in [(400,'INVALID_ARGUMENT','permanent'),(404,'UNREGISTERED','invalid_token')]:
        adapter=FCM('tulshe-push-test',lambda:'mock-token',client=httpx.Client(transport=httpx.MockTransport(lambda request:httpx.Response(status,json={'error':{'status':code}}))))
        assert adapter.send(target,'opaque-token',3600).kind==expected

def test_google_oauth_assertion_has_only_official_scope_and_host():
    key=rsa.generate_private_key(public_exponent=65537,key_size=2048);pem=key.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption()).decode();requests=[]
    account={'type':'service_account','project_id':'tulshe-push-test','client_email':'push@tulshe-push-test.iam.gserviceaccount.com','private_key':pem,'private_key_id':'test-key','token_uri':'https://oauth2.googleapis.com/token'}
    def response(request):requests.append(request);return httpx.Response(200,json={'access_token':'mock-access-token','expires_in':3600})
    auth=GoogleAccessToken(account,'tulshe-push-test',client=httpx.Client(transport=httpx.MockTransport(response)))
    assert auth()=='mock-access-token' and auth()=='mock-access-token' and len(requests)==1
    request=requests[0];assert str(request.url)=='https://oauth2.googleapis.com/token'
    from urllib.parse import parse_qs
    claims=jwt.decode(parse_qs(request.content.decode())['assertion'][0],key.public_key(),algorithms=['RS256'],audience='https://oauth2.googleapis.com/token')
    assert claims['scope']=='https://www.googleapis.com/auth/firebase.messaging'

def test_token_envelope_context_and_rotation():
    vault=TokenVault({'old':b'a'*32},'old');value=vault.seal('private-token','installation:ios:com.tulshe.app')
    rotated=TokenVault({'old':b'a'*32,'new':b'b'*32},'new')
    assert rotated.open(value,'installation:ios:com.tulshe.app')=='private-token'
    with pytest.raises(Exception):rotated.open(value,'another-installation:ios:com.tulshe.app')

def test_default_configuration_is_disabled_and_contains_no_credentials(monkeypatch):
    for name in list(__import__('os').environ):
        if name.startswith('PUSH_'):monkeypatch.delenv(name)
    value=PushPolicy.from_env(token_vault_ready=False).public()
    assert not value['enabled'] and not value['delivery_enabled']
    assert not any(row['enabled'] for row in value['platforms'].values())
    assert 'private_key' not in json.dumps(value) and all('credentials' not in row for row in value['platforms'].values())
