"""Pinned native Diffusers Kandinsky6 distilled SD audiovisual route.

The selected Diffusers API has no native audio-conditioning input. Master-audio
conditioning and lip-sync remain disabled; muxing audio is not presented as
model conditioning. Text-only AV is the initial measured profile.
"""
import hashlib,threading,time
from pathlib import Path
from .pins import verify_snapshot,gpu_serial
from .validation import MediaError
MODEL='kandinskylab/Kandinsky-6.0-Lite-distill-5s-Diffusers'
REVISION='4c487e8b4aeeb9059e5a77905aa2ddb59ec28f81'
RELEASE='kandinsky6-lite-distill-4c487e8b-d043-offload-v2'
CHECKPOINT='621637cdcb802269d61656707c06d5f7411dce73ee31fb3fbfb48daf165fc560'
def settings(prompt,p=None):
 if not isinstance(prompt,str) or not prompt.strip() or len(prompt)>2000:raise MediaError('INVALID_INPUT','A bounded audiovisual prompt is required')
 p=p or {}
 if not isinstance(p,dict) or set(p)-{'width','height','duration_seconds','num_inference_steps','seed'}:raise MediaError('UNSUPPORTED_OPTION','Only the declared fixed SD audiovisual preset is supported')
 for key,value in [('width',864),('height',480),('duration_seconds',5),('num_inference_steps',10)]:
  actual=p.get(key,value)
  if type(actual) is not int or actual!=value:raise MediaError('UNSUPPORTED_PRESET','This exact checkpoint uses864×480,121frames and10steps')
 seed=p.get('seed',42)
 if type(seed) is not int or not 0<=seed<=2147483647:raise MediaError('INVALID_LIMIT','A bounded integer seed is required')
 return {'width':864,'height':480,'duration_seconds':5,'num_inference_steps':10,'seed':seed}

def validate_video(path,*,expected=None):
 import av,numpy as np
 path=Path(path)
 if not path.is_file() or not 1024<=path.stat().st_size<=20*1024*1024:raise MediaError('INVALID_VIDEO','Video size exceeds its admitted bound')
 with av.open(str(path),'r') as container:
  if len(container.streams)!=2 or len(container.streams.video)!=1 or len(container.streams.audio)!=1:raise MediaError('INVALID_VIDEO','Exactly one video and one generated audio track are required')
  v=container.streams.video[0];a=container.streams.audio[0]
  if (v.width,v.height)!=(864,480) or v.codec_context.name!='h264' or a.codec_context.name!='aac':raise MediaError('INVALID_VIDEO','Video geometry or codec mismatch')
  video_duration=float(v.duration*v.time_base) if v.duration else 0;audio_duration=float(a.duration*a.time_base) if a.duration else 0;audio_rate=a.codec_context.sample_rate;audio_channels=a.codec_context.channels
  if not 5<=video_duration<=5.1 or not 4.9<=audio_duration<=5.1 or abs(video_duration-audio_duration)>.1:raise MediaError('AV_SYNC','Generated audio/video exceed the declared5.1second container cap or drift bound')
  previous=None;frames=0
  for frame in container.decode(video=0):
   if (frame.width,frame.height)!=(864,480) or frame.pts is None or previous is not None and frame.pts<=previous:raise MediaError('INVALID_VIDEO','Decoded video chronology/dimensions are invalid')
   previous=frame.pts;frames+=1
  if frames!=121:raise MediaError('INVALID_VIDEO','Full decode did not produce121frames')
 with av.open(str(path),'r') as container:
  samples=0;energy=0
  for frame in container.decode(audio=0):
   audio=frame.to_ndarray()
   if not np.isfinite(audio).all():raise MediaError('INVALID_AUDIO','Decoded generated audio is nonfinite')
   samples+=audio.size;energy+=float(np.square(audio.astype(np.float64)).sum())
  if samples<1000 or energy/max(samples,1)<1e-10:raise MediaError('EMPTY_AUDIO','Generated audiovisual output has no usable audio')
 meta={'mime_type':'video/mp4','codec':'h264+aac','width':864,'height':480,'frame_rate':24.0,'duration_ms':round(video_duration*1000),'audio_present':True,'sample_rate':audio_rate,'channels':audio_channels,'size_bytes':path.stat().st_size,'sha256':hashlib.sha256(path.read_bytes()).hexdigest(),'av_drift_ms':round(abs(video_duration-audio_duration)*1000),'frame_count':frames}
 if expected and any(k in expected and expected[k]!=v for k,v in meta.items()):raise MediaError('MANIFEST_MISMATCH','Audiovisual bytes differ from declared manifest')
 return meta
class NativeVideoGenerator:
 capability_id='video-kandinsky6-lite';suffix='.mp4'
 def __init__(self,model_path,runtime_digest):
  import torch
  from diffusers import Kandinsky6TI2VAPipeline
  if CHECKPOINT is None:raise MediaError('UNPINNED_CHECKPOINT','Exact staged video manifest must be frozen before activation')
  self.manifest=verify_snapshot(model_path,MODEL,REVISION,CHECKPOINT);self.runtime_digest=runtime_digest;self.lock=threading.Lock();start=time.monotonic()
  self.pipe=Kandinsky6TI2VAPipeline.from_pretrained(model_path,torch_dtype=torch.bfloat16,local_files_only=True)
  self.pipe.enable_model_cpu_offload()
  self.load_seconds=time.monotonic()-start
 @staticmethod
 def validate(body):
  if body.get('lyrics') or body.get('style'):raise MediaError('UNSUPPORTED_OPTION','This audiovisual profile accepts only a text prompt')
  return settings(body.get('prompt'),body.get('parameters'))
 def health(self):
  import importlib.metadata as m
  return {'ready':True,'capability_id':self.capability_id,'model_id':MODEL,'release_id':RELEASE,'upstream_revision':REVISION,'checkpoint_digest':self.manifest['checkpoint_digest'],'runtime_image_digest':self.runtime_digest,'load_seconds':self.load_seconds,'runtime_versions':{n:m.version(n) for n in ['torch','transformers','diffusers','av']},'conditioning':['text'],'memory_profile':'model-cpu-offload','audio_to_video':False,'qualified':False}
 def generate_job(self,body,path,*,cancelled):
  import torch
  from diffusers.utils import encode_video
  p=self.validate(body)
  with self.lock,gpu_serial(cancelled):
   if cancelled():raise InterruptedError('Audiovisual generation cancelled before dispatch')
   torch.cuda.reset_peak_memory_stats();start=time.monotonic()
   def step(pipe,index,timestep,callback_kwargs):
    if cancelled():raise InterruptedError('Audiovisual generation cancelled during denoising')
    return callback_kwargs
   output=self.pipe(prompt=body['prompt'],width=864,height=480,num_frames=121,frame_rate=24,num_inference_steps=10,guidance_scale=1.0,sample_audio=True,expand_prompts=False,generator=torch.Generator(device='cuda').manual_seed(p['seed']),callback_on_step_end=step)
   if cancelled():raise InterruptedError('Audiovisual generation cancelled before encoding')
   path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
   encode_video(output.frames[0],fps=24,output_path=str(path),audio=output.audio[0][None],audio_sample_rate=self.pipe.audio_sample_rate)
   if cancelled():path.unlink(missing_ok=True);raise InterruptedError('Audiovisual generation cancelled before publication')
   meta=validate_video(path);meta.update(schema_version='1.0.0',model_id=MODEL,release_id=RELEASE,upstream_revision=REVISION,checkpoint_digest=self.manifest['checkpoint_digest'],runtime_image_digest=self.runtime_digest,engine='diffusers-kandinsky6-native',environment_profile='gpu-staging',synthetic=False,qualified=False,license='Kandinsky6 MIT; component licenses retained in pinned snapshot',seed=p['seed'],num_inference_steps=10,completion_seconds=time.monotonic()-start,peak_allocated_bytes=torch.cuda.max_memory_allocated(),runtime_versions=self.health()['runtime_versions'])
   return meta
