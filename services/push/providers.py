"""Official APNs HTTP/2 and FCM HTTP v1 transports, injected in offline tests.

The dispatcher runs in its own process. Never enable HTTP request/debug tracing
there: APNs necessarily places its device token in the official request path.
"""
from __future__ import annotations
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import hashlib
import json
import re
import time
from pathlib import Path
import httpx
import jwt
from .models import DeliveryTarget, SendResult

class CredentialUnavailable(Exception):
    pass

def retry_after(response: httpx.Response, *, minimum=1, clock=time.time):
    raw=response.headers.get('Retry-After','')
    try:value=int(raw)
    except ValueError:
        try:value=int(parsedate_to_datetime(raw).timestamp()-clock())
        except (ValueError,TypeError,OverflowError):value=minimum
    return min(3600,max(minimum,value))

def safe_code(value, fallback):
    return value if isinstance(value,str) and re.fullmatch(r'[A-Za-z0-9_]{1,80}',value) else fallback

class APNs:
    def __init__(self, *, team_id, key_id, topic, private_key, environment='sandbox', client=None, clock=time.time):
        if environment not in {'sandbox','production'} or not re.fullmatch(r'[A-Za-z0-9.-]{1,255}',topic):raise ValueError('Invalid APNs configuration')
        self.team_id,self.key_id,self.topic,self.private_key=team_id,key_id,topic,private_key
        self.host='https://api.sandbox.push.apple.com' if environment=='sandbox' else 'https://api.push.apple.com'
        self.client=client if client is not None else httpx.Client(http2=True,timeout=10,follow_redirects=False,trust_env=False)
        self.clock=clock;self._jwt=None;self._issued=0

    def authorization(self):
        stamp=int(self.clock())
        if self._jwt is None or stamp-self._issued>=2700:
            self._jwt=jwt.encode({'iss':self.team_id,'iat':stamp},self.private_key,algorithm='ES256',headers={'kid':self.key_id});self._issued=stamp
        return self._jwt

    def send(self,target:DeliveryTarget,token:str,ttl:int):
        if target.app_id!=self.topic or not re.fullmatch(r'[0-9a-fA-F]{32,512}',token) or len(token)%2:return SendResult('permanent','invalid_transport_target')
        body={'aps':{'alert':{'title':'Your creation has an update','body':'Open Tulshe to view it.'},'sound':'default'},'tulshe':target.payload()}
        encoded=json.dumps(body,separators=(',',':')).encode()
        if len(encoded)>4096:return SendResult('permanent','payload_too_large')
        headers={'authorization':'bearer '+self.authorization(),'apns-topic':self.topic,'apns-push-type':'alert','apns-priority':'10','apns-id':target.event_id,'apns-expiration':str(int(self.clock())+ttl),'apns-collapse-id':hashlib.sha256(target.job_id.encode()).hexdigest(),'content-type':'application/json'}
        response=self.client.post(self.host+'/3/device/'+token,headers=headers,content=encoded)
        if response.status_code==200:return SendResult('sent',provider_message_id=response.headers.get('apns-id',target.event_id))
        try:reason=safe_code(response.json().get('reason'),'apns_rejected')
        except ValueError:reason='apns_rejected'
        if reason in {'BadDeviceToken','DeviceTokenNotForTopic','Unregistered'}:return SendResult('invalid_token',reason)
        if reason=='ExpiredProviderToken':self._jwt=None;return SendResult('retry',reason,1)
        if response.status_code in {429,500,503}:return SendResult('retry',reason,retry_after(response,clock=self.clock))
        return SendResult('permanent',reason)

class GoogleAccessToken:
    def __init__(self,credentials,project_id,*,client=None,clock=time.time):
        if credentials.get('type')!='service_account' or credentials.get('project_id')!=project_id or credentials.get('token_uri','https://oauth2.googleapis.com/token')!='https://oauth2.googleapis.com/token':raise ValueError('Invalid FCM service account')
        if not re.fullmatch(r'[^\s@]+@[^\s@]+\.iam\.gserviceaccount\.com',credentials.get('client_email','')):raise ValueError('Invalid FCM service account')
        self.credentials=credentials;self.client=client if client is not None else httpx.Client(timeout=10,follow_redirects=False,trust_env=False);self.clock=clock;self._cached=None

    def __call__(self):
        stamp=int(self.clock())
        if self._cached and self._cached[1]>stamp+60:return self._cached[0]
        assertion=jwt.encode({'iss':self.credentials['client_email'],'scope':'https://www.googleapis.com/auth/firebase.messaging','aud':'https://oauth2.googleapis.com/token','iat':stamp,'exp':stamp+3600},self.credentials['private_key'],algorithm='RS256',headers={'kid':self.credentials.get('private_key_id','')})
        response=self.client.post('https://oauth2.googleapis.com/token',data={'grant_type':'urn:ietf:params:oauth:grant-type:jwt-bearer','assertion':assertion})
        try:value=response.json()
        except ValueError:raise CredentialUnavailable() from None
        if response.status_code!=200 or not isinstance(value.get('access_token'),str) or not 1<=value.get('expires_in',0)<=3600:raise CredentialUnavailable()
        self._cached=(value['access_token'],stamp+value['expires_in']);return value['access_token']

class FCM:
    def __init__(self,project_id,access_token,*,client=None,clock=time.time):
        if not re.fullmatch(r'[a-z][a-z0-9-]{4,62}',project_id):raise ValueError('Invalid FCM project')
        self.url='https://fcm.googleapis.com/v1/projects/'+project_id+'/messages:send';self.access_token=access_token;self.clock=clock
        self.client=client if client is not None else httpx.Client(timeout=10,follow_redirects=False,trust_env=False)

    def send(self,target:DeliveryTarget,token:str,ttl:int):
        # Data-only delivery lets the app check account/consent/binding and dedupe
        # before presenting. Provider-controlled notification text is never used.
        message={'token':token,'data':target.payload(),'android':{'priority':'high','ttl':str(ttl)+'s','restricted_package_name':target.app_id}}
        response=self.client.post(self.url,headers={'Authorization':'Bearer '+self.access_token(),'Content-Type':'application/json'},json={'message':message})
        if response.status_code==200:
            try:name=response.json().get('name')
            except ValueError:name=None
            return SendResult('sent',provider_message_id=name if isinstance(name,str) else None)
        try:
            error=response.json().get('error',{});code=error.get('status')
            for detail in error.get('details',[]):
                if detail.get('@type')=='type.googleapis.com/google.firebase.fcm.v1.FcmError':code=detail.get('errorCode',code)
            code=safe_code(code,'fcm_rejected')
        except (ValueError,TypeError,AttributeError):code='fcm_rejected'
        if code in {'UNREGISTERED','SENDER_ID_MISMATCH'}:return SendResult('invalid_token',code)
        if response.status_code in {429,500,503} or code in {'QUOTA_EXCEEDED','UNAVAILABLE','INTERNAL'}:return SendResult('retry',code,retry_after(response,minimum=60 if response.status_code==429 else 1,clock=self.clock))
        if response.status_code==401:return SendResult('retry','provider_auth_unavailable',60)
        return SendResult('permanent',code)

def configured_transports(policy):
    result={}
    for platform,setting in policy.platforms.items():
        if not setting.enabled:continue
        cfg=setting.credentials
        if platform=='ios':result[platform]=APNs(team_id=cfg['team_id'],key_id=cfg['key_id'],topic=cfg['topic'],private_key=Path(cfg['key_file']).read_bytes(),environment=cfg['environment'])
        else:
            credentials=json.loads(Path(cfg['service_account_file']).read_text());result[platform]=FCM(cfg['project_id'],GoogleAccessToken(credentials,cfg['project_id']))
    return result
