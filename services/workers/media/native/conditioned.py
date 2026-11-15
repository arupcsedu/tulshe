"""Native conditioned-video bindings, disabled until exact runtime/access qualification.

Commands use documented upstream entry points, not an unconditioned model plus
an audio mux presented as conditioning. No target is added to application Auto.
"""
from __future__ import annotations
import hashlib,json,os,re,shutil,signal,subprocess,tempfile,time,wave
from dataclasses import dataclass,field
from pathlib import Path
from .pins import verify_snapshot
from .validation import MediaError
TARGETS={
 'ltx25-audio':{'model_id':'Lightricks/LTX-2.5','revision':'49b093a39c19169a8a81721dcc541e07e945232f','source_revision':'f0f2f8607189c78a72420b2b63cb1975b5eca179','source':'https://github.com/Lightricks/LTX-2','license':'ltx-2.x-community-license-agreement','width':768,'height':512,'fps':24,'frames':121,'needs_audio':True,'needs_image':False,'blocker':'Gated weights/custom license acceptance, complete component pins and native runtime/GPU qualification absent.'},
 'wan22-performer':{'model_id':'Wan-AI/Wan2.2-S2V-14B','revision':'dab4e9c55bbe4c8c4d03db1c2c98c7f0ac9c454b','source_revision':'1ea34ff48f87168174e12956e200b1d908b1c5ff','source':'https://github.com/Wan-Video/Wan2.2','license':'Apache-2.0','width':1024,'height':704,'fps':16,'frames':80,'needs_audio':True,'needs_image':True,'blocker':'Exact49.15GB snapshot/native runtime and consent-conditioned GPU/AV qualification absent.'},
 'kandinsky6-image':{'model_id':'kandinskylab/Kandinsky-6.0-Lite-distill-5s-Diffusers','revision':'4c487e8b4aeeb9059e5a77905aa2ddb59ec28f81','source_revision':None,'source':'https://github.com/huggingface/diffusers','license':'MIT','width':864,'height':480,'fps':24,'frames':121,'needs_audio':False,'needs_image':True,'blocker':'Exact existing checkpoint supports the image API; no conditioned GPU or quality qualification has been run.'},
 'kandinsky6-master-audio':{'model_id':'kandinskylab/Kandinsky-6.0-Lite-distill-5s-Diffusers','revision':'4c487e8b4aeeb9059e5a77905aa2ddb59ec28f81','source_revision':'73b892b730885e02ab58fbf7fc5cb10b78e1e3da','source':'https://github.com/kandinskylab/kandinsky-6','license':'MIT','width':864,'height':480,'fps':24,'frames':121,'needs_audio':True,'needs_image':False,'blocker':'Native audio-VAE-encoder activation, Python3.13+/SageAttention runtime and conditioned GPU qualification absent; Diffusers text-only profile is not a substitute.'},
}
SHA=re.compile(r'^[0-9a-f]{64}$')
def digest(path):
 result=hashlib.sha256()
 with Path(path).open('rb') as stream:
  for data in iter(lambda:stream.read(1024*1024),b''):result.update(data)
 return result.hexdigest()
@dataclass(frozen=True)
class LocalAsset:
 asset_id:str
 workspace_id:str
 path:Path
 mime_type:str
 sha256:str
@dataclass(frozen=True)
class ConditioningConsent:
 reference_asset_id:str
 subject_id:str
 accepted:bool
 purpose:str='performer-animation'
 evidence_id:str=''
@dataclass(frozen=True)
class ConditionedProfile:
 target:str
 model_path:Path
 source_path:Path
 checkpoint_digest:str
 runtime_image_digest:str
 enabled:bool=False
 license_approved:bool=False
 isolated_offline_runtime:bool=False
 gpu_profile_approved:bool=False
 component_files:dict[str,str]=field(default_factory=dict)
 python_path:str='/usr/bin/python3'

class NativeConditionedAdapter:
 def __init__(self,profile:ConditionedProfile,*,asset_root:Path,runner=None,kandinsky_factory=None):
  if profile.target not in TARGETS:raise MediaError('UNSUPPORTED_PROFILE','Unknown exact conditioned target')
  self.profile=profile;self.spec=TARGETS[profile.target];self.asset_root=Path(asset_root).resolve();self.runner=runner or run_private_command;self.kandinsky_factory=kandinsky_factory or load_kandinsky_pipeline
 def readiness(self):
  return {'available':False,'qualified':False,'environment_profile':'native-conditioning-blocked','target':self.profile.target,'model_id':self.spec['model_id'],'checkpoint_revision':self.spec['revision'],'source_revision':self.spec['source_revision'],'reason':self.spec['blocker']}
 def _gate(self):
  p=self.profile
  if not all(value is True for value in [p.enabled,p.license_approved,p.isolated_offline_runtime,p.gpu_profile_approved]):raise MediaError('CONDITIONING_DISABLED','Explicit access/license, isolated runtime and exact GPU profile approval are required')
  if not SHA.fullmatch(p.checkpoint_digest) or not re.fullmatch(r'sha256:[0-9a-f]{64}',p.runtime_image_digest):raise MediaError('UNPINNED_CHECKPOINT','Exact checkpoint/runtime image digests are required')
  if os.getenv('TULSHE_RUNTIME_IMAGE_DIGEST')!=p.runtime_image_digest or any(os.getenv(k)!='1' for k in ['HF_HUB_OFFLINE','TRANSFORMERS_OFFLINE']):raise MediaError('RUNTIME_MISMATCH','The exact offline container identity must be asserted before loading')
  if self.spec['revision'] is None:raise MediaError('UNPINNED_CHECKPOINT','The native audio-conditioning checkpoint has not been selected; no substitution is allowed')
  verify_snapshot(p.model_path,self.spec['model_id'],self.spec['revision'],p.checkpoint_digest)
  if self.spec['source_revision']:
   result=subprocess.run(['git','-C',str(p.source_path),'rev-parse','HEAD'],capture_output=True,text=True,timeout=5)
   dirty=subprocess.run(['git','-C',str(p.source_path),'status','--porcelain','--untracked-files=all'],capture_output=True,text=True,timeout=5)
   if result.returncode or result.stdout.strip()!=self.spec['source_revision'] or dirty.returncode or dirty.stdout.strip():raise MediaError('SOURCE_MISMATCH','The exact clean upstream native source checkout is required')
 def _asset(self,asset,workspace,mimes):
  if not isinstance(asset,LocalAsset) or asset.workspace_id!=workspace:raise MediaError('ASSET_SCOPE','Conditioning assets must belong to the admitted workspace')
  path=asset.path.resolve()
  if asset.path.is_symlink():raise MediaError('ASSET_POLICY','Symlink conditioning assets are forbidden')
  if not path.is_relative_to(self.asset_root) or not path.is_file() or path.is_symlink() or asset.mime_type not in mimes or not SHA.fullmatch(asset.sha256) or not 0<path.stat().st_size<=20*1024*1024:raise MediaError('ASSET_POLICY','A bounded local canonical conditioning asset is required')
  if digest(path)!=asset.sha256:raise MediaError('ASSET_INTEGRITY','Conditioning asset bytes changed after admission')
  return path
 def _image(self,asset,workspace,target):
  from services.asset_processing.client import validate_content,run_ffmpeg,SandboxError
  path=self._asset(asset,workspace,{'image/png','image/jpeg'})
  try:
   metadata=validate_content({'mime_type':asset.mime_type,'size_bytes':path.stat().st_size,'sha256':asset.sha256},path)
   if min(metadata['width'],metadata['height'])<32 or max(metadata['width'],metadata['height'])>2048 or metadata['width']*metadata['height']>2048**2:raise MediaError('IMAGE_BOUNDS','Conditioning image exceeds its admitted pixel bounds')
   run_ffmpeg(['-i',str(path),'-frames:v','1','-map_metadata','-1','-pix_fmt','rgb24','-threads','1',str(target)],inputs=[path],output=target,timeout=20,max_output_bytes=16*1024*1024)
  except SandboxError:raise MediaError('IMAGE_DECODE','Conditioning image failed isolated complete decode/normalization')
  return target
 def _excerpt(self,asset,workspace,target,offset_ms,duration_ms):
  path=self._asset(asset,workspace,{'audio/wav'})
  if type(offset_ms) is not int or offset_ms<0 or duration_ms!=5000:raise MediaError('AUDIO_BOUNDS','A five-second master excerpt and nonnegative integer offset are required')
  try:
   with wave.open(str(path),'rb') as audio:
    rate=audio.getframerate();channels=audio.getnchannels();width=audio.getsampwidth();frames=audio.getnframes()
    if rate not in {24000,44100,48000} or channels not in {1,2} or width!=2 or audio.getcomptype()!='NONE' or frames>rate*120:raise MediaError('AUDIO_BOUNDS','Master must be bounded PCM16 WAV with a declared supported rate')
    start=offset_ms*rate//1000;count=duration_ms*rate//1000
    if start+count>frames:raise MediaError('AUDIO_BOUNDS','Master excerpt exceeds available audio; no padding or replacement is allowed')
    # Full input decode verifies truncation before selecting the admitted excerpt.
    if len(audio.readframes(frames))!=frames*channels*width:raise MediaError('AUDIO_DECODE','Master audio is truncated')
    audio.setpos(start);pcm=audio.readframes(count)
   with wave.open(str(target),'wb') as output:output.setnchannels(channels);output.setsampwidth(width);output.setframerate(rate);output.writeframes(pcm)
  except (wave.Error,EOFError):raise MediaError('AUDIO_DECODE','Master audio is not a complete PCM WAV')
  return target
 def _component(self,key):
  relative=self.profile.component_files.get(key)
  if not isinstance(relative,str):raise MediaError('MISSING_COMPONENT','Every exact upstream component must be explicitly pinned')
  root=self.profile.model_path.resolve();path=(root/relative).resolve()
  if not path.is_relative_to(root) or not path.is_file():raise MediaError('MISSING_COMPONENT','Pinned model component is unavailable')
  manifest=json.loads((root/'snapshot-manifest.json').read_text())
  if relative not in {r['path'] for r in manifest['files']}:raise MediaError('MISSING_COMPONENT','Component is outside the verified snapshot file manifest')
  return str(path)
 def command(self,prompt,audio,image,output,seed):
  p=self.profile
  if p.target=='ltx25-audio':
   command=[p.python_path,'-m','ltx_pipelines.a2vid_two_stage']
   for key,flag in [('transformer','--transformer-path'),('text_encoder','--text-encoder-path'),('video_vae','--video-vae-path'),('audio_vae','--audio-vae-path'),('spatial_upsampler','--spatial-upsampler-path'),('distilled_lora','--distilled-lora')]:command.extend([flag,self._component(key)])
   return command+['--prompt',prompt,'--audio-path',str(audio),'--audio-start-time','0','--num-frames','121','--width','768','--height','512','--frame-rate','24','--num-inference-steps','30','--seed',str(seed),'--offload','cpu','--output-path',str(output)]
  if p.target=='wan22-performer':return [p.python_path,str(p.source_path/'generate.py'),'--task','s2v-14B','--size','1024*704','--ckpt_dir',str(p.model_path),'--offload_model','True','--convert_model_dtype','--prompt',prompt,'--image',str(image),'--audio',str(audio),'--infer_frames','80','--sample_steps','40','--base_seed',str(seed),'--save_file',str(output)]
  raise MediaError('UNSUPPORTED_PROFILE','This target uses the native Python pipeline rather than a CLI')
 def generate(self,prompt,output_path,*,workspace_id,job_id,master=None,reference=None,master_offset_ms=0,duration_ms=5000,seed=42,performer_consent=None,cancelled=lambda:False):
  if not isinstance(prompt,str) or not prompt.strip() or len(prompt)>2000 or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}',workspace_id) or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}',job_id):raise MediaError('INVALID_INPUT','A bounded prompt and scoped job/workspace identities are required')
  if type(seed) is not int or not 0<=seed<=2147483647 or type(duration_ms) is not int or duration_ms!=5000:raise MediaError('INVALID_LIMIT','Only the fixed five-second profile and integer seed are supported')
  if (master is not None)!=self.spec['needs_audio'] or (reference is not None)!=self.spec['needs_image']:raise MediaError('UNSUPPORTED_CONDITIONING','The exact target requires its declared image/audio inputs; incompatible conditioning is not ignored')
  if reference is not None and not isinstance(reference,LocalAsset):raise MediaError('ASSET_SCOPE','A typed scoped reference asset is required')
  if self.profile.target=='wan22-performer' and (not isinstance(performer_consent,ConditioningConsent) or performer_consent.accepted is not True or performer_consent.reference_asset_id!=reference.asset_id or performer_consent.purpose!='performer-animation' or not performer_consent.subject_id or not performer_consent.evidence_id):raise MediaError('PERFORMER_CONSENT_REQUIRED','Subject-specific approved performer-animation consent is required before loading the model')
  self._gate()
  if cancelled():raise InterruptedError('Conditioned generation cancelled before asset preparation')
  output=Path(output_path)
  if output.suffix!='.mp4' or output.exists():raise MediaError('OUTPUT_POLICY','A new private quarantine MP4 path is required')
  output.parent.mkdir(parents=True,exist_ok=True)
  try:
   with tempfile.TemporaryDirectory(prefix='conditioned-',dir=output.parent) as temporary:
    private=Path(temporary);image=self._image(reference,workspace_id,private/'reference.png') if reference else None;audio=self._excerpt(master,workspace_id,private/'master.wav',master_offset_ms,duration_ms) if master else None
    if cancelled():raise InterruptedError('Conditioned generation cancelled before inference')
    if self.profile.target.startswith('kandinsky6'):
     if self.kandinsky_factory is None:raise MediaError('RUNTIME_UNAVAILABLE','A qualified native conditioning pipeline factory must be mounted')
     pipe=self.kandinsky_factory(self.profile)
     if self.profile.target=='kandinsky6-image':
      from PIL import Image
      import torch
      from diffusers.utils import encode_video
      with Image.open(image) as loaded:reference_pixels=loaded.convert('RGB')
      def stop_step(pipe,index,timestep,kwargs):
       if cancelled():raise InterruptedError('Conditioned image generation cancelled during denoising')
       return kwargs
      result=pipe(prompt=prompt,image=reference_pixels,width=864,height=480,num_frames=121,frame_rate=24,num_inference_steps=10,guidance_scale=1.,sample_audio=True,expand_prompts=False,generator=torch.Generator(device='cuda').manual_seed(seed),callback_on_step_end=stop_step)
      encode_video(result.frames[0],fps=24,output_path=str(output),audio=result.audio[0][None],audio_sample_rate=pipe.audio_sample_rate)
     else:pipe(text=prompt,audio=str(audio),save_path=str(output),width=864,height=480,time_length=5,seed=seed)
    else:self.runner(self.command(prompt,audio,image,output,seed),cwd=self.profile.source_path,cancelled=cancelled,timeout_seconds=600)
    if cancelled():raise InterruptedError('Conditioned generation cancelled before validation')
    if master and digest(master.path)!=master.sha256:raise MediaError('MASTER_CHANGED','The original master asset must remain byte-identical')
    metadata=validate_conditioned_video(output,self.spec)
    return dict(metadata,schema_version='1.0.0',model_id=self.spec['model_id'],checkpoint_revision=self.spec['revision'],checkpoint_digest=self.profile.checkpoint_digest,runtime_image_digest=self.profile.runtime_image_digest,source_revision=self.spec['source_revision'],qualified=False,synthetic=False,validation_state='quarantined',conditioning_target=self.profile.target,reference_asset_id=reference.asset_id if reference else None,master_asset_id=master.asset_id if master else None,master_offset_ms=master_offset_ms if master else None,master_source_sha256=master.sha256 if master else None,master_source_unchanged=master is not None,master_audio_preserved=False,audio_preservation_policy='Source asset unchanged; generated output audio is unverified. P2 must use the accepted original master for final composition.' if master else None)
  except BaseException:output.unlink(missing_ok=True);raise

def load_kandinsky_pipeline(profile):
 if profile.target=='kandinsky6-image':
  from .video import NativeVideoGenerator
  return NativeVideoGenerator(profile.model_path,profile.runtime_image_digest).pipe
 # Pinned upstream factory exposes this model configuration. All component
 # paths are absolute to bypass its default mutable-Hub snapshot resolver.
 import torch
 from kandinsky.pipeline.config import load_config
 from kandinsky.pipeline.factory import _build_pipeline
 root=profile.model_path.resolve();cfg=load_config(['h100','lite-distill'])
 paths=cfg.paths.model_copy(update={name:str(root/relative) for name,relative in [('dit','transformer/diffusion_pytorch_model.safetensors'),('vae','vae'),('qwen','text_encoder'),('clip','text_encoder_2')]})
 cfg=cfg.model_copy(update={'paths':paths,'audio_vae':cfg.audio_vae.model_copy(update={'tod_vae_ckpt':str(root/'audio_vae'),'need_vae_encoder':True}),'vocoder':cfg.vocoder.model_copy(update={'ckpt':str(root/'vocoder')}),'cache':cfg.cache.model_copy(update={'mode':'none'}),'beautifier':cfg.beautifier.model_copy(update={'name':'none'})})
 return _build_pipeline(cfg,torch.device('cuda'),None,cache_mode='none',offload_strategy=None)

def run_private_command(command,*,cwd,cancelled,timeout_seconds):
 """One native subprocess, no shell/retry/prompt logs, kill its group on stop."""
 environment={k:v for k,v in os.environ.items() if k in {'PATH','LD_LIBRARY_PATH','CUDA_VISIBLE_DEVICES','TULSHE_RUNTIME_IMAGE_DIGEST','HF_HUB_OFFLINE','TRANSFORMERS_OFFLINE','HF_HOME','XDG_CACHE_HOME','FLASHINFER_WORKSPACE_BASE'}}
 environment.update(HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',WANDB_DISABLED='true',TOKENIZERS_PARALLELISM='false')
 environment['PYTHONPATH']=os.pathsep.join([str(cwd),str(Path(cwd)/'packages/ltx-core/src'),str(Path(cwd)/'packages/ltx-pipelines/src')])
 process=subprocess.Popen(command,cwd=cwd,env=environment,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,start_new_session=True)
 start=time.monotonic()
 try:
  while process.poll() is None:
   if cancelled():raise InterruptedError('Native conditioned generation cancelled')
   if time.monotonic()-start>timeout_seconds:raise MediaError('INFERENCE_TIMEOUT','Native conditioned attempt exceeded its deadline')
   time.sleep(.025)
  if process.returncode:raise MediaError('NATIVE_FAILURE','Native conditioned pipeline failed; no retry or model substitution is allowed')
 finally:
  if process.poll() is None:
   os.killpg(process.pid,signal.SIGKILL);process.wait(timeout=5)

def codec_binary(name):
 found=shutil.which(name)
 if found:return found
 local=Path(__file__).resolve().parents[4]/'.tools/ffmpeg-7.0.2-amd64-static'/name
 if local.is_file():return str(local)
 raise MediaError('CODEC_UNAVAILABLE','A pinned FFmpeg/FFprobe installation is required')

def validate_conditioned_video(path,spec):
 path=Path(path)
 if not path.is_file() or not 1024<=path.stat().st_size<=20*1024*1024:raise MediaError('OUTPUT_CAP','Conditioned MP4 output exceeds its admitted byte bound')
 try:
  from services.asset_processing.client import probe,SandboxError
  data=probe(path,count_frames=True,timeout=20,max_duration_seconds=5.1,max_width=spec['width'],max_height=spec['height'],max_tracks=2,max_frame_rate=spec['fps'],max_frames=spec['frames'])
  if data.get('_sandbox',{}).get('full_decode') is not True:raise ValueError()
  videos=[s for s in data['streams'] if s['codec_type']=='video'];audios=[s for s in data['streams'] if s['codec_type']=='audio']
  if len(data['streams'])!=2 or len(videos)!=1 or len(audios)!=1:raise ValueError()
  video=videos[0];audio=audios[0];duration=float(video['duration']);aduration=float(audio['duration']);frames=int(video['nb_read_frames'])
  if (video['width'],video['height'])!=(spec['width'],spec['height']) or video['codec_name']!='h264' or audio['codec_name']!='aac' or not 4.9<=duration<=5.1 or abs(aduration-duration)>.1 or frames!=spec['frames']:raise ValueError()
  numerator,denominator=map(int,video['avg_frame_rate'].split('/'))
  if abs(numerator/denominator-spec['fps'])>.001:raise ValueError()
 except (ValueError,KeyError,SandboxError):raise MediaError('OUTPUT_DECODE','Conditioned audiovisual bytes failed complete bounded decode/geometry/sync checks')
 return {'mime_type':'video/mp4','codec':'h264+aac','width':video['width'],'height':video['height'],'duration_ms':round(duration*1000),'frame_count':frames,'audio_present':True,'av_drift_ms':round(abs(aduration-duration)*1000),'sha256':digest(path),'size_bytes':path.stat().st_size,'decode_sandbox':data['_sandbox']}
