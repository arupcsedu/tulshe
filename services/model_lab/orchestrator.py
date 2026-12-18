"""Seven real roles, parallel bounded waves, and one fixed native operation.

Model output is advice in a closed decision schema. It cannot execute code,
change the frozen recipe, qualify a metric or approve a public release.
"""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import base64
import hashlib
import json
import os
import re

from ml.ltx_lab import bridge,dataset,spec
from services.api import config,model_lab as lab
from services.api.db import transaction,digest
from .agent_jobs import Client,AgentFailure
from . import verifier_checks

DEVELOPERS=('data_developer','training_developer','evaluation_developer')
VERIFIERS=('data_verifier','training_verifier','evaluation_verifier')

class NativeUncertain(ValueError):pass

def checks(configuration):
 manifest=dataset.dataset_manifest();train=[x for x in manifest['scenes']if x['split']=='train'];held=[x for x in manifest['scenes']if x['split']=='evaluation']
 tests={
  'dataset_pinned':manifest['digest']==configuration['dataset']['digest'],
  'original_synthetic':manifest['rights']['origin']=='original-procedural-geometry'and manifest['rights']['external_assets']is False,
  'disjoint_scenes':not {x['scene_seed']for x in train}&{x['scene_seed']for x in held},
  'disjoint_characters':not {x['character_id']for x in train}&{x['character_id']for x in held},
  'noncommercial':configuration['policy']['purpose']=='noncommercial_research'and configuration['policy']['production_eligible']is False,
  'physical_devices':configuration['policy']['devices']==[0,4],
  'bounded_training':1<=configuration['parameters']['steps']<=4 and configuration['parameters']['rank']in {2,4},
 }
 if not all(tests.values()):raise AgentFailure('MODEL_LAB_PREFLIGHT_FAILED')
 return {'executed_checks':tests,'method':'deterministic-original-dataset-and-frozen-policy-v1','dataset_digest':manifest['digest']}

def persist_artifacts(row,packet):
 result=packet['result'];bundle=packet['bundle'];artifacts=result['artifacts']
 if type(bundle)is not dict or type(artifacts)is not list or len(artifacts)>20:raise ValueError('MODEL_LAB_ARTIFACT_SCHEMA')
 root=Path(config.DATA_ROOT)
 for component in ('model-lab',row['id'],'artifacts'):
  root=root/component;root.mkdir(mode=0o700,exist_ok=True)
  if root.is_symlink()or root.stat().st_mode&0o077:raise ValueError('MODEL_LAB_ARTIFACT_SCOPE')
 output=[];total=0
 for artifact in artifacts:
  name=artifact['path']
  if not isinstance(name,str)or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,127}',name)or name not in bundle:raise ValueError('MODEL_LAB_ARTIFACT_SCOPE')
  raw=base64.b64decode(bundle[name],validate=True);total+=len(raw)
  if total>min(row['config']['parameters']['max_storage_bytes'],spec.MAX_BUNDLE_BYTES)or len(raw)!=artifact['size_bytes']or hashlib.sha256(raw).hexdigest()!=artifact['sha256']:raise ValueError('MODEL_LAB_ARTIFACT_INTEGRITY')
  path=root/name
  if path.exists():
   if path.is_symlink()or path.stat().st_nlink!=1 or spec.file_sha(path)!=artifact['sha256']:raise ValueError('MODEL_LAB_ARTIFACT_CONFLICT')
  else:
   fd=os.open(path,os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_NOFOLLOW,0o600)
   with os.fdopen(fd,'wb')as stream:stream.write(raw);stream.flush();os.fsync(stream.fileno())
  mime='image/gif'if name.endswith('.gif')else'application/json'if name.endswith('.json')else'application/octet-stream'
  metadata={key:artifact[key]for key in ('variant','sample_id','seed')if key in artifact}
  if mime=='image/gif':
   sample=next((x for x in row['config']['evaluation']['samples']if x['source_sample_id']==artifact.get('sample_id')and x['seed']==artifact.get('seed')),None)
   if not sample:raise ValueError('MODEL_LAB_ARTIFACT_PAIRING')
   metadata['sample_id']=sample['id']
  output.append({'filename':name,'sha256':artifact['sha256'],'size_bytes':artifact['size_bytes'],'mime_type':mime,'role':artifact['role'],**metadata})
 if set(bundle)!={x['path']for x in artifacts}:raise ValueError('MODEL_LAB_ARTIFACT_EXTRA')
 manifest={'schema_version':'ltx-model-lab-artifacts-v1','experiment_id':row['id'],'workspace_id':row['workspace_id'],'config_sha256':row['config_sha256'],'files':output}
 manifest_path=root/'manifest.json';raw=spec.packed(manifest)
 if manifest_path.exists():
  if manifest_path.is_symlink()or manifest_path.read_bytes()!=raw:raise ValueError('MODEL_LAB_ARTIFACT_CONFLICT')
 else:
  fd=os.open(manifest_path,os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_NOFOLLOW,0o600)
  with os.fdopen(fd,'wb')as stream:stream.write(raw)
 return {'manifest_sha256':hashlib.sha256(raw).hexdigest(),'count':len(output),'total_bytes':total}

class Orchestrator:
 def __init__(self,row,guard,*,client=None,native=None):
  self.row=row;self.guard=guard;self.client=client or Client(row,guard);self.native=native or bridge.execute
 def call(self,role,slot,round,packet):
  if role in VERIFIERS:
   tests=verifier_checks.run(role,packet)
   decision=self.client.call(role,slot,round,{**packet,'role_tests':tests})
   return {**decision,'tests_passed':tests['passed'],'executed_tests':tests}
  return self.client.call(role,slot,round,packet)
 def wave(self,roles,prefix,round,packet):
  # Submit the whole wave before observing it. Canonical GPU admission decides
  # execution concurrency; no role claims it has a separate physical GPU.
  with ThreadPoolExecutor(max_workers=3,thread_name_prefix='model-lab-role')as pool:
   tasks={role:pool.submit(self.call,role,prefix+'-'+role,round,packet)for role in roles}
   return {role:future.result()for role,future in tasks.items()}
 def decision(self,decision,reason,call,round=0):
  lab.decide(self.row,decision,reason,evidence=call['evidence'],round=round)
 def run(self):
  row=self.row;self.guard();preflight=checks(row['config'])
  packet={'experiment_id':row['id'],'config':row['config'],'config_sha256':row['config_sha256'],'preflight':preflight,
   'goal':'Complete a bounded noncommercial engineering pilot. Perceptual identity, human quality and commercial rights are explicitly unqualified; these limitations alone do not block this private engineering test.'}
  master=self.call('master','master-plan',0,packet)
  if master['verdict']=='block'or master['next_task']=='block':self.decision('block',master['summary'],master);return lab.finish(row,'blocked','MODEL_LAB_MASTER_BLOCKED')
  developers=self.wave(DEVELOPERS,'develop',0,{**packet,'master':master})
  ready=self.call('master','master-execute',0,{**packet,'developers':developers,'operation':'Approve exactly the fixed train_evaluate operation or block it. The frozen configuration cannot change. Verifier roles have NOT run yet; do not claim verifier approval. Their independent tests run after native receipts exist.'})
  if ready['verdict']=='block'or ready['next_task']=='block':self.decision('block',ready['summary'],ready);return lab.finish(row,'blocked','MODEL_LAB_MASTER_BLOCKED')
  if ready['verdict']=='revise'or ready['next_task']=='revise':
   self.decision('revise',ready['summary'],ready)
   developers=self.wave(DEVELOPERS,'develop-revision',1,{**packet,'developers':developers,'master_feedback':ready})
   ready=self.call('master','master-execute-revision',1,{**packet,'developers':developers,'operation':'Final bounded execution decision; accept the immutable engineering test or block. No more pre-training revisions.'})
   if ready['verdict']!='accept'or ready['next_task']!='execute':self.decision('block',ready['summary'],ready,1);return lab.finish(row,'blocked','MODEL_LAB_REVISION_LIMIT')
  if ready['verdict']!='accept'or ready['next_task']!='execute':self.decision('block','The master did not approve the fixed native operation.',ready);return lab.finish(row,'blocked','MODEL_LAB_MASTER_BLOCKED')
  if any(x['verdict']=='block'for x in developers.values()):self.decision('block','A developer reported a blocking issue.',ready);return lab.finish(row,'blocked','MODEL_LAB_DEVELOPER_BLOCKED')
  self.decision('proceed',ready['summary'],ready)
  self.guard();action_id='lnative_'+digest({'experiment':row['id'],'config':row['config_sha256']})[:32];attempt_id='lattempt_'+digest({'action':action_id})[:32]
  action=lab.reserve_native(row,action_id,attempt_id)
  if action['execution_state']=='planned':lab.native_state(row,action_id,'preparing')
  def native_progress(phase,done,total):
   self.guard()
   # Progress carries facts only; it cannot mark any model role completed.
   with transaction()as conn:
    lab.authority(conn,row)
    last=conn.execute("SELECT detail FROM model_lab_events WHERE experiment_id=%s AND kind='native_progress' ORDER BY id DESC LIMIT 1",(row['id'],)).fetchone()
    detail={'phase':str(phase)[:80],'completed':int(done),'total':int(total),'native_action_id':action_id}
    if not last or last['detail']!=detail:lab.event(conn,row['id'],'training_developer','native_progress',detail)
  if action['execution_state']in {'planned','preparing'}:lab.native_state(row,action_id,'running')
  native_row={**row,'native_action_id':action_id,'native_attempt_id':attempt_id}
  def settle(evidence):
   if action['execution_state']!='done':
    lab.native_state(row,action_id,'restoring',evidence)
    try:
     if self.native is bridge.execute:bridge.restore(native_row,self.guard)
    except BaseException as error:
     lab.native_state(row,action_id,'uncertain',{**evidence,'restoration_required':True})
     raise NativeUncertain('MODEL_LAB_RESTORE_UNCERTAIN')from error
    lab.native_state(row,action_id,'done',evidence)
  try:
   result=self.native(native_row,row['config'],self.guard,progress=native_progress)
  except BaseException as error:
   if getattr(error,'native_terminal',False):
    settle({'native_confirmed':True,'receipt_sha256':error.receipt_sha256,'failed':True,'error_code':getattr(error,'code','MODEL_LAB_NATIVE_FAILED')})
    raise
   lab.native_state(row,action_id,'uncertain',{'status_recovery_required':True})
   raise NativeUncertain('MODEL_LAB_NATIVE_UNCERTAIN')from error
  measured=result['result']
  native_evidence={'native_confirmed':True,'adapter_sha256':measured['adapter_sha256'],'receipt_sha256':result['receipt_sha256']}
  # Verified terminal packets are durably encrypted by the bridge before this
  # restoration. Artifact publication errors cannot strand physical GPU4.
  settle(native_evidence)
  artifact_receipt=persist_artifacts(row,result)
  native_evidence.update(artifact_receipt)
  lab.register_candidate(row,{'adapter_sha256':measured['adapter_sha256'],'runtime_image_digest':row['config']['runtime']['runtime_image_digest'],'executor_digest':row['config']['runtime']['executor_digest'],'native_action_id':action_id})
  lab.record_measurements(row,result['canonical_measurements'])
  native_fields=('training','timing','quality_qualified','full_state_resume_supported','adapter_sha256','base_checkpoint_digest','dataset_digest','settings_digest','runtime_image_digest','executor_digest','performance_scope','reference_conditioning')
  evidence={**packet,'developers':developers,'native':{key:measured[key]for key in native_fields if key in measured},'native_receipt':native_evidence,'measurements':result['canonical_measurements'],'operation':'Review actual receipts and measurements. Distinguish engineering success from unqualified perceptual quality. Return actionable feedback for the matching developer.'}
  verifiers=self.wave(VERIFIERS,'verify',1,evidence)
  final=self.call('master','master-final',1,{**evidence,'verifiers':verifiers,'operation':'Decide complete if the engineering operation and evidence passed. Record proposed future experiments in feedback. Block any actual integrity/custody/training failure. Never qualify perceptual quality or release rights.'})
  if any(x['verdict']=='block'or x.get('tests_passed')is False for x in verifiers.values())or final['verdict']=='block':self.decision('block',final['summary'],final,1);return lab.finish(row,'blocked','MODEL_LAB_VERIFICATION_BLOCKED')
  if (any(x['verdict']=='revise'for x in verifiers.values())or final['verdict']=='revise')and len(developers)==3:
   # Route feedback to all developers without silently modifying this version.
   # Three developers + three verifiers + final master fit the 16-call ceiling
   # when no earlier revision was needed. Otherwise record the next experiment.
   with transaction()as conn:used=len(lab.calls(conn,row))
   if used+7<=row['config']['policy']['agent_call_limit']:
    revisions=self.wave(DEVELOPERS,'feedback',2,{**evidence,'verifier_feedback':verifiers,'operation':'Respond to verifier feedback with a bounded next-version plan. Current adapter/configuration stay immutable; do not claim a new training execution.'})
    reviewed=self.wave(VERIFIERS,'feedback-check',2,{**evidence,'developer_updates':revisions,'operation':'Check the proposed follow-up against the original receipts. No new generation was executed.'})
    final=self.call('master','master-feedback-final',2,{**packet,'developer_updates':revisions,'verifiers':reviewed,'native_receipt':native_evidence,'operation':'Record engineering completion and select the next bounded experiment, or block on an actual integrity failure.'})
    if final['verdict']=='block'or any(x['verdict']=='block'or x.get('tests_passed')is False for x in reviewed.values()):self.decision('block',final['summary'],final,2);return lab.finish(row,'blocked','MODEL_LAB_VERIFICATION_BLOCKED')
  if final['verdict']!='accept'or final['next_task']!='complete':
   self.decision('revise',final['summary'],final,2)
   return lab.finish(row,'blocked','MODEL_LAB_NEXT_VERSION_REQUIRED')
  self.decision('complete',final['summary'],final,2)
  return lab.finish(row,'completed')
