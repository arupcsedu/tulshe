"""CPU-only LTX identity, placement, command and cleanup controls; no model calls."""
from contextlib import contextmanager
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
import base64,hashlib,json,os
import pytest
from . import conditioned_ltx as adapter,conditioned_ltx_profile as spec,conditioned_ltx_runtime as runtime
from .conditioned import ConditionedProfile
from .conditioned_server import ConditionedStore
from .conditioned_ltx_server import startup_app
from .validation import MediaError

@pytest.fixture
def profile(tmp_path):
    return ConditionedProfile(spec.TARGET,tmp_path/'models',tmp_path/'source',spec.CHECKPOINT_DIGEST,'sha256:'+'1'*64,
        True,True,True,True,deepcopy(spec.COMPONENT_FILES),'/opt/ltx/bin/python')

@pytest.fixture
def placement(monkeypatch):
    value={'TULSHE_GPU_PROFILE':'two-a100','TULSHE_LTX_PHYSICAL_DEVICE':'4','NVIDIA_VISIBLE_DEVICES':'4',
        'CUDA_VISIBLE_DEVICES':'0','TULSHE_CONDITIONED_RESOURCE_POOL_ID':'gpu-image',
        'TULSHE_MEDIA_GPU_LOCK':'/shared/gpu4.lock','HF_HUB_OFFLINE':'1','TRANSFORMERS_OFFLINE':'1'}
    for key,item in value.items():monkeypatch.setenv(key,item)
    return value

@pytest.mark.parametrize('key,value',[('TULSHE_LTX_PHYSICAL_DEVICE','1'),('NVIDIA_VISIBLE_DEVICES','0,4'),('NVIDIA_VISIBLE_DEVICES','all'),('NVIDIA_VISIBLE_DEVICES','0'),('NVIDIA_VISIBLE_DEVICES','1'),('CUDA_VISIBLE_DEVICES','4'),('TULSHE_MEDIA_GPU_LOCK','/shared/gpu1.lock'),('HF_HUB_OFFLINE','0')])
def test_placement_cannot_expand_or_borrow_another_physical_device(placement,monkeypatch,key,value):
    assert adapter.placement_environment()==placement;monkeypatch.setenv(key,value)
    with pytest.raises(MediaError,match='physical A1004'):adapter.placement_environment()

def test_cdi_void_normalization_keeps_all_other_placement_checks(placement,monkeypatch):
    monkeypatch.setenv('NVIDIA_VISIBLE_DEVICES','void')
    assert adapter.placement_environment()=={**placement,'NVIDIA_VISIBLE_DEVICES':'void'}
    monkeypatch.setenv('TULSHE_LTX_PHYSICAL_DEVICE','1')
    with pytest.raises(MediaError):adapter.placement_environment()

def test_component_roles_cannot_be_swapped_among_valid_snapshot_files(profile,tmp_path):
    changed=deepcopy(profile.component_files);changed['video_vae'],changed['audio_vae']=changed['audio_vae'],changed['video_vae']
    bad=ConditionedProfile(**{**profile.__dict__,'component_files':changed})
    with pytest.raises(MediaError,match='six exact component'):adapter.NativeLTXAdapter(bad,asset_root=tmp_path)._gate()

def test_command_uses_exact_audio_driven_split_components_and_fixed_controls(profile,tmp_path,monkeypatch):
    native=adapter.NativeLTXAdapter(profile,asset_root=tmp_path);monkeypatch.setattr(native,'_component',lambda key:'/models/'+spec.COMPONENT_FILES[key])
    argv=native.command('Original synthetic prompt',Path('/private/master.wav'),None,Path('/private/output.mp4'),42)
    assert argv[:3]==['/opt/ltx/bin/python','-m','services.workers.media.native.conditioned_ltx_worker']
    for key,flag in [('transformer','--transformer-path'),('text_encoder','--text-encoder-path'),('video_vae','--video-vae-path'),('audio_vae','--audio-vae-path'),('spatial_upsampler','--spatial-upsampler-path'),('distilled_lora','--distilled-lora')]:assert argv[argv.index(flag)+1]=='/models/'+spec.COMPONENT_FILES[key]
    for flag,value in [('--audio-path','/private/master.wav'),('--width','768'),('--height','512'),('--num-frames','121'),('--frame-rate','24'),('--num-inference-steps','30'),('--offload','cpu'),('--max-batch-size','1')]:assert argv[argv.index(flag)+1]==value
    assert '--enhance-prompt'not in argv and '--quantization'not in argv
    with pytest.raises(MediaError):native.command('Synthetic',Path('/master'),Path('/image'),Path('/output'),42)

def test_native_runner_uses_only_immutable_ltx_budget_not_legacy_or_request_limit(profile,tmp_path):
    seen=[];native=adapter.NativeLTXAdapter(profile,asset_root=tmp_path,runner=lambda *a,**k:seen.append(k))
    native._run(['synthetic'],cwd=tmp_path,cancelled=lambda:False,timeout_seconds=600)
    assert seen[0]['timeout_seconds']==3000

def test_child_environment_does_not_forward_tokens_or_credentials(profile,tmp_path,placement,monkeypatch):
    monkeypatch.setenv('HF_TOKEN','private-credential-must-not-pass');monkeypatch.setenv('AWS_SECRET_ACCESS_KEY','private-credential-must-not-pass');seen={}
    class Child:
        returncode=0
        def __init__(self,*args,**kwargs):
            import io
            seen.update(kwargs);self.stderr=io.BytesIO(b'')
        def poll(self):return 0
    monkeypatch.setattr(adapter.subprocess,'Popen',Child)
    native=adapter.NativeLTXAdapter(profile,asset_root=tmp_path);native._run(['synthetic'],cwd=tmp_path,cancelled=lambda:False,timeout_seconds=1)
    assert not any(key in seen['env']for key in('HF_TOKEN','AWS_SECRET_ACCESS_KEY','TULSHE_CONDITIONED_TOKEN_FILE'))
    assert seen['env']['CUDA_VISIBLE_DEVICES']=='0'and seen['env']['NVIDIA_VISIBLE_DEVICES']=='4'
    assert seen['env']['HF_HUB_OFFLINE']==seen['env']['TRANSFORMERS_OFFLINE']=='1'and seen['start_new_session']is True
    assert seen['env']['OMP_NUM_THREADS']=='4'and seen['env']['TULSHE_TORCH_INTEROP_THREADS']=='2'
    assert seen['env']['USER']==seen['env']['LOGNAME']=='tulshe-ltx25'and seen['env']['TORCHINDUCTOR_CACHE_DIR']=='/tmp/inductor'

def test_cancel_kills_and_waits_only_the_original_native_process_group(profile,tmp_path,placement,monkeypatch):
    import io,signal
    seen=[];state={'polls':0,'stopped':False,'cancelled_checks':0}
    class Child:
        pid=424242;returncode=None
        def __init__(self,*a,**k):self.stderr=io.BytesIO(b'');seen.append('one-native-dispatch')
        def poll(self):return -9 if state['stopped']else None
        def wait(self,timeout):seen.append(('wait',timeout));state['stopped']=True;self.returncode=-9
    def stop(pid,sig):seen.append(('kill-group',pid,sig));state['stopped']=True
    def cancelled():state['cancelled_checks']+=1;return state['cancelled_checks']>1
    monkeypatch.setattr(adapter.subprocess,'Popen',Child);monkeypatch.setattr(adapter.os,'killpg',stop)
    native=adapter.NativeLTXAdapter(profile,asset_root=tmp_path)
    with pytest.raises(InterruptedError):native._run(['synthetic'],cwd=tmp_path,cancelled=cancelled,timeout_seconds=1)
    assert seen==['one-native-dispatch',('kill-group',424242,signal.SIGKILL),('wait',10)]and native.cleanup_failed is False

def test_immutable_timeout_stops_original_without_retry(profile,tmp_path,placement,monkeypatch):
    import io
    state={'clock':0,'stop':False,'dispatches':0,'waits':0}
    class Child:
        pid=424243;returncode=None
        def __init__(self,*a,**k):self.stderr=io.BytesIO(b'');state['dispatches']+=1
        def poll(self):return -9 if state['stop']else None
        def wait(self,timeout):state['waits']+=1;self.returncode=-9
    def clock():state['clock']+=3001;return state['clock']
    def stop(pid,sig):assert pid==424243;state['stop']=True
    monkeypatch.setattr(adapter.subprocess,'Popen',Child);monkeypatch.setattr(adapter.time,'monotonic',clock);monkeypatch.setattr(adapter.os,'killpg',stop)
    native=adapter.NativeLTXAdapter(profile,asset_root=tmp_path)
    with pytest.raises(MediaError)as error:native._run(['synthetic'],cwd=tmp_path,cancelled=lambda:False,timeout_seconds=999999)
    assert error.value.code=='INFERENCE_TIMEOUT'and state['dispatches']==state['waits']==1

def test_generation_preserves_master_and_uses_exact_physical_lock(profile,tmp_path,placement,monkeypatch):
    seen=[]
    @contextmanager
    def physical(path,**kwargs):seen.append(path);yield;kwargs.get('synchronize',lambda:None)()
    monkeypatch.setattr(runtime,'serial',physical);monkeypatch.setattr(runtime,'configure_cpu_threads',lambda:{'intra_op':4,'inter_op':2});monkeypatch.setattr(runtime,'synchronize_loaded_cuda',lambda:None)
    original=b'synthetic-scoped-original-bytes';checksum=hashlib.sha256(original).hexdigest()
    def generate(prompt,path,**kwargs):
        assert kwargs['master'].path.read_bytes()==original and kwargs['cancelled']()is False
        return {'sha256':'a'*64,'size_bytes':1024}
    fake=SimpleNamespace(cleanup_failed=False,generate=generate)
    gen=runtime.NativeLTXGenerator(profile,root=tmp_path/'inputs',adapter=fake)
    monkeypatch.setattr(gen,'validate',lambda body:{'seed':42,'num_inference_steps':30})
    body={'job_id':'synthetic-job','workspace_id':'synthetic-workspace','prompt':'Original synthetic prompt',
        'conditioning_refs':{'master':{'asset_id':'synthetic-master','mime_type':'audio/wav','sha256':checksum,'size_bytes':len(original)}},
        'assets':{'master':base64.b64encode(original).decode()},'master_offset_ms':0}
    result=gen.generate_job(body,tmp_path/'output.mp4',cancelled=lambda:False)
    assert seen==['/shared/gpu4.lock']and result['physical_device']==4 and result['resource_pool_id']=='gpu-image'
    assert result['master_source_sha256']==checksum and result['master_source_unchanged']is True and result['master_audio_preserved']is False
    assert not list(gen.root.iterdir())

def test_process_drain_failure_fences_device_and_readiness(profile,tmp_path,placement,monkeypatch):
    from services.workers.gpu_device import serial,fenced
    monkeypatch.setattr(runtime,'configure_cpu_threads',lambda:{'intra_op':4,'inter_op':2});monkeypatch.setattr(runtime,'synchronize_loaded_cuda',lambda:None)
    native=SimpleNamespace(cleanup_failed=True);gen=runtime.NativeLTXGenerator(profile,root=tmp_path/'inputs',adapter=native);path=tmp_path/'gpu4.lock'
    with pytest.raises(RuntimeError,match='GPU_DEVICE_FENCED'):
        with serial(path,synchronize=gen._drain):pass
    assert fenced(path)and gen.health()['ready']is False

def test_restart_prunes_only_owned_abandoned_payloads_and_never_reinfers(tmp_path):
    inputs=tmp_path/'inputs';inputs.mkdir();gen=SimpleNamespace(root=inputs,health=lambda:{'ready':True})
    root=tmp_path/'attempts';store=ConditionedStore(root,gen);store.save({'request_id':'old','workspace_id':'workspace','state':'processing'})
    private=root/'conditioned-abandoned';private.mkdir();(private/'master.wav').write_bytes(b'private')
    outside=tmp_path/'outside';outside.mkdir();(outside/'keep').write_bytes(b'keep');(root/'conditioned-symlink').symlink_to(outside,target_is_directory=True)
    store.owner.close();app=startup_app(gen,root,'synthetic-service-token-'+'x'*48)
    try:
        assert app.state.store.get('old','workspace')['state']=='failed'and app.state.abandoned_payloads_removed==1
        assert not private.exists()and(root/'conditioned-symlink').is_symlink()and(outside/'keep').read_bytes()==b'keep'
    finally:app.state.store.owner.close()

def test_failure_diagnostic_contains_only_bounded_code_locations():
    from .conditioned_ltx_worker import safe_diagnostic
    try:raise RuntimeError('private prompt and secret token must never be logged')
    except RuntimeError as error:value=safe_diagnostic(error)
    assert adapter.validate_diagnostic(value)==value and len(json.dumps(value).encode())<=4096
    assert 'private prompt'not in json.dumps(value)and 'secret token'not in json.dumps(value)
    assert all('/'not in frame['file']and set(frame)=={'file','function','line'}for frame in value['frames'])
    assert adapter.validate_diagnostic({**value,'message':'private'})is None
    assert adapter.validate_diagnostic({**value,'frames':[{'file':'/private/file.py','function':'run','line':1}]})is None
