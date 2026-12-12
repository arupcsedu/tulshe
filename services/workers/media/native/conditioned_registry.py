"""Catalog and private-origin configuration for distinct conditioned releases."""
import json,os,re
from pathlib import Path
import httpx
from .client import private_origin
from .conditioned import TARGETS
from .conditioned_protocol import PROFILES,adapter_digest
from .validation import MediaError
from .conditioned_native_runtime import EXECUTION_SECONDS,execution_seconds as native_execution_seconds
from . import conditioned_ltx_profile as ltx

def execution_seconds(target):
 if target not in PROFILES:raise MediaError('UNSUPPORTED_PROFILE','Unknown conditioned execution target')
 if target==ltx.TARGET:return ltx.MAX_EXECUTION_SECONDS
 return native_execution_seconds(target) if target in EXECUTION_SECONDS else 600
def _valid_execution(value,target):
 seconds=value.get('max_execution_seconds',None if target in EXECUTION_SECONDS or target==ltx.TARGET else 600)
 return type(seconds)is int and seconds==execution_seconds(target)

STAGING_PROFILES={'kandinsky6-master-audio':{'price_credits':180,'checkpoint_digest':'621637cdcb802269d61656707c06d5f7411dce73ee31fb3fbfb48daf165fc560'},'wan22-performer':{'price_credits':225,'checkpoint_digest':'bf8c28cad9bf25401a3faf449ed0038476f402830beaee67b74c36d58373c260'}}
def profile_for(target):return ltx.profile() if target==ltx.TARGET else {**PROFILES[target],**STAGING_PROFILES.get(target,{})}

def expected_adapter_digest(target):
 if target==ltx.TARGET:
  from .conditioned_ltx_runtime import source_digest
  return source_digest()
 if target=='kandinsky6-master-audio':
  from .conditioned_audio_runtime import source_digest
  return source_digest()
 if target=='wan22-performer':
  from .conditioned_wan_runtime import source_digest
  return source_digest()
 return adapter_digest()

def resource_pool(config,target):
 pool=config.get('resource_pool_id','gpu-media' if target=='kandinsky6-image' else None)
 if pool not in {'gpu-media','gpu-image'}:raise ValueError('Exact trusted conditioned device pool required')
 if target in {'kandinsky6-master-audio','wan22-performer'} and pool!='gpu-image':raise ValueError('This exact native release is deployed only in the shared GPU1 pool')
 if target==ltx.TARGET:
  from services.workers.gpu_policy import profile_name
  if pool!=ltx.RESOURCE_POOL_ID or profile_name()!='two-a100':raise ValueError('This LTX profile requires the two-A100 physical GPU4 deployment')
 return pool

def configuration(target,*,runtime_file=None):
 if target not in PROFILES:raise MediaError('UNSUPPORTED_PROFILE','Unknown conditioned target')
 try:
  value=json.loads(Path(runtime_file or os.environ['TULSHE_CONDITIONED_RUNTIME_FILE']).read_text())
  if not isinstance(value,dict):raise ValueError()
  config=value['targets'][target]
  if not isinstance(config,dict):raise ValueError()
  if value.get('schema_version')!='1.0.0' or config.get('enabled') is not True:raise ValueError()
  config={**config,'base_url':private_origin(config['base_url']),'resource_pool_id':resource_pool(config,target)}
  secret=Path(config['token_file']).read_text().strip()
  if len(secret)<32 or config.get('adapter_digest')!=expected_adapter_digest(target) or not re.fullmatch('sha256:[0-9a-f]{64}',config.get('runtime_image_digest','')):raise ValueError()
  profile=profile_for(target)
  expected={'model_id':TARGETS[target]['model_id'],'upstream_revision':TARGETS[target]['revision'],'release_id':profile['release_id']}
  if any(config.get(k)!=v for k,v in expected.items()) or not re.fullmatch('[0-9a-f]{64}',str(config.get('checkpoint_digest',''))):raise ValueError()
  if profile['checkpoint_digest'] and config['checkpoint_digest']!=profile['checkpoint_digest']:raise ValueError()
  if not _valid_execution(config,target):raise ValueError()
  if target==ltx.TARGET:
   expected=ltx.health_fields()
   if config['base_url']!='http://127.0.0.1:'+str(ltx.PORT):raise ValueError()
   for key in ('physical_device','native_source_revision','width','height','frame_count','frame_rate'):
    if type(config.get(key))is not type(expected[key])or config[key]!=expected[key]:raise ValueError()
  return config,secret
 except (OSError,ValueError,KeyError,TypeError):raise MediaError('RUNTIME_UNAVAILABLE','The exact conditioned worker is not configured and enabled') from None

def status(target,*,runtime_file=None):
 try:
  config,secret=configuration(target,runtime_file=runtime_file)
  with httpx.Client(timeout=.5,trust_env=False,follow_redirects=False) as client:response=client.get(config['base_url']+'/healthz',headers={'Authorization':'Bearer '+secret})
  candidate=response.json()
  if response.status_code!=200 or not isinstance(candidate,dict) or candidate.get('ready') is not True or candidate.get('target')!=target or any(candidate.get(k)!=config[k] for k in ['model_id','upstream_revision','release_id','checkpoint_digest','runtime_image_digest','adapter_digest']):return {}
  if resource_pool(candidate,target)!=config['resource_pool_id']:return {}
  if not _valid_execution(candidate,target):return {}
  if target==ltx.TARGET and not ltx.health_matches(candidate,{key:config[key]for key in ('model_id','upstream_revision','release_id','checkpoint_digest','runtime_image_digest','adapter_digest')}):return {}
  return candidate
 except (MediaError,httpx.HTTPError,ValueError,TypeError):return {}

def capabilities(plan,retention_days,*,health=None):
 result=[];pools={}
 for target in PROFILES:
  profile=profile_for(target)
  spec=TARGETS[target];info=status(target) if health is None else health.get(target,{})
  try:pools[target]=resource_pool(info,target)
  except ValueError:pools[target]=None
  ready=profile['price_credits']>0 and info.get('ready') is True and info.get('target')==target and info.get('release_id')==profile['release_id'] and info.get('model_id')==spec['model_id'] and info.get('upstream_revision')==spec['revision'] and info.get('adapter_digest')==expected_adapter_digest(target) and info.get('checkpoint_digest')==profile['checkpoint_digest'] and bool(re.fullmatch('sha256:[0-9a-f]{64}',str(info.get('runtime_image_digest',''))))
  ready=ready and pools[target] is not None
  ready=ready and _valid_execution(info,target)
  if target==ltx.TARGET:ready=ready and ltx.health_matches(info)
  entitled=plan!='free';available=ready and entitled
  conditioning={'target':target,'reference_image':'required' if spec['needs_image'] else 'unsupported','master_audio':profile['master_audio'],'performer_consent_required':target=='wan22-performer','model_conditions_on_audio':spec['needs_audio'],'adapter_digest':info.get('adapter_digest')}
  params={name:{'type':'integer','enum':[value],'minimum':value,'maximum':value,'default':value,'title':name.replace('_',' ').capitalize()} for name,value in [('width',spec['width']),('height',spec['height']),('duration_seconds',5),('num_inference_steps',10 if target.startswith('kandinsky') else 40 if target.startswith('wan') else 30)]}
  params['seed']={'type':'integer','minimum':0,'maximum':2147483647,'default':42,'title':'Seed'}
  label={'kandinsky6-image':'Kandinsky6 · reference image to SD video/audio','kandinsky6-master-audio':'Kandinsky6 native · audio-conditioned video','wan22-performer':'Wan2.2 · consented performer clip','ltx25-audio':'LTX2.5 · native audio-driven video'}[target]
  limitation='Reference image conditions the first frame. Optional original master is retained only for P2 composition; generated audio is separate.' if target=='kandinsky6-image' else 'Native model conditioning, not a posthoc audio mux. Performer/lip-sync and output-audio fidelity require separate qualification.'
  result.append({'id':profile['id'],'name':label,'label':label,'mode':'video','model_id':spec['model_id'],'route':'native-conditioned-video','release_id':profile['release_id'],'readiness':'dev_ready' if ready else 'blocked','available':available,'qualified':False,'environment_profile':'gpu-staging','unavailable_reason':None if available else 'A paid plan is required.' if ready and not entitled else 'The exact image-conditioned private runtime is not enabled or healthy; retained smoke evidence does not bypass readiness.' if target=='kandinsky6-image' else spec['blocker'],'unavailable_code':None if available else 'entitlement_required' if ready else 'route_unavailable','price_credits':profile['price_credits'],'price_scope':'Provisional local engineering credits; production pricing/quality unqualified.' if profile['price_credits'] else 'Unpriced blocked candidate; zero is not a purchasable quote.','parameters':params,'limits':{'max_input_characters':2000,'max_duration_seconds':5,'max_output_bytes':20*1024*1024,'width':spec['width'],'height':spec['height'],'frame_count':spec['frames'],'frame_rate':spec['fps'],'max_reference_image_pixels':2048**2},'inputs':['text']+(['reference_image'] if spec['needs_image'] else [])+(['master_audio'] if profile['master_audio']!='unsupported' else []),'outputs':['video','audio'],'output_mime_types':['video/mp4'],'supports_reference_images':spec['needs_image'],'supports_reference_audio':spec['needs_audio'],'conditioning':conditioning,'conditioning_adapter_digest':info.get('adapter_digest'),'languages':['en'],'external':False,'provider':None,'paid_only':True,'retention_days':retention_days,'checkpoint_revision':spec['revision'],'checkpoint_digest':info.get('checkpoint_digest',profile['checkpoint_digest']),'runtime_image_digest':info.get('runtime_image_digest'),'runtime_version':'Exact private native conditioned profile; see worker health pins','license':spec['license'],'data_handling_terms':'Only the selected authorized immutable reference image and original master WAV, when supplied, are staged in the private local worker. It validates/selects the accepted five-second excerpt. Editor-only masters never condition the image model; P2 retains the unchanged original for composition. Staged inputs/outputs are purged after canonical publication or cancellation.','limitation':limitation,'partial_terms':'No unchecked or incomplete clip is published. Cancellation or unusable output releases the hold. P2 composition preserves the accepted original master.'})
 for cap in result:
  target=cap['conditioning']['target']
  cap['auto_eligible']=False
  if target=='kandinsky6-master-audio':cap['limitation']='The model consumes the accepted five-second audio excerpt, converted to44100Hz mono with at most one frame of temporal zero padding. P2 retains the original master; compressed output audio is not byte-identical. Quality and lip-sync are unqualified.'
  if cap['unavailable_code']=='route_unavailable' and target=='kandinsky6-master-audio':cap['unavailable_reason']='The exact native audio private worker is not enabled or healthy; retained staging evidence does not bypass current readiness.'
  if cap['unavailable_code']=='route_unavailable' and target=='wan22-performer':cap['unavailable_reason']='The full exact checkpoint and225-credit engineering profile are staged. The exact native worker must be loaded and healthy before use; scoped performer permission is required.'
  if target==ltx.TARGET:
   cap['limitation']='The model consumes the accepted five-second master WAV excerpt through its native audio-conditioning pipeline. The original master is retained for composition; generated compressed audio is not claimed to be byte-identical. This explicit 30-step BF16 profile may take up to 50 minutes locally. Visual quality, semantic fidelity and lip-sync remain unqualified.'
   if cap['unavailable_code']=='route_unavailable':cap['unavailable_reason']='The exact LTX2.5 native worker is not enabled or healthy. Prepare the approved profile before creating.'
  if pools[target] is not None:cap['resource_pool_id']=pools[target]
  cap['limits'].update(reference_mime_types=['image/png','image/jpeg'],min_reference_dimension=32,max_reference_width=2048,max_reference_height=2048,master_audio_mime_types=['audio/wav'],master_max_duration_seconds=120,master_sample_rates=[24000,44100,48000],master_channels=[1,2],master_sample_width_bytes=2,master_clip_duration_ms=5000,master_max_offset_ms=120000)
  if target=='wan22-performer':cap['limits'].update(reference_exact_width=1024,reference_exact_height=704)
  cap['limits']['max_execution_seconds']=execution_seconds(target)
  if target=='wan22-performer':cap['limitation']+=' May take up to 50 minutes locally. This explicit 40-step profile remains mechanically unqualified.'
  cap['parameters']['duration_seconds']['title']='Model clip length (~5s; container up to5.1s)'
  cap['cancel_terms']='Queued cancellation releases all credits. Running cancellation requests a stop at the native boundary; no unchecked or incomplete clip is published and unusable output releases the hold.'
 return result
