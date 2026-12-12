"""Target budgets, scoped measured progress and fail-closed placement recovery."""
from contextlib import contextmanager
from pathlib import Path
import json,types
import pytest
from . import conditioned_native_runtime as runtime
from .conditioned import ConditionedProfile
from .validation import MediaError

def generator(tmp_path,target='wan22-performer',adapter=None):
 profile=ConditionedProfile(target,Path('/weights'),Path('/source'),'0'*64,'sha256:'+'1'*64)
 return runtime.GPU1ConditionedGenerator(profile,root=tmp_path/'inputs',adapter=adapter or types.SimpleNamespace(cleanup_failed=False))

def test_target_execution_budget_cannot_be_borrowed_by_another_profile(tmp_path):
 from .conditioned_registry import execution_seconds
 assert generator(tmp_path/'wan').health()['max_execution_seconds']==3000
 assert generator(tmp_path/'audio','kandinsky6-master-audio').health()['max_execution_seconds']==600
 with pytest.raises(MediaError):runtime.execution_seconds('kandinsky6-image')
 with pytest.raises(MediaError):runtime.execution_seconds('arbitrary')
 assert execution_seconds('wan22-performer')==3000 and execution_seconds('kandinsky6-master-audio')==600
 assert execution_seconds('kandinsky6-image')==600 and execution_seconds('ltx25-audio')==3000
 with pytest.raises(MediaError):execution_seconds('arbitrary')

@pytest.mark.parametrize('target,elapsed,expired',[('kandinsky6-master-audio',601,True),('wan22-performer',601,False),('wan22-performer',3001,True)])
def test_actual_generation_guard_uses_only_trusted_target_policy(tmp_path,monkeypatch,target,elapsed,expired):
 state={'clock':0};monkeypatch.setattr(runtime.time,'monotonic',lambda:state['clock'])
 @contextmanager
 def physical(*args,**kwargs):yield
 monkeypatch.setattr(runtime,'serial',physical)
 def run(*args,**kwargs):state['clock']=elapsed;assert kwargs['cancelled']() is False;return {}
 gen=generator(tmp_path,target,types.SimpleNamespace(generate=run));monkeypatch.setattr(gen,'validate',lambda body:{'seed':42,'num_inference_steps':40})
 body={'job_id':'job_policy','workspace_id':'workspace_policy','conditioning_refs':{},'assets':{},'performer_consent':None,'prompt':'Synthetic private text.','master_offset_ms':0}
 if expired:
  with pytest.raises(MediaError) as error:gen.generate_job(body,tmp_path/'out',cancelled=lambda:False)
  assert error.value.code=='INFERENCE_TIMEOUT'
 else:gen.generate_job(body,tmp_path/'out',cancelled=lambda:False)
 if target=='wan22-performer':assert gen.adapter.progress.__closure__ is None # no accepted prompt/base64 body retained on the persistent adapter.

def test_progress_is_job_scoped_monotonic_and_contains_no_input_metadata(tmp_path):
 gen=generator(tmp_path);gen._progress('job_one','preparing',begin=True);gen._progress('job_one','denoising',16)
 assert gen.health()['native_progress']=={'job_id':'job_one','phase':'denoising','forward_returns':16,'total_forwards':80}
 with pytest.raises(MediaError):gen._progress('job_one','denoising',15)
 for count in [-1,True,81]:
  with pytest.raises(MediaError):gen._progress('job_one','denoising',count)
 gen._progress('job_two','preparing',begin=True);gen._progress('job_one','encoding',80);gen._terminal_progress('job_one','failed')
 assert gen.health()['native_progress']=={'job_id':'job_two','phase':'preparing','forward_returns':0,'total_forwards':80}
 gen._terminal_progress('job_two','cancelled');assert gen.health()['native_progress']['phase']=='cancelled'
 assert set(gen.health()['native_progress'])=={'job_id','phase','forward_returns','total_forwards'}

def test_failed_native_offload_fences_the_shared_device_before_physical_unlock(tmp_path,monkeypatch):
 from services.workers.gpu_device import serial,fenced
 gen=generator(tmp_path,adapter=types.SimpleNamespace(cleanup_failed=True));monkeypatch.setattr(runtime,'synchronize_loaded_cuda',lambda:None)
 path=tmp_path/'gpu1.lock'
 with pytest.raises(RuntimeError,match='GPU_DEVICE_FENCED'):
  with serial(path,synchronize=gen._drain):pass
 assert fenced(path) and gen.health()['ready'] is False
 assert json.loads(Path(str(path)+'.poison').read_text())['error_class']=='RuntimeError'

@pytest.mark.parametrize('budget',[600,3001,'3000',True,None])
def test_unapproved_private_configuration_budget_fails_before_transport(tmp_path,budget):
 from .conditioned_registry import configuration
 from .test_conditioned_activation import wan_health
 key=tmp_path/'service.token';key.write_text('synthetic-private-key-'+'x'*40)
 config={**wan_health(),'enabled':True,'base_url':'http://127.0.0.1:19999','token_file':str(key)}
 if budget is None:config.pop('max_execution_seconds')
 else:config['max_execution_seconds']=budget
 path=tmp_path/'runtime.json';path.write_text(json.dumps({'schema_version':'1.0.0','targets':{'wan22-performer':config}}))
 with pytest.raises(MediaError):configuration('wan22-performer',runtime_file=path)
