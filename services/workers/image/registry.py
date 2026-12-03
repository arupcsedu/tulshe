"""Pinned compatible image models and fail-closed staging readiness."""
import os,time,threading
from pathlib import Path
from . import reference as edit
MODELS={
 'image-flux-klein':{'model_id':'black-forest-labs/FLUX.2-klein-4B','revision':'e7b7dc27f91deacad38e78976d1f2b499d76a294','release_id':'flux2-klein-e7b7dc27-d037-v1','checkpoint_digest':'d84b269db35a50f33bfd2abeedd6c2beebef7f84f04420a98940eafc2d2cf3f6','pipeline':'Flux2KleinPipeline','name':'FLUX.2 Klein 4B','steps':4,'guidance':1.0,'license':'Apache-2.0'},
 'image-z-turbo':{'model_id':'Tongyi-MAI/Z-Image-Turbo','revision':'f332072aa78be7aecdf3ee76d5c247082da564a6','release_id':'z-image-turbo-f332072a-d037-v1','checkpoint_digest':'57374f33c873b792370a051b21bbf823462594aefea4b6aba9730cbc4259e017','pipeline':'ZImagePipeline','name':'Z-Image Turbo','steps':9,'guidance':0.0,'license':'Apache-2.0'},
}
MODELS[edit.CAPABILITY]={**MODELS['image-flux-klein'],'release_id':edit.RELEASE,'name':'FLUX.2 Klein 4B · reference edit'}
_CACHE={};_LOCK=threading.Lock()
def service_token():
 path=os.getenv('TULSHE_IMAGE_TOKEN_FILE','')
 return Path(path).read_text().strip() if path and Path(path).is_file() else ''
def service_endpoint(capability_id='image-flux-klein'):
 if capability_id not in MODELS:raise ValueError('Unknown pinned image capability')
 return os.getenv('TULSHE_IMAGE_Z_URL','http://127.0.0.1:18114').rstrip('/')if capability_id=='image-z-turbo'else os.getenv('TULSHE_IMAGE_URL','http://127.0.0.1:18101').rstrip('/')
def runtime_status(capability_id='image-flux-klein'):
 if os.getenv('TULSHE_IMAGE_ENABLED')!='1':return {}
 endpoint=service_endpoint(capability_id);cache_key=(capability_id,endpoint)
 with _LOCK:
  cached=_CACHE.get(cache_key,{})
  if time.monotonic()-cached.get('at',-2)<2:return dict(cached['value'])
  value={}
  try:
   import httpx
   from urllib.parse import urlsplit
   url=urlsplit(endpoint)
   if url.scheme!='http' or url.hostname not in {'127.0.0.1','localhost','image-worker','image-worker.internal'} or url.username or url.password or url.path or url.query or url.fragment:raise ValueError('Image worker must be an approved private local origin')
   token=service_token()
   if len(token)<32:raise ValueError('Missing private image service credential')
   with httpx.Client(timeout=0.35,trust_env=False,follow_redirects=False) as client:
    response=client.get(endpoint+'/healthz',headers={'Authorization':'Bearer '+token})
   if response.status_code==200:
    data=response.json()
    if isinstance(data,dict) and data.get('ready') is True:value=data
  except (OSError,ValueError,ImportError):pass
  except Exception:pass # Dependency/transport faults make the route unavailable.
  _CACHE[cache_key]={'at':time.monotonic(),'value':value};return dict(value)
def capabilities(plan,retention_days,status=None):
 statuses={ident:runtime_status(ident)for ident in('image-flux-klein','image-z-turbo')}if status is None else {ident:status for ident in('image-flux-klein','image-z-turbo')}
 result=[]
 for ident,model in MODELS.items():
  if ident==edit.CAPABILITY:continue
  status=statuses[ident]
  ready=status.get('ready') is True and status.get('model_id')==model['model_id'] and status.get('release_id')==model['release_id'] and status.get('upstream_revision')==model['revision'] and (not model.get('checkpoint_digest') or status.get('checkpoint_digest')==model['checkpoint_digest'])
  controls={
   'width':{'type':'integer','minimum':256,'maximum':1024,'multipleOf':32,'default':512,'title':'Width (pixels)'},
   'height':{'type':'integer','minimum':256,'maximum':1024,'multipleOf':32,'default':512,'title':'Height (pixels)'},
   'num_inference_steps':{'type':'integer','minimum':model['steps'],'maximum':model['steps'],'enum':[model['steps']],'default':model['steps'],'title':'Model inference steps'},
   'seed':{'type':'integer','minimum':0,'maximum':2147483647,'default':0,'title':'Seed'},
  }
  result.append({'id':ident,'name':model['name'],'label':model['name'],'mode':'image','model_id':model['model_id'],'route':'native-diffusers-image','release_id':model['release_id'],'price_credits':20,'price_scope':'Provisional local/staging engineering credits; production pricing is unqualified.','readiness':'dev_ready' if ready else 'blocked','qualified':False,'available':ready,'unavailable_code':None if ready else 'route_unavailable','unavailable_reason':None if ready else 'The compatible pinned image worker is not ready; no model substitution is permitted.','environment_profile':'gpu-staging','languages':['en'],'inputs':['text'],'outputs':['image'],'output_mime_types':['image/png'],'supports_reference_images':False,'limits':{'max_input_tokens':8000,'max_images':1,'max_width':1024,'max_height':1024,'max_pixels':1048576,'dimension_multiple':32,'max_steps':model['steps'],'max_output_bytes':8388608},'parameters':controls,'external':False,'paid_only':False,'retention_days':retention_days,'provider':None,'provider_details':{},'checkpoint_revision':model['revision'],'checkpoint_digest':status.get('checkpoint_digest') if ready else None,'runtime_image_digest':status.get('runtime_image_digest') if ready else None,'runtime_version':'diffusers==0.37.0','license':model['license']})
 result.append(reference_capability(plan,retention_days,statuses['image-flux-klein']))
 return result


def reference_capability(plan,retention_days,status):
 model=MODELS[edit.CAPABILITY];base=MODELS['image-flux-klein'];info=status.get('reference_edit_profile',{})
 ready=False
 if (status.get('ready')is True and isinstance(status.get('runtime_image_digest'),str)and __import__('re').fullmatch('sha256:[a-f0-9]{64}',status['runtime_image_digest'])and status.get('capability_id')=='image-flux-klein'and
     all(status.get(k)==v for k,v in [('model_id',base['model_id']),('release_id',base['release_id']),('upstream_revision',base['revision']),('checkpoint_digest',base['checkpoint_digest'])])):
  try:
   expected=edit.profile(status)
   ready=isinstance(info,dict)and set(info)==set(expected)and all(type(info[k])is type(v)and info[k]==v for k,v in expected.items())
  except (KeyError,TypeError,ValueError):ready=False
 controls={
  'width':{'type':'integer','minimum':256,'maximum':1024,'multipleOf':32,'default':512,'title':'Output width (pixels)'},
  'height':{'type':'integer','minimum':256,'maximum':1024,'multipleOf':32,'default':512,'title':'Output height (pixels)'},
  'num_inference_steps':{'type':'integer','enum':[4],'minimum':4,'maximum':4,'default':4,'title':'Model inference steps'},
  'seed':{'type':'integer','minimum':0,'maximum':2147483647,'default':0,'title':'Seed'}}
 digest=edit.source_digest()
 return {'id':edit.CAPABILITY,'name':model['name'],'label':model['name'],'mode':'image','model_id':model['model_id'],
  'route':'native-diffusers-image','release_id':edit.RELEASE,'price_credits':20,
  'price_scope':'Provisional local engineering credits; reference-edit quality and production pricing unqualified.',
  'readiness':'dev_ready'if ready else'blocked','available':ready,'qualified':False,'auto_eligible':False,
  'unavailable_code':None if ready else'route_unavailable',
  'unavailable_reason':None if ready else'The exact pinned FLUX reference-edit runtime is not ready; text-only or other image workers cannot substitute.',
  'environment_profile':'gpu-staging','languages':['en'],'inputs':['text','image'],'outputs':['image'],
  'output_mime_types':['image/png'],'supports_reference_images':True,'supports_reference_audio':False,
  'conditioning':{'target':edit.TARGET,'reference_image':'required','master_audio':'unsupported','performer_consent_required':False,'model_conditions_on_audio':False,'adapter_digest':digest},
  'conditioning_adapter_digest':digest,
  'limits':{'max_input_tokens':8000,'max_images':1,'max_width':1024,'max_height':1024,'max_pixels':1048576,
   'dimension_multiple':32,'max_steps':4,'max_output_bytes':8388608,'max_reference_images':1,
   'min_reference_dimension':32,'max_reference_width':1024,'max_reference_height':1024,
   'max_reference_image_pixels':edit.MAX_PIXELS,'reference_dimension_multiple':32,
   'max_reference_bytes':edit.MAX_BYTES,'reference_mime_types':['image/png','image/jpeg']},
  'parameters':controls,'external':False,'paid_only':False,'retention_days':retention_days,'provider':None,'provider_details':{},
  'checkpoint_revision':model['revision'],'checkpoint_digest':model['checkpoint_digest'],
  'runtime_image_digest':status.get('runtime_image_digest')if ready else None,'runtime_version':'diffusers==0.37.0',
  'license':model['license'],'input_training_included':False,
  'data_handling_terms':'One authorized immutable PNG/JPEG reference is staged only in the local private worker for the accepted edit. It is decoded to RGB without spatial resizing or cropping. Original source bytes are unchanged; derived retention cannot outlast the source. Transient source/result payloads are purged after publication or cancellation. User inputs are excluded from training.',
  'limitation':'One aligned reference image and one output PNG only. This is an explicit local engineering image-edit profile; identity preservation, mask editing, additional references and human quality are unqualified.'}
