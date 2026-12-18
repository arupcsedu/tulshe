"""CPU orchestration fault/concurrency tests; never claim native verification."""
from contextlib import contextmanager
from copy import deepcopy
from threading import Barrier,Lock
import base64
import json
from pathlib import Path
import pytest
from services.api import model_lab as lab
from services.api.db import digest
from services.api.test_model_lab import ready
from . import orchestrator as flow
from .agent_jobs import parse,AgentFailure
from .roles import ROLE_IDS,manifest

def row():
 cfg=lab.configuration({'request_id':'test-one'},ready())
 return {'id':'experiment-one','workspace_id':'workspaceA','operator_id':'operator','config':cfg,'config_sha256':digest(cfg)}

class Calls:
 def __init__(self,revise=False,block=False):self.log=[];self.lock=Lock();self.barriers={};self.revise=revise;self.block=block
 def call(self,role,slot,round,packet):
  with self.lock:self.log.append((role,slot,round,packet))
  if role!='master':
   phase=slot.rsplit('-'+role,1)[0]
   with self.lock:barrier=self.barriers.setdefault(phase,Barrier(3))
   barrier.wait(timeout=3)
  verdict='block'if self.block and slot=='master-execute'else'revise'if self.revise and slot.startswith('verify-')else'accept'
  return {'role':role,'summary':'Explicit CPU test decision, not a model response.','verdict':verdict,'feedback':['Bounded next-version plan.']if verdict=='revise'else[],'next_task':'block'if verdict=='block'else'revise'if verdict=='revise'else'execute'if slot.startswith('master-execute')else'complete','evidence':{'canonical_job_id':'fixture-'+slot}}

@pytest.fixture
def api(monkeypatch,tmp_path):
 log=[]
 for method in ('decide','native_state','register_candidate','record_measurements','finish'):
  monkeypatch.setattr(lab,method,lambda *a,_method=method,**k:log.append((_method,a,k)))
 monkeypatch.setattr(lab,'reserve_native',lambda *a,**k:{'execution_state':'planned'})
 monkeypatch.setattr(lab,'calls',lambda *a:list(range(9)))
 monkeypatch.setattr(flow.verifier_checks,'run',lambda role,packet:{'method':'explicit-cpu-test-receipt','checks':{'fixture':True},'passed':True,'digest':'d'*64})
 @contextmanager
 def tx():yield None
 monkeypatch.setattr(flow,'transaction',tx)
 monkeypatch.setattr(flow.config,'DATA_ROOT',tmp_path)
 return log

def native(row,config,authority,**kwargs):
 authority();raw=b'CPU test adapter bytes, not actual tensors';sha=__import__('hashlib').sha256(raw).hexdigest()
 return {'result':{'artifacts':[{'path':'adapter_model.safetensors','sha256':sha,'size_bytes':len(raw),'role':'adapter'}],'adapter_sha256':sha,'training':{'updates':2},'timing':{'wall_seconds':1},'quality_qualified':False,'full_state_resume_supported':False},'bundle':{'adapter_model.safetensors':base64.b64encode(raw).decode()},'canonical_measurements':[],'receipt_sha256':'b'*64}

def test_all_seven_real_role_boundaries_parallel_and_native_once(api):
 client=Calls();native_calls=[]
 def execute(*a,**k):native_calls.append(1);return native(*a,**k)
 flow.Orchestrator(row(),lambda:None,client=client,native=execute).run()
 assert set(x[0]for x in client.log)==set(ROLE_IDS)
 assert len(client.log)==9 and len(native_calls)==1
 assert [x[1][2]for x in api if x[0]=='native_state']==['preparing','running','restoring','done']
 assert api[-1][0]=='finish'and api[-1][1][1]=='completed'

def test_verifier_feedback_reaches_developers_without_retraining_same_version(api):
 client=Calls(revise=True);flow.Orchestrator(row(),lambda:None,client=client,native=native).run()
 assert len(client.log)==16
 updates=[x for x in client.log if x[1].startswith('feedback-')and x[0]in flow.DEVELOPERS]
 assert len(updates)==3 and all('verifier_feedback'in x[3]for x in updates)
 assert len([x for x in api if x[0]=='register_candidate'])==1

def test_master_block_prevents_gpu_action(api):
 flow.Orchestrator(row(),lambda:None,client=Calls(block=True),native=lambda *_a,**_k:pytest.fail('Blocked GPU operation')).run()
 assert not any(x[0]=='native_state'for x in api)
 assert api[-1][1][1]=='blocked'

def test_failed_executed_verifier_check_cannot_be_overridden_by_model(api,monkeypatch):
 monkeypatch.setattr(flow.verifier_checks,'run',lambda role,packet:{'method':'explicit-cpu-test-receipt','checks':{'fixture':role!='training_verifier'},'passed':role!='training_verifier','digest':'d'*64})
 client=Calls();flow.Orchestrator(row(),lambda:None,client=client,native=native).run()
 assert api[-1][0]=='finish'and api[-1][1][1]=='blocked'
 packets=[x[3]for x in client.log if x[0]=='training_verifier']
 assert packets and packets[0]['role_tests']['passed']is False

def test_unknown_native_ack_retains_fence_and_cannot_complete(api):
 def unknown(*a,**k):raise TimeoutError()
 with pytest.raises(flow.NativeUncertain):flow.Orchestrator(row(),lambda:None,client=Calls(),native=unknown).run()
 assert api[-1][0]=='native_state'and api[-1][1][2]=='uncertain'
 assert not any(x[0]in {'register_candidate','finish'}for x in api)

def test_completed_native_recovery_never_moves_custody_backwards(api,monkeypatch):
 monkeypatch.setattr(lab,'reserve_native',lambda *a,**k:{'execution_state':'done'})
 flow.Orchestrator(row(),lambda:None,client=Calls(),native=native).run()
 assert not any(x[0]=='native_state'for x in api)
 assert api[-1][0]=='finish'and api[-1][1][1]=='completed'

def test_confirmed_native_failure_restores_before_failure_is_reported(api):
 class DrainedFailure(ValueError):native_terminal=True;receipt_sha256='c'*64;code='CPU_FIXTURE_FAILED'
 def fail(*a,**k):raise DrainedFailure()
 with pytest.raises(DrainedFailure):flow.Orchestrator(row(),lambda:None,client=Calls(),native=fail).run()
 assert [x[1][2]for x in api if x[0]=='native_state']==['preparing','running','restoring','done']
 assert not any(x[0]=='register_candidate'for x in api)

def test_artifact_failure_occurs_after_native_restoration(api,monkeypatch):
 monkeypatch.setattr(flow,'persist_artifacts',lambda *_:(_ for _ in()).throw(ValueError('Artifact integrity failure')))
 with pytest.raises(ValueError,match='integrity'):flow.Orchestrator(row(),lambda:None,client=Calls(),native=native).run()
 assert [x[1][2]for x in api if x[0]=='native_state'][-2:]==['restoring','done']
 assert not any(x[0]=='register_candidate'for x in api)

@pytest.mark.parametrize('change',[lambda x:x['policy'].update(devices=[0,1]),lambda x:x['dataset'].update(digest='a'*64),lambda x:x['policy'].update(production_eligible=True)])
def test_preflight_blocks_foreign_scope(change):
 value=row()['config'];change(value)
 with pytest.raises(AgentFailure):flow.checks(value)

def test_private_artifact_manifest_and_corruption(api,tmp_path):
 item=row();packet=native(item,item['config'],lambda:None)
 proof=flow.persist_artifacts(item,packet);assert proof['count']==1
 folder=tmp_path/'model-lab'/item['id']/'artifacts';saved=json.loads((folder/'manifest.json').read_text())
 assert saved['workspace_id']=='workspaceA'and saved['files'][0]['filename']=='adapter_model.safetensors'
 assert flow.persist_artifacts(item,packet)==proof
 (folder/'adapter_model.safetensors').write_bytes(b'corrupt')
 with pytest.raises(ValueError,match='CONFLICT'):flow.persist_artifacts(item,packet)

@pytest.mark.parametrize('name',['../escape','/absolute','a/b','..'])
def test_artifact_paths_are_closed(api,name):
 item=row();packet=native(item,item['config'],lambda:None);packet['result']['artifacts'][0]['path']=name
 with pytest.raises(ValueError):flow.persist_artifacts(item,packet)

def test_agent_structured_boundary_rejects_code_or_unbounded_feedback():
 valid={'role':'master','summary':'Bounded engineering decision.','verdict':'accept','feedback':[],'next_task':'execute'}
 assert parse(json.dumps(valid),'master')==valid
 for bad in [dict(valid,role='developer'),dict(valid,command='sh'),dict(valid,feedback=['x']*5),dict(valid,next_task='run_shell'),dict(valid,next_task='block')]:
  with pytest.raises(AgentFailure):parse(json.dumps(bad),'master')
 with pytest.raises(AgentFailure):parse('I executed every test.','master')

def test_seven_separate_versioned_skills():
 roles=manifest();assert len(roles)==7 and {x['id']for x in roles}==set(ROLE_IDS)
 assert len({x['skill_file']for x in roles})==7 and all(len(x['skill_sha256'])==64 for x in roles)
