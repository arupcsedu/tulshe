"""Native prompt-video execution under one physical4 lock and durable attempt."""
from __future__ import annotations
from datetime import datetime,timezone
import hashlib,json,os,re,subprocess,tempfile,time,wave
from pathlib import Path
from services.workers.gpu_device import serial,fenced,synchronize_loaded_cuda
from . import story_video_spec as spec
from .conditioned_protocol import ID,decode_asset
from .conditioned_native_runtime import configure_cpu_threads
from .validation import MediaError

def file_sha(path):
 with Path(path).open('rb')as stream:return hashlib.file_digest(stream,'sha256').hexdigest()

def placement():
 if os.getenv('TULSHE_PRIVATE_LTX_PHYSICAL_DEVICE')is not None:
  from .story_ltx_binding import placement_environment
  return placement_environment()
 expected={'TULSHE_GPU_PROFILE':'two-a100','TULSHE_STORY_PHYSICAL_DEVICE':'4','CUDA_VISIBLE_DEVICES':'0',
  'TULSHE_STORY_RESOURCE_POOL_ID':'gpu-media','TULSHE_MEDIA_GPU_LOCK':'/shared/gpu4.lock','HF_HUB_OFFLINE':'1','TRANSFORMERS_OFFLINE':'1'}
 if os.getenv('NVIDIA_VISIBLE_DEVICES')not in{'4','void'}or any(os.getenv(k)!=v for k,v in expected.items()):
  raise MediaError('GPU_PROFILE_MISMATCH','Native video requires the exact physical A1004 namespace and shared lock')

def verify_snapshot(launch):
 p=spec.profile(launch['capability_id']);root=Path(launch['model_path']);source=Path(launch['source_path']);wanted=spec.manifest(p['capability_id'])
 if not root.is_absolute()or root.resolve()!=root or not source.is_absolute()or source.resolve()!=source:
  raise MediaError('CHECKPOINT_MISMATCH','Exact canonical offline model/source directories are required')
 try:
  if json.loads((root/'snapshot-manifest.json').read_text())!=wanted:raise ValueError()
  for row in wanted['files']:
   path=root/row['path']
   if path.resolve()!=path or not path.is_file()or path.stat().st_size!=row['size_bytes']or file_sha(path)!=row['sha256']:raise ValueError()
  revision=subprocess.check_output(['git','-C',str(source),'rev-parse','HEAD'],stderr=subprocess.DEVNULL,text=True).strip()
  dirty=subprocess.check_output(['git','-C',str(source),'status','--porcelain','--untracked-files=all'],stderr=subprocess.DEVNULL,text=True).strip()
  if revision!=p['native_source_revision']or dirty:raise ValueError()
 except (OSError,ValueError,KeyError,TypeError,subprocess.CalledProcessError):
  raise MediaError('CHECKPOINT_MISMATCH','Native video requires every exact component and the clean pinned source')from None

def validate_refs(refs,*,workspace_id,duration_seconds,master_offset_ms):
 if type(refs)is not dict or set(refs)-{'reference','master','master_offset_ms','duration_ms'}:
  raise MediaError('INVALID_INPUT','Only selected immutable image/audio sources are accepted')
 if refs.get('duration_ms')!=duration_seconds*1000 or type(refs.get('duration_ms'))is not int or refs.get('master_offset_ms')!=master_offset_ms:
  raise MediaError('SOURCE_MISMATCH','The accepted source excerpt duration or offset changed')
 if type(master_offset_ms)is not int or not 0<=master_offset_ms<=120000 or 'master'not in refs and master_offset_ms:
  raise MediaError('INVALID_LIMIT','An in-bounds audio offset requires a selected master')
 for role in('reference','master'):
  if role not in refs:continue
  ref=refs[role]
  if (type(ref)is not dict or set(ref)-{'asset_id','workspace_id','project_id','sha256','mime_type','size_bytes','expires_at','width','height'}or
      any(not isinstance(ref.get(k),str)or not ID.fullmatch(ref[k])for k in('asset_id','workspace_id','project_id'))or
      ref['workspace_id']!=workspace_id or not re.fullmatch('[a-f0-9]{64}',str(ref.get('sha256')))or
      type(ref.get('size_bytes'))is not int or not 1<=ref['size_bytes']<=spec.MAX_SOURCE_BYTES or
      ref.get('mime_type')not in({'image/png','image/jpeg'}if role=='reference'else{'audio/wav'})):
   raise MediaError('ASSET_SCOPE','The selected source differs from its accepted scope/hash/type')
  try:valid=datetime.fromisoformat(ref['expires_at'].replace('Z','+00:00'))>datetime.now(timezone.utc)
  except (ValueError,KeyError,TypeError):valid=False
  if not valid:raise MediaError('ASSET_EXPIRED','An accepted video source expired')

def validate_local_source(path,role,duration,offset):
 if role=='reference':
  from PIL import Image
  try:
   with Image.open(path)as image:
    if image.format not in{'PNG','JPEG'}or getattr(image,'n_frames',1)!=1 or not 32<=image.width<=2048 or not 32<=image.height<=2048 or image.width*image.height>2048**2:raise ValueError()
    image.load()
  except (OSError,ValueError):raise MediaError('IMAGE_BOUNDS','Use one complete bounded PNG or JPEG reference')from None
 else:
  try:
   with wave.open(str(path),'rb')as audio:
    rate=audio.getframerate();channels=audio.getnchannels();width=audio.getsampwidth();frames=audio.getnframes()
    if rate not in{24000,44100,48000}or channels not in{1,2}or width!=2 or audio.getcomptype()!='NONE'or frames>rate*120 or offset*rate//1000+duration*rate>frames:raise ValueError()
    if len(audio.readframes(frames))!=frames*channels*width:raise ValueError()
  except (wave.Error,EOFError,ValueError):raise MediaError('AUDIO_BOUNDS','Use a complete PCM16 WAV containing the full selected excerpt')from None

def validate_output(path,capability_id,parameters,*,has_master=False):
 from services.asset_processing.client import probe,SandboxError
 p=spec.profile(capability_id);geometry=spec.geometry(capability_id,parameters);duration=parameters['duration_seconds'];frames=duration*spec.FPS;path=Path(path)
 if not path.is_file()or path.is_symlink()or not 1024<=path.stat().st_size<=spec.MAX_BYTES:raise MediaError('OUTPUT_CAP','The complete video exceeds its declared byte envelope')
 try:
  data=probe(path,count_frames=True,timeout=90,max_duration_seconds=duration+.08,max_width=geometry['width'],max_height=geometry['height'],max_tracks=2,max_frame_rate=spec.FPS,max_frames=frames)
  video=[s for s in data['streams']if s['codec_type']=='video'];audio=[s for s in data['streams']if s['codec_type']=='audio']
  want_audio=p['engine']=='ltx'or has_master
  if len(video)!=1 or len(audio)!=(1 if want_audio else 0)or len(data['streams'])!=1+len(audio)or data.get('_sandbox',{}).get('full_decode')is not True:raise ValueError()
  v=video[0];num,den=map(int,v['avg_frame_rate'].split('/'));actual=float(v.get('duration',data['format']['duration']))
  if v['codec_name']!='h264'or v['width']!=geometry['width']or v['height']!=geometry['height']or int(v['nb_read_frames'])!=frames or not den or abs(num/den-spec.FPS)>.001 or not duration-.02<=actual<=duration+.02:raise ValueError()
  if audio and(audio[0]['codec_name']!='aac'or abs(float(audio[0].get('duration',data['format']['duration']))-duration)>.08):raise ValueError()
 except (SandboxError,ValueError,KeyError,TypeError,ZeroDivisionError):raise MediaError('OUTPUT_DECODE','Complete isolated video/audio decoding did not match the accepted duration and geometry')from None
 return {'mime_type':'video/mp4','codec':'h264+aac'if audio else'h264','width':geometry['width'],'height':geometry['height'],'frame_rate':spec.FPS,
  'frame_count':frames,'duration_ms':duration*1000,'duration_limit_seconds':duration,'size_bytes':path.stat().st_size,'sha256':file_sha(path),
  'audio_present':bool(audio),'decode_sandbox':data['_sandbox']}

class StoryVideoGenerator:
 suffix='.mp4'
 max_output_bytes=spec.MAX_BYTES
 def __init__(self,launch,*,root,adapter=None):
  self.profile=dict(launch);self.capability_id=launch['capability_id'];self.p=spec.profile(self.capability_id);self.target=self.p['target'];self.root=Path(root)
  self.root.mkdir(parents=True,exist_ok=True,mode=0o700);self.root.chmod(0o700);placement();self.cpu_threads=configure_cpu_threads()
  if (launch.get('checkpoint_digest')!=self.p['checkpoint_digest']or launch.get('target')!=self.target or launch.get('max_execution_seconds')!=spec.MAX_EXECUTION_SECONDS or
      any(launch.get(k)is not True for k in('enabled','license_approved','execution_approved'))):raise MediaError('INVALID_PROFILE','Exact explicitly approved native video launch profile required')
  self.native_execution=adapter is None
  if adapter is None:
   if self.p['engine']=='ltx':
    from .story_ltx_binding import NativeLTXStoryBinding
    adapter=NativeLTXStoryBinding(launch,asset_root=self.root)
   else:
    from .story_wan import NativeWANStoryBinding
    adapter=NativeWANStoryBinding(launch,asset_root=self.root)
   with serial('/shared/gpu4.lock'):verify_snapshot(launch);adapter.load()
  self.adapter=adapter;self.ready_fields=spec.health_fields(self.capability_id,self.profile['runtime_image_digest'])
 def health(self):
  return {**self.ready_fields,
   'ready':not fenced('/shared/gpu4.lock')and not self.adapter.cleanup_failed,'cpu_threads':self.cpu_threads,
   'model_loading_policy':'Exact offline files verified; native pipeline instantiated per accepted job.'}
 def validate(self,body):
  fields={'schema_version','request_id','workspace_id','job_id','capability_id','target','model_id','release_id','checkpoint_digest','runtime_image_digest','adapter_digest','prompt','parameters','conditioning_refs','assets','master_offset_ms','scene_plan'}
  if type(body)is not dict or set(body)!=fields or body['schema_version']!='1.0.0'or any(not isinstance(body[k],str)or not ID.fullmatch(body[k])for k in('request_id','workspace_id','job_id')):
   raise MediaError('INVALID_INPUT','The exact scoped native video envelope is required')
  health=self.health()
  if any(body.get(k)!=health[k]for k in('capability_id','target','model_id','release_id','checkpoint_digest','runtime_image_digest','adapter_digest')):
   raise MediaError('RELEASE_MISMATCH','The accepted video identity or source image changed')
  spec.require_format(body['parameters'])
  parameters=spec.settings(self.capability_id,body['prompt'],body['parameters'])
  if body['parameters']!=parameters or body['scene_plan']!=spec.scene_plan(body['prompt'],parameters):raise MediaError('SOURCE_PLAN_MISMATCH','The native video plan or settings changed')
  validate_refs(body['conditioning_refs'],workspace_id=body['workspace_id'],duration_seconds=parameters['duration_seconds'],master_offset_ms=body['master_offset_ms'])
  if type(body['assets'])is not dict or set(body['assets'])!={role for role in('reference','master')if role in body['conditioning_refs']}:raise MediaError('ASSET_SCOPE','Only the accepted optional source bytes may be staged')
  return parameters
 def _drain(self):
  synchronize_loaded_cuda()
  if self.adapter.cleanup_failed:raise RuntimeError('NATIVE_STORY_DRAIN_FAILED')
 def generate_job(self,body,path,*,cancelled):
  parameters=self.validate(body);started=time.monotonic();refs=body['conditioning_refs']
  def interrupted():
   if cancelled():return True
   if time.monotonic()-started>spec.MAX_EXECUTION_SECONDS:raise MediaError('INFERENCE_TIMEOUT','Native video exceeded its accepted execution ceiling')
   self.validate(body);return False
  with tempfile.TemporaryDirectory(prefix='conditioned-input-',dir=self.root)as temporary:
   folder=Path(temporary);sources={}
   for role in('reference','master'):
    if role not in refs:continue
    ref=refs[role];local=folder/(role+('.wav'if role=='master'else'.png'if ref['mime_type']=='image/png'else'.jpg'))
    decode_asset(body['assets'][role],ref,local);validate_local_source(local,role,parameters['duration_seconds'],body['master_offset_ms']);sources[role]=local
   if interrupted():raise InterruptedError('Video cancelled before native dispatch')
   with serial('/shared/gpu4.lock',cancelled=interrupted,synchronize=self._drain):
    verify_snapshot(self.profile)
    metadata=self.adapter.generate(body['prompt'],parameters,path,reference_path=sources.get('reference'),master_path=sources.get('master'),master_offset_ms=body['master_offset_ms'],scene_plan=body['scene_plan'],cancelled=interrupted)
   if interrupted():raise InterruptedError('Video cancelled before complete validation')
   if any(file_sha(source)!=refs[role]['sha256']for role,source in sources.items()):raise MediaError('ASSET_INTEGRITY','An original video source changed during inference')
   checked=validate_output(path,self.capability_id,parameters,has_master='master'in sources)
   return {**metadata,**checked,'schema_version':'1.0.0','target':self.target,'capability_id':self.capability_id,'model_id':self.p['model_id'],'release_id':self.p['release_id'],
    'checkpoint_digest':self.p['checkpoint_digest'],'upstream_revision':self.p['revision'],'native_source_revision':self.p['native_source_revision'],
    'runtime_image_digest':self.profile['runtime_image_digest'],'adapter_digest':spec.source_digest(),'resource_pool_id':'gpu-media','physical_device':4,
    'qualified':False,'synthetic':False,'environment_profile':'gpu-staging','native_execution_verified':self.native_execution,'native_process_drained':not self.adapter.cleanup_failed,
    'source_assets':[{'role':role,**{key:refs[role][key]for key in('asset_id','workspace_id','mime_type','sha256','size_bytes')}}for role in('reference','master')if role in sources],
    'conditioning_refs':refs,'original_sources_unchanged':True,'master_source_unchanged':True if'master'in sources else None,
    'master_source_sha256':refs.get('master',{}).get('sha256'),'master_asset_id':refs.get('master',{}).get('asset_id'),
    'reference_asset_id':refs.get('reference',{}).get('asset_id'),'reference_source_sha256':refs.get('reference',{}).get('sha256'),
    'reference_source_unchanged':True if'reference'in sources else None,
    'master_offset_ms':body['master_offset_ms'],'scene_plan_sha256':spec.digest(body['scene_plan']),'scene_plan_method':body['scene_plan']['method'],
    **({**spec.geometry(self.capability_id,parameters),'output_geometry_policy':'native-64-grid-center-crop-no-rescale'}if'resolution'in parameters else{}),
    'num_inference_steps':parameters['num_inference_steps'],'seed':parameters['seed'],'completion_seconds':time.monotonic()-started,
    'license':self.p['license'],'input_training_included':False}
