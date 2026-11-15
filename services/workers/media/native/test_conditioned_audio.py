"""CPU proof of explicit native profile selection and cancellation wiring."""
import sys,types
from pathlib import Path
from unittest.mock import Mock
import pytest
from . import conditioned_audio as audio
from .conditioned import ConditionedProfile,NativeConditionedAdapter
from .validation import MediaError

class Config(types.SimpleNamespace):
 def model_copy(self,*,update):return Config(**{**vars(self),**update})

def fixture(monkeypatch,*,engine='sage',capability=(8,0)):
 cfg=Config(paths=Config(),audio_vae=Config(need_vae_encoder=False),vocoder=Config(),cache=Config(mode='none'),beautifier=Config(name='qwen25'),compile=Config(strategy='none'),attention=Config(engine=engine),offload=Config(strategy='module'))
 loader=Mock(return_value=cfg);builder=Mock(return_value='pinned-pipe')
 monkeypatch.setattr(audio,'runtime_versions',lambda:audio.RUNTIME_PACKAGES)
 monkeypatch.setitem(sys.modules,'torch',types.SimpleNamespace(cuda=types.SimpleNamespace(is_available=lambda:True,get_device_capability=lambda:capability),device=lambda name:name))
 monkeypatch.setitem(sys.modules,'kandinsky.pipeline.config',types.SimpleNamespace(load_config=loader))
 monkeypatch.setitem(sys.modules,'kandinsky.pipeline.factory',types.SimpleNamespace(_build_pipeline=builder))
 profile=ConditionedProfile('kandinsky6-master-audio',Path('/weights/pinned'),Path('/source/pinned'),'0'*64,'sha256:'+'1'*64)
 return profile,loader,builder

def test_factory_selects_exact_a100_audio_encoder_and_module_offload(monkeypatch):
 profile,loader,builder=fixture(monkeypatch)
 assert audio.load_audio_pipeline(profile)=='pinned-pipe';loader.assert_called_once_with(['a100-80gb','lite-distill'])
 cfg=builder.call_args.args[0]
 assert cfg.paths.dit=='/weights/pinned/transformer/diffusion_pytorch_model.safetensors'
 assert cfg.audio_vae.need_vae_encoder is True and cfg.audio_vae.tod_vae_ckpt=='/weights/pinned/audio_vae'
 assert cfg.cache.mode=='none' and cfg.beautifier.name=='none' and cfg.compile.strategy=='none'
 assert builder.call_args.kwargs=={'attention_engine':'sage','cache_mode':'none','offload_strategy':'module'}

def test_factory_rejects_attention_fallback_before_build(monkeypatch):
 profile,_,builder=fixture(monkeypatch,engine='auto')
 with pytest.raises(MediaError,match='explicitly'):audio.load_audio_pipeline(profile)
 builder.assert_not_called()

def test_factory_rejects_other_gpu_architecture_before_build(monkeypatch):
 profile,loader,builder=fixture(monkeypatch,capability=(9,0))
 with pytest.raises(MediaError,match='SM80'):audio.load_audio_pipeline(profile)
 loader.assert_not_called();builder.assert_not_called()

def test_forward_cancellation_always_removes_hook(monkeypatch,tmp_path):
 profile,_,_=fixture(monkeypatch);removed=[];hooks=[]
 raw=types.SimpleNamespace(register_forward_pre_hook=lambda hook:(hooks.append(hook) or types.SimpleNamespace(remove=lambda:removed.append(True))))
 adapter=audio.NativeAudioAdapter(profile,asset_root=tmp_path,pipeline=types.SimpleNamespace(raw_dit=raw))
 def generate(self,*args,**kwargs):hooks[0](None,None)
 monkeypatch.setattr(NativeConditionedAdapter,'generate',generate)
 with pytest.raises(InterruptedError):adapter.generate('prompt',tmp_path/'output.mp4',cancelled=lambda:True)
 assert removed==[True]
