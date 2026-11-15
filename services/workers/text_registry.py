"""Fail-closed discovery of the pinned persistent text runtime."""
import json,os,threading,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
MODEL_ID='Qwen/Qwen3.5-9B';RELEASE_ID='qwen35-9b-c2022362-vllm-0191'
_CACHE={'at':0.0,'value':{}};_LOCK=threading.Lock()
def token():
 file=Path(os.getenv('TULSHE_TEXT_TOKEN_FILE',str(ROOT/'.data/text-runtime.token')))
 return file.read_text().strip() if file.is_file() else ''
def configuration():
 file=Path(os.getenv('TULSHE_TEXT_RUNTIME_FILE',str(ROOT/'.data/text-runtime.json')))
 return json.loads(file.read_text()) if file.is_file() else {}
def status():
 if os.getenv('TULSHE_TEXT_ENABLED')!='1':return {}
 with _LOCK:
  if time.monotonic()-_CACHE['at']<2:return dict(_CACHE['value'])
  value={}
  try:
   import httpx
   cfg=configuration();secret=token()
   if cfg.get('model_id')!=MODEL_ID or cfg.get('release_id')!=RELEASE_ID or len(secret)<32:raise ValueError('Text runtime is not pinned')
   headers={'Authorization':'Bearer '+secret}
   with httpx.Client(base_url=cfg['base_url'],timeout=0.35,trust_env=False,follow_redirects=False) as client:
    health=client.get('/health',headers=headers);models=client.get('/v1/models',headers=headers)
   if health.status_code==200 and models.status_code==200 and any(row.get('id')==MODEL_ID for row in models.json().get('data',[])):value=cfg
  except Exception:pass
  _CACHE.update(at=time.monotonic(),value=value);return dict(value)
def capability(retention_days):
 cfg=status();ready=bool(cfg)
 return {'id':'text-qwen35-9b','label':'Qwen3.5 9B · local GPU','name':'Qwen3.5 9B · local GPU','mode':'text','model_id':MODEL_ID,'route':'native-vllm-text','release_id':RELEASE_ID,'price_credits':20,'readiness':'dev_ready' if ready else 'blocked','qualified':False,'available':ready,'unavailable_code':None if ready else 'route_unavailable','unavailable_reason':None if ready else 'The pinned local language model is not ready.','environment_profile':'gpu-staging','languages':['en'],'inputs':['text'],'outputs':['text'],'supports_reference_images':False,'limits':{'max_input_tokens':8000,'max_output_tokens':2000},'parameters':{'max_output_tokens':{'type':'integer','minimum':1,'maximum':2000,'default':512,'title':'Maximum output tokens'}},'external':False,'paid_only':False,'retention_days':retention_days,'provider':None,'provider_details':{},'checkpoint_revision':'c202236235762e1c871ad0ccb60c8ee5ba337b9a','checkpoint_digest':cfg.get('checkpoint_digest'),'runtime_image_digest':cfg.get('image_digest'),'runtime_version':'vllm0.19.1.dev6+g6d4a8e6d2.cu130'}
