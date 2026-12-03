"""Control-plane adapter for the pinned resident image worker."""
import base64,concurrent.futures,json,os,re,time,uuid
from copy import deepcopy
from pathlib import Path
import httpx
from .registry import MODELS,service_token,service_endpoint
from .validation import ImageError,settings,validate_png
from . import reference as edit

def generate_image(prompt,parameters,output_path,*,capability_id='image-flux-klein',request_id=None,job_id='local-image-job',workspace_id='local-staging',model_id=None,release_id=None,checkpoint_digest=None,runtime_image_digest=None,cancelled=lambda:False,reference=None,conditioning_refs=None,conditioning_adapter_digest=None):
 model=MODELS[capability_id];values=settings(parameters,model);request_id=request_id or 'image_'+uuid.uuid4().hex
 if cancelled():raise InterruptedError('Image job cancelled before submission')
 is_edit=capability_id==edit.CAPABILITY
 if not is_edit and any(v is not None for v in(reference,conditioning_refs,conditioning_adapter_digest)):raise ImageError('UNSUPPORTED_CONDITIONING','This image profile accepts no reference source.')
 ref=None
 if is_edit:
  conditioning_refs=deepcopy(conditioning_refs);ref=edit.validate_refs(conditioning_refs,workspace_id)
  if model_id!=model['model_id']or release_id!=edit.RELEASE or checkpoint_digest!=model['checkpoint_digest']or not isinstance(runtime_image_digest,str)or not re.fullmatch('sha256:[a-f0-9]{64}',runtime_image_digest)or conditioning_adapter_digest!=edit.source_digest():raise ImageError('IMAGE_RESULT_PIN','The accepted reference edit components changed before dispatch.')
 endpoint=service_endpoint(capability_id);token=service_token()
 from urllib.parse import urlsplit
 url=urlsplit(endpoint)
 if url.scheme!='http' or url.hostname not in {'127.0.0.1','localhost','image-worker','image-worker.internal'} or url.username or url.password or url.path or url.query or url.fragment:raise ImageError('IMAGE_ENDPOINT_POLICY','Only a configured private image origin is allowed')
 if len(token)<32:raise ImageError('IMAGE_SERVICE_AUTH','Private image service identity is unavailable')
 body={'schema_version':'1.0.0','request_id':request_id,'job_id':job_id,'workspace_id':workspace_id,'model_id':model_id or model['model_id'],'release_id':release_id or model['release_id'],'prompt':prompt,'parameters':values,'checkpoint_digest':checkpoint_digest,'runtime_image_digest':runtime_image_digest}
 if is_edit:body.update(schema_version='2.0.0',capability_id=edit.CAPABILITY,conditioning_refs=conditioning_refs,conditioning_adapter_digest=conditioning_adapter_digest,reference_base64=base64.b64encode(edit.local_bytes(reference,conditioning_refs,workspace_id)).decode('ascii'))
 headers={'Authorization':'Bearer '+token,'X-Workspace-ID':workspace_id};deadline=time.monotonic()+180
 def request(method,path,data=None):
  with httpx.Client(timeout=180,trust_env=False,follow_redirects=False) as client:
   with client.stream(method,endpoint+path,headers=headers,json=data) as response:
    if response.status_code not in {200,202}:raise ImageError('IMAGE_SERVICE_ERROR','Private image worker rejected the request')
    chunks=[];size=0
    for chunk in response.iter_bytes():
     size+=len(chunk)
     if size>12000000:raise ImageError('IMAGE_RESPONSE_LIMIT','Image worker response exceeds the transfer cap')
     chunks.append(chunk)
    return json.loads(b''.join(chunks))
 pool=concurrent.futures.ThreadPoolExecutor(max_workers=1)
 try:
  future=pool.submit(request,'POST','/v1/images/generate',body)
  while not future.done():
   if is_edit:
    try:edit.live(ref)
    except ImageError:
     request('POST',f'/v1/images/{request_id}/cancel',{});raise
   if cancelled():
    try:request('POST',f'/v1/images/{request_id}/cancel',{})
    finally:raise InterruptedError('Image job cancellation requested')
   if time.monotonic()>deadline:raise ImageError('IMAGE_DEADLINE','Image worker exceeded its admitted deadline')
   time.sleep(0.1)
  try:result=future.result()
  except httpx.HTTPError:result=request('GET',f'/v1/images/{request_id}') # Reconcile original ID; never repeat submit.
  while result.get('state')=='processing' and time.monotonic()<deadline:
   if cancelled():request('POST',f'/v1/images/{request_id}/cancel',{});raise InterruptedError('Image cancelled during reconciliation')
   time.sleep(0.2);result=request('GET',f'/v1/images/{request_id}')
  if result.get('state')=='cancelled':raise InterruptedError('Native image generation was cancelled')
  if result.get('state')!='completed' or result.get('request_id')!=request_id:raise ImageError('IMAGE_GENERATION_FAILED','No validated image was completed')
  metadata=result['manifest']
  for key,expected in [('model_id',body['model_id']),('release_id',body['release_id']),('upstream_revision',model['revision'])]:
   if metadata.get(key)!=expected:raise ImageError('IMAGE_RESULT_PIN','Image result does not match the accepted model release')
  for key in ['checkpoint_digest','runtime_image_digest']:
   if body[key] and metadata.get(key)!=body[key]:raise ImageError('IMAGE_RESULT_PIN','Image result runtime pin changed')
  if metadata.get('synthetic') is not False or metadata.get('environment_profile')!='gpu-staging':raise ImageError('IMAGE_RESULT_PROVENANCE','A native image route cannot return a synthetic fixture')
  if is_edit:
   edit.local_bytes(reference,conditioning_refs,workspace_id)
   if any(type(metadata.get(k))is not type(v)or metadata.get(k)!=v for k,v in edit.manifest(ref).items()):raise ImageError('IMAGE_REFERENCE_MANIFEST','The image result does not bind the accepted reference and source adapter.')
  elif metadata.get('conditioning_target')or metadata.get('reference_asset_id'):raise ImageError('IMAGE_REFERENCE_MANIFEST','A text-only result cannot silently contain reference conditioning.')
  try:raw=base64.b64decode(result['image_base64'],validate=True)
  except (ValueError,KeyError):raise ImageError('CORRUPT_IMAGE','Private worker returned invalid image bytes') from None
  output=Path(output_path);output.parent.mkdir(parents=True,exist_ok=True);quarantine=output.with_name(output.name+'.quarantine.png');quarantine.write_bytes(raw)
  try:
   actual=validate_png(quarantine,expected_width=values['width'],expected_height=values['height'])
   if any(metadata.get(key)!=actual[key] for key in ['sha256','size_bytes','mime_type','width','height','color_mode']):raise ImageError('IMAGE_MANIFEST_MISMATCH','Image bytes disagree with the declared manifest')
   if cancelled():raise InterruptedError('Image job cancelled before artifact publication')
   os.replace(quarantine,output)
  finally:quarantine.unlink(missing_ok=True)
  return metadata
 finally:pool.shutdown(wait=False,cancel_futures=True)


def purge_image(request_id,workspace_id,*,job_id=None,quote=None):
 """Idempotently remove payload while retaining the original attempt receipt."""
 endpoint=service_endpoint(quote['capability_id']if quote is not None else'image-flux-klein')
 from urllib.parse import urlsplit
 parsed=urlsplit(endpoint)
 if parsed.scheme!='http' or parsed.hostname not in {'127.0.0.1','localhost','image-worker','image-worker.internal'} or parsed.username or parsed.password or parsed.path or parsed.query or parsed.fragment:raise ImageError('IMAGE_ENDPOINT_POLICY','Only a private image origin is allowed')
 if not isinstance(request_id,str) or not __import__('re').fullmatch(r'[A-Za-z0-9_.:-]{1,128}',request_id):raise ImageError('IMAGE_ENDPOINT_POLICY','Invalid immutable image attempt ID')
 secret=service_token()
 if len(secret)<32:raise ImageError('IMAGE_SERVICE_AUTH','Private image identity is missing')
 payload={}
 if quote is not None and quote['capability_id']!=edit.CAPABILITY:
  model=MODELS[quote['capability_id']]
  payload['proof']={'schema_version':'1.0.0','request_id':request_id,'job_id':job_id or request_id,'workspace_id':workspace_id,'model_id':quote['model_id'],'release_id':quote['release_id'],'prompt':quote['input']['prompt'],'parameters':settings(quote.get('parameters',{}),model),'checkpoint_digest':quote.get('checkpoint_digest'),'runtime_image_digest':quote.get('runtime_image_digest')}
 with httpx.Client(timeout=3,trust_env=False,follow_redirects=False) as client:
  response=client.request('DELETE',endpoint+'/v1/images/'+request_id,headers={'Authorization':'Bearer '+secret,'X-Workspace-ID':workspace_id},json=payload)
 if response.status_code!=200:raise ImageError('IMAGE_PURGE_FAILED','Private payload purge must be retried without inference')
 return response.json().get('deleted') is True
