"""Private native song/video clients: one submit, status recovery, quarantine."""
import base64,hashlib,json,os,re,subprocess,time
from pathlib import Path
import httpx
from .client import private_origin,token
from .validation import MediaError

def _video_check(path,metadata,cancelled):
 from services.api.assets import binary
 probe=subprocess.run([binary('ffprobe'),'-v','error','-protocol_whitelist','file,pipe','-count_frames','-show_format','-show_streams','-of','json',str(path)],capture_output=True,timeout=30,check=True)
 info=json.loads(probe.stdout);streams=info.get('streams',[]);v=[s for s in streams if s.get('codec_type')=='video'];a=[s for s in streams if s.get('codec_type')=='audio']
 if len(streams)!=2 or len(v)!=1 or len(a)!=1 or (v[0].get('width'),v[0].get('height'),v[0].get('codec_name'),int(v[0].get('nb_read_frames','0')))!=(864,480,'h264',121) or a[0].get('codec_name')!='aac':raise MediaError('INVALID_VIDEO','Full video decode differs from declared native preset')
 duration=float(info.get('format',{}).get('duration',0));video_duration=float(v[0].get('duration',0));audio_duration=float(a[0].get('duration',0))
 if not 5<=duration<=5.1 or abs(video_duration-audio_duration)>.1 or round(video_duration*1000)!=metadata.get('duration_ms'):raise MediaError('AV_SYNC','Audio/video cap or synchronization mismatch')
 process=subprocess.Popen([binary('ffmpeg'),'-v','error','-nostdin','-protocol_whitelist','file,pipe','-i',str(path),'-threads','2','-f','null','-'],stdout=subprocess.DEVNULL,stderr=subprocess.PIPE);started=time.monotonic()
 try:
  while process.poll() is None:
   if cancelled():raise InterruptedError('Video validation cancelled')
   if time.monotonic()-started>60:raise MediaError('DECODE_TIMEOUT','Full audiovisual decode exceeded its bound')
   time.sleep(.05)
  _,stderr=process.communicate()
  if process.returncode:raise MediaError('INVALID_VIDEO','Complete audiovisual decode failed')
 finally:
  if process.poll() is None:process.kill();process.communicate()

def _generate(profile,prompt,parameters,output_path,*,job_id,workspace_id,request_id=None,lyrics='',style='',model_id=None,release_id=None,checkpoint_digest=None,runtime_image_digest=None,cancelled=lambda:False,_transport=None):
 if profile=='music':
  from .music import MODEL,RELEASE,CHECKPOINT,settings,validate_music
  p=settings(prompt,parameters,lyrics=lyrics,style=style);capability='song-acestep15';port=18105;mime='audio/wav';maximum=11520044;payload_key='audio_base64';deadline_seconds=300
 elif profile=='effects':
  from .effects import MODEL,RELEASE,CHECKPOINT,settings
  p=settings(prompt,parameters);capability='effects-moss';port=18107;mime='audio/wav';maximum=480044;payload_key='audio_base64';deadline_seconds=300
  if lyrics or style:raise MediaError('UNSUPPORTED_OPTION','Effects accept a description only')
 else:
  from .video import MODEL,RELEASE,CHECKPOINT,settings
  p=settings(prompt,parameters);capability='video-kandinsky6-lite';port=18106;mime='video/mp4';maximum=20*1024*1024;payload_key='video_base64';deadline_seconds=600
  if lyrics or style:raise MediaError('UNSUPPORTED_OPTION','This audiovisual preset accepts a text prompt only')
 endpoint=private_origin(os.getenv({'music':'TULSHE_MUSIC_URL','video':'TULSHE_VIDEO_URL','effects':'TULSHE_EFFECTS_URL'}[profile],f'http://127.0.0.1:{port}'));secret=token();ident=request_id or job_id
 if len(secret)<32 or not CHECKPOINT:raise MediaError('RUNTIME_UNAVAILABLE','Pinned native runtime is not configured')
 if not isinstance(ident,str) or not re.fullmatch(r'[a-zA-Z0-9_:.\-]{1,160}',ident):raise MediaError('INVALID_INPUT','A bounded immutable request ID is required')
 if cancelled():raise InterruptedError('Cancelled before native media dispatch')
 def request(client,method,path,body=None):
  with client.stream(method,path,json=body) as response:
   data=bytearray()
   for chunk in response.iter_bytes():
    data.extend(chunk)
    if len(data)>maximum*4//3+65536:raise MediaError('RESPONSE_LIMIT','Private media response exceeds its transfer cap')
   try:value=json.loads(data)
   except ValueError:raise MediaError('MALFORMED_RESPONSE','Private media response is not JSON')
   if not isinstance(value,dict):raise MediaError('MALFORMED_RESPONSE','Private media response is not an object')
   return response.status_code,value
 with httpx.Client(base_url=endpoint,headers={'Authorization':'Bearer '+secret,'X-Workspace-ID':workspace_id},timeout=httpx.Timeout(2,connect=1),trust_env=False,follow_redirects=False,transport=_transport) as client:
  code,health=request(client,'GET','/healthz')
  if code!=200 or health.get('ready') is not True:raise MediaError('RUNTIME_UNAVAILABLE','Native media worker is unavailable')
  pins={'model_id':model_id or MODEL,'release_id':release_id or RELEASE,'checkpoint_digest':checkpoint_digest or CHECKPOINT,'runtime_image_digest':runtime_image_digest or health.get('runtime_image_digest')}
  if any(health.get(k)!=v for k,v in pins.items()) or not re.fullmatch(r'sha256:[0-9a-f]{64}',str(pins['runtime_image_digest'])):raise MediaError('RELEASE_MISMATCH','Accepted native media pins do not match this worker')
  body={'schema_version':'1.0.0','request_id':ident,'workspace_id':workspace_id,'job_id':job_id,'capability_id':capability,**pins,'prompt':prompt,'parameters':p,'lyrics':lyrics,'style':style};state=None
  try:
   code,state=request(client,'POST','/v1/media/generate',body)
   if code not in {200,202}:raise MediaError('DISPATCH_REJECTED','Private media rejected the immutable request')
  except httpx.TransportError:pass
  deadline=time.monotonic()+deadline_seconds
  while True:
   if cancelled():
    try:request(client,'POST','/v1/media/'+ident+'/cancel')
    except httpx.HTTPError:pass
    raise InterruptedError('Native media cancelled')
   if isinstance(state,dict) and state.get('state') in {'completed','failed','cancelled'}:break
   if time.monotonic()>deadline:raise MediaError('ATTEMPT_UNKNOWN','Native attempt remains unknown; do not redispatch')
   time.sleep(.1)
   try:
    code,state=request(client,'GET','/v1/media/'+ident)
    if code==404:raise MediaError('ATTEMPT_UNKNOWN','No durable receipt after uncertain dispatch; do not retry')
    if code!=200:raise MediaError('STATUS_FAILED','Private media status is unavailable')
   except httpx.TransportError:continue
  if state['state']=='cancelled':raise InterruptedError('Native media cancelled')
  if state['state']!='completed':raise MediaError('GENERATION_FAILED','Native media did not return a validated artifact')
  metadata=state.get('metadata');encoded=state.get(payload_key)
  if not isinstance(metadata,dict) or any(metadata.get(k)!=v for k,v in pins.items()):raise MediaError('MANIFEST_MISMATCH','Native output provenance differs from the accepted pins')
  if not isinstance(encoded,str) or len(encoded)>maximum*4//3+8:raise MediaError('RESPONSE_LIMIT','Native media exceeds encoded output cap')
  try:data=base64.b64decode(encoded,validate=True)
  except ValueError:raise MediaError('MALFORMED_RESPONSE','Native output is not valid base64')
  if len(data)>maximum or metadata.get('size_bytes')!=len(data) or metadata.get('sha256')!=hashlib.sha256(data).hexdigest() or metadata.get('mime_type')!=mime:raise MediaError('MANIFEST_MISMATCH','Native output MIME, size or checksum differs')
  path=Path(output_path);path.parent.mkdir(parents=True,exist_ok=True);quarantine=path.with_suffix(path.suffix+'.quarantine')
  try:
   quarantine.write_bytes(data)
   if profile=='music':validate_music(data,duration_seconds=p['duration_seconds'],expected=metadata)
   elif profile=='effects':
    from .validation import validate_wav
    validate_wav(data,duration_seconds=p['duration_seconds'],expected=metadata)
   else:_video_check(quarantine,metadata,cancelled)
   if cancelled():raise InterruptedError('Native media cancelled before publication')
   os.replace(quarantine,path)
  finally:quarantine.unlink(missing_ok=True)
  return metadata

def generate_song(prompt,parameters,output_path,**kwargs):return _generate('music',prompt,parameters,output_path,**kwargs)
def generate_video(prompt,parameters,output_path,**kwargs):return _generate('video',prompt,parameters,output_path,**kwargs)

def generate_effects(prompt,parameters,output_path,**kwargs):return _generate('effects',prompt,parameters,output_path,**kwargs)
