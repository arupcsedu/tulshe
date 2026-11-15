"""No-model tests of native Wan pins, single-clip semantics and stop boundary."""
import sys,types
from pathlib import Path
from unittest.mock import Mock
import pytest
from . import conditioned_wan as wan_adapter
from .conditioned import ConditionedProfile,NativeConditionedAdapter
from .validation import MediaError

def profile():return ConditionedProfile('wan22-performer',Path('/models'),Path('/source'),'0'*64,'sha256:'+'1'*64)
def bind(monkeypatch,*,fa3=False):
 trace=[];pipe=types.SimpleNamespace(noise_model=types.SimpleNamespace(cpu=lambda:trace.append('denoiser-cpu')))
 constructor=Mock(side_effect=lambda **kwargs:(trace.append('constructor') or pipe));constructor.trace=trace;constructor.pipeline=pipe;monkeypatch.setattr(wan_adapter,'runtime_versions',lambda:wan_adapter.PACKAGES)
 monkeypatch.setitem(sys.modules,'torch',types.SimpleNamespace(cuda=types.SimpleNamespace(is_available=lambda:True,get_device_capability=lambda:(8,0),empty_cache=lambda:trace.append('empty-cache'))))
 monkeypatch.setitem(sys.modules,'wan',types.SimpleNamespace(WanS2V=constructor));monkeypatch.setitem(sys.modules,'wan.configs',types.SimpleNamespace(WAN_CONFIGS={'s2v-14B':'native-config'}));monkeypatch.setitem(sys.modules,'wan.modules.attention',types.SimpleNamespace(FLASH_ATTN_2_AVAILABLE=True,FLASH_ATTN_3_AVAILABLE=fa3))
 return constructor

def test_exact_native_factory_stages_gpu_t5_after_explicit_denoiser_cpu_offload(monkeypatch):
 constructor=bind(monkeypatch);assert wan_adapter.load_pipeline(profile()) is constructor.pipeline
 assert constructor.call_args.kwargs=={'config':'native-config','checkpoint_dir':'/models','device_id':0,'rank':0,'t5_fsdp':False,'dit_fsdp':False,'use_sp':False,'t5_cpu':False,'init_on_cpu':True,'convert_model_dtype':True}
 assert constructor.trace==['constructor','denoiser-cpu','empty-cache']

def test_an_alternate_attention_engine_cannot_silently_replace_fa2(monkeypatch):
 constructor=bind(monkeypatch,fa3=True)
 with pytest.raises(MediaError,match='exact FA2'):wan_adapter.load_pipeline(profile())
 constructor.assert_not_called()

@pytest.mark.parametrize('cancel',[False,True])
def test_generation_binds_original_audio_single_clip_first_frame_and_removes_hook(monkeypatch,tmp_path,cancel):
 hooks=[];post=[];removed=[];encoded=[];muxed=[];cleanup=[];progress=[]
 monkeypatch.setitem(sys.modules,'torch',types.SimpleNamespace(cuda=types.SimpleNamespace(empty_cache=lambda:cleanup.append('empty'))))
 class Video:
  def __getitem__(self,key):return 'synthetic-frames'
 def generate(**kwargs):
  for _ in range(80):hooks[-1](None,None);post[0](None,None,None)
  return Video()
 module=lambda:types.SimpleNamespace(cpu=lambda:cleanup.append('cpu'),register_forward_pre_hook=lambda hook:(hooks.append(hook) or types.SimpleNamespace(remove=lambda:removed.append(True))))
 text=module();text.blocks=[module(),module()]
 noise=module();noise.register_forward_hook=lambda hook:(post.append(hook) or types.SimpleNamespace(remove=lambda:removed.append(True)))
 pipe=types.SimpleNamespace(text_encoder=types.SimpleNamespace(model=text),noise_model=noise,generate=Mock(side_effect=generate))
 adapter=wan_adapter.NativeWanAdapter(profile(),asset_root=tmp_path,pipeline=pipe)
 adapter.progress=lambda phase,count:progress.append((phase,count))
 def encode(**kwargs):encoded.append(kwargs);Path(kwargs['save_file']).write_bytes(b'synthetic temporary encoding')
 monkeypatch.setitem(sys.modules,'wan.utils.utils',types.SimpleNamespace(save_video=encode));monkeypatch.setattr(wan_adapter,'run_private_command',lambda argv,**kwargs:muxed.append(argv))
 request=adapter.command('Original synthetic avatar.',tmp_path/'accepted.wav',tmp_path/'reference.png',tmp_path/'output.mp4',42)
 if cancel:
  with pytest.raises(InterruptedError):adapter._run(request,cwd=tmp_path,cancelled=lambda:True,timeout_seconds=600)
  assert not encoded and not muxed
 else:
  adapter._run(request,cwd=tmp_path,cancelled=lambda:False,timeout_seconds=600)
  kwargs=pipe.generate.call_args.kwargs
  assert kwargs['audio_path']==str(tmp_path/'accepted.wav') and kwargs['ref_image_path']==str(tmp_path/'reference.png')
  assert kwargs['num_repeat']==1 and kwargs['init_first_frame'] is True and kwargs['infer_frames']==80 and kwargs['sampling_steps']==40
  assert kwargs['enable_tts'] is False and kwargs['pose_video'] is None and kwargs['tts_text'] is None
  assert '-shortest' not in muxed[0] and muxed[0][-3:-1]==['-t','5'] and str(tmp_path/'accepted.wav') in muxed[0]
  assert sorted({n for phase,n in progress if phase=='denoising'})==list(range(81))
  assert progress[-1]==('encoding',80)
 assert removed==[True]*5 and cleanup==['cpu','cpu','empty'] and not (tmp_path/'output.native-silent.mp4').exists()

@pytest.mark.parametrize('stop',['cancel','deadline'])
def test_stop_is_checked_inside_text_blocks_before_denoising(monkeypatch,tmp_path,stop):
 hooks=[];removed=[];state={'clock':0,'cancel':False};monkeypatch.setattr(wan_adapter.time,'monotonic',lambda:state['clock']);monkeypatch.setitem(sys.modules,'torch',types.SimpleNamespace(cuda=types.SimpleNamespace(empty_cache=lambda:None)))
 def module():return types.SimpleNamespace(cpu=lambda:None,register_forward_pre_hook=lambda hook:(hooks.append(hook) or types.SimpleNamespace(remove=lambda:removed.append(True))))
 text=module();text.blocks=[module()]
 def generate(**kwargs):
  state.update(clock=3001 if stop=='deadline' else 0,cancel=stop=='cancel')
  hooks[1](None,None) # native T5 block boundary, before any DiT forward.
  raise AssertionError('A stopped text stage reached denoising')
 noise=module();noise.register_forward_hook=lambda hook:types.SimpleNamespace(remove=lambda:removed.append(True))
 pipe=types.SimpleNamespace(text_encoder=types.SimpleNamespace(model=text),noise_model=noise,generate=generate)
 adapter=wan_adapter.NativeWanAdapter(profile(),asset_root=tmp_path,pipeline=pipe)
 error=MediaError if stop=='deadline' else InterruptedError
 with pytest.raises(error):adapter._run(adapter.command('Synthetic.',tmp_path/'audio',tmp_path/'image',tmp_path/'out',42),cwd=tmp_path,cancelled=lambda:state['cancel'],timeout_seconds=600)
 assert removed==[True]*4

@pytest.mark.parametrize('offload_fault',[False,True])
def test_partial_native_forwards_keep_measured_count_and_always_restore_both_models(monkeypatch,tmp_path,offload_fault):
 pre=[];post=[];cleanup=[];progress=[]
 monkeypatch.setitem(sys.modules,'torch',types.SimpleNamespace(cuda=types.SimpleNamespace(empty_cache=lambda:cleanup.append('empty'))))
 def offload(name):
  cleanup.append(name)
  if name=='noise' and offload_fault:raise RuntimeError('synthetic offload failure')
 def module(name):return types.SimpleNamespace(cpu=lambda:offload(name),register_forward_pre_hook=lambda hook:(pre.append(hook) or types.SimpleNamespace(remove=lambda:None)))
 text=module('text');text.blocks=[];noise=module('noise');noise.register_forward_hook=lambda hook:(post.append(hook) or types.SimpleNamespace(remove=lambda:None))
 def generate(**kwargs):
  for _ in range(3):pre[-1](None,None);post[0](None,None,None)
  raise MediaError('INFERENCE_TIMEOUT','Synthetic bounded native timeout')
 adapter=wan_adapter.NativeWanAdapter(profile(),asset_root=tmp_path,pipeline=types.SimpleNamespace(text_encoder=types.SimpleNamespace(model=text),noise_model=noise,generate=generate));adapter.progress=lambda phase,n:progress.append((phase,n))
 with pytest.raises(MediaError) as error:adapter._run(adapter.command('Private synthetic prompt.',tmp_path/'audio',tmp_path/'image',tmp_path/'out',42),cwd=tmp_path,cancelled=lambda:False,timeout_seconds=999999)
 assert error.value.code==('RUNTIME_OFFLOAD_FAILED' if offload_fault else 'INFERENCE_TIMEOUT')
 assert cleanup==['noise','text','empty'] and progress[-1]==('denoising',3)
 assert adapter.cleanup_failed is offload_fault

def test_reference_geometry_is_exact_before_native_dispatch(monkeypatch,tmp_path):
 from services.asset_processing import client
 path=tmp_path/'reference.png';path.write_bytes(b'synthetic normalized test bytes');monkeypatch.setattr(NativeConditionedAdapter,'_image',lambda *args:path);monkeypatch.setattr(client,'validate_content',lambda *args,**kwargs:{'width':704,'height':1024})
 adapter=wan_adapter.NativeWanAdapter(profile(),asset_root=tmp_path,pipeline=object())
 with pytest.raises(MediaError,match='1024x704'):adapter._image(None,None,None)

def test_actual_durationless_png_passes_isolated_still_scan_without_temporal_probe(tmp_path):
 import hashlib
 from PIL import Image
 from .conditioned import LocalAsset
 image=tmp_path/'original.png';Image.new('RGB',(1024,704),(173,127,69)).save(image)
 source=LocalAsset('asset_original','workspace_original',image,'image/png',hashlib.sha256(image.read_bytes()).hexdigest())
 adapter=wan_adapter.NativeWanAdapter(profile(),asset_root=tmp_path)
 normalized=adapter._image(source,'workspace_original',tmp_path/'normalized.png')
 assert normalized.is_file()
 with Image.open(normalized) as decoded:assert decoded.size==(1024,704)
