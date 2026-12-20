"""CPU orchestration tests; stub receipts are never native qualification."""
from contextlib import contextmanager
from copy import deepcopy
import hashlib
import pytest
from services.api import model_lab as lab
from services.api.db import digest
from . import production_orchestrator as flow
from .test_orchestrator import Calls


def row():
 pair={'approved_pair_id':'cpu-pair','campaign_id':'current-campaign','head_epoch':2,
  'source_adapter_campaign_id':'historical-campaign','source_adapter_dataset_digest':'a'*64,
  'dataset_digest':'b'*64,'adapter_sha256':'c'*64,'approval_digest':'d'*64,'prompt':'Original CPU geometry fixture, no model-generated video.','prompt_digest':'e'*64,
  'reference_asset_id':None,'reference_digest':None,'settings_digest':'f'*64,
  'parameters':{'duration_seconds':5,'resolution':'480p','aspect_ratio':'16:9','seed':42},
  'command_schema_version':2,'command_digests':{'baseline':'1'*64,'candidate':'2'*64},'base':lab.base_pins(),
  'quality_qualified':False,'release_qualified':False}
 cfg={'operation':'production_evaluation','production':pair,'base':lab.base_pins(),
  'policy':{'purpose':'noncommercial_research','production_eligible':False,'devices':[0,4],'agent_call_limit':9}}
 return {'id':'lab_'+'0'*32,'workspace_id':'workspaceA','operation':'production_evaluation','config':cfg,'config_sha256':digest(cfg)}


class Children:
 def __init__(self):self.create_calls=0;self.observations=0;self.cancelled=[];self.failed=False
 def create_children(self,conn,row):self.create_calls+=1
 def observe(self,conn,row):
  self.observations+=1
  jobs={'baseline':{'id':'real-shape-cpu-fixture-base','state':'completed','asset_id':'asset-base','output_sha256':'3'*64}}
  state='pending'
  if self.observations>=2:
   jobs['candidate']={'id':'real-shape-cpu-fixture-candidate','state':'failed'if self.failed else'completed','asset_id':'asset-candidate','output_sha256':'4'*64}
   state='failed'if self.failed else'completed'
  return {'state':state,'jobs':jobs,'evidence':{'paired_native_completed':state=='completed','quality_qualified':False,'release_qualified':False}}
 def cancel_for_experiment(self,conn,ident):self.cancelled.append(ident)


@pytest.fixture
def api(monkeypatch):
 log=[]
 for name in ('decide','finish'):
  monkeypatch.setattr(lab,name,lambda *args,_name=name,**kwargs:log.append((_name,args,kwargs)))
 monkeypatch.setattr(lab,'authority',lambda *args,**kwargs:True)
 monkeypatch.setattr(lab,'event',lambda *args,**kwargs:None)
 for name in ('reserve_native','native_state','register_candidate','record_measurements'):
  monkeypatch.setattr(lab,name,lambda *args,_name=name,**kwargs:pytest.fail('Production called training API: '+_name))
 @contextmanager
 def tx():yield None
 monkeypatch.setattr(flow,'transaction',tx)
 # These explicit orchestration stubs have no canonical database. The real
 # persisted admission/cleanup boundary is tested in owned PostgreSQL.
 from services.api import model_lab_phase_timing
 monkeypatch.setattr(model_lab_phase_timing,'before_media_admission',lambda _:None)
 return log


def test_seven_parallel_roles_nine_calls_two_sequential_original_children_no_training(api):
 client=Calls();children=Children();flow.ProductionOrchestrator(row(),lambda:None,client=client,children=children,pause=lambda _:None).run()
 assert len(client.log)==9 and {call[0]for call in client.log}==lab.ROLE_IDS
 assert children.create_calls==children.observations==2 and children.cancelled==[]
 assert api[-1][0]=='finish'and api[-1][1][1]=='completed'
 assert all(call[3]['training_executed']is False for call in client.log)
 assert all(call[3]['role_tests']['passed']for call in client.log if call[0]in flow.VERIFIERS)


def test_master_block_creates_no_media_or_optimizer(api):
 children=Children();flow.ProductionOrchestrator(row(),lambda:None,client=Calls(block=True),children=children).run()
 assert children.create_calls==0 and api[-1][1][1]=='blocked'


def test_developer_block_is_binding_even_when_master_execute_accepts(api):
 client=Calls();original=client.call
 def evaluation_block(role,slot,round,packet):
  decision=original(role,slot,round,packet)
  if slot=='develop-evaluation_developer':decision.update(verdict='block',next_task='block')
  return decision
 client.call=evaluation_block;children=Children();value=row()
 value['config']['agent_capability_id']='text-qwen35-9b';value['config_sha256']=digest(value['config'])
 class Lane:
  def acquire(self,cycle):pass
  def cleanup(self):pass
 flow.ProductionOrchestrator(value,lambda:None,client=client,children=children,lane=Lane()).run()
 assert children.create_calls==0 and len(client.log)==5
 assert next(packet for role,slot,round,packet in client.log if slot=='develop-evaluation_developer')['operation']=='production_evaluation'
 assert api[-1][0]=='finish'and api[-1][1][1]=='blocked'


def test_failed_original_child_cancels_only_existing_jobs_and_never_replaces(api):
 children=Children();children.failed=True
 with pytest.raises(flow.AgentFailure):flow.ProductionOrchestrator(row(),lambda:None,client=Calls(),children=children,pause=lambda _:None).run()
 assert children.create_calls==2 and children.cancelled==[row()['id']]
 assert not any(item[0]=='finish'for item in api)


def test_lost_ack_propagates_and_only_original_children_are_cancelled(api):
 children=Children()
 def unknown(conn,row):raise TimeoutError('Acknowledgement uncertain')
 children.observe=unknown
 with pytest.raises(TimeoutError):flow.ProductionOrchestrator(row(),lambda:None,client=Calls(),children=children,pause=lambda _:None).run()
 assert children.create_calls==1 and children.cancelled==[row()['id']]


def test_source_or_output_check_failure_cannot_be_overridden_by_accepting_agents(api):
 children=Children();original=children.observe
 def broken(conn,row):
  result=original(conn,row)
  if 'candidate'in result['jobs']:result['jobs']['candidate'].pop('asset_id')
  return result
 children.observe=broken
 flow.ProductionOrchestrator(row(),lambda:None,client=Calls(),children=children,pause=lambda _:None).run()
 assert api[-1][1][1]=='blocked'


@pytest.mark.parametrize('change',[lambda cfg:cfg.update(operation='train_evaluate'),
 lambda cfg:cfg['production']['parameters'].update(duration_seconds=30),lambda cfg:cfg['policy'].update(devices=[0,1]),
 lambda cfg:cfg['production'].update(quality_qualified=True)])
def test_unapproved_scope_or_quality_promotion_fails_before_agents(change):
 cfg=row()['config'];change(cfg)
 with pytest.raises(flow.AgentFailure):flow.preflight(cfg)


def test_honest_full_canonical_builder_parameters_are_accepted():
 from services.workers.media.native import story_video_spec
 cfg=row()['config'];pair=cfg['production']
 pair['parameters']=story_video_spec.settings('video-ltx25',pair['prompt'],pair['parameters'])
 assert pair['parameters']['width']==854 and pair['parameters']['height']==480 and pair['parameters']['num_inference_steps']==30
 assert all(flow.preflight(cfg)['executed_checks'].values())


def test_model_lab_worker_dispatches_explicit_operation_without_training_bridge(api,monkeypatch):
 from . import worker
 calls=[]
 class Production:
  def __init__(self,row,guard):calls.append(row['operation'])
  def run(self):calls.append('production-run')
 monkeypatch.setattr(flow,'ProductionOrchestrator',Production)
 monkeypatch.setattr(worker,'Orchestrator',lambda *_:pytest.fail('Training dispatch selected'))
 monkeypatch.setattr(worker.bridge,'execute',lambda *_a,**_k:pytest.fail('Training native bridge called'))
 item=row();item['config']['policy']['max_wall_seconds']=300
 worker.execute(item)
 assert calls==['production_evaluation','production-run']


@pytest.mark.parametrize('done',[False,True])
def test_parent_cleanup_only_observes_original_canonical_children(api,monkeypatch,done):
 from . import worker
 calls=[]
 @contextmanager
 def tx():yield None
 monkeypatch.setattr(worker,'transaction',tx)
 monkeypatch.setattr(lab,'cleanup_authority',lambda *_:calls.append('lease-only'))
 monkeypatch.setattr(lab,'finish_cleanup',lambda *_:calls.append('finished'))
 monkeypatch.setattr(worker.bridge,'execute',lambda *_a,**_k:pytest.fail('Training native bridge called'))
 monkeypatch.setattr(worker.bridge,'restore',lambda *_a,**_k:pytest.fail('Parent attempted native restoration'))
 monkeypatch.setattr(flow.media,'cleanup_children',lambda *_:{'done':done})
 if done:worker.cleanup(row());assert calls==['lease-only','finished']
 else:
  with pytest.raises(worker.NativeUncertain):worker.cleanup(row())
  assert calls==['lease-only']


def test_nine_b_planning_cycles_are_cold_before_media_and_reacquired_for_verifiers(api):
 value=row();value['config']['agent_capability_id']='text-qwen35-9b';value['config_sha256']=digest(value['config']);events=[]
 class Lane:
  def acquire(self,cycle):events.append(('acquire',cycle))
  def release(self):events.append(('release',None))
  def cleanup(self):events.append(('cleanup',None))
 children=Children();original=children.create_children
 def create(conn,row):
  assert events==[('acquire','prepare'),('release',None)]
  return original(conn,row)
 children.create_children=create
 flow.ProductionOrchestrator(value,lambda:None,client=Calls(),children=children,pause=lambda _:None,lane=Lane()).run()
 assert events==[('acquire','prepare'),('release',None),('acquire','verify'),('cleanup',None)]
 assert api[-1][1][1]=='completed'

def test_nine_b_master_block_still_releases_only_owned_planning_lane(api):
 value=row();value['config']['agent_capability_id']='text-qwen35-9b';value['config_sha256']=digest(value['config']);events=[]
 class Lane:
  def acquire(self,cycle):events.append(('acquire',cycle))
  def cleanup(self):events.append(('cleanup',None))
 flow.ProductionOrchestrator(value,lambda:None,client=Calls(block=True),children=Children(),lane=Lane()).run()
 assert events==[('acquire','prepare'),('cleanup',None)]


def test_explicit_engineering_baseline_uses_nine_real_role_calls_and_one_original_native(api):
 value=row();cfg=value['config'];pair=cfg['production'];manifest=lab.role_manifest(required=True,scope='engineering-calibration-v1')
 cfg.update(engineering_qualification={'collection_id':'synthetic-original'},agents={
  'scope':'engineering-calibration-v1','manifest':manifest,'digest':digest(manifest)})
 cfg['policy'].update(purpose='noncommercial_engineering_calibration',devices=[0])
 pair.update(runtime={'physical_device':0},command_digests={'baseline':'1'*64},
  campaign_scope={'control_kind':'base-only'},baseline_authorization_handle_only=True)
 value['config_sha256']=digest(cfg)
 class Baseline(Children):
  def observe(self,conn,parent):
   self.observations+=1
   return {'state':'completed','jobs':{'baseline':{'id':'original-base','state':'completed','asset_id':'base-asset','output_sha256':'3'*64}},
    'evidence':{'baseline_control_completed':True,'quality_qualified':False,'release_qualified':False}}
 children=Baseline();client=Calls()
 flow.ProductionOrchestrator(value,lambda:None,client=client,children=children,pause=lambda _:None).run()
 assert len(client.log)==9 and {v[0]for v in client.log}==lab.ROLE_IDS
 assert children.create_calls==children.observations==1 and not children.cancelled
 assert api[-1][1][1]=='completed'
