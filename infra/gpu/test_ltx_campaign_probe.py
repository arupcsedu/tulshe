"""CPU-only prerequisite-probe ownership and failure-fencing checks."""
from contextlib import contextmanager
import os
from pathlib import Path
from types import SimpleNamespace
import pytest
from infra.gpu import ltx_campaign_probe as probe

@pytest.fixture(autouse=True)
def context_guard_is_separate_from_these_post_stop_fault_controls(monkeypatch):
 monkeypatch.setattr(probe,'assert_pre_eviction_contexts',lambda *_:{'synthetic_guard':'separately-tested'})

def test_private_proof_is_immutable_bounded_and_rejects_links(tmp_path):
 tmp_path.chmod(0o700);path=tmp_path/'receipt.json';probe.write(path,{'status':'completed'})
 assert probe.load(path)=={'status':'completed'}
 with pytest.raises(FileExistsError):probe.write(path,{'status':'changed'})
 with pytest.raises(ValueError):probe.load(path,limit=2)
 path.chmod(0o644)
 with pytest.raises(ValueError):probe.load(path)
 path.chmod(0o600);linked=tmp_path/'linked.json';linked.symlink_to(path)
 with pytest.raises(OSError):probe.load(linked)

class GPU:
 def __init__(self):self.events=[]
 @contextmanager
 def admission_maintenance(self,device):
  assert device==4;self.events.append('admission_blocked')
  try:yield
  finally:self.events.append('maintenance_released')
 def fence_controller(self,device,value):
  assert device==4 and value['native_action_id']=='original';self.events.append('persistent_fault')

@pytest.mark.parametrize('state',[
 {'start_sent':True,'drained':False},
 {'peer_evicted':True,'restored':False},
 {'start_sent':True,'drained':True,'peer_evicted':True,'restored':False},
])
def test_uncertain_cuda_or_restore_is_fenced_before_admission_reopens(state):
 gpu=GPU()
 with pytest.raises(RuntimeError):
  with probe.maintained(gpu,{'native_action_id':'original',**state}):raise RuntimeError('injected')
 assert gpu.events==['admission_blocked','persistent_fault','maintenance_released']

@pytest.mark.parametrize('state',[
 {},
 {'start_sent':False,'peer_evicted':False},
 {'start_sent':True,'drained':True,'peer_evicted':True,'restored':True},
])
def test_preflight_or_already_drained_restored_failure_does_not_create_false_gpu_fault(state):
 gpu=GPU()
 with pytest.raises(RuntimeError):
  with probe.maintained(gpu,{'native_action_id':'original',**state}):raise RuntimeError('injected')
 assert gpu.events==['admission_blocked','maintenance_released']

def test_probe_source_closure_binds_native_runner_and_engine():
 files=probe.source_files()
 assert {'infra/gpu/ltx_campaign_probe.py','ml/ltx_lab/campaign.py','ml/ltx_lab/campaign_engine.py','ml/ltx_lab/kubric.py'}<=set(files)
 assert all(probe.SHA.fullmatch(value)for value in files.values())
 assert not any(name.startswith('.data/')or 'credentials'in name for name in files)

def checkpoint_fixture(tmp_path):
 from ml.ltx_lab import campaign,spec
 records=[]
 for index,split in [(0,'train'),(1,'validation')]:
  records.append({'dataset_id':campaign.DATASET_ID,'sample_id':f'scn{index:05d}-cam00','group_id':f'scn{index:05d}','split':split,'caption_minimal':'Synthetic scene.','caption_structured':'Synthetic scene with camera.','camera':{'motion_class':'static'},'camera_windows':{str(n):{'motion_class':'static','caption':'The camera remains static.'}for n in [17,49,60]}})
 config=campaign.freeze_run('S00',records,'a'*64,steps=2,validation_ids=[records[-1]['sample_id']],max_wall_seconds=1200,max_output_bytes=1024**3)
 path=tmp_path/'checkpoint';path.mkdir(mode=0o700)
 for name in ['weights.safetensors','state.pt']:
  (path/name).write_bytes(b'Bounded synthetic hash fixture; not tensor-resume evidence.');(path/name).chmod(0o600)
 files={name:{'sha256':spec.file_sha(path/name),'size_bytes':(path/name).stat().st_size}for name in ['weights.safetensors','state.pt']}
 manifest={'schema_version':'ltx-kubric-checkpoint-v1',**{key:config[key]for key in ['config_digest','recipe_digest','dataset_digest','records_digest']},'step':1,'sample_order_digest':spec.digest(campaign.training_order(records,config['recipe'],config['steps'])),'files':files,'resume_qualification':False}
 probe.write(path/'manifest.json',manifest)
 return path,config,records

def test_resume_intent_binds_original_config_order_files_and_checkpoint(tmp_path):
 path,config,records=checkpoint_fixture(tmp_path);value=probe.resume_identity(path,config,records)
 assert value['step']==1 and value['manifest_sha256']==probe.file_sha(path/'manifest.json')
 (path/'state.pt').write_bytes(b'Changed state')
 with pytest.raises(ValueError):probe.resume_identity(path,config,records)

def test_resume_refuses_public_or_missing_checkpoint_without_creating_source(tmp_path):
 path,config,records=checkpoint_fixture(tmp_path);(path/'state.pt').chmod(0o644)
 with pytest.raises(ValueError):probe.resume_identity(path,config,records)
 missing=tmp_path/'missing'
 with pytest.raises(ValueError):probe.resume_identity(missing,config,records)
 assert not missing.exists()

def test_resume_refuses_another_configuration_or_symlinked_source(tmp_path):
 from ml.ltx_lab import campaign
 path,config,records=checkpoint_fixture(tmp_path)
 other=campaign.freeze_run('S02',records,'a'*64,steps=2,validation_ids=[records[-1]['sample_id']],max_wall_seconds=1200,max_output_bytes=1024**3)
 with pytest.raises(ValueError):probe.resume_identity(path,other,records)
 link=tmp_path/'link';link.symlink_to(path,target_is_directory=True)
 with pytest.raises(ValueError):probe.resume_identity(link,config,records)

class PreparingGPU(GPU):
 def __init__(self):
  super().__init__();self.CELLS={'story-ltx':SimpleNamespace(device=4)}
 def attest_clone(self,key,row,record):
  assert key=='story-ltx'and row['Id']==record['id'];self.events.append('prior_attested')
 def hardware(self,device):
  assert device==4;self.events.append('hardware_checked');return 81919
 def assert_activation_faults_clear(self,device):
  assert device==4;self.events.append('faults_checked')

class PreparingDocker:
 def __init__(self,path,events,*,fail_stop=False):
  self.path=path;self.events=events;self.fail_stop=fail_stop;self.created=0;self.started=0
 def inspect(self,ident):return {'Id':ident,'State':{'Running':True,'StartedAt':'registered-prior-epoch'}}
 def stop(self,ident):
  intent=probe.load(self.path/'custody-intent.json')
  assert intent['prior_profile']=='story-ltx'and intent['prior_record']['id']==ident
  assert intent['phase']=='before_peer_stop';self.events.append('peer_stop_sent')
  if self.fail_stop:raise RuntimeError('injected unknown stop acknowledgement')
 def create(self,*args):self.created+=1;pytest.fail('Pre-admission failure must not create a CUDA container')
 def start(self,*args):self.started+=1;pytest.fail('Pre-admission failure must not start CUDA')

def preparing_fixture(tmp_path,*,fail_stop=False):
 tmp_path.chmod(0o700);(tmp_path/'inputs').mkdir(mode=0o700)
 intent={'native_action_id':'original','image_digest':'sha256:'+'a'*64,'device':4}
 probe.write(tmp_path/'inputs/intent.json',intent)
 gpu=PreparingGPU();docker=PreparingDocker(tmp_path,gpu.events,fail_stop=fail_stop)
 deployed={'cells':{'story-ltx':{'id':'preserved-cell','image':'sha256:'+'b'*64,'fingerprint':'c'*64}}}
 state={'native_action_id':'original','start_sent':False,'peer_evicted':False,'drained':False,'restored':False}
 return gpu,docker,deployed,intent,state

@pytest.mark.parametrize('boundary',['stop','drain'])
def test_prior_identity_is_durable_before_failed_stop_or_drain_and_fences_admission(tmp_path,monkeypatch,boundary):
 gpu,docker,deployed,intent,state=preparing_fixture(tmp_path,fail_stop=boundary=='stop')
 def drain(device):
  assert device==4;assert probe.load(tmp_path/'custody-intent.json')['prior_record']==deployed['cells']['story-ltx']
  gpu.events.append('drain_checked');raise ValueError('PROBE_PREPARATION_DRAIN_UNCONFIRMED')
 monkeypatch.setattr(probe,'wait_drained',drain)
 with pytest.raises((RuntimeError,ValueError)):
  with probe.maintained(gpu,state):probe.prepare_peer(gpu,docker,tmp_path,deployed,intent,state)
 assert (tmp_path/'custody-intent.json').is_file()
 assert state['peer_evicted']is True and state['start_sent']is False
 assert docker.created==docker.started==0 and 'hardware_checked'not in gpu.events
 assert gpu.events[-2:]==['persistent_fault','maintenance_released']

def test_verified_drain_precedes_hardware_and_has_no_implicit_gpu_admission(tmp_path,monkeypatch):
 gpu,docker,deployed,intent,state=preparing_fixture(tmp_path)
 def drain(device):gpu.events.append('drain_verified')
 monkeypatch.setattr(probe,'wait_drained',drain)
 result=probe.prepare_peer(gpu,docker,tmp_path,deployed,intent,state)
 assert result['prior_profile']=='story-ltx'
 assert gpu.events==['prior_attested','peer_stop_sent','drain_verified','faults_checked','hardware_checked']
 assert state['prior_drained']is True and state['stage']=='preparation_complete'
 assert state['start_sent']is False and docker.created==docker.started==0

def test_failed_custody_intent_write_cannot_evict_prior_peer(tmp_path,monkeypatch):
 gpu,docker,deployed,intent,state=preparing_fixture(tmp_path)
 def failed_write(*args):raise OSError('storage unavailable')
 monkeypatch.setattr(probe,'write',failed_write)
 with pytest.raises(OSError):probe.prepare_peer(gpu,docker,tmp_path,deployed,intent,state)
 assert gpu.events==['prior_attested']and state['peer_evicted']is False

class Clock:
 def __init__(self):self.now=0.
 def monotonic(self):return self.now
 def sleep(self,seconds):self.now+=seconds

def test_drain_wait_retries_only_readonly_pid_queries_and_respects_deadline(monkeypatch):
 clock=Clock();calls=[]
 monkeypatch.setattr(probe.time,'monotonic',clock.monotonic);monkeypatch.setattr(probe.time,'sleep',clock.sleep)
 def query(command,**kwargs):
  calls.append((command,kwargs['timeout']));assert command==['nvidia-smi','-i','4','--query-compute-apps=pid','--format=csv,noheader,nounits']
  clock.now+=kwargs['timeout'];raise probe.subprocess.TimeoutExpired(command,kwargs['timeout'])
 monkeypatch.setattr(probe.subprocess,'check_output',query)
 with pytest.raises(ValueError,match='PROBE_PREPARATION_DRAIN_UNCONFIRMED'):probe.wait_drained(4)
 assert clock.now==30 and len(calls)==3 and calls[-1][1]<10

def test_drain_wait_allows_transient_context_disappearance_without_signals(monkeypatch):
 clock=Clock();outputs=iter(['12345\n','12345\n',''])
 monkeypatch.setattr(probe.time,'monotonic',clock.monotonic);monkeypatch.setattr(probe.time,'sleep',clock.sleep)
 monkeypatch.setattr(probe.subprocess,'check_output',lambda *args,**kwargs:next(outputs))
 probe.wait_drained(4)
 assert clock.now==pytest.approx(.2)

def test_host_failure_receipt_keeps_original_identity_and_never_exposes_exception_text(tmp_path):
 gpu,docker,deployed,intent,state=preparing_fixture(tmp_path)
 state.update(peer_evicted=True,stage='preparation_drain_wait')
 probe.host_failure(tmp_path,intent,state,RuntimeError('private service secret must stay out of receipts'))
 value=probe.load(tmp_path/'host-failure.json')
 assert value['native_action_id']=='original'and value['status_only']is True
 assert value['error_code']=='PROBE_HOST_FAILURE'and value['start_sent']is False
 assert 'secret'not in (tmp_path/'host-failure.json').read_text()
 with pytest.raises(FileExistsError):probe.host_failure(tmp_path,intent,state,ValueError('PROBE_DIFFERENT_FAILURE'))

def test_new_peer_fault_after_stop_blocks_hardware_and_cuda_even_when_pid_query_drains(tmp_path,monkeypatch):
 gpu,docker,deployed,intent,state=preparing_fixture(tmp_path)
 monkeypatch.setattr(probe,'wait_drained',lambda *_:None)
 def fault(device):raise RuntimeError('Original peer left a persistent fault')
 monkeypatch.setattr(gpu,'assert_activation_faults_clear',fault)
 with pytest.raises(RuntimeError):
  with probe.maintained(gpu,state):probe.prepare_peer(gpu,docker,tmp_path,deployed,intent,state)
 assert 'hardware_checked'not in gpu.events and docker.created==docker.started==0
 assert probe.load(tmp_path/'custody-intent.json')['prior_profile']=='story-ltx'
 assert gpu.events[-2:]==['persistent_fault','maintenance_released']
