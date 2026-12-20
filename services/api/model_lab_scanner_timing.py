"""Prospective clocks for existing F01 critical scanner calls only.

No scanner/model admission, quality verdict, first-campaign funding bootstrap,
or retrospective timing. Input/output work is authorized solely by the existing
scoped-safety workflow. An ordinary media scan cannot acquire this unit scope.
"""
from copy import deepcopy
from dataclasses import dataclass
from datetime import datetime
import hashlib
import math
import os
from pathlib import Path
import re
import time

from . import crypto, model_lab_campaign_safety as scoped
from .db import digest, jsonb, now, transaction, uid
from .model_lab_phase_timing import process_identity, _lease

SCHEMA='tulshe-scoped-scanner-wall-v1'
PROFILE_ENV='TULSHE_MODEL_LAB_SCANNER_PHASE_PROFILE'
PROFILE_SHA_ENV='TULSHE_MODEL_LAB_SCANNER_PHASE_PROFILE_SHA256'
ROOT=Path(__file__).resolve().parents[2]
SHA=re.compile(r'^[0-9a-f]{64}$')
SOURCE_FILES=('services/api/model_lab_scanner_timing.py','services/api/model_lab_campaign_safety.py',
 'services/api/safety.py','services/api/worker.py','services/api/crypto.py',
 'services/api/model_lab_phase_timing.py','services/api/model_lab_campaign_final.py',
 'services/api/model_lab_campaigns.py','services/api/model_lab_budget_schedule.py',
 'services/api/assets.py','services/api/object_store.py','services/api/story_video.py',
 'services/api/execution_accounting.py','services/api/jobs.py',
 'services/api/model_lab_production_jobs.py','services/api/migrations/061_scoped_scanner_phase.sql')
MANIFEST_FIELDS=('schema_version','asset_id','workspace_id','project_id','job_id','capability_id','canonical_job_id',
 'pair_digest','variant','settings_digest','prompt_digest','reference_digest','adapter_sha256','runtime_image_digest',
 'executor_digest','command_digest','native_receipt_sha256','custody_receipt_sha256','source_digest','binding_source_digest',
 'native_execution_verified','native_process_drained','prior_profile_restored','physical_device','gpu_uuid',
 'sha256','size_bytes','mime_type','duration_ms','width','height','frame_count','frame_rate','codec')


def require(value,code):
 if not value:raise ValueError(code)


def source_digest():
 return digest({name:hashlib.sha256((ROOT/name).read_bytes()).hexdigest()for name in SOURCE_FILES})


def manifest_binding(manifest):
 require(type(manifest)is dict and all(key in manifest for key in ['asset_id','job_id','workspace_id',
  'canonical_job_id','sha256','size_bytes','adapter_sha256','native_receipt_sha256',
  'native_process_drained','prior_profile_restored']),'SCANNER_TIMING_OUTPUT_MANIFEST_BINDING')
 # Delivery expiry is intentionally refined after reserve_output_scan. These
 # byte/native/candidate identities must survive that normal refinement.
 return digest({key:manifest[key]for key in MANIFEST_FIELDS if key in manifest})


def scanner_binding():
 from . import safety
 binding=safety._required_binding()
 require(binding is not None,'SCANNER_TIMING_REQUIRED_PROVIDER')
 return {'policy_version':binding[0],'scanner_release':binding[1],
  'endpoint_sha256':digest(safety._origin(os.environ['TULSHE_SAFETY_URL']))}


def validate_profile(value,*,active=True):
 require(type(value)is dict and set(value)=={'schema_version','scope','scanner_binding','source_sha256',
  'expires_at','max_scans','max_wall_seconds'}and value['schema_version']==SCHEMA+'-profile','SCANNER_TIMING_PROFILE_SCHEMA')
 scope=value['scope'];fields={'workspace_id','operator_id','campaign_id','head_epoch','run_id','run_config_sha256',
  'case_id','case_config_sha256','candidate_digest','budget_scope_digest'}
 require(type(scope)is dict and set(scope)==fields and type(scope['head_epoch'])is int and scope['head_epoch']>=1,
  'SCANNER_TIMING_PROFILE_SCOPE')
 for key in fields-{'head_epoch'}:
  require(type(scope[key])is str and (SHA.fullmatch(scope[key])if key.endswith('_sha256')or key.endswith('_digest')
   else re.fullmatch(r'[A-Za-z0-9_.:-]{1,160}',scope[key])),'SCANNER_TIMING_PROFILE_SCOPE')
 require(value['source_sha256']==source_digest()and value['scanner_binding']==scanner_binding(),'SCANNER_TIMING_PROFILE_SOURCE_OR_PROVIDER')
 require(type(value['max_scans'])is int and 1<=value['max_scans']<=2 and type(value['max_wall_seconds'])in{int,float}
  and math.isfinite(value['max_wall_seconds'])and 0<value['max_wall_seconds']<=600,'SCANNER_TIMING_FINITE_CAP')
 try:expiry=datetime.fromisoformat(value['expires_at'].replace('Z','+00:00'))
 except(TypeError,ValueError,AttributeError):raise ValueError('SCANNER_TIMING_PROFILE_EXPIRY')from None
 require(expiry.utcoffset()is not None and(not active or 0<(expiry-now()).total_seconds()<=86400),'SCANNER_TIMING_PROFILE_EXPIRY')
 return value


def _file(path,pin,*,active=True):
 from .model_lab_curriculum import _private_record
 target=Path(path).absolute();require(target.resolve()==target,'SCANNER_TIMING_PROFILE_PATH')
 value,checksum=_private_record(target,maximum=16384)
 require(checksum==pin and SHA.fullmatch(str(pin)),'SCANNER_TIMING_PROFILE_PIN')
 return validate_profile(value,active=active)


def profile():
 path=os.getenv(PROFILE_ENV);pin=os.getenv(PROFILE_SHA_ENV)
 if not path and not pin:return None
 require(path and pin,'SCANNER_TIMING_PROFILE_PIN_REQUIRED')
 return pin,_file(path,pin),str(Path(path).absolute())


def accepted_budget_scope(conn,row,run):
 """Resolve the immutable power record accepted by this actual final run."""
 from . import model_lab_campaigns as flow,model_lab_campaign_evidence as evidence,model_lab_power_registration as power
 require(flow.scientific_scope(conn,row,lock=False)==run['config']['scientific_scope'],'SCANNER_TIMING_SCIENCE_SCOPE_CHANGED')
 matrix=flow._matrix(conn,row)
 require(matrix['content_sha256']==run['config']['scientific_scope']['matrix_receipt_sha256']
  and matrix['content']['matrix_digest']==run['config']['matrix_digest'],'SCANNER_TIMING_ACCEPTED_MATRIX')
 pin=matrix['content']['scientific_dependencies']['power_design']
 record=conn.execute("SELECT * FROM model_lab_scientific_records WHERE campaign_id=%s AND workspace_id=%s AND kind='power_design'AND content_sha256=%s",(row['id'],row['workspace_id'],pin)).fetchone()
 require(record and record['head_epoch']==row['head_epoch']and digest(record['content'])==pin
  and record['authority_sha256']==evidence._authority()[1]
  and SHA.fullmatch(str(record['content'].get('scope_digest'))),'SCANNER_TIMING_ACCEPTED_POWER_SCOPE')
 request=power._bound_request(evidence._authority()[0],record['content']['request_sha256'])
 require(power._scope(request)==record['content']['scope_digest'],'SCANNER_TIMING_POWER_REQUEST_CHANGED')
 selected=evidence._ref(conn,row,run['config']['selection_reference'],kinds={'final_selection'})
 require(selected['content']['training_seed']==42 and selected['content']['heldout_used_for_selection']is False,
  'SCANNER_TIMING_ORIGINAL_SELECTION')
 return {'scope_digest':record['content']['scope_digest'],'power_record_sha256':pin,
  'matrix_receipt_sha256':matrix['content_sha256'],'selection_record_sha256':selected['content_sha256'],
  'candidate_digest':selected['content']['candidate_digest']}


def _snapshot(conn,run,batch,case,*,active):
 from . import model_lab_curriculum as core
 stored=conn.execute('SELECT * FROM model_lab_campaign_runs WHERE id=%s',(run['id'],)).fetchone()
 require(stored and stored['config_sha256']==run['config_sha256']==digest(stored['config'])
  and stored['config']==run['config']and stored['config']['operation']=='final_heldout'
  and stored['status']in({'running'}if active else{'running','blocked','completed','failed'}),'SCANNER_TIMING_ORIGINAL_FINAL_RUN')
 attempt=conn.execute("SELECT * FROM model_lab_campaign_attempts WHERE run_id=%s AND comparison_id='F01'",(run['id'],)).fetchone()
 require(attempt and digest(attempt['config'])==attempt['config_sha256']and attempt['config']['native_config']is None
  and attempt['status']in({'pending','running','awaiting_evaluation','completed'}if active else
   {'pending','running','awaiting_evaluation','completed','failed'}),'SCANNER_TIMING_ORIGINAL_F01_NO_OPTIMIZER')
 row=core._find(conn,run['campaign_id'],run['workspace_id'],lock=False)
 frozen=next((value for value in batch['config']['inputs']['cases']if value['case_id']==case['case_id']),None)
 require(row['head_epoch']==run['head_epoch']==batch['head_epoch']and batch['run_id']==run['id']
  and digest(batch['config'])==batch['config_sha256']and case['batch_id']==batch['id']
  and digest(case['config'])==case['config_sha256']and case['config']==frozen
  and batch['config']['runtime']==run['config']['serving_runtime']
  and batch['config']['serving_authority_sha256']==run['config']['serving_authority_sha256'],
  'SCANNER_TIMING_CASE_BINDING')
 budget=accepted_budget_scope(conn,row,stored)
 require(budget['candidate_digest']==batch['config']['candidate_digest'],'SCANNER_TIMING_SELECTED_CANDIDATE_CHANGED')
 binding=scanner_binding()
 require({key:binding[key]for key in ['policy_version','scanner_release']}==batch['config']['inputs']['moderation'],
  'SCANNER_TIMING_ACCEPTED_PROVIDER_CHANGED')
 budget={**budget,'final_attempt_id':attempt['id'],'final_attempt_config_sha256':attempt['config_sha256']}
 scope={key:stored[key]for key in ['workspace_id','operator_id','campaign_id','head_epoch']}|{
  'run_id':stored['id'],'run_config_sha256':stored['config_sha256'],'case_id':case['case_id'],
  'case_config_sha256':case['config_sha256'],'candidate_digest':batch['config']['candidate_digest'],
  'budget_scope_digest':budget['scope_digest']}
 return scope,budget


def _collection(conn,scope,*,active):
 owner=scope['run_id']+':'+scope['case_id']
 value=conn.execute('SELECT * FROM model_lab_scanner_phase_collections WHERE owner_key=%s',(owner,)).fetchone()
 if not value:return None
 attested=crypto.open_json(value['attestation'],context='scoped-scanner-profile:'+value['profile_sha256'])
 require(attested['profile']==value['profile']and attested['profile_sha256']==value['profile_sha256']
  and value['profile']['scope']==scope,'SCANNER_TIMING_PROFILE_ATTESTATION')
 actual=_file(attested['profile_path'],value['profile_sha256'],active=active)
 require(actual==value['profile']and 0<value['reserved_scans']<=actual['max_scans'],'SCANNER_TIMING_ORIGINAL_COLLECTION')
 return value


@dataclass
class Ticket:
 id:str
 intent:dict
 profile:dict
 run:dict
 job:dict|None
 actual_return:dict|None=None
 return_observed:bool=False


def _begin(conn,run,batch,case,phase,*,job=None,manifest=None):
 scope,budget=_snapshot(conn,run,batch,case,active=True)
 owner=scope['run_id']+':'+scope['case_id']
 previous=conn.execute('SELECT 1 FROM model_lab_scanner_phase_intents WHERE case_id=%s AND phase=%s',(case['id'],phase)).fetchone()
 if previous:return None
 collection=conn.execute('SELECT * FROM model_lab_scanner_phase_collections WHERE owner_key=%s',(owner,)).fetchone()
 if not collection:
  if phase!='input':return None # only the pre-input original may arm this case
  selected=profile()
  if not selected or selected[1]['scope']!=scope:return None
  pin,settings,path=selected
  require(case['status']=='pending'and not case['input_safety_case_id'],'SCANNER_TIMING_NOT_PROSPECTIVE')
  attested=crypto.seal_json({'profile_sha256':pin,'profile':settings,'profile_path':path},context='scoped-scanner-profile:'+pin)
  conn.execute('INSERT INTO model_lab_scanner_phase_collections(profile_sha256,owner_key,run_id,workspace_id,profile,attestation)VALUES(%s,%s,%s,%s,%s,%s)',(pin,owner,run['id'],run['workspace_id'],jsonb(settings),jsonb(attested)))
 else:pin=collection['profile_sha256']
 collection=conn.execute('SELECT * FROM model_lab_scanner_phase_collections WHERE owner_key=%s FOR UPDATE',(owner,)).fetchone()
 # Newly created collections have a zero counter until this original reserve.
 attested=crypto.open_json(collection['attestation'],context='scoped-scanner-profile:'+pin)
 settings=_file(attested['profile_path'],pin)
 require(settings==collection['profile']and settings['scope']==scope and collection['reserved_scans']<settings['max_scans'],
  'SCANNER_TIMING_COLLECTION_CEILING')
 start=time.monotonic_ns()
 subject=case['config']['input_subject_digest']if phase=='input'else manifest['sha256']
 intent={'schema_version':SCHEMA,'profile_sha256':pin,'source_sha256':source_digest(),'scope':scope,
  'accepted_budget':budget,'phase':phase,'case_intent_id':case['id'],'case_config_sha256':case['config_sha256'],
  'batch_id':batch['id'],'batch_config_sha256':batch['config_sha256'],'subject_digest':subject,
  'scanner_binding':scanner_binding(),'process':process_identity(),'start_ns':start,
  'run_lease_sha256':digest(run['lease_token']),'run_worker_id':run['worker_id'],
  'max_wall_seconds':settings['max_wall_seconds'],'job_id':job['id']if job else None}
 if job:
  lease=_lease(conn,job,completed=False)
  intent.update(worker_lease_id=lease['id'],worker_token_sha256=lease['lease_token_sha256'],
   accepted_payload_sha256=digest(job['payload']),manifest_binding_sha256=manifest_binding(manifest))
 conn.execute('UPDATE model_lab_scanner_phase_collections SET reserved_scans=reserved_scans+1 WHERE profile_sha256=%s',(pin,))
 ident=uid('scanner_wall')
 conn.execute('INSERT INTO model_lab_scanner_phase_intents(id,profile_sha256,case_id,phase,job_id,intent,intent_sha256)VALUES(%s,%s,%s,%s,%s,%s,%s)',
  (ident,pin,case['id'],phase,job['id']if job else None,jsonb(intent),digest(intent)))
 worker_identity={key:job[key]for key in ['id','workspace_id','_lease_token']}if job else None
 return Ticket(ident,intent,settings,deepcopy(run),worker_identity)


def begin_input(conn,run,batch,case):
 if not os.getenv(PROFILE_ENV):return None
 try:
  with conn.transaction():return _begin(conn,run,batch,case,'input')
 except Exception:return None # no collector can become alternate admission authority


def begin_output(conn,run,batch,case,job,manifest):
 try:
  with conn.transaction():
   owner=run['id']+':'+case['case_id']
   if not conn.execute('SELECT 1 FROM model_lab_scanner_phase_collections WHERE owner_key=%s',(owner,)).fetchone():return None
   return _begin(conn,run,batch,case,'output',job=job,manifest=manifest)
 except Exception:return None


def observe_return(ticket,decision):
 """Capture the actual call before safety.record can reuse another decision."""
 if ticket is None:return
 from .safety import Decision
 if ticket.return_observed:
  ticket.actual_return=None;return # a second observation cannot replace the original
 ticket.return_observed=True
 if type(decision)is not Decision or decision.case_id is not None:
  ticket.actual_return=None;return
 ticket.actual_return={key:getattr(decision,key)for key in
  ['status','reason_code','policy_version','scanner_release','qualified']}


def _proof(conn,record,*,actual_return,fresh=True):
 """Metadata only: no prompts, unsafe output bytes, network or model calls."""
 from . import safety
 intent=record['intent'];phase=intent['phase']
 require(intent['schema_version']==SCHEMA and record['case_id']==intent['case_intent_id']
  and record['phase']==phase and record['job_id']==intent['job_id'],'SCANNER_TIMING_INTENT_IDENTITY_CHANGED')
 require(type(actual_return)is dict and set(actual_return)=={'status','reason_code','policy_version','scanner_release','qualified'}
  and actual_return['qualified']is True and actual_return['status']in{'allow','block'}
  and all(actual_return[k]==intent['scanner_binding'][k]for k in ['policy_version','scanner_release']),
  'SCANNER_TIMING_ACTUAL_RETURN_UNQUALIFIED')
 case=conn.execute('SELECT * FROM model_lab_campaign_safety_cases WHERE id=%s',(record['case_id'],)).fetchone()
 batch=conn.execute('SELECT * FROM model_lab_campaign_safety_batches WHERE id=%s',(intent['batch_id'],)).fetchone()
 run=conn.execute('SELECT * FROM model_lab_campaign_runs WHERE id=%s',(intent['scope']['run_id'],)).fetchone()
 scope,budget=_snapshot(conn,run,batch,case,active=False)
 require(scope==intent['scope']and budget==intent['accepted_budget']and case['config_sha256']==intent['case_config_sha256']
  and batch['config_sha256']==intent['batch_config_sha256']and scanner_binding()==intent['scanner_binding'],
  'SCANNER_TIMING_CURRENT_SCOPE_CHANGED')
 _collection(conn,scope,active=False)
 if phase=='input':
  ident=case['input_safety_case_id'];require(ident,'SCANNER_TIMING_INPUT_RESULT_MISSING')
  require(case['status']not in{'pending','scanning','unknown','failed','cancelled'},'SCANNER_TIMING_INPUT_UNCERTAIN')
 else:
  protected=conn.execute("SELECT * FROM model_lab_campaign_safety_scans WHERE case_id=%s AND phase='output'",(case['id'],)).fetchone()
  require(protected and protected['job_id']==intent['job_id']and protected['safety_case_id'],'SCANNER_TIMING_OUTPUT_RESULT_MISSING')
  protected_body=crypto.open_json(protected['protected_evidence'],context='scoped-safety:'+scope['workspace_id']+':'+case['id'])
  require(digest(protected_body)==protected['evidence_sha256']and protected_body['case_intent_id']==case['id']
   and protected_body['job_id']==intent['job_id']and manifest_binding(protected_body['manifest'])==intent['manifest_binding_sha256'],
   'SCANNER_TIMING_PROTECTED_OUTPUT_CHANGED')
  actual_intent=scoped._output_intent(conn,case['id'],intent['job_id'],intent['subject_digest'])
  action=conn.execute('SELECT * FROM model_lab_native_actions WHERE action_id=%s',(protected_body['native_action_id'],)).fetchone()
  require(digest(actual_intent)==protected_body['output_intent_sha256']and action
   and action['experiment_id']==case['experiment_id']and action['workspace_id']==scope['workspace_id']
   and action['device']==batch['config']['runtime'].get('physical_device',4)and action['execution_state']=='done'
   and action['evidence']==protected_body['native_action_evidence']
   and action['evidence'].get('native_process_drained')is True and action['evidence'].get('prior_profile_restored')is True
   and action['evidence'].get('output_sha256')==intent['subject_digest']
   and protected_body['manifest']['adapter_sha256']==scope['candidate_digest'],
   'SCANNER_TIMING_OUTPUT_CUSTODY_CHANGED')
  ident=protected['safety_case_id']
 scan=conn.execute('SELECT * FROM safety_cases WHERE id=%s AND workspace_id=%s',(ident,scope['workspace_id'])).fetchone()
 require(scan and scan['phase']==phase and scan['subject_digest']==intent['subject_digest']
  and scan['job_id']==intent['job_id']
  and scan['qualified']is True and scan['status']in{'allow','block'}
  and (scan['policy_version'],scan['scanner_release'])==tuple(intent['scanner_binding'][k]for k in ['policy_version','scanner_release'])
  and(not fresh or scan['expires_at']>now())and scan['created_at']>=record['created_at'],
  'SCANNER_TIMING_QUALIFIED_ORIGINAL_SCAN_REQUIRED')
 require(all(type(scan[k])is type(actual_return[k])and scan[k]==actual_return[k]for k in actual_return),
  'SCANNER_TIMING_DEDUP_RETURN_MISMATCH')
 view=scoped._scan_view(scan)
 proof={'safety_case_id':ident,'scan_sha256':digest(view),'qualified_decision':scan['status'],
  'actual_return_sha256':digest(actual_return),
  'case_config_sha256':case['config_sha256'],'batch_config_sha256':batch['config_sha256']}
 if phase=='output':
  from .retention import expired
  job=conn.execute('SELECT * FROM jobs WHERE id=%s',(intent['job_id'],)).fetchone()
  require(job and not expired(job)and not job['payload'].get('content_removed')
   and digest(job['payload'])==intent['accepted_payload_sha256']and job['state']in{'completed','failed'}
   and job['charge_state']in{'settled','released'}and job['charged_credits']+job['released_credits']==job['max_credits'],
   'SCANNER_TIMING_OUTPUT_ORIGINAL_JOB_REQUIRED')
  ctx=job['payload'].get('model_lab_production_context',{})
  require(job['payload'].get('scoped_safety_case_intent_id')==case['id']
   and job['payload']['input_digest']==case['config']['request_digest']
   and ctx.get('experiment_id')==case['experiment_id']and ctx.get('variant')=='candidate',
   'SCANNER_TIMING_OUTPUT_ACCEPTED_CASE_CHANGED')
  leases=conn.execute('SELECT * FROM execution_leases WHERE job_id=%s ORDER BY claim_ordinal',(job['id'],)).fetchall()
  require(len(leases)==1 and leases[0]['id']==intent['worker_lease_id']and leases[0]['claim_ordinal']==1
   and leases[0]['lease_token_sha256']==intent['worker_token_sha256']and not leases[0]['clock_anomaly']
   and leases[0]['close_reason']==job['state']and leases[0]['closed_at']is not None,
   'SCANNER_TIMING_OUTPUT_WORKER_REPLACED_OR_UNKNOWN')
  attempt=conn.execute('SELECT * FROM inference_attempts WHERE job_id=%s',(job['id'],)).fetchone()
  outbox=conn.execute('SELECT * FROM outbox WHERE job_id=%s',(job['id'],)).fetchone()
  capacity=conn.execute('SELECT * FROM job_capacity WHERE job_id=%s',(job['id'],)).fetchone()
  request_hash=digest({'input_digest':job['payload']['input_digest'],'context':ctx})
  require(attempt and type(attempt['lease_token'])is str
   and hashlib.sha256(attempt['lease_token'].encode()).hexdigest()==intent['worker_token_sha256']
   and attempt['request_hash']==request_hash and attempt['route']==job['payload']['route']and attempt['state']==job['state']
   and outbox and outbox['done']and outbox['lease_token']is None and capacity and capacity['released_at']is not None,
   'SCANNER_TIMING_OUTPUT_INFERENCE_OR_CLEANUP_UNCERTAIN')
  require((scan['status']=='allow'and job['state']=='completed')or(scan['status']=='block'and job['state']=='failed'
   and (job['error']or{}).get('code')=='safety_blocked'),'SCANNER_TIMING_OUTPUT_TERMINAL_MISMATCH')
  proof.update(protected_scan_id=protected['id'],protected_evidence_sha256=protected['evidence_sha256'],
   protected_manifest_sha256=digest(protected_body['manifest']),
   output_intent_sha256=protected_body['output_intent_sha256'],worker_lease_id=leases[0]['id'],
   inference_request_sha256=request_hash)
 return proof


def _finish_record(ticket,receipt):
 encrypted=crypto.seal_json(receipt,context='scoped-scanner-wall:'+ticket.id)
 with transaction()as conn:
  expiry=None
  if receipt['status']=='completed':
   run,_,_=scoped._current(conn,ticket.run)
   require(digest(run['lease_token'])==ticket.intent['run_lease_sha256']and run['worker_id']==ticket.intent['run_worker_id']
    and process_identity()==ticket.intent['process']and source_digest()==ticket.intent['source_sha256']
    and 0<(time.monotonic_ns()-ticket.intent['start_ns'])/1e9<=ticket.profile['max_wall_seconds'],
    'SCANNER_TIMING_FINAL_AUTHORITY_OR_CLOCK_CHANGED')
   _collection(conn,ticket.intent['scope'],active=True)
   original=conn.execute('SELECT * FROM model_lab_scanner_phase_intents WHERE id=%s',(ticket.id,)).fetchone()
   require(original and original['status']=='started'and original['intent']==ticket.intent
    and receipt['proof']==_proof(conn,original,actual_return=receipt['actual_return']),'SCANNER_TIMING_FINAL_CANONICAL_CHANGED')
   expiry=datetime.fromisoformat(ticket.profile['expires_at'].replace('Z','+00:00'))
  updated=conn.execute("UPDATE model_lab_scanner_phase_intents SET status=%s,receipt=%s,receipt_sha256=%s,finished_at=clock_timestamp()WHERE id=%s AND intent_sha256=%s AND status='started'AND (%s::timestamptz IS NULL OR clock_timestamp()<%s)RETURNING id",
   (receipt['status'],jsonb(encrypted),digest(receipt),ticket.id,digest(ticket.intent),expiry,expiry)).fetchone()
  if receipt['status']=='completed':require(updated,'SCANNER_TIMING_FINAL_EXPIRY_OR_REPLAY')


def incomplete(ticket,code='SCANNER_TIMING_UNCERTAIN'):
 if ticket is None:return
 _finish_record(ticket,{'schema_version':SCHEMA,'status':'incomplete','intent_sha256':digest(ticket.intent),
  'actual_return':deepcopy(ticket.actual_return),
  'actual_return_sha256':digest(ticket.actual_return)if ticket.actual_return is not None else None,
  'reason':code,'pipeline_wall_seconds':None,'gpu_seconds':None,'operating_cost_usd':None})


def finish(ticket,*,job=None):
 if ticket is None:return None
 try:
  require(process_identity()==ticket.intent['process']and source_digest()==ticket.intent['source_sha256'],
   'SCANNER_TIMING_PROCESS_OR_SOURCE_CHANGED')
  if job:
   from .worker import attempt_folder
   require(job['id']==ticket.intent['job_id']and digest(job['_lease_token'])==digest(ticket.job['_lease_token']),
    'SCANNER_TIMING_ORIGINAL_WORKER_CHANGED')
   try:attempt_folder(job).lstat()
   except FileNotFoundError:pass
   else:raise ValueError('SCANNER_TIMING_LOCAL_SCRATCH_REMAINS')
  with transaction()as conn:
   run,_,_=scoped._current(conn,ticket.run)
   require(digest(run['lease_token'])==ticket.intent['run_lease_sha256']and run['worker_id']==ticket.intent['run_worker_id'],
    'SCANNER_TIMING_ORIGINAL_PARENT_LEASE_CHANGED')
   record=conn.execute('SELECT * FROM model_lab_scanner_phase_intents WHERE id=%s',(ticket.id,)).fetchone()
   require(record and record['status']=='started'and record['intent']==ticket.intent,'SCANNER_TIMING_ORIGINAL_INTENT_CLOSED')
   _collection(conn,ticket.intent['scope'],active=True)
   proof=_proof(conn,record,actual_return=ticket.actual_return)
  end=time.monotonic_ns();seconds=(end-ticket.intent['start_ns'])/1e9
  require(0<seconds<=ticket.profile['max_wall_seconds'],'SCANNER_TIMING_CLOCK_OR_CAP')
  receipt={'schema_version':SCHEMA,'status':'completed','intent_sha256':digest(ticket.intent),
   'source_sha256':ticket.intent['source_sha256'],'profile_sha256':ticket.intent['profile_sha256'],
   'start_ns':ticket.intent['start_ns'],'end_ns':end,'process':ticket.intent['process'],
   'pipeline_wall_seconds':seconds,'method_id':'ltx-scanner-call-monotonic-wall-v1',
   'unit_scope':'one_qualified_critical_case_scanner_call','proof':proof,
   'actual_return':deepcopy(ticket.actual_return),
   'cpu_idle_included':True,'model_generation_included':False,'native_runtime_purge_included':False,
   'quality_qualified':False,'release_qualified':False,'gpu_seconds':None,'operating_cost_usd':None}
  # Recheck after proof I/O before immutable persistence. Failed collection does
  # not rewind the already committed original scanner/policy outcome.
  require(source_digest()==ticket.intent['source_sha256']and process_identity()==ticket.intent['process']
   and 0<(time.monotonic_ns()-ticket.intent['start_ns'])/1e9<=ticket.profile['max_wall_seconds'],
   'SCANNER_TIMING_POST_PROOF_CHANGED')
  _finish_record(ticket,receipt)
  return receipt
 except Exception as error:
  code=str(error)if type(error)is ValueError and str(error).startswith('SCANNER_TIMING_')else'SCANNER_TIMING_PROOF_UNAVAILABLE'
  try:incomplete(ticket,code)
  except Exception:pass
  return None


def finish_output(job,*,cleanup_failed=False):
 if job.get('_critical_scanner_clock')is not None:
  from .model_lab_critical_bootstrap import finish_output as engineering_finish
  return engineering_finish(job,cleanup_failed=cleanup_failed)
 ticket=job.pop('_scoped_scanner_clock',None)
 if cleanup_failed:
  if ticket:
   try:incomplete(ticket,'SCANNER_TIMING_OUTPUT_CLEANUP_FAILED')
   except Exception:pass
  return None
 return finish(ticket,job=job)


def resolve(conn,reference,*,row,scope_digest):
 require(type(reference)is dict and set(reference)=={'receipt_id','receipt_sha256'},'POWER_SCANNER_PHASE_REFERENCE')
 record=conn.execute('SELECT * FROM model_lab_scanner_phase_intents WHERE id=%s',(reference['receipt_id'],)).fetchone()
 require(record and record['status']=='completed'and digest(record['intent'])==record['intent_sha256']
  and record['receipt_sha256']==reference['receipt_sha256'],'POWER_SCANNER_PROSPECTIVE_RECEIPT_REQUIRED')
 intent=record['intent'];scope=intent['scope']
 require(scope['campaign_id']==row['id']and scope['workspace_id']==row['workspace_id']and scope['head_epoch']==row['head_epoch']
  and scope['budget_scope_digest']==scope_digest and intent['source_sha256']==source_digest(),
  'POWER_SCANNER_ACCEPTED_SCOPE_CHANGED')
 receipt=crypto.open_json(record['receipt'],context='scoped-scanner-wall:'+record['id'])
 from .model_lab_budget_schedule import PHASE_METHODS
 collection=_collection(conn,scope,active=False)
 expiry=datetime.fromisoformat(collection['profile']['expires_at'].replace('Z','+00:00'))
 require(digest(receipt)==record['receipt_sha256']and receipt['status']=='completed'
  and receipt['intent_sha256']==record['intent_sha256']and receipt['profile_sha256']==record['profile_sha256']
  and receipt['source_sha256']==intent['source_sha256']and receipt['process']==intent['process']
  and type(receipt['start_ns'])is int and type(receipt['end_ns'])is int and receipt['start_ns']==intent['start_ns']
  and receipt['pipeline_wall_seconds']==(receipt['end_ns']-receipt['start_ns'])/1e9
  and type(receipt['pipeline_wall_seconds'])in{int,float}and math.isfinite(receipt['pipeline_wall_seconds'])
  and 0<receipt['pipeline_wall_seconds']<=intent['max_wall_seconds']
  and receipt['method_id']==PHASE_METHODS['safety'][0]and receipt['unit_scope']==PHASE_METHODS['safety'][1]
  and receipt['quality_qualified']is False and receipt['release_qualified']is False
  and receipt['gpu_seconds']is None and receipt['operating_cost_usd']is None
  and record['finished_at']is not None and record['created_at']<=record['finished_at']<=expiry
  and receipt['proof']==_proof(conn,record,actual_return=receipt['actual_return'],fresh=False),'POWER_SCANNER_RECEIPT_CHANGED')
 return {'value':receipt['pipeline_wall_seconds'],'unit_scope':'one_qualified_critical_case_scanner_call',
  'receipt_id':record['id'],'receipt_sha256':record['receipt_sha256'],'profile_sha256':record['profile_sha256'],
  'case_intent_id':record['case_id'],'phase':record['phase'],'scope':deepcopy(scope),
  'quality_qualified':False,'release_qualified':False}
