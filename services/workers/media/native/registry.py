"""Live readiness of the exact native stock-voice runtime, never fixture parity."""
import os,threading,time
from .speech import MODEL,RELEASE,CHECKPOINT
from .stage_speech import REVISION
from .client import private_origin,token
_CACHE={'at':0,'value':{}};LOCK=threading.Lock()
def status():
 if os.getenv('TULSHE_MEDIA_ENABLED')!='1':return {}
 with LOCK:
  if time.monotonic()-_CACHE['at']<2:return dict(_CACHE['value'])
  value={}
  try:
   import httpx
   secret=token()
   if len(secret)<32:raise ValueError('Missing private credential')
   endpoint=private_origin(os.getenv('TULSHE_MEDIA_URL','http://127.0.0.1:18104'))
   with httpx.Client(timeout=.35,trust_env=False,follow_redirects=False) as client:r=client.get(endpoint+'/healthz',headers={'Authorization':'Bearer '+secret})
   if r.status_code==200:
    data=r.json()
    if data.get('ready') is True and data.get('model_id')==MODEL and data.get('release_id')==RELEASE and data.get('checkpoint_digest')==CHECKPOINT and data.get('upstream_revision')==REVISION:value=data
  except Exception:pass
  _CACHE.update(at=time.monotonic(),value=value);return dict(value)
def capabilities(retention_days,*,health=None):
 health=status() if health is None else health;ready=health.get('ready') is True and health.get('model_id')==MODEL and health.get('release_id')==RELEASE and health.get('checkpoint_digest')==CHECKPOINT and health.get('upstream_revision')==REVISION
 return [{'id':'speech-qwen3-06b','label':'Qwen3-TTS0.6B · local stock voices','name':'Qwen3-TTS0.6B · local stock voices','mode':'speech','model_id':MODEL,'route':'native-qwen3-tts','release_id':RELEASE,'price_credits':60,'price_scope':'Provisional local engineering credits; production pricing unqualified.','readiness':'dev_ready' if ready else 'blocked','qualified':False,'available':ready,'unavailable_code':None if ready else 'route_unavailable','unavailable_reason':None if ready else 'The pinned native stock-voice worker is not ready.','environment_profile':'gpu-staging','inputs':['text'],'outputs':['audio'],'output_mime_types':['audio/wav'],'supports_reference_images':False,'supports_reference_audio':False,'languages':['en'],'voices':['Ryan','Aiden'],'limits':{'max_input_characters':1000,'max_duration_seconds':60,'max_output_bytes':2880044,'sample_rate':24000,'channels':1},'parameters':{'voice':{'type':'string','enum':['Ryan','Aiden'],'default':'Ryan','title':'Stock voice'},'language':{'type':'string','enum':['en'],'default':'en','title':'Language'},'duration_seconds':{'type':'integer','minimum':1,'maximum':60,'default':15,'title':'Maximum duration (seconds)'},'seed':{'type':'integer','minimum':0,'maximum':2147483647,'default':0,'title':'Seed'}},'external':False,'paid_only':False,'provider':None,'provider_details':{},'retention_days':retention_days,'checkpoint_revision':REVISION,'checkpoint_digest':CHECKPOINT,'runtime_image_digest':health.get('runtime_image_digest'),'runtime_version':'qwen-tts==0.1.1','license':'Apache-2.0','limitation':'English stock voices only. A maximum duration can stop generation before all text is spoken; no cloned voice, emotion instruction or Bengali quality claim.'}]
