"""Separate pinned A100 native audio factory; does not alter the image cell."""
from __future__ import annotations
from importlib.metadata import version
from pathlib import Path
from .conditioned import NativeConditionedAdapter
from .validation import MediaError

UPSTREAM_SOURCE='73b892b730885e02ab58fbf7fc5cb10b78e1e3da'
SAGE_SOURCE='eb615cf6cf4d221338033340ee2de1c37fbdba4a'
RUNTIME_PACKAGES={'torch':'2.14.1+cu130','torchvision':'0.29.1+cu130','diffusers':'0.42.0','transformers':'5.18.0','accelerate':'1.15.0','av':'19.0.1','safetensors':'0.8.0','kandinsky-6-sr':'1.1.0','sageattention':'2.2.0'}

def runtime_versions():
 import sys
 if sys.version_info[:2]!=(3,13):raise MediaError('RUNTIME_MISMATCH','Native audio requires the separately pinned Python3.13 runtime')
 result={name:version(name) for name in RUNTIME_PACKAGES}
 if result!=RUNTIME_PACKAGES:raise MediaError('RUNTIME_MISMATCH','Native audio package versions differ from the frozen consumer profile')
 from sageattention.core import SM80_ENABLED
 if SM80_ENABLED is not True:raise MediaError('RUNTIME_MISMATCH','The pinned Sage runtime lacks its actual compiled SM80 extension')
 return {'python':sys.version.split()[0],**result}

def load_audio_pipeline(profile):
 runtime_versions()
 import torch
 from kandinsky.pipeline.config import load_config
 from kandinsky.pipeline.factory import _build_pipeline
 if profile.target!='kandinsky6-master-audio':raise MediaError('UNSUPPORTED_PROFILE','Native audio factory serves only its exact audio-conditioned target')
 if not torch.cuda.is_available() or torch.cuda.get_device_capability()!=(8,0):raise MediaError('GPU_PROFILE_MISMATCH','The qualified candidate requires one A100 SM80 device')
 cfg=load_config(['a100-80gb','lite-distill'])
 if cfg.attention.engine!='sage' or cfg.offload.strategy!='module':raise MediaError('RUNTIME_MISMATCH','The pinned A100 preset must select Sage and module offload explicitly')
 root=Path(profile.model_path).resolve()
 paths=cfg.paths.model_copy(update={name:str(root/relative) for name,relative in [('dit','transformer/diffusion_pytorch_model.safetensors'),('vae','vae'),('qwen','text_encoder'),('clip','text_encoder_2')]})
 cfg=cfg.model_copy(update={'paths':paths,'audio_vae':cfg.audio_vae.model_copy(update={'tod_vae_ckpt':str(root/'audio_vae'),'need_vae_encoder':True}),'vocoder':cfg.vocoder.model_copy(update={'ckpt':str(root/'vocoder')}),'cache':cfg.cache.model_copy(update={'mode':'none'}),'beautifier':cfg.beautifier.model_copy(update={'name':'none'}),'compile':cfg.compile.model_copy(update={'strategy':'none'})})
 # An explicit engine fails if unavailable; upstream's auto/FA3 fallback is
 # intentionally never selected. Module offload leaves idle weights on CPU.
 return _build_pipeline(cfg,torch.device('cuda'),attention_engine='sage',cache_mode='none',offload_strategy='module')

class NativeAudioAdapter(NativeConditionedAdapter):
 def __init__(self,profile,*,asset_root,pipeline=None):
  if profile.target!='kandinsky6-master-audio':raise MediaError('UNSUPPORTED_PROFILE','This adapter accepts only the native audio profile')
  self.pipe=pipeline
  super().__init__(profile,asset_root=asset_root,kandinsky_factory=self._factory)
 def load(self):
  self._gate()
  if self.pipe is None:self.pipe=load_audio_pipeline(self.profile)
  return self
 def _factory(self,profile):
  if self.pipe is None:raise MediaError('RUNTIME_UNAVAILABLE','The exact native audio pipeline must be loaded before admitting work')
  return self.pipe
 def generate(self,*args,cancelled=lambda:False,**kwargs):
  if self.pipe is None:raise MediaError('RUNTIME_UNAVAILABLE','Native audio is not loaded')
  def boundary(_module,_args):
   if cancelled():raise InterruptedError('Native audio cancelled before a denoising forward pass')
  # No upstream source patch or synthetic progress bar: each actual DiT forward
  # checks cancellation, accepted expiry and consent through the trusted caller.
  hook=self.pipe.raw_dit.register_forward_pre_hook(boundary)
  try:return super().generate(*args,cancelled=cancelled,**kwargs)
  finally:hook.remove()
