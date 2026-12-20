"""Fixed original engineering comparison; no scientific or release admission.

The executor accepts only an original leased database row. It invokes pinned
repository adapters, ordinary accounted agent/media jobs and the original
prospective coordinator collector. It never imports arbitrary callbacks.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import threading
import time

from services.api import model_lab_comparison_bootstrap as api
from services.api.db import transaction,digest,uid
from services.api.model_lab_phase_timing import process_identity

DEVELOPERS=('data_developer','training_developer','evaluation_developer')
VERIFIERS=('data_verifier','training_verifier','evaluation_verifier')
OUTER_SLOTS=('master.plan',*('prepare.'+r for r in DEVELOPERS),'master.execute',
 *('verify.'+r for r in VERIFIERS),'master.review',*('audit.'+r for r in DEVELOPERS),
 *('audit.'+r for r in VERIFIERS),'master.complete')


def require(value,code):api.require(value,code)


def require_accept(result):
 require(result['verdict']=='accept'and result['next_task']in{'execute','complete'},'GENUINE_AGENT_VETO')
 return result


def _call(client,role,slot,round,packet,*,required_next=None):
 result=require_accept(client.call(role,slot,round,packet))
 require(required_next is None or result['next_task']==required_next,'MASTER_NEXT_TASK_VETO')
 return result


def _wave(client,roles,prefix,round,packet):
 # Join every original sibling before release/cleanup. A veto never causes a
 # replacement pass, forced feedback, synthetic result or extra native action.
 with ThreadPoolExecutor(max_workers=3)as pool:
  pending=[pool.submit(_call,client,role,prefix+'.'+role,round,{**packet,'assigned_role':role})for role in roles]
  results=[];failure=None
  for future in pending:
   try:results.append(future.result())
   except BaseException as error:
    if failure is None:failure=error
  if failure:raise failure
  return results


def _planning(row,carrier,guard,cycle,action):
 from infra.gpu.planning_lane import acquire_owned_planning_lane,release_owned_planning_lane
 owner={'kind':'model_lab_production','id':carrier['id'],'config_sha256':carrier['config_sha256'],
  'capability_id':'text-qwen35-9b','cycle':cycle}
 owned=acquire_owned_planning_lane(owner,guard=guard)
 try:return action()
 finally:
  # The original owned lane helper stops only its exact proven container after
  # all actual bound jobs are terminal. Unknown cleanup keeps ordinary fences.
  release_owned_planning_lane(owned,guard=guard,agent_jobs=lambda:api.outer_jobs(row))


def _train(row,guard):
 from . import campaign_native as native,campaign_telemetry as telemetry
 p,_=api._load(row);n=p['native'];loaded=native.load_profile(n['profile_path'])
 descriptor={'plan_path':n['plan_path'],'plan_sha256':n['plan_sha256'],
  'profile_sha256':n['profile_sha256'],'case_id':n['case_id']}
 selected=native._prospective(loaded,descriptor);config=selected['config']
 require(config==row['config']['inputs']['native_config'],'TRAINING_RECIPE_CHANGED')
 api.reserve_storage(row,'training',config['max_output_bytes']+loaded['value']['max_snapshot_bytes']+2*1024**2)
 phase=api.start_phase(row,'training','native',{'native_action_id':n['native_action_id'],
  'config_sha256':digest(config),'prospective':selected['binding']})
 scope={'run_id':None,'attempt_id':None,'campaign_id':None,'head_epoch':None,'workspace_id':None,
  'run_config_sha256':None,'attempt_config_sha256':None,'native_action_id':n['native_action_id'],
  'campaign_matrix_digest':None,'runtime':None,'prospective_calibration':selected['binding'],
  'max_storage_bytes':config['max_output_bytes']+loaded['value']['max_snapshot_bytes']+2*1024**2}
 result=native._execute(n['profile_path'],config,scope,guard,None,engineering=True,
  _meter=telemetry.Meter(),prospective=descriptor)
 api.finish_phase(row,phase,result)
 api.reserve_storage(row,'private-adapter',515*1024**2)
 approval=api.approve_host_adapter(row,result,guard)
 return result,approval


def execute(claimed_row):
 """One original claim. Interruption/unknown is terminal and never requeued."""
 from services.api import model_lab_coordinator_timing as clock
 from .agent_jobs import Client
 row=dict(claimed_row);require(row.get('status')=='running'and row.get('worker_id')and row.get('lease_token'),'ORIGINAL_CLAIM_REQUIRED')
 source=api.source_digest();process=process_identity();stop=threading.Event();lost=threading.Event();ticket=None;heartbeat=None
 def guard():
  require(not lost.is_set()and process_identity()==process and api.source_digest()==source,'ORIGINAL_PROCESS_OR_SOURCE_CHANGED')
  with transaction()as conn:api.current(conn,row)
  return True
 def pulse():
  while not stop.wait(20):
   try:api.heartbeat(row)
   except BaseException:lost.set();return
 try:
  guard();ticket=clock.begin_engineering_comparison(row);require(ticket is not None,'PROSPECTIVE_COORDINATOR_REQUIRED')
  heartbeat=threading.Thread(target=pulse,name='comparison-original-heartbeat',daemon=True);heartbeat.start()
  row,carrier=api.create_carrier(row);client=Client(carrier,guard)
  inputs=row['config']['inputs'];approved_inputs={k:inputs[k]for k in ['authority_sha256','dataset_digest','validation_manifest_digest','native_config_sha256','grid_sha256','required_wall_seconds','required_storage_bytes','full_grid','required_validation_units','required_final_units','license_sha256','serving_runtime']}
  approved_inputs['native_recipe']=inputs['native_config']['recipe'];approved_inputs['planned_pairs']=len(inputs['samples'])
  packet={'schema_version':api.SCHEMA+'-agent-packet','engineering_only':True,'collection_id':row['id'],
   'config_sha256':row['config_sha256'],'approved_inputs':approved_inputs,
   'approved_limits':row['config']['limits'],'scientific_training_admitted':False,
   'quality_qualified':False,'release_qualified':False}
  def prepare():
   master=_call(client,'master','master.plan',0,{**packet,'task':'Check the exact finite engineering plan and real dependency gates. Use next_task execute only to permit this fixed plan.'},required_next='execute')
   developers=_wave(client,DEVELOPERS,'prepare',0,{**packet,'task':'Audit the frozen engineering inputs and recipe before execution.','master':master})
   return _call(client,'master','master.execute',0,{**packet,'task':'Decide whether this exact separately approved engineering operation may execute. Use next_task execute only to permit the fixed native work.','developers':developers},required_next='execute')
  _planning(row,carrier,guard,'prepare',prepare)
  trained,approval=_train(row,guard);pair_receipts=[]
  for sample in row['config']['inputs']['samples']:
   guard();phase,parent=api.create_pair(row,sample,approval)
   receipt=api.wait_pair(row,phase,parent,guard);api.finish_phase(row,phase,receipt)
   pair_receipts.append({'sample_id':sample['sample_id'],'seed':sample['seed'],'parent_id':parent['id'],'receipt_sha256':digest(receipt)})
  evidence={**packet,'signed_training_result_sha256':digest(trained),'adapter_approval_digest':approval['digest'],
   'actual_pair_receipts_sha256':digest(pair_receipts),'observed_pair_count':len(pair_receipts),
   'task':'Audit the retained actual original engineering receipt summary and limits. The backend independently verifies every canonical worker/settlement/cleanup receipt. Preserve unavailable evidence or veto; hashes alone do not establish model quality.'}
  def verify():
   verifiers=_wave(client,VERIFIERS,'verify',0,evidence)
   review=_call(client,'master','master.review',0,{**evidence,'verifiers':verifiers})
   # Distinct preregistered adversarial audit work, not invented revise feedback.
   audit={'task':'Second audit: independently challenge original call/lease counts, full grid and declared caps, source/adapter binding, missing human/scientific authority, failures and cleanup. No new native work is authorized.',
    **{k:v for k,v in evidence.items()if k!='task'},'first_review':review}
   developers=_wave(client,DEVELOPERS,'audit',1,audit)
   checked=_wave(client,VERIFIERS,'audit',1,{**audit,'developer_audit':developers})
   return _call(client,'master','master.complete',1,{**audit,'task':'Decide whether this original engineering operation may complete. Use next_task complete only if all engineering evidence is sufficient; science, quality and release remain unqualified.','developer_audit':developers,'independent_audit':checked},required_next='complete')
  _planning(row,carrier,guard,'verify-and-audit',verify)
  boundary=api.start_phase(row,'canonical-outputs','boundary',{'training_sha256':digest(trained),'pair_receipts_sha256':digest(pair_receipts)})
  api.finish_phase(row,boundary,{'actual_pairs':len(pair_receipts),'scientific_training_admitted':False,'quality_qualified':False,'release_qualified':False})
  stop.set();heartbeat.join(timeout=5)
  require(not heartbeat.is_alive()and not lost.is_set(),'HEARTBEAT_UNKNOWN')
  measured=clock.finish(ticket,lost=lost.is_set(),heartbeat_alive=heartbeat.is_alive());ticket=None
  require(measured and measured['status']=='completed','ORIGINAL_COORDINATOR_UNAVAILABLE')
  with transaction()as conn:
   original=conn.execute("SELECT id,receipt_sha256 FROM model_lab_coordinator_intents WHERE owner_key=%s AND status='completed'",('engineering-comparison:'+row['id'],)).fetchone()
  require(original,'COMMITTED_COORDINATOR_REQUIRED')
  result={'schema_version':api.SCHEMA+'-result','engineering_only':True,'coverage':measured['evidence']['coverage'],
   'coordinator_receipt':{'receipt_id':original['id'],'receipt_sha256':original['receipt_sha256']},
   'full_grid_observed':row['config']['inputs']['full_grid'],'scientific_training_admitted':False,
   'quality_qualified':False,'release_qualified':False}
  api.complete(row,result);return result
 except BaseException as error:
  if ticket:
   try:clock.incomplete(ticket,'COMPARISON_ENGINEERING_ORIGINAL_INTERRUPTED')
   except Exception:pass
  try:api.incomplete(row,type(error).__name__+':'+str(error)[:160])
  except Exception:pass
  raise
 finally:
  stop.set()
  if heartbeat:heartbeat.join(timeout=5)


def main(argv=None):
 parser=argparse.ArgumentParser(description=__doc__);commands=parser.add_subparsers(dest='command',required=True)
 admit=commands.add_parser('admit');admit.add_argument('--profile',required=True);admit.add_argument('--expected-profile-sha256',required=True)
 admit.add_argument('--session-hash',required=True);admit.add_argument('--request-id',required=True);admit.add_argument('--expected-head-epoch',required=True,type=int)
 run=commands.add_parser('execute');run.add_argument('--collection-id',required=True)
 args=parser.parse_args(argv)
 if args.command=='admit':result=api.admit_from_profile(args.profile,args.expected_profile_sha256,session_hash=args.session_hash,request_id=args.request_id,expected_head_epoch=args.expected_head_epoch)
 else:
  row=api.claim(uid('comparison_worker'),args.collection_id);require(row is not None,'ORIGINAL_STATUS_ONLY');result=execute(row)
 print(json.dumps(result,sort_keys=True))


if __name__=='__main__':main()
