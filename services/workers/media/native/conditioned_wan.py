"""Native Wan S2V Python binding; no TTS, prompt service or alternate model."""
from importlib.metadata import version
from pathlib import Path
import hashlib,time,traceback
from .conditioned import NativeConditionedAdapter,run_private_command
from .validation import MediaError
from .conditioned_native_runtime import execution_seconds

SOURCE='1ea34ff48f87168174e12956e200b1d908b1c5ff'
FLASH_WHEEL_SHA256='910d8db9def162de5b7c15474b933e7e2371e93733b980e9d3c07cd3bf2f568e'
PACKAGES={'torch':'2.10.0+cu130','transformers':'4.51.3','numpy':'1.26.4','diffusers':'0.35.1','flash-attn':'2.8.3'}
def mux_arguments(silent,audio,output):
 # FFmpeg4.4's -shortest can stop AAC at the copied H264 decoding timestamp,
 # before reordered video frames finish. Both accepted sources are exactly5s;
 # retain the full excerpt under that explicit output bound instead.
 return ['/usr/bin/ffmpeg','-nostdin','-v','error','-i',str(silent),'-i',str(audio),'-map','0:v:0','-map','1:a:0','-c:v','copy','-c:a','aac','-map_metadata','-1','-t','5',str(output)]

def runtime_versions():
 import sys
 values={name:version(name) for name in PACKAGES}
 if sys.version_info[:2]!=(3,12) or values!=PACKAGES:raise MediaError('RUNTIME_MISMATCH','Wan requires its exact isolated CP312/Torch2.10/CUDA13/FA2 stack')
 return {'python':sys.version.split()[0],**values}

def load_pipeline(profile):
 runtime_versions()
 import torch
 if profile.target!='wan22-performer' or not torch.cuda.is_available() or torch.cuda.get_device_capability()!=(8,0):raise MediaError('GPU_PROFILE_MISMATCH','The exact Wan profile requires A100 SM80')
 # Upstream T5 has a CUDA current_device default argument, so native source
 # import intentionally occurs only after explicit GPU startup authorization.
 import wan
 from wan.configs import WAN_CONFIGS
 from wan.modules.attention import FLASH_ATTN_2_AVAILABLE,FLASH_ATTN_3_AVAILABLE
 if FLASH_ATTN_2_AVAILABLE is not True or FLASH_ATTN_3_AVAILABLE is not False:raise MediaError('RUNTIME_MISMATCH','The Wan profile requires exact FA2, with no alternate attention kernel')
 pipe=wan.WanS2V(config=WAN_CONFIGS['s2v-14B'],checkpoint_dir=str(profile.model_path),device_id=0,rank=0,t5_fsdp=False,dit_fsdp=False,use_sp=False,t5_cpu=False,init_on_cpu=True,convert_model_dtype=True)
 # Upstream constructs DiT on CUDA despite init_on_cpu=True. Release it before
 # the native GPU-T5 stage; generate(offload_model=True) returns T5 to CPU
 # before loading DiT. Keep the checkpoint's BF16 precision on both stages.
 pipe.noise_model.cpu()
 torch.cuda.empty_cache()
 return pipe

class NativeWanAdapter(NativeConditionedAdapter):
 def __init__(self,profile,*,asset_root,pipeline=None):
  if profile.target!='wan22-performer':raise MediaError('UNSUPPORTED_PROFILE','Wan adapter serves only its exact S2V profile')
  self.pipe=pipeline;self.cleanup_failed=False;self.progress=lambda phase,count:None
  super().__init__(profile,asset_root=asset_root,runner=self._run)
 def load(self):
  self._gate()
  if self.pipe is None:self.pipe=load_pipeline(self.profile)
  return self
 def command(self,prompt,audio,image,output,seed):
  return {'prompt':prompt,'audio':audio,'image':image,'output':output,'seed':seed}
 def _image(self,*args):
  path=super()._image(*args)
  from services.asset_processing.client import validate_content,SandboxError
  # A still PNG has no temporal duration. Use the image scan recipe rather
  # than the audiovisual probe, while binding normalized bytes and geometry.
  row={'mime_type':'image/png','size_bytes':path.stat().st_size,'sha256':hashlib.sha256(path.read_bytes()).hexdigest()}
  try:info=validate_content(row,path)
  except SandboxError:raise MediaError('IMAGE_BOUNDS','Wan reference failed exact geometry/full decode validation') from None
  if (info.get('width'),info.get('height'))!=(1024,704):raise MediaError('IMAGE_BOUNDS','The initial Wan profile requires an exact1024x704 reference; no hidden crop or geometry switch')
  return path
 def _run(self,request,*,cwd,cancelled,timeout_seconds):
  if self.pipe is None:raise MediaError('RUNTIME_UNAVAILABLE','Exact native Wan pipeline must be loaded before admission')
  started=time.monotonic();limit=execution_seconds(self.profile.target);returns=0
  def boundary(_module,_args):
   if cancelled():raise InterruptedError('Wan cancelled before a native forward pass')
   # The frozen common adapter passes its legacy600s command bound. This
   # target's trusted, advertised envelope is authoritative, never a request.
   if time.monotonic()-started>limit:raise MediaError('INFERENCE_TIMEOUT','Wan preprocessing or denoising exceeded its declared execution bound')
  def text_boundary(module,args):boundary(module,args);self.progress('text_encoding',returns)
  def denoising_boundary(module,args):boundary(module,args);self.progress('denoising',returns)
  def returned(_module,_args,_output):
   nonlocal returns
   returns+=1
   if returns>80:raise MediaError('INVALID_PROGRESS','Wan exceeded its exact80forward envelope')
   self.progress('denoising',returns)
  hooks=[]
  try:
   # Both text contexts precede denoising. Check each native T5 block as well
   # as DiT, so stop/deadline is not deferred until the first denoising step.
   text=self.pipe.text_encoder.model
   for module in [text,*text.blocks]:hooks.append(module.register_forward_pre_hook(text_boundary))
   hooks.append(self.pipe.noise_model.register_forward_pre_hook(denoising_boundary))
   hooks.append(self.pipe.noise_model.register_forward_hook(returned))
   boundary(None,None)
   self.progress('preparing',0)
   video=self.pipe.generate(input_prompt=request['prompt'],ref_image_path=str(request['image']),audio_path=str(request['audio']),enable_tts=False,tts_prompt_audio=None,tts_prompt_text=None,tts_text=None,num_repeat=1,pose_video=None,max_area=1024*704,infer_frames=80,shift=3,sample_solver='unipc',sampling_steps=40,guide_scale=4.5,seed=request['seed'],offload_model=True,init_first_frame=True)
   if returns!=80:raise MediaError('INVALID_PROGRESS','Wan did not complete its exact80native forwards')
  except BaseException as error:
   # Release finished upstream frames holding CUDA activations before cache
   # cleanup; keep the typed exception and no prompt-bearing traceback state.
   traceback.clear_frames(error.__traceback__);raise
  finally:
   failures=[]
   for hook in reversed(hooks):
    try:hook.remove()
    except BaseException as error:failures.append(type(error).__name__)
   for model in [self.pipe.noise_model,self.pipe.text_encoder.model]:
    try:model.cpu()
    except BaseException as error:failures.append(type(error).__name__)
   try:
    import torch
    torch.cuda.empty_cache()
   except BaseException as error:failures.append(type(error).__name__)
   if failures:
    self.cleanup_failed=True
    raise MediaError('RUNTIME_OFFLOAD_FAILED','Native placement could not be restored; the shared device must remain fenced')
  if cancelled():raise InterruptedError('Wan cancelled before output encoding')
  self.progress('encoding',returns)
  from wan.utils.utils import save_video
  silent=Path(request['output']).with_suffix('.native-silent.mp4')
  try:
   # The native model has already consumed the same accepted audio. Muxing the
   # original excerpt is output assembly, never represented as conditioning.
   save_video(tensor=video[None],save_file=str(silent),fps=16,nrow=1,normalize=True,value_range=(-1,1))
   run_private_command(mux_arguments(silent,request['audio'],request['output']),cwd=cwd,cancelled=cancelled,timeout_seconds=30)
  finally:silent.unlink(missing_ok=True)
