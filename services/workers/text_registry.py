"""Fail-closed discovery of the pinned persistent text runtime."""
import hashlib,json,os,threading,time
from pathlib import Path
from urllib.parse import urlsplit
ROOT=Path(__file__).resolve().parents[2]
MODEL_ID='Qwen/Qwen3.5-9B';RELEASE_ID='qwen35-9b-c2022362-vllm-0191'
_CACHE={'at':0.0,'value':{},'stamp':None};_LOCK=threading.Lock()
def token(profile="interactive"):
 if profile=="research64k_bf16":
  file=Path(os.getenv("TULSHE_RESEARCH64K_BF16_TOKEN_FILE",str(ROOT/".data/research64k-bf16-runtime.token")))
  return file.read_text().strip() if file.is_file() else ""
 file=Path(os.getenv('TULSHE_RESEARCH_TOKEN_FILE' if profile=='research' else 'TULSHE_TEXT_TOKEN_FILE',str(ROOT/('.data/research-runtime.token' if profile=='research' else '.data/text-runtime.token'))))
 return file.read_text().strip() if file.is_file() else ''
def private_origin(value,*,dedicated=False):
 if not isinstance(value,str) or len(value)>256:raise ValueError('Private text origin must be a bounded URL')
 parsed=urlsplit(value.rstrip('/'))
 if parsed.scheme!='http' or (parsed.hostname not in {'127.0.0.1','localhost','vllm','text-worker','text-worker.internal','sglang','research-worker','research-worker.internal'} and not (dedicated and __import__('ipaddress').ip_address(parsed.hostname) in __import__('ipaddress').ip_network('172.16.0.0/12'))) or parsed.username or parsed.password or parsed.path or parsed.query or parsed.fragment:
  raise ValueError('Only an approved private text origin is permitted')
 if parsed.port is not None and not 1<=parsed.port<=65535:raise ValueError('Invalid private text port')
 return value.rstrip('/')
def configuration(profile="interactive"):
 if profile=="research64k_bf16":
  file=Path(os.getenv("TULSHE_RESEARCH64K_BF16_RUNTIME_FILE",str(ROOT/".data/research64k-bf16-runtime.json")))
  value=json.loads(file.read_text()) if file.is_file() else {}
  if value:
   value["base_url"]=private_origin(value.get("base_url"))
   if value.get("tokenizer_base_url"):value["tokenizer_base_url"]=private_origin(value["tokenizer_base_url"])
  return value
 file=Path(os.getenv('TULSHE_RESEARCH_RUNTIME_FILE' if profile=='research' else 'TULSHE_TEXT_RUNTIME_FILE',str(ROOT/('.data/research-runtime.json' if profile=='research' else '.data/text-runtime.json'))))
 value=json.loads(file.read_text()) if file.is_file() else {}
 if value:
  value['base_url']=private_origin(value.get('base_url'))
  if value.get('tokenizer_base_url'):value['tokenizer_base_url']=private_origin(value['tokenizer_base_url'])
 return value
def status():
 if os.getenv('TULSHE_TEXT_ENABLED')!='1':
  with _LOCK:_CACHE.update(at=0.0,value={},stamp=None)
  return {}
 with _LOCK:
  value={}
  try:
   from .text_adapter import RuntimeConfig
   cfg=configuration();secret=token();RuntimeConfig(**{key:value for key,value in cfg.items() if key in RuntimeConfig.__dataclass_fields__})
   stamp=hashlib.sha256(json.dumps(cfg,sort_keys=True,separators=(',',':')).encode()+hashlib.sha256(secret.encode()).digest()).hexdigest()
   if stamp==_CACHE['stamp'] and time.monotonic()-_CACHE['at']<2:return json.loads(json.dumps(_CACHE['value']))
   import httpx
   if cfg.get('model_id')!=MODEL_ID or cfg.get('release_id')!=RELEASE_ID or len(secret)<32:raise ValueError('Text runtime is not pinned')
   headers={'Authorization':'Bearer '+secret}
   with httpx.Client(base_url=cfg['base_url'],timeout=0.35,trust_env=False,follow_redirects=False) as client:
    health=client.get('/health',headers=headers);models=client.get('/v1/models',headers=headers)
   if health.status_code==200 and models.status_code==200 and any(row.get('id')==MODEL_ID for row in models.json().get('data',[])):value=cfg
  except Exception:stamp=None
  _CACHE.update(at=time.monotonic(),value=value,stamp=stamp);return json.loads(json.dumps(value))
def capability(retention_days):
 cfg=status();ready=bool(cfg)
 value={'id':'text-qwen35-9b','label':'Qwen3.5 9B · local GPU','name':'Qwen3.5 9B · local GPU','mode':'text','model_id':MODEL_ID,'route':'native-vllm-text','release_id':RELEASE_ID,'price_credits':20,'readiness':'dev_ready' if ready else 'blocked','qualified':False,'available':ready,'unavailable_code':None if ready else 'route_unavailable','unavailable_reason':None if ready else 'The pinned local language model is not ready.','environment_profile':'gpu-staging','languages':['en'],'inputs':['text'],'outputs':['text'],'supports_reference_images':False,'limits':{'max_input_tokens':8000,'max_output_tokens':2000},'parameters':{'max_output_tokens':{'type':'integer','minimum':1,'maximum':2000,'default':512,'title':'Maximum output tokens'}},'external':False,'paid_only':False,'retention_days':retention_days,'provider':None,'provider_details':{},'checkpoint_revision':'c202236235762e1c871ad0ccb60c8ee5ba337b9a','checkpoint_digest':cfg.get('checkpoint_digest'),'runtime_image_digest':cfg.get('image_digest'),'tokenizer_digest':cfg.get('tokenizer_digest'),'template_digest':cfg.get('template_digest'),'upstream_revision':cfg.get('upstream_revision'),'runtime_version':'vllm0.19.1.dev6+g6d4a8e6d2.cu130'}

 from .fixed_json import native_output_profile,preset_descriptor,FixedJSONError
 from .json_presets import preset_ids
 presets=[]
 for preset_id in preset_ids():
  try:
   native_output_profile(cfg,preset_id=preset_id)
   descriptor=preset_descriptor(preset_id=preset_id)
  except FixedJSONError:continue
  presets.append(descriptor)
 if not presets:return value
 value['output_presets']=presets;value['outputs']=['text','json']
 value['parameters']['output_preset']={'type':'string','enum':[p['preset_id'] for p in presets],'title':'Output format'}
 return value

def dedicated_configuration(workspace_id,cache_profile_id,*,cache_profile_digest=None,deployment_cell_id=None):
 from .text_cache import configured,CacheError
 from .text_adapter import RuntimeConfig,TextAdapterError
 try:
  row=configured().resolve(workspace_id,cache_profile_id)
  if cache_profile_digest is not None and row['profile_digest']!=cache_profile_digest:raise CacheError('CACHE_PROFILE_MISMATCH')
  if deployment_cell_id is not None and row['id']!=deployment_cell_id:raise CacheError('CACHE_CELL_MISMATCH')
  value=json.loads(row['config']);RuntimeConfig(**{key:item for key,item in value.items() if key in RuntimeConfig.__dataclass_fields__});return value
 except CacheError as error:raise TextAdapterError(error.code,'The workspace dedicated cache profile is unavailable') from None

def dedicated_token(workspace_id,cache_profile_id):
 from .text_cache import configured,_token
 return _token(configured().resolve(workspace_id,cache_profile_id)['service_token_file'])

def dedicated_ready(row):
 try:
  import httpx
  from .text_cache import _token,PINS,digest,control_code_digest,attest_container,require_cache_hardware
  require_cache_hardware(attest_container(row))
  cfg=json.loads(row['config'])
  with httpx.Client(base_url=cfg['base_url'],headers={'Authorization':'Bearer '+_token(row['control_token_file'])},timeout=.35,trust_env=False,follow_redirects=False) as client:
   response=client.get('/internal/cache/status');value=response.json()
  return response.status_code==200 and value['state']=='active' and value['cell_id']==row['id'] and value['workspace_namespace']==row['workspace'] and value['pins_sha256']==digest({key:cfg[key] for key in PINS}) and value['control_code_sha256']==control_code_digest()
 except Exception:return False

def dedicated_capabilities(retention_days,workspace_id):
 if not workspace_id:return []
 try:
  from .text_cache import configured
  row=configured().resolve(workspace_id)
  if not dedicated_ready(row):return []
  cfg=dedicated_configuration(workspace_id,row['profile_id']);maximum=cfg['max_output_tokens']
  return [{'id':'text-dedicated-cache','name':'Qwen · workspace cache','label':'Qwen · workspace cache','mode':'text','model_id':cfg['model_id'],'route':'native-dedicated-text','release_id':cfg['release_id'],'price_credits':20,'readiness':'dev_ready','qualified':False,'cache_qualified':True,'available':True,'auto_eligible':False,'environment_profile':'gpu-dedicated-cache','languages':['en'],'inputs':['text'],'outputs':['text'],'supports_reference_images':False,'external':False,'paid_only':False,'retention_days':retention_days,'provider':None,'provider_details':{},'limits':{'max_input_tokens':cfg['max_input_tokens'],'max_output_tokens':maximum},'parameters':{'max_output_tokens':{'type':'integer','minimum':1,'maximum':maximum,'default':min(maximum,32),'title':'Maximum output tokens'}},'checkpoint_digest':cfg['checkpoint_digest'],'runtime_image_digest':cfg['image_digest'],'tokenizer_digest':cfg['tokenizer_digest'],'template_digest':cfg['template_digest'],'upstream_revision':cfg['upstream_revision'],'cache_profile_id':row['profile_id'],'cache_profile_digest':row['profile_digest'],'deployment_cell_id':row['id']}]
 except Exception:return []
