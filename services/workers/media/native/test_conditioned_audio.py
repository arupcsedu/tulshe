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

@pytest.mark.parametrize('fail',[False,True])
def test_gpu1_native_boundary_drains_after_success_or_cancellation(monkeypatch,tmp_path,fail):
 import base64
 from contextlib import contextmanager
 from services.workers.gpu_device import serial
 from . import conditioned_native_runtime as runtime
 from .test_conditioned_service import refs
 from .conditioned_protocol import PROFILES
 image,master,sources=refs(tmp_path);target='kandinsky6-master-audio';trace=[]
 @contextmanager
 def physical(path,*,cancelled,synchronize):
  assert path=='/shared/gpu1.lock'
  def drain():synchronize();trace.append('drained')
  with serial(tmp_path/'device.lock',cancelled=cancelled,synchronize=drain):yield
 monkeypatch.setattr(runtime,'serial',physical)
 def generate(*args,**kwargs):
  trace.append('generation')
  if fail:raise InterruptedError('synthetic native cancellation')
  return {'synthetic':True}
 profile=ConditionedProfile(target,Path('/weights'),Path('/source'),'0'*64,'sha256:'+'1'*64)
 generator=runtime.GPU1ConditionedGenerator(profile,root=tmp_path/'inputs',adapter=types.SimpleNamespace(generate=generate));generator.source_digest='a'*64
 h=generator.health();body={'schema_version':'1.0.0','request_id':'job_audio','workspace_id':'workspace_alpha','job_id':'job_audio','target':target,'capability_id':PROFILES[target]['id'],**{k:h[k] for k in ['model_id','release_id','checkpoint_digest','runtime_image_digest','adapter_digest']},'prompt':'An original scene.','parameters':{},'conditioning_refs':{'master':sources['master']},'assets':{'master':base64.b64encode(master.read_bytes()).decode()},'master_offset_ms':0,'performer_consent':None}
 if fail:
  with pytest.raises(InterruptedError):generator.generate_job(body,tmp_path/'out.mp4',cancelled=lambda:False)
 else:assert generator.generate_job(body,tmp_path/'out.mp4',cancelled=lambda:False)['master_source_unchanged']
 assert trace==['generation','drained'] and not list(generator.root.iterdir())

def test_gpu1_health_refuses_persistent_device_fence(monkeypatch,tmp_path):
 from . import conditioned_native_runtime as runtime
 profile=ConditionedProfile('kandinsky6-master-audio',Path('/weights'),Path('/source'),'0'*64,'sha256:'+'1'*64)
 generator=runtime.GPU1ConditionedGenerator(profile,root=tmp_path/'inputs',adapter=object());monkeypatch.setattr(runtime,'fenced',lambda path:True)
 assert generator.health()['ready'] is False

def test_cpu_torch_threads_are_explicitly_bounded_before_model_load(monkeypatch):
 from .conditioned_native_runtime import configure_cpu_threads
 calls=[];monkeypatch.setitem(sys.modules,'torch',types.SimpleNamespace(set_num_threads=lambda n:calls.append(('intra',n)),set_num_interop_threads=lambda n:calls.append(('inter',n))))
 monkeypatch.setenv('TULSHE_TORCH_NUM_THREADS','4');monkeypatch.setenv('TULSHE_TORCH_INTEROP_THREADS','2')
 assert configure_cpu_threads()=={'intra_op':4,'inter_op':2} and calls==[('intra',4),('inter',2)]

@pytest.mark.parametrize('value',['1024','invalid'])
def test_unbounded_cpu_thread_settings_fail_before_configuration(monkeypatch,value):
 from .conditioned_native_runtime import configure_cpu_threads
 setter=Mock();monkeypatch.setitem(sys.modules,'torch',types.SimpleNamespace(set_num_threads=setter,set_num_interop_threads=setter));monkeypatch.setenv('TULSHE_TORCH_NUM_THREADS',value)
 with pytest.raises(MediaError):configure_cpu_threads()
 setter.assert_not_called()
