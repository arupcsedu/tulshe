"""CPU-only prerequisite-probe ownership and failure-fencing checks."""
from contextlib import contextmanager
import os
from pathlib import Path
import pytest
from infra.gpu import ltx_campaign_probe as probe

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
