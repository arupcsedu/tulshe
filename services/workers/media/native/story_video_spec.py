"""Closed native prompt-video profiles with optional immutable sources.

These new releases do not rewrite the historical five-second conditioning
closures. Runtime metadata, preparation, admission and publication share these
exact identities; engineering eligibility is separate from model quality.
"""
from __future__ import annotations
import hashlib,json,math,os,re,stat
from pathlib import Path
import httpx
from . import conditioned_ltx_profile as ltx
from .validation import MediaError

ROUTE='native-story-video'
RUNTIME_KEY='TULSHE_STORY_VIDEO_RUNTIME_FILE'
MAX_EXECUTION_SECONDS=10800
MAX_BYTES=20*1024*1024
MAX_SOURCE_BYTES=20*1024*1024
FPS=24
PRICE_CREDITS=225
PROFILES={
 'video-ltx25':{'target':'ltx25-story','engine':'ltx','name':'LTX2.5','controller_key':'story-ltx','profile_id':'ltx25-story-v1',
  'flag':'TULSHE_STORY_LTX_ENABLED','port':18122,'width':768,'height':512,'steps':30,
  'model_id':ltx.MODEL_ID,'revision':ltx.UPSTREAM_REVISION,'native_source_revision':ltx.NATIVE_SOURCE_REVISION,
  'release_id':'ltx25-prompt-30s-49b093a3-v1','license':'ltx-2.x-community-license-agreement'},
 'video-wan22':{'target':'wan22-ti2v','engine':'wan','name':'Wan2.2','controller_key':'story-wan','profile_id':'wan22-ti2v-story-v1',
  'flag':'TULSHE_STORY_WAN_ENABLED','port':18121,'width':1280,'height':704,'steps':50,
  'model_id':'Wan-AI/Wan2.2-TI2V-5B','revision':'921dbaf3f1674a56f47e83fb80a34bac8a8f203e',
  'native_source_revision':'1ea34ff48f87168174e12956e200b1d908b1c5ff',
  'release_id':'wan22-ti2v-prompt-30s-921dbaf3-v1','license':'Apache-2.0'},
}

def packed(value):return json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False).encode()
def digest(value):return hashlib.sha256(packed(value)).hexdigest()

def manifest(capability_id):
 p=PROFILES[capability_id]
 if p['engine']=='ltx':return ltx.snapshot_manifest()
 value=json.loads(Path(__file__).with_name('story_wan_manifest.json').read_text())
 files=value.get('files')
 if (value.get('model_id')!=p['model_id']or value.get('upstream_revision')!=p['revision']or not isinstance(files,list)or
     not files or files!=sorted(files,key=lambda x:x['path'])or value.get('checkpoint_digest')!=digest(files)):
  raise MediaError('CHECKPOINT_MISMATCH','The exact public WAN snapshot manifest is unavailable')
 for row in files:
  if set(row)!={'path','size_bytes','sha256'}or not isinstance(row['path'],str)or Path(row['path']).is_absolute()or '..'in Path(row['path']).parts or type(row['size_bytes'])is not int or row['size_bytes']<=0 or not re.fullmatch('[a-f0-9]{64}',str(row['sha256'])):
   raise MediaError('CHECKPOINT_MISMATCH','The public WAN component identities are invalid')
 return value

def profile(capability_id):
 if capability_id not in PROFILES:raise MediaError('UNSUPPORTED_PROFILE','Choose an exact native video profile')
 return {**PROFILES[capability_id],'capability_id':capability_id,'checkpoint_digest':manifest(capability_id)['checkpoint_digest'],
         'physical_device':4,'resource_pool_id':'gpu-media','frame_rate':FPS,'max_execution_seconds':MAX_EXECUTION_SECONDS}

def launch_profile(capability_id):
 p=profile(capability_id)
 if p['engine']=='ltx':components=dict(ltx.COMPONENT_FILES)
 else:
  from .story_wan import COMPONENT_FILES
  components=dict(COMPONENT_FILES)
 return {'capability_id':capability_id,'target':p['target'],'model_path':'/models',
  'source_path':'/opt/ltx-src'if p['engine']=='ltx'else'/opt/wan-src','python_path':'/opt/ltx/bin/python'if p['engine']=='ltx'else'/opt/wan/bin/python',
  'checkpoint_digest':p['checkpoint_digest'],'component_files':components,'max_execution_seconds':MAX_EXECUTION_SECONDS,
  'enabled':True,'license_approved':True,'execution_approved':True}

def source_digest():
 root=Path(__file__).parent
 names=('story_video_spec.py','story_video_runtime.py','story_video_client.py','story_video_server.py',
        'story_ltx_binding.py','story_ltx_worker.py','story_wan.py','story_wan_worker.py','story_wan_manifest.json',
        'conditioned_ltx_profile.py','conditioned_ltx.py','conditioned_ltx_worker.py','conditioned_ltx_server.py',
        'conditioned_server.py','conditioned_protocol.py','conditioned.py',
        'conditioned_native_runtime.py','validation.py')
 from .conditioned_protocol import adapter_digest
 from .conditioned_ltx_runtime import source_digest as ltx_helpers_digest
 return digest({**{name:hashlib.sha256((root/name).read_bytes()).hexdigest()for name in names},
  'common_conditioned':adapter_digest(),'old_ltx_helpers':ltx_helpers_digest(),
  'gpu_device.py':hashlib.sha256((root.parents[1]/'gpu_device.py').read_bytes()).hexdigest(),
  'gpu_policy.py':hashlib.sha256((root.parents[1]/'gpu_policy.py').read_bytes()).hexdigest()})

def settings(capability_id,prompt,values):
 p=PROFILES.get(capability_id)
 if not p:raise MediaError('UNSUPPORTED_PROFILE','Choose an exact native video profile')
 if not isinstance(prompt,str)or not prompt.strip()or '\0'in prompt or len(prompt)>2000:
  raise MediaError('INVALID_INPUT','Enter a nonempty scene prompt within 2000 characters')
 try:prompt.encode('utf-8',errors='strict')
 except UnicodeError:raise MediaError('INVALID_INPUT','Use a valid UTF-8 scene prompt')from None
 if type(values)is not dict or set(values)-{'width','height','duration_seconds','num_inference_steps','seed'}:
  raise MediaError('UNSUPPORTED_OPTION','Choose only the displayed video controls')
 fixed={'width':p['width'],'height':p['height'],'num_inference_steps':p['steps']}
 if any(k in values and(type(values[k])is not int or values[k]!=v)for k,v in fixed.items()):
  raise MediaError('UNSUPPORTED_OPTION','Native geometry and inference steps are fixed for this release')
 duration=values.get('duration_seconds',5);seed=values.get('seed',42)
 if type(duration)is not int or not 1<=duration<=30 or type(seed)is not int or not 0<=seed<=2147483647:
  raise MediaError('INVALID_LIMIT','Choose an integer duration from 1 to 30 seconds and a valid seed')
 return {**fixed,'duration_seconds':duration,'seed':seed}

def scene_plan(prompt,parameters):
 """Source-bound shot structure; no invented scene facts or private reasoning.

 Explicit scene/shot lines are distributed across the timeline in source order.
 An unstructured scene is retained verbatim. WAN consumes these real shot
 prompts; LTX uses its native temporal carry and retains the original prompt.
 """
 duration=parameters['duration_seconds'];count=math.ceil(duration/5)
 pattern=re.compile(r'^\s*(?:scene|shot)\s*\d*\s*:\s*(.+)$',re.IGNORECASE)
 scenes=[match.group(1).strip()for line in prompt.splitlines()if(match:=pattern.match(line))]
 context='\n'.join(line for line in prompt.splitlines()if not pattern.match(line)).strip()
 shots=[];start=0
 for index in range(count):
  seconds=min(5,duration-start)
  if len(scenes)>count:
   # Retain every adjacent source scene when several share one native shot.
   assigned=scenes[index*len(scenes)//count:(index+1)*len(scenes)//count]
  else:assigned=[scenes[min(index*len(scenes)//count,len(scenes)-1)]]if scenes else[]
  shot_prompt='\n'.join(part for part in(context,*assigned)if part)if scenes else prompt
  shots.append({'index':index,'start_ms':start*1000,'duration_seconds':seconds,'prompt':shot_prompt,'seed':(parameters['seed']+index)%2147483648})
  start+=seconds
 return {'schema_version':'video-scene-plan-v1','method':'source-bound-shot-plan-v1','source_prompt_sha256':hashlib.sha256(prompt.encode()).hexdigest(),
         'duration_seconds':duration,'shots':shots,'model_calls':0,'source_scenes':len(scenes),'invented_scene_details':False}

def private_bytes(path,maximum=262144):
 path=Path(path);fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
 with os.fdopen(fd,'rb')as f:
  before=os.fstat(f.fileno())
  if path.resolve()!=path or not stat.S_ISREG(before.st_mode)or before.st_uid!=os.getuid()or before.st_nlink!=1 or stat.S_IMODE(before.st_mode)&0o077 or not 0<before.st_size<=maximum:raise ValueError('private_story_authority_required')
  raw=f.read(maximum+1);after=os.fstat(f.fileno());linked=path.lstat()
  seal=lambda x:(x.st_dev,x.st_ino,x.st_size,x.st_mtime_ns,x.st_ctime_ns)
  if seal(before)!=seal(after)or seal(after)!=seal(linked)or len(raw)!=before.st_size:raise ValueError('story_authority_changed')
 return raw

def runtime_target(capability_id,image_id,token_file,*,enabled=False):
 p=profile(capability_id)
 return {k:p[k]for k in('target','capability_id','model_id','release_id','checkpoint_digest','physical_device','resource_pool_id','max_execution_seconds','width','height','frame_rate','native_source_revision')}|{
  'upstream_revision':p['revision'],'adapter_digest':source_digest(),'base_url':'http://127.0.0.1:'+str(p['port']),
  'enabled':enabled,'runtime_image_digest':image_id,'token_file':str(token_file)}

def configuration(capability_id,*,runtime_file=None):
 try:
  p=profile(capability_id)
  from services.workers.gpu_policy import profile_name
  if profile_name()!='two-a100'or os.getenv(p['flag'])!='1':raise ValueError('story_disabled')
  value=json.loads(private_bytes(runtime_file or os.environ[RUNTIME_KEY]));cfg=value['targets'][p['target']]
  if value.get('schema_version')!='1.0.0'or type(cfg)is not dict or cfg.get('enabled')is not True:raise ValueError('story_disabled')
  expected={k:p[k]for k in('target','capability_id','model_id','release_id','checkpoint_digest','physical_device','resource_pool_id','max_execution_seconds','width','height','frame_rate','native_source_revision')}
  expected.update(upstream_revision=p['revision'],adapter_digest=source_digest(),base_url='http://127.0.0.1:'+str(p['port']))
  if set(cfg)!=set(expected)|{'enabled','runtime_image_digest','token_file'}or any(type(cfg.get(k))is not type(v)or cfg[k]!=v for k,v in expected.items())or not re.fullmatch('sha256:[a-f0-9]{64}',str(cfg.get('runtime_image_digest'))):raise ValueError('story_runtime_pins_changed')
  secret=private_bytes(cfg['token_file'],4096).decode('ascii').strip()
  if not 32<=len(secret)<=4096 or any(not 33<=ord(c)<=126 for c in secret):raise ValueError('story_identity_invalid')
  return cfg,secret
 except (OSError,ValueError,KeyError,TypeError):raise MediaError('RUNTIME_UNAVAILABLE','The exact native video worker is not configured and enabled')from None

def health_fields(capability_id,image_id):
 p=profile(capability_id)
 return {k:p[k]for k in('target','capability_id','model_id','release_id','checkpoint_digest','physical_device','resource_pool_id','max_execution_seconds','width','height','frame_rate','native_source_revision')}|{
  'ready':True,'upstream_revision':p['revision'],'adapter_digest':source_digest(),'runtime_image_digest':image_id,
  'min_duration_seconds':1,'max_duration_seconds':30,'qualified':False,'synthetic':False,
  'environment_profile':'gpu-staging','model_loaded':False,'source_policy':'optional-image-and-audio; prompt-only supported'}

def health_matches(value,capability_id,cfg):
 if type(value)is not dict:return False
 expected=health_fields(capability_id,cfg['runtime_image_digest'])
 return all(type(value.get(k))is type(v)and value[k]==v for k,v in expected.items())

def status(capability_id,*,runtime_file=None):
 try:
  cfg,secret=configuration(capability_id,runtime_file=runtime_file)
  with httpx.Client(timeout=.5,trust_env=False,follow_redirects=False)as c:r=c.get(cfg['base_url']+'/healthz',headers={'Authorization':'Bearer '+secret})
  health=r.json()
  return health if r.status_code==200 and health_matches(health,capability_id,cfg)else{}
 except (MediaError,OSError,httpx.HTTPError,ValueError,KeyError,TypeError):return{}

def capabilities(plan,retention_days,*,health=None,include_disabled=False):
 result=[]
 for ident,declared in PROFILES.items():
  if not include_disabled and os.getenv(declared['flag'])!='1':continue
  try:p=profile(ident)
  except (MediaError,OSError,ValueError):continue
  try:cfg,_=configuration(ident)
  except MediaError:cfg={}
  live=status(ident)if health is None else health.get(ident,{})
  ready=bool(cfg and health_matches(live,ident,cfg));entitled=plan in{'creator','pro','team','enterprise'}
  params={'duration_seconds':{'type':'integer','title':'Video duration (seconds)','enum':list(range(1,31)),'default':5},
   'width':{'type':'integer','enum':[p['width']],'default':p['width']},'height':{'type':'integer','enum':[p['height']],'default':p['height']},
   'num_inference_steps':{'type':'integer','enum':[p['steps']],'default':p['steps']},'seed':{'type':'integer','minimum':0,'maximum':2147483647,'default':42}}
  limitation=('LTX carries motion and audio across the video. A selected WAV guides generation; otherwise the prompt guides both video and audio. An optional image guides its appearance.'if p['engine']=='ltx'else
   'Wan generates each scene from text or an optional image. Longer videos join newly generated shots using the preceding final frame for continuity. Optional master audio is added to the final video and does not guide Wan generation. Without a master, the video has no audio track.')
  result.append({'id':ident,'name':p['name'],'label':p['name'],'mode':'video','route':ROUTE,'model_id':p['model_id'],'release_id':p['release_id'],
   'readiness':'dev_ready'if ready else'blocked','available':ready and entitled,'qualified':False,'auto_eligible':True,'environment_profile':'gpu-staging',
   'unavailable_reason':None if ready and entitled else'A paid plan is required.'if ready else'The native model will load automatically when you create.',
   'unavailable_code':None if ready and entitled else'entitlement_required'if ready else'route_unavailable','price_credits':PRICE_CREDITS,
   'price_scope':'Flat 225 engineering test credits for a video of 1–30 seconds; production price and costs unqualified.','parameters':params,
   'limits':{'max_input_characters':2000,'min_duration_seconds':1,'max_duration_seconds':30,'max_output_bytes':MAX_BYTES,'width':p['width'],'height':p['height'],'frame_rate':FPS,
     'max_execution_seconds':MAX_EXECUTION_SECONDS,'max_reference_image_pixels':2048**2,'master_audio_mime_types':['audio/wav'],'master_max_duration_seconds':120,
     'master_sample_rates':[24000,44100,48000],'master_channels':[1,2],'master_sample_width_bytes':2,'master_max_offset_ms':120000,'master_clip_duration_parameter':'duration_seconds'},
   'inputs':['text','reference_image','master_audio'],'outputs':['video','audio'],'output_mime_types':['video/mp4'],'supports_reference_images':True,'supports_reference_audio':True,
   'conditioning':{'target':p['target'],'reference_image':'optional','master_audio':'optional','performer_consent_required':False,'model_conditions_on_audio':p['engine']=='ltx'},
   'conditioning_adapter_digest':cfg.get('adapter_digest'),'adapter_digest':cfg.get('adapter_digest'),'checkpoint_digest':p['checkpoint_digest'],'checkpoint_revision':p['revision'],
   'upstream_revision':p['revision'],'runtime_image_digest':cfg.get('runtime_image_digest'),'runtime_version':'Pinned offline native video pipeline; source-bound release',
   'resource_pool_id':'gpu-media','license':p['license'],'languages':['en'],'external':False,'provider':None,'paid_only':True,'retention_days':retention_days,
   'limitation':limitation+' Visual quality, semantic fidelity, lip-sync and production performance remain unqualified.',
   'data_handling_terms':'Prompt-only input is sufficient. Only selected immutable sources are staged locally. Private input/output payloads are purged after canonical publication or cancellation.',
   'cancel_terms':'Cancellation requests a stop at the native boundary; an unusable or incomplete result releases the hold.',
   'partial_terms':'Only a completely validated video at the accepted duration is published; no partial unchecked video or automatic inference retry.'})
 return result
