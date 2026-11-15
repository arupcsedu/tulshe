"""Control-plane adapter for the pinned resident image worker."""
import base64,concurrent.futures,json,os,time,uuid
from pathlib import Path
import httpx
from .registry import MODELS,service_token
from .validation import ImageError,settings,validate_png

def generate_image(prompt,parameters,output_path,*,capability_id='image-flux-klein',request_id=None,job_id='local-image-job',workspace_id='local-staging',model_id=None,release_id=None,checkpoint_digest=None,runtime_image_digest=None,cancelled=lambda:False):
 model=MODELS[capability_id];values=settings(parameters,model);request_id=request_id or 'image_'+uuid.uuid4().hex
 if cancelled():raise InterruptedError('Image job cancelled before submission')
 endpoint=os.getenv('TULSHE_IMAGE_URL','http://127.0.0.1:18101').rstrip('/');token=service_token()
 from urllib.parse import urlsplit
 url=urlsplit(endpoint)
 if url.scheme!='http' or url.hostname not in {'127.0.0.1','localhost','image-worker','image-worker.internal'} or url.username or url.password or url.path or url.query or url.fragment:raise ImageError('IMAGE_ENDPOINT_POLICY','Only a configured private image origin is allowed')
 if len(token)<32:raise ImageError('IMAGE_SERVICE_AUTH','Private image service identity is unavailable')
 body={'schema_version':'1.0.0','request_id':request_id,'job_id':job_id,'workspace_id':workspace_id,'model_id':model_id or model['model_id'],'release_id':release_id or model['release_id'],'prompt':prompt,'parameters':values,'checkpoint_digest':checkpoint_digest,'runtime_image_digest':runtime_image_digest}
 headers={'Authorization':'Bearer '+token};deadline=time.monotonic()+180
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
