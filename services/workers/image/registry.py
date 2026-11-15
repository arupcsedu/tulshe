"""Pinned compatible image models and fail-closed staging readiness."""
import os,time,threading
from pathlib import Path
MODELS={
 'image-flux-klein':{'model_id':'black-forest-labs/FLUX.2-klein-4B','revision':'e7b7dc27f91deacad38e78976d1f2b499d76a294','release_id':'flux2-klein-e7b7dc27-d037-v1','checkpoint_digest':'d84b269db35a50f33bfd2abeedd6c2beebef7f84f04420a98940eafc2d2cf3f6','pipeline':'Flux2KleinPipeline','name':'FLUX.2 Klein 4B','steps':4,'guidance':1.0,'license':'Apache-2.0'},
 'image-z-turbo':{'model_id':'Tongyi-MAI/Z-Image-Turbo','revision':'f332072aa78be7aecdf3ee76d5c247082da564a6','release_id':'z-image-turbo-f332072a-d037-v1','pipeline':'ZImagePipeline','name':'Z-Image Turbo','steps':9,'guidance':0.0,'license':'Apache-2.0'},
}
_CACHE={'at':0.0,'value':{}};_LOCK=threading.Lock()
def service_token():
 path=os.getenv('TULSHE_IMAGE_TOKEN_FILE','')
 return Path(path).read_text().strip() if path and Path(path).is_file() else ''
def runtime_status():
 if os.getenv('TULSHE_IMAGE_ENABLED')!='1':return {}
 with _LOCK:
  if time.monotonic()-_CACHE['at']<2:return dict(_CACHE['value'])
  value={}
  try:
   import httpx
   from urllib.parse import urlsplit
   endpoint=os.getenv('TULSHE_IMAGE_URL','http://127.0.0.1:18101').rstrip('/')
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
  _CACHE.update(at=time.monotonic(),value=value);return dict(value)
def capabilities(plan,retention_days,status=None):
 status=runtime_status() if status is None else status
 result=[]
 for ident,model in MODELS.items():
  ready=status.get('ready') is True and status.get('model_id')==model['model_id'] and status.get('release_id')==model['release_id'] and status.get('upstream_revision')==model['revision'] and (not model.get('checkpoint_digest') or status.get('checkpoint_digest')==model['checkpoint_digest'])
  controls={
   'width':{'type':'integer','minimum':256,'maximum':1024,'multipleOf':32,'default':512,'title':'Width (pixels)'},
   'height':{'type':'integer','minimum':256,'maximum':1024,'multipleOf':32,'default':512,'title':'Height (pixels)'},
   'num_inference_steps':{'type':'integer','minimum':model['steps'],'maximum':model['steps'],'enum':[model['steps']],'default':model['steps'],'title':'Model inference steps'},
   'seed':{'type':'integer','minimum':0,'maximum':2147483647,'default':0,'title':'Seed'},
  }
  result.append({'id':ident,'name':model['name'],'label':model['name'],'mode':'image','model_id':model['model_id'],'route':'native-diffusers-image','release_id':model['release_id'],'price_credits':20,'price_scope':'Provisional local/staging engineering credits; production pricing is unqualified.','readiness':'dev_ready' if ready else 'blocked','qualified':False,'available':ready,'unavailable_code':None if ready else 'route_unavailable','unavailable_reason':None if ready else 'The compatible pinned image worker is not ready; no model substitution is permitted.','environment_profile':'gpu-staging','languages':['en'],'inputs':['text'],'outputs':['image'],'output_mime_types':['image/png'],'supports_reference_images':False,'limits':{'max_input_tokens':8000,'max_images':1,'max_width':1024,'max_height':1024,'max_pixels':1048576,'dimension_multiple':32,'max_steps':model['steps'],'max_output_bytes':8388608},'parameters':controls,'external':False,'paid_only':False,'retention_days':retention_days,'provider':None,'provider_details':{},'checkpoint_revision':model['revision'],'checkpoint_digest':status.get('checkpoint_digest') if ready else None,'runtime_image_digest':status.get('runtime_image_digest') if ready else None,'runtime_version':'diffusers==0.37.0','license':model['license']})
 return result
