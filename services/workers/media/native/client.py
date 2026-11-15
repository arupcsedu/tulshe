"""One-dispatch private client with durable status recovery and WAV quarantine."""
import base64,os,re,time
from pathlib import Path
from urllib.parse import urlsplit
import httpx
from .validation import MediaError,settings,validate_wav
from .speech import MODEL,RELEASE,CHECKPOINT

def private_origin(value):
 if not isinstance(value,str) or len(value)>256:raise MediaError('PRIVATE_ORIGIN','A private media origin is required')
 p=urlsplit(value.rstrip('/'))
 if p.scheme!='http' or p.hostname not in {'127.0.0.1','localhost','media-worker','media-worker.internal'} or p.username or p.password or p.path or p.query or p.fragment:raise MediaError('PRIVATE_ORIGIN','Only the approved private media origin is allowed')
 try:port=p.port
 except ValueError:raise MediaError('PRIVATE_ORIGIN','Invalid private media port')
 if port is not None and not 1<=port<=65535:raise MediaError('PRIVATE_ORIGIN','Invalid private media port')
 return value.rstrip('/')
def token():
 path=Path(os.getenv('TULSHE_MEDIA_TOKEN_FILE','/raid/arup/tulshe/.data/media-runtime.token'))
 return path.read_text().strip() if path.is_file() else ''
def generate_speech(prompt,parameters,output_path,*,job_id,workspace_id,request_id=None,model_id=None,release_id=None,checkpoint_digest=None,runtime_image_digest=None,cancelled=lambda:False,_transport=None):
 p=settings(prompt,parameters);endpoint=private_origin(os.getenv('TULSHE_MEDIA_URL','http://127.0.0.1:18104'));secret=token()
 if len(secret)<32:raise MediaError('RUNTIME_UNAVAILABLE','Native media service credential is missing')
 if cancelled():raise InterruptedError('Cancelled before media dispatch')
 ident=request_id or job_id
 if not isinstance(ident,str) or not re.fullmatch(r'[a-zA-Z0-9_:.\-]{1,160}',ident):raise MediaError('INVALID_INPUT','A bounded immutable attempt ID is required')
 with httpx.Client(base_url=endpoint,headers={'Authorization':'Bearer '+secret,'X-Workspace-ID':workspace_id},timeout=httpx.Timeout(2,connect=1),trust_env=False,follow_redirects=False,transport=_transport) as client:
  health=client.get('/healthz')
  if health.status_code!=200:raise MediaError('RUNTIME_UNAVAILABLE','Native media worker is unavailable')
  info=health.json()
  if not isinstance(info,dict) or not re.fullmatch(r'sha256:[0-9a-f]{64}',str(info.get('runtime_image_digest',''))):raise MediaError('RELEASE_MISMATCH','Native runtime image digest is missing')
  for key,value in [('model_id',model_id or MODEL),('release_id',release_id or RELEASE),('checkpoint_digest',checkpoint_digest or CHECKPOINT),('runtime_image_digest',runtime_image_digest or info.get('runtime_image_digest'))]:
   if info.get(key)!=value:raise MediaError('RELEASE_MISMATCH','Native media runtime differs from accepted pins')
  if info.get('ready') is not True:raise MediaError('RUNTIME_UNAVAILABLE','Native media worker is not ready')
  body={'schema_version':'1.0.0','request_id':ident,'job_id':job_id,'workspace_id':workspace_id,'capability_id':'speech-qwen3-06b','model_id':MODEL,'release_id':RELEASE,'checkpoint_digest':CHECKPOINT,'runtime_image_digest':info['runtime_image_digest'],'prompt':prompt,'parameters':p}
  state=None
  try:
   response=client.post('/v1/media/generate',json=body)
   if response.status_code not in {200,202}:raise MediaError('DISPATCH_REJECTED','Private native media rejected the immutable request')
   state=response.json()
  except httpx.TransportError:pass # An uncertain POST is followed only by status, never another POST.
  deadline=time.monotonic()+240
  while True:
   if cancelled():
    try:client.post('/v1/media/'+ident+'/cancel')
    except httpx.HTTPError:pass
    raise InterruptedError('Native media cancellation requested')
   if isinstance(state,dict) and state.get('state') in {'completed','failed','cancelled'}:break
   if time.monotonic()>=deadline:raise MediaError('ATTEMPT_UNKNOWN','Recorded native media attempt requires reconciliation; do not redispatch')
   time.sleep(.1)
   try:
    response=client.get('/v1/media/'+ident)
    if response.status_code==200:state=response.json()
    elif response.status_code==404:raise MediaError('ATTEMPT_UNKNOWN','No durable receipt found after uncertain dispatch; do not retry')
    else:raise MediaError('STATUS_FAILED','Native media status is unavailable; retain attempt identity')
   except httpx.TransportError:continue
  if state['state']=='cancelled':raise InterruptedError('Native media cancelled')
  if state['state']!='completed':raise MediaError('GENERATION_FAILED','Native media did not produce a validated artifact')
  metadata=state.get('metadata')
  if not isinstance(metadata,dict):raise MediaError('MANIFEST_MISMATCH','Native artifact metadata is missing')
  for key in ['model_id','release_id','checkpoint_digest','runtime_image_digest']:
   if metadata.get(key)!=body[key]:raise MediaError('MANIFEST_MISMATCH','Native artifact provenance differs from accepted pins')
  encoded=state.get('audio_base64')
  if not isinstance(encoded,str) or len(encoded)>4000000:raise MediaError('INVALID_AUDIO','Encoded speech exceeds the output bound')
  try:data=base64.b64decode(encoded,validate=True)
  except ValueError:raise MediaError('INVALID_AUDIO','Speech payload is not valid base64')
  validate_wav(data,duration_seconds=p['duration_seconds'],expected=metadata)
  if cancelled():raise InterruptedError('Native media cancelled before publication')
  path=Path(output_path);path.parent.mkdir(parents=True,exist_ok=True);temp=path.with_suffix(path.suffix+'.quarantine');temp.write_bytes(data);os.replace(temp,path)
  return metadata


def purge_media(request_id,workspace_id,*,profile='speech'):
 if profile not in {'speech','music','video','effects'}:raise MediaError('UNSUPPORTED_PROFILE','Unknown private media profile')
 if not isinstance(request_id,str) or not re.fullmatch(r'[A-Za-z0-9_:.\-]{1,160}',request_id):raise MediaError('INVALID_INPUT','Invalid immutable media attempt ID')
 variable={'speech':'TULSHE_MEDIA_URL','music':'TULSHE_MUSIC_URL','video':'TULSHE_VIDEO_URL','effects':'TULSHE_EFFECTS_URL'}[profile]
 port={'speech':18104,'music':18105,'video':18106,'effects':18107}[profile];endpoint=private_origin(os.getenv(variable,f'http://127.0.0.1:{port}'));secret=token()
 if len(secret)<32:raise MediaError('RUNTIME_UNAVAILABLE','Private media identity is missing')
 with httpx.Client(timeout=3,trust_env=False,follow_redirects=False) as client:response=client.delete(endpoint+'/v1/media/'+request_id,headers={'Authorization':'Bearer '+secret,'X-Workspace-ID':workspace_id})
 if response.status_code!=200:raise MediaError('PURGE_FAILED','Private media purge must be retried without inference')
 return response.json().get('deleted') is True
