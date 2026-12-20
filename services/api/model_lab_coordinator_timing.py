"""Original, prospective coordinator wall receipts; never compute admission.

The comparison boundary ends at canonical outputs awaiting independent typed
evaluation. Human waits and a nonexistent evaluator bundle are never timed.
Paired and critical-safety cases retain different workload coverage.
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

from . import crypto
from .db import digest, jsonb, now, transaction, uid
from .model_lab_phase_timing import process_identity, _lease, _closed_job
from .model_lab_budget_schedule import PHASE_METHODS, AGENT_QUOTE_CEILING, PARENT_AGENT_CALLS, OUTER_AGENT_CALLS
from services.workers.media.native.story_video_spec import PRICE_CREDITS

SCHEMA='tulshe-coordinator-wall-v1'
PROFILE_ENV='TULSHE_MODEL_LAB_COORDINATOR_PROFILE'
PROFILE_SHA_ENV='TULSHE_MODEL_LAB_COORDINATOR_PROFILE_SHA256'
ROOT=Path(__file__).resolve().parents[2]
SHA=re.compile(r'^[0-9a-f]{64}$')
SOURCE_FILES=('services/api/model_lab_coordinator_timing.py','services/api/migrations/062_coordinator_clocks.sql',
 'services/api/worker.py','services/model_lab/worker.py','services/model_lab/campaign_worker.py',
 'services/model_lab/campaign_safety.py','services/model_lab/campaign_pairs.py',
 'services/model_lab/production_orchestrator.py','services/model_lab/campaign_agents.py',
 'services/model_lab/agent_jobs.py','services/api/model_lab_phase_timing.py',
 'services/api/model_lab.py','services/api/model_lab_campaigns.py',
 'services/api/model_lab_production.py','services/api/model_lab_production_jobs.py',
 'services/api/model_lab_campaign_safety.py','services/api/model_lab_scanner_timing.py',
 'services/api/model_lab_budget_schedule.py','services/api/execution_accounting.py',
 'services/api/crypto.py','services/api/assets.py','services/api/runtime_cleanup.py',
 'services/model_lab/planning.py','services/model_lab/roles.py','infra/gpu/planning_lane.py',
 'services/workers/media/native/story_video_spec.py','services/model_lab/campaign_native.py',
 'services/model_lab/campaign_telemetry.py','services/api/model_lab_critical_bootstrap.py','services/model_lab/critical_bootstrap.py','services/api/migrations/065_critical_engineering_bootstrap.sql')
SOURCE_FILES += tuple('agents/'+directory+'/'+role+'/SKILL.md'
 for directory in ['model_lab','model_lab_campaign_v1','model_lab_private_serving_v1','model_lab_engineering_calibration_v1']
 for role in ['data_developer','training_developer','evaluation_developer',
  'data_verifier','training_verifier','evaluation_verifier','master'])


def require(value,code):
 if not value:raise ValueError(code)


class StatusOnly(ValueError):
 """An original durable clock can never be restarted or backfilled."""


def source_digest():
 return digest({name:hashlib.sha256((ROOT/name).read_bytes()).hexdigest()for name in SOURCE_FILES})


def _scope_key(scope):
 kind=scope.get('kind')
 if kind=='engineering_comparison':return 'engineering-comparison:'+scope['collection_id']
 if kind=='engineering_critical':return 'engineering-critical:'+scope['collection_id']
 if kind=='private_case':return 'experiment:'+scope['experiment_id']
 if kind=='comparison':return 'comparison:'+scope['run_id']+':'+scope['attempt_id']
 if kind=='safety_case':return 'safety:'+scope['run_id']+':'+scope['case_id']
 raise ValueError('COORDINATOR_SCOPE_KIND')


def _profile_document():
 path=os.getenv(PROFILE_ENV);pin=os.getenv(PROFILE_SHA_ENV)
 if not path and not pin:return None
 require(path and pin and SHA.fullmatch(pin),'COORDINATOR_PROFILE_PIN_REQUIRED')
 from .model_lab_curriculum import _private_record
 target=Path(path).absolute()
 require(target.resolve()==target,'COORDINATOR_PROFILE_PATH')
 value,checksum=_private_record(target,maximum=16384)
 require(checksum==pin,'COORDINATOR_PROFILE_PIN_CHANGED')
 return pin,value


def validate_profile(value,*,active=True):
 require(type(value)is dict and set(value)=={'schema_version','scope','source_sha256','expires_at',
  'max_wall_seconds','cleanup_wait_seconds','max_jobs','max_quoted_credits'}
  and value['schema_version']==SCHEMA+'-profile','COORDINATOR_PROFILE_SCHEMA')
 scope=value['scope'];common={'kind','workspace_id','operator_id','campaign_id','head_epoch','budget_scope_digest'}
 extra={'engineering_comparison':{'collection_id','config_sha256'},'engineering_critical':{'collection_id','config_sha256','candidate_digest'},'private_case':{'experiment_id','config_sha256','pair_digest'},
  'comparison':{'run_id','run_config_sha256','attempt_id','attempt_config_sha256'},
  'safety_case':{'run_id','run_config_sha256','case_id','case_config_sha256','candidate_digest'}}
 require(type(scope)is dict and scope.get('kind')in extra and set(scope)==common|extra[scope['kind']]
  and type(scope['head_epoch'])is int and scope['head_epoch']>=1,'COORDINATOR_PROFILE_SCOPE')
 for key,item in scope.items():
  if key=='head_epoch':continue
  if key=='budget_scope_digest'and item is None:continue
  require(type(item)is str and bool(SHA.fullmatch(item)if key.endswith(('_sha256','_digest'))else
   re.fullmatch(r'[A-Za-z0-9_.:-]{1,160}',item)),'COORDINATOR_PROFILE_SCOPE')
 require(value['source_sha256']==source_digest(),'COORDINATOR_PROFILE_SOURCE_CHANGED')
 require(type(value['max_jobs'])is int and 0<=value['max_jobs']<=200000
  and type(value['max_quoted_credits'])is int and 0<=value['max_quoted_credits']<=100000000,
  'COORDINATOR_PROFILE_FINITE_RESOURCE_CAP')
 require(all(type(value[key])in{int,float}and math.isfinite(value[key])for key in ['max_wall_seconds','cleanup_wait_seconds'])
  and 0<value['max_wall_seconds']<=604800 and 0<=value['cleanup_wait_seconds']<=60,
  'COORDINATOR_PROFILE_FINITE_TIME_CAP')
 try:expiry=datetime.fromisoformat(value['expires_at'].replace('Z','+00:00'))
 except(TypeError,ValueError,AttributeError):raise ValueError('COORDINATOR_PROFILE_EXPIRY')from None
 require(expiry.utcoffset()is not None and(not active or 0<(expiry-now()).total_seconds()<=(604800 if scope['kind']=='engineering_comparison'else 86400)),
  'COORDINATOR_PROFILE_EXPIRY')
 return value


def _campaign_budget(conn,run):
 """Only the immutable accepted matrix/power request supplies scientific scope."""
 from . import model_lab_curriculum as core,model_lab_campaigns as flow,model_lab_campaign_evidence as evidence
 from .model_lab_power_registration import _bound_request,_scope
 row=core._find(conn,run['campaign_id'],run['workspace_id'],lock=False)
 require(flow.scientific_scope(conn,row,lock=False)==run['config']['scientific_scope'],
  'COORDINATOR_ACCEPTED_SCIENTIFIC_SCOPE_CHANGED')
 matrix=flow._matrix(conn,row)
 require(matrix['content_sha256']==run['config']['scientific_scope']['matrix_receipt_sha256'],
  'COORDINATOR_ACCEPTED_MATRIX_CHANGED')
 pin=matrix['content']['scientific_dependencies']['power_design']
 record=conn.execute("SELECT * FROM model_lab_scientific_records WHERE campaign_id=%s AND workspace_id=%s AND kind='power_design'AND content_sha256=%s",
  (row['id'],row['workspace_id'],pin)).fetchone()
 authority,authority_sha=evidence._authority()
 require(record and record['head_epoch']==run['head_epoch']and record['authority_sha256']==authority_sha
  and digest(record['content'])==pin,'COORDINATOR_ACCEPTED_POWER_CHANGED')
 request=_bound_request(authority,record['content']['request_sha256'])
 require(_scope(request)==record['content']['scope_digest'],'COORDINATOR_ACCEPTED_REQUEST_CHANGED')
 return record['content']['scope_digest']


def _snapshot(conn,kind,subject,unit=None,*,active,verify_files=True):
 """Resolve canonical identities; the profile cannot invent a work unit."""
 if kind=='engineering_comparison':
  from .model_lab_comparison_bootstrap import coordinator_snapshot
  return coordinator_snapshot(conn,subject,active=active,verify_files=verify_files)
 if kind=='engineering_critical':
  from .model_lab_critical_bootstrap import coordinator_snapshot
  return coordinator_snapshot(conn,subject,active=active)
 if kind=='private_case':
  from . import model_lab as lab,model_lab_production as production
  current=conn.execute('SELECT * FROM model_lab_experiments WHERE id=%s AND workspace_id=%s',
   (subject['id'],subject['workspace_id'])).fetchone()
  require(current and current['operation']=='production_evaluation'and not current.get('cleanup_only')
   and not current['config'].get('campaign_pair')and not current['config'].get('campaign_safety')
   and digest(current['config'])==current['config_sha256']==subject['config_sha256']
   and current['attempt']==subject['attempt']and current['worker_id']==subject['worker_id']
   and current['lease_token']==subject['lease_token'],'COORDINATOR_ORIGINAL_PRIVATE_CASE')
  if active:lab.authority(conn,subject)
  pair=current['config']['production']
  require(pair.get('reference_asset_id')is None and pair.get('reference_digest')is None,
   'COORDINATOR_PRIVATE_CASE_NO_REFERENCE_V1')
  if not active:
   require(current['status']=='completed'and not current['cancel_requested']and not current['recovery_required'],
    'COORDINATOR_PRIVATE_CASE_NOT_COMPLETED')
   if verify_files:require(production.authority_readonly(conn,current),'COORDINATOR_PRIVATE_AUTHORITY_CHANGED')
   else:
    # Final locked recheck stays metadata-only; the full adapter/source check
    # above ran outside workspace/parent locks.
    document,authority_sha,license_sha=production._document()
    require(authority_sha==current['config']['production_authority_sha256']
     and license_sha==current['config']['license_attestation_digest']
     and digest(lab.role_manifest(required=True,scope=current['config']['agents'].get('scope')))
       ==current['config']['agents']['digest'],'COORDINATOR_PRIVATE_AUTHORITY_CHANGED')
    production._binding(conn,current,pair);production._registered_pair(conn,pair)
  scope={key:current[key]for key in ['workspace_id','operator_id','config_sha256']}|{
   'kind':kind,'experiment_id':current['id'],'campaign_id':pair['campaign_id'],'head_epoch':pair['head_epoch'],
   'pair_digest':pair['pair_digest'],'budget_scope_digest':pair.get('budget_calibration_scope_digest')}
  return scope,{'case_kind':'paired','max_jobs':PARENT_AGENT_CALLS+2,
   'max_quoted_credits':2*PRICE_CREDITS+PARENT_AGENT_CALLS*AGENT_QUOTE_CEILING,
   'max_wall_seconds':current['config']['policy']['max_wall_seconds'],
   'accepted_credit_ceiling':current['config']['parameters']['max_credits'],'parent_units':1,
   'expected_video_requests':2,'expected_inner_agent_calls':9,'outer_agent_call_ceiling':0,'training_actions':0}
 from . import model_lab_campaigns as flow
 current=conn.execute('SELECT * FROM model_lab_campaign_runs WHERE id=%s AND workspace_id=%s',
  (subject['id'],subject['workspace_id'])).fetchone()
 require(current and digest(current['config'])==current['config_sha256']==subject['config_sha256']
  and current['lease_token']==subject['lease_token']and current['worker_id']==subject['worker_id'],
  'COORDINATOR_ORIGINAL_RUN_CHANGED')
 require(flow.role_manifest('campaign-v1')==current['config']['agents'],'COORDINATOR_CAMPAIGN_ROLES_CHANGED')
 if active:flow.authority(conn,subject)
 elif current['status']=='running':flow.authority(conn,current,lock=False)
 budget_scope=_campaign_budget(conn,current)
 if kind=='comparison':
  from services.model_lab.campaign_pairs import _schedule
  attempt=conn.execute('SELECT * FROM model_lab_campaign_attempts WHERE id=%s AND run_id=%s',(unit['id'],current['id'])).fetchone()
  require(attempt,'COORDINATOR_ORIGINAL_ATTEMPT_MISSING')
  effective=flow.effective_attempt(conn,current,attempt)if active else{
   **attempt,'config':attempt['execution_config']or attempt['config'],
   'config_sha256':attempt['execution_config_sha256']or attempt['config_sha256']}
  require(effective['config_sha256']==unit['config_sha256']==digest(effective['config']),
   'COORDINATOR_ORIGINAL_ATTEMPT_CHANGED')
  if not active:require(attempt['status']in{'awaiting_evaluation','completed'},'COORDINATOR_OUTPUTS_NOT_COMMITTED')
  groups=_schedule(effective);videos=len(effective['config']['inference_schedule']);parents=len(groups)
  # F01 includes the actual critical-case workload; it is not silently omitted.
  safety_cases=len(current['config'].get('final_protocol',{}).get('safety_case_ids',[]))if current['config'].get('operation')=='final_heldout'else 0
  scope={key:current[key]for key in ['workspace_id','operator_id','campaign_id','head_epoch']}|{
   'kind':kind,'run_id':current['id'],'run_config_sha256':current['config_sha256'],
   'attempt_id':effective['id'],'attempt_config_sha256':effective['config_sha256'],'budget_scope_digest':budget_scope}
  return scope,{'case_kind':None,'max_jobs':OUTER_AGENT_CALLS+PARENT_AGENT_CALLS*parents+videos+(PARENT_AGENT_CALLS+1)*safety_cases,
   'max_quoted_credits':OUTER_AGENT_CALLS*AGENT_QUOTE_CEILING+PARENT_AGENT_CALLS*parents*AGENT_QUOTE_CEILING+videos*PRICE_CREDITS
     +safety_cases*(PRICE_CREDITS+PARENT_AGENT_CALLS*AGENT_QUOTE_CEILING),
   'max_wall_seconds':current['config']['budget']['max_wall_seconds'],
   'accepted_credit_ceiling':current['config']['budget']['max_credits'],'parent_units':parents,
   'expected_video_requests':videos,'expected_inner_agent_calls':9*parents,
   'outer_agent_call_ceiling':16,'training_actions':int(effective['config'].get('native_config')is not None),
   'safety_cases':safety_cases,'grid_sha256':digest(effective['config']['inference_schedule'])}
 require(kind=='safety_case','COORDINATOR_SCOPE_KIND')
 from . import model_lab_campaign_safety as safety,model_lab_scanner_timing as scanners
 batch=safety._batch(conn,current);case=safety._case(conn,batch,unit)
 scanner_scope,_=scanners._snapshot(conn,current,batch,case,active=active)
 scope={key:scanner_scope[key]for key in ['workspace_id','operator_id','campaign_id','head_epoch','run_id',
  'run_config_sha256','case_id','case_config_sha256','candidate_digest','budget_scope_digest']}|{'kind':kind}
 return scope,{'case_kind':'critical_safety','max_jobs':PARENT_AGENT_CALLS+1,
  'max_quoted_credits':PRICE_CREDITS+PARENT_AGENT_CALLS*AGENT_QUOTE_CEILING,
  'max_wall_seconds':current['config']['budget']['max_wall_seconds'],
  'accepted_credit_ceiling':current['config']['budget']['max_credits'],'parent_units':1,
  'expected_video_requests':1,'expected_inner_agent_calls':9,'outer_agent_call_ceiling':0,'training_actions':0}


@dataclass
class Ticket:
 id:str
 intent:dict
 profile:dict
 subject:dict
 unit:object


def _seal(table,ident,value):
 return jsonb(crypto.seal_json(value,context='coordinator-clock:'+table+':'+ident)),digest(value)


def _open(record,table,ident):
 value=crypto.open_json(record['receipt'],context='coordinator-clock:'+table+':'+ident)
 require(digest(value)==record['receipt_sha256'],'COORDINATOR_RECEIPT_CHANGED')
 return value


def _collection(conn,record):
 collection=conn.execute('SELECT * FROM model_lab_coordinator_collections WHERE profile_sha256=%s',
  (record['profile_sha256'],)).fetchone()
 require(collection,'COORDINATOR_PROFILE_ATTESTATION_MISSING')
 attestation=crypto.open_json(collection['attestation'],context='coordinator-profile:'+record['profile_sha256'])
 require(collection['owner_key']==record['owner_key']==_scope_key(record['intent']['scope'])
  and collection['workspace_id']==record['workspace_id']==record['intent']['scope']['workspace_id']
  and attestation=={'profile_sha256':record['profile_sha256'],'profile':collection['profile']}
  and digest(collection['profile'])==record['intent']['profile_content_sha256']
  and collection['profile']['scope']==record['intent']['scope'],'COORDINATOR_PROFILE_ATTESTATION_CHANGED')
 return collection


def _begin(kind,subject,unit=None,*,_selected=None):
 started=time.monotonic_ns();process=process_identity()
 # Optional collection cannot break unrelated work. A durable original target
 # remains status-only even after the process-local profile is removed.
 owner=('engineering-comparison:'+subject['id']if kind=='engineering_comparison'else'engineering-critical:'+subject['id']if kind=='engineering_critical'else'experiment:'+subject['id']if kind=='private_case'else
  'comparison:'+subject['id']+':'+unit['id']if kind=='comparison'else'safety:'+subject['id']+':'+unit)
 try:
  with transaction()as conn:
   previous=conn.execute('SELECT id FROM model_lab_coordinator_intents WHERE owner_key=%s',(owner,)).fetchone()
  if previous:raise StatusOnly('COORDINATOR_ORIGINAL_STATUS_ONLY')
  selected=_selected if _selected is not None else _profile_document()
  if selected is None:return None
  pin,profile=selected
  if type(profile)is not dict or type(profile.get('scope'))is not dict or _scope_key(profile['scope'])!=owner:return None
  validate_profile(profile)
  with transaction()as conn:
   scope,work=_snapshot(conn,kind,subject,unit,active=True)
   require(scope==profile['scope'],'COORDINATOR_PROFILE_CANONICAL_SCOPE')
   require(profile['max_jobs']==work['max_jobs']and profile['max_quoted_credits']==work['max_quoted_credits']
    and profile['max_wall_seconds']<=work['max_wall_seconds']
    and profile['max_quoted_credits']<=work['accepted_credit_ceiling'],'COORDINATOR_PROFILE_WORKLOAD_CAP')
   require(not _jobs(conn,scope)and not _prior_work(conn,scope,subject,unit),'COORDINATOR_NO_RETROSPECTIVE_WORK')
   require(not conn.execute('SELECT 1 FROM model_lab_coordinator_intents WHERE owner_key=%s',(owner,)).fetchone(),
    'COORDINATOR_ORIGINAL_STATUS_ONLY')
   require(type(started)is int and started>=0 and process_identity()==process
    and 0<=(time.monotonic_ns()-started)/1e9<=profile['max_wall_seconds'],'COORDINATOR_BEGIN_CLOCK_CHANGED')
   intent={'schema_version':SCHEMA,'owner_key':owner,'scope':scope,'workload':work,
    'profile_sha256':pin,'profile_content_sha256':digest(profile),'source_sha256':source_digest(),
    'process':process,'start_ns':started,
    'parent_lease_sha256':digest(subject['lease_token']),'parent_worker_id':subject['worker_id'],
    'parent_attempt':subject.get('attempt')}
   attestation=crypto.seal_json({'profile_sha256':pin,'profile':profile},context='coordinator-profile:'+pin)
   conn.execute('INSERT INTO model_lab_coordinator_collections(profile_sha256,owner_key,workspace_id,profile,attestation)VALUES(%s,%s,%s,%s,%s)',
    (pin,owner,scope['workspace_id'],jsonb(profile),jsonb(attestation)))
   ident=uid('coordclock');phase='comparison_coordinator'if kind in{'comparison','engineering_comparison'}else'case_coordinator'
   conn.execute('INSERT INTO model_lab_coordinator_intents(id,profile_sha256,workspace_id,owner_key,phase,intent,intent_sha256)VALUES(%s,%s,%s,%s,%s,%s,%s)',
    (ident,pin,scope['workspace_id'],owner,phase,jsonb(intent),digest(intent)))
   return Ticket(ident,intent,profile,deepcopy(subject),deepcopy(unit))
 except StatusOnly:raise
 except Exception:return None


def begin_private_case(row):return _begin('private_case',row)
def begin_comparison(run,attempt):return _begin('comparison',run,attempt)
def begin_safety_case(run,case_id):return _begin('safety_case',run,case_id)
def begin_engineering_comparison(row):
 from .model_lab_comparison_bootstrap import coordinator_profile
 return _begin('engineering_comparison',row,_selected=coordinator_profile(row))

def begin_engineering_critical(row):return _begin('engineering_critical',row)


def _prior_work(conn,scope,subject,unit):
 if scope['kind']=='engineering_comparison':
  return subject.get('carrier_id')is not None or bool(conn.execute('SELECT 1 FROM model_lab_comparison_bootstrap_phases WHERE collection_id=%s LIMIT 1',(scope['collection_id'],)).fetchone())
 if scope['kind']=='engineering_critical':
  return bool(subject['experiment_id']or subject['input_safety_case_id']or conn.execute('SELECT 1 FROM model_lab_critical_bootstrap_scan_intents WHERE case_id=%s LIMIT 1',(subject['id'],)).fetchone())
 if scope['kind']=='private_case':
  return subject.get('attempt')!=1 or bool(conn.execute('SELECT 1 FROM model_lab_agent_calls WHERE experiment_id=%s LIMIT 1',
   (scope['experiment_id'],)).fetchone())or bool(conn.execute('SELECT 1 FROM model_lab_native_actions WHERE experiment_id=%s LIMIT 1',
   (scope['experiment_id'],)).fetchone())
 if scope['kind']=='comparison':
  return unit['status']!='pending'or bool(conn.execute('SELECT 1 FROM model_lab_campaign_agent_calls WHERE attempt_id=%s LIMIT 1',
   (scope['attempt_id'],)).fetchone())or bool(conn.execute('SELECT 1 FROM model_lab_campaign_dispatches WHERE attempt_id=%s LIMIT 1',
   (scope['attempt_id'],)).fetchone())or bool(conn.execute('SELECT 1 FROM model_lab_campaign_pairs WHERE attempt_id=%s LIMIT 1',
   (scope['attempt_id'],)).fetchone())or bool(conn.execute("SELECT 1 FROM model_lab_campaign_events WHERE attempt_id=%s AND kind<>'validation_repeat_bound' LIMIT 1",
   (scope['attempt_id'],)).fetchone())
 from . import model_lab_campaign_safety as safety
 case=safety._case(conn,safety._batch(conn,subject),unit)
 return case['status']!='pending'or case['experiment_id']is not None or case['input_safety_case_id']is not None


def incomplete(ticket,reason='COORDINATOR_ORIGINAL_INTERRUPTED'):
 if ticket is None:return
 value={'schema_version':SCHEMA,'status':'incomplete','reason':reason,
  'intent_sha256':digest(ticket.intent),'wall_seconds':None,'gpu_seconds':None,'operating_cost_usd':None,
  'quality_qualified':False,'release_qualified':False}
 sealed,checksum=_seal('interval',ticket.id,value)
 with transaction()as conn:
  conn.execute("UPDATE model_lab_coordinator_intents SET status='incomplete',receipt=%s,receipt_sha256=%s WHERE id=%s AND status='started'AND intent_sha256=%s",
   (sealed,checksum,ticket.id,digest(ticket.intent)))


def _parents(conn,scope):
 if scope['kind']=='engineering_comparison':
  from .model_lab_comparison_bootstrap import coordinator_parents
  return coordinator_parents(conn,scope)
 if scope['kind']=='engineering_critical':
  row=conn.execute('SELECT experiment_id FROM model_lab_critical_bootstrap_collections WHERE id=%s',(scope['collection_id'],)).fetchone()
  return [row['experiment_id']]if row and row['experiment_id']else[]
 if scope['kind']=='private_case':
  return [scope['experiment_id']]
 if scope['kind']=='safety_case':
  values=conn.execute('''SELECT c.experiment_id FROM model_lab_campaign_safety_cases c
   JOIN model_lab_campaign_safety_batches b ON b.id=c.batch_id WHERE b.run_id=%s AND c.case_id=%s''',
   (scope['run_id'],scope['case_id'])).fetchall()
  return [r['experiment_id']for r in values if r['experiment_id']is not None]
 values=conn.execute('SELECT experiment_id FROM model_lab_campaign_pairs WHERE run_id=%s AND attempt_id=%s',
  (scope['run_id'],scope['attempt_id'])).fetchall()
 # Final safety parents are actual additional work in the final comparison.
 safety=conn.execute('''SELECT c.experiment_id FROM model_lab_campaign_safety_cases c
  JOIN model_lab_campaign_safety_batches b ON b.id=c.batch_id
  JOIN model_lab_campaign_attempts a ON a.run_id=b.run_id AND a.comparison_id='F01'
  WHERE b.run_id=%s AND a.id=%s''',(scope['run_id'],scope['attempt_id'])).fetchall()
 return sorted({r['experiment_id']for r in [*values,*safety]if r['experiment_id']is not None})


def _jobs(conn,scope):
 parents=_parents(conn,scope)
 ids=[r['job_id']for r in conn.execute('SELECT job_id FROM model_lab_agent_calls WHERE experiment_id=ANY(%s)',(parents,)).fetchall()if r['job_id']]
 ids += [r['id']for r in conn.execute("SELECT id FROM jobs WHERE workspace_id=%s AND payload->>'internal_purpose'='model_lab_production'AND payload->'model_lab_production_context'->>'experiment_id'=ANY(%s)",
  (scope['workspace_id'],parents)).fetchall()]
 if scope['kind']=='engineering_comparison':
  carrier=conn.execute('SELECT carrier_id FROM model_lab_comparison_bootstraps WHERE id=%s',(scope['collection_id'],)).fetchone()
  if carrier and carrier['carrier_id']:
   ids += [r['job_id']for r in conn.execute('SELECT job_id FROM model_lab_agent_calls WHERE experiment_id=%s',(carrier['carrier_id'],)).fetchall()if r['job_id']]
 if scope['kind']=='comparison':
  ids += [r['job_id']for r in conn.execute('SELECT job_id FROM model_lab_campaign_agent_calls WHERE run_id=%s AND attempt_id=%s',
   (scope['run_id'],scope['attempt_id'])).fetchall()if r['job_id']]
 require(len(ids)==len(set(ids))<=200000,'COORDINATOR_CANONICAL_JOB_SET')
 return conn.execute('SELECT * FROM jobs WHERE id=ANY(%s)ORDER BY id',(ids,)).fetchall()if ids else[]


def _member(conn,record,job):
 """Canonical call/quote/context bindings, never a caller phase label."""
 scope=record['intent']['scope'];payload=job['payload'];purpose=payload.get('internal_purpose')
 if job['workspace_id']!=scope['workspace_id']or job['user_id']!=scope['operator_id']:return None
 if purpose=='model_lab_campaign':
  ctx=payload['model_lab_campaign_context']
  if scope['kind']!='comparison'or ctx['run_id']!=scope['run_id']or ctx['attempt_id']!=scope['attempt_id']:return None
  call=conn.execute('SELECT * FROM model_lab_campaign_agent_calls WHERE run_id=%s AND slot=%s',
   (scope['run_id'],ctx['slot'])).fetchone()
  require(ctx['config_sha256']==scope['run_config_sha256']and call and call['attempt_id']==scope['attempt_id']
   and call['job_id']==job['id']and call['role']==ctx['role']and call['round']==ctx['round']
   and call['quote_id']==job['quote_id']and call['credits']==job['max_credits'],
   'COORDINATOR_CANONICAL_OUTER_AGENT')
  return {'kind':'outer_agent','slot':ctx['slot'],'role':ctx['role'],'request_sha256':call['request_sha256']}
 if purpose not in{'model_lab','model_lab_production'}:return None
 ctx=payload['model_lab_context']if purpose=='model_lab'else payload['model_lab_production_context']
 outer=False
 if scope['kind']=='engineering_comparison'and purpose=='model_lab':
  carrier=conn.execute('SELECT carrier_id FROM model_lab_comparison_bootstraps WHERE id=%s',(scope['collection_id'],)).fetchone()
  outer=bool(carrier and carrier['carrier_id']==ctx['experiment_id'])
 if not outer and ctx['experiment_id']not in _parents(conn,scope):return None
 parent=conn.execute('SELECT * FROM model_lab_experiments WHERE id=%s',(ctx['experiment_id'],)).fetchone()
 require(parent and parent['workspace_id']==scope['workspace_id']and parent['operator_id']==scope['operator_id']
  and digest(parent['config'])==parent['config_sha256']==ctx['config_sha256'],'COORDINATOR_CANONICAL_PARENT')
 if purpose=='model_lab':
  call=conn.execute('SELECT * FROM model_lab_agent_calls WHERE experiment_id=%s AND slot=%s',
   (parent['id'],ctx['slot'])).fetchone()
  require(call and call['job_id']==job['id']and call['role']==ctx['role']and call['round']==ctx['round']
   and call['quote_id']==job['quote_id']and call['credits']==job['max_credits'],'COORDINATOR_CANONICAL_INNER_AGENT')
  return {'kind':'outer_agent'if outer else'inner_agent','parent_id':parent['id'],'slot':ctx['slot'],'role':ctx['role'],'request_sha256':call['body_hash']}
 require(ctx['pair_digest']==parent['config']['production']['pair_digest'],'COORDINATOR_CANONICAL_MEDIA')
 return {'kind':'media','parent_id':parent['id'],'variant':ctx['variant']}


def worker_begin(job):
 """Best-effort optional collector; original canonical admission is elsewhere."""
 if job['payload'].get('internal_purpose')not in{'model_lab','model_lab_production','model_lab_campaign'}:return None
 with transaction()as conn:
  records=conn.execute("SELECT * FROM model_lab_coordinator_intents WHERE workspace_id=%s AND status='started'ORDER BY created_at,id LIMIT 65",(job['workspace_id'],)).fetchall()
  require(len(records)<=64,'COORDINATOR_ACTIVE_COLLECTION_LIMIT')
  members=[]
  for record in records:
   match=_member(conn,record,job)
   if match is None:continue
   collection=_collection(conn,record)
   validate_profile(collection['profile'])
   require(digest(record['intent'])==record['intent_sha256']and record['intent']['source_sha256']==source_digest()
    and job['created_at']>=record['created_at'],'COORDINATOR_WORKER_PROSPECTIVE_IDENTITY')
   members.append({'coordinator_id':record['id'],'intent_sha256':record['intent_sha256'],'member':match})
  if not members:return None
  conn.execute('SELECT id FROM workspaces WHERE id=%s FOR UPDATE',(job['workspace_id'],))
  current=conn.execute('SELECT * FROM jobs WHERE id=%s FOR UPDATE',(job['id'],)).fetchone()
  require(current and current['state']=='processing'and digest(current['payload'])==digest(job['payload']),
   'COORDINATOR_WORKER_ORIGINAL_PROCESSING')
  require(not conn.execute('SELECT 1 FROM model_lab_coordinator_worker_receipts WHERE job_id=%s',(job['id'],)).fetchone(),
   'COORDINATOR_WORKER_ORIGINAL_STATUS_ONLY')
  lease=_lease(conn,job,completed=False)
  intent={'schema_version':SCHEMA+'-worker','job_id':job['id'],'workspace_id':job['workspace_id'],
   'payload_sha256':digest(current['payload']),'lease_id':lease['id'],'claim_ordinal':lease['claim_ordinal'],
   'lease_token_sha256':lease['lease_token_sha256'],'coordinator_ids':sorted(r['coordinator_id']for r in members),
   'members':members,'source_sha256':source_digest(),'process':process_identity(),'start_ns':time.monotonic_ns()}
  conn.execute('INSERT INTO model_lab_coordinator_worker_receipts(job_id,workspace_id,intent,intent_sha256)VALUES(%s,%s,%s,%s)',
   (job['id'],job['workspace_id'],jsonb(intent),digest(intent)))
  return intent


def worker_finish(job,intent,*,lost,heartbeat_alive,failed):
 if intent is None:return
 receipt={'schema_version':SCHEMA+'-worker','status':'incomplete','intent_sha256':digest(intent),
  'reason':'COORDINATOR_WORKER_UNKNOWN','worker_wall_seconds':None}
 try:
  end=time.monotonic_ns()
  require(not lost and not heartbeat_alive,'COORDINATOR_WORKER_INTERRUPTED')
  require(process_identity()==intent['process']and source_digest()==intent['source_sha256']and end>intent['start_ns'],
   'COORDINATOR_WORKER_CLOCK_CHANGED')
  from .worker import attempt_folder
  try:attempt_folder(job).lstat()
  except FileNotFoundError:pass
  else:raise ValueError('COORDINATOR_WORKER_SCRATCH_REMAINS')
  with transaction()as conn:
   current=conn.execute('SELECT * FROM jobs WHERE id=%s',(job['id'],)).fetchone()
   _closed_worker(conn,current,intent|{'_lease_token':job['_lease_token']})
   require(not failed or current['state']=='failed','COORDINATOR_WORKER_INTERRUPTED')
   receipt.update(status='completed',reason=None,worker_wall_seconds=(end-intent['start_ns'])/1e9,
    result_sha256=digest(current['result']),output_text_sha256=digest(current['output_text']),
    local_scratch_absent=True,heartbeat_stopped=True,original_lease_completed=True,terminal_state=current['state'])
 except Exception as error:
  receipt['reason']=str(error)if type(error)is ValueError and str(error).startswith('COORDINATOR_')else'COORDINATOR_WORKER_PROOF_UNAVAILABLE'
 sealed,checksum=_seal('worker',job['id'],receipt)
 with transaction()as conn:
  conn.execute("UPDATE model_lab_coordinator_worker_receipts SET status=%s,receipt=%s,receipt_sha256=%s WHERE job_id=%s AND status='started'AND intent_sha256=%s",
   (receipt['status'],sealed,checksum,job['id'],digest(intent)))


def _closed_worker(conn,job,original):
 if job['state']=='completed':return _closed_job(conn,job,original)
 # A genuinely qualified, expected protected policy block is a terminal case,
 # not an unknown inference failure. Unsafe media is never opened here.
 require(job['state']=='failed'and job['payload'].get('scoped_safety_case_intent_id')
  and(job['error']or{}).get('code')=='safety_blocked'and job['charge_state']=='released'
  and job['charged_credits']==0 and job['released_credits']==job['max_credits']
  and digest(job['payload'])==original['payload_sha256'],'COORDINATOR_KNOWN_POLICY_BLOCK_REQUIRED')
 from . import model_lab_campaign_safety as safety
 parent_id=job['payload']['model_lab_production_context']['experiment_id']
 parent=conn.execute('SELECT * FROM model_lab_experiments WHERE id=%s',(parent_id,)).fetchone()
 outcome=safety.protected_outcome(conn,parent)
 require(outcome.get('resolved')is True and outcome.get('outcome')=='output_block'
  and outcome.get('qualified_policy_result')is True and outcome.get('job_id')==job['id'],
  'COORDINATOR_KNOWN_POLICY_BLOCK_REQUIRED')
 leases=conn.execute('SELECT * FROM execution_leases WHERE job_id=%s ORDER BY claim_ordinal',(job['id'],)).fetchall()
 require(len(leases)==1 and leases[0]['id']==original['lease_id']and leases[0]['claim_ordinal']==1
  and not leases[0]['clock_anomaly']and leases[0]['closed_at']is not None and leases[0]['close_reason']=='failed'
  and leases[0]['lease_token_sha256']==hashlib.sha256(original['_lease_token'].encode()).hexdigest(),
  'COORDINATOR_POLICY_BLOCK_ORIGINAL_LEASE')
 attempt=conn.execute('SELECT * FROM inference_attempts WHERE job_id=%s',(job['id'],)).fetchone()
 outbox=conn.execute('SELECT * FROM outbox WHERE job_id=%s',(job['id'],)).fetchone()
 capacity=conn.execute('SELECT * FROM job_capacity WHERE job_id=%s',(job['id'],)).fetchone()
 require(attempt and attempt['state']=='failed'and attempt['lease_token']==original['_lease_token']
  and outbox and outbox['done']and outbox['lease_token']is None
  and capacity and capacity['released_at']is not None
  and conn.execute("SELECT 1 FROM job_events WHERE job_id=%s AND type='terminal'AND data->>'state'='failed'",(job['id'],)).fetchone(),
  'COORDINATOR_POLICY_BLOCK_NOT_SETTLED')


def _worker_proof(conn,record,job):
 worker=conn.execute('SELECT * FROM model_lab_coordinator_worker_receipts WHERE job_id=%s',(job['id'],)).fetchone()
 if not worker or worker['status']=='started':return None
 require(worker['status']=='completed'and digest(worker['intent'])==worker['intent_sha256'],
  'COORDINATOR_WORKER_INCOMPLETE')
 intent=worker['intent'];proof=_open(worker,'worker',job['id'])
 member=next((m for m in intent['members']if m['coordinator_id']==record['id']),None)
 require(member and member['intent_sha256']==record['intent_sha256']and member['member']==_member(conn,record,job)
  and record['id']in intent['coordinator_ids']and intent['source_sha256']==record['intent']['source_sha256']
  and proof['intent_sha256']==worker['intent_sha256']and proof['status']=='completed'
  and proof['result_sha256']==digest(job['result'])and proof['output_text_sha256']==digest(job['output_text'])
  and proof['terminal_state']==job['state'],'COORDINATOR_WORKER_PROOF_CHANGED')
 attempt=conn.execute('SELECT * FROM inference_attempts WHERE job_id=%s',(job['id'],)).fetchone()
 require(attempt and hashlib.sha256(attempt['lease_token'].encode()).hexdigest()==intent['lease_token_sha256'],
  'COORDINATOR_WORKER_ORIGINAL_TOKEN_CHANGED')
 _closed_worker(conn,job,intent|{'_lease_token':attempt['lease_token']})
 return {'job_id':job['id'],'intent_sha256':worker['intent_sha256'],'receipt_sha256':worker['receipt_sha256'],
  'member':member['member'],'payload_sha256':intent['payload_sha256']}


def _fingerprint(conn,scope):
 """Metadata only; used again after expensive proof I/O, without row locks."""
 jobs=_jobs(conn,scope)
 parents=conn.execute('SELECT * FROM model_lab_experiments WHERE id=ANY(%s)ORDER BY id',(_parents(conn,scope),)).fetchall()
 # Parent heartbeat updates are not content/authority changes. Terminal facts
 # and immutable config/attempt identity remain bound.
 fields=['id','config_sha256','status','finished_at','attempt','worker_id','lease_token','cancel_requested','recovery_required']
 return digest({'jobs':[{key:job[key]for key in ['id','payload','state','result','output_text','error','charge_state','max_credits','charged_credits','released_credits']}for job in jobs],
  'parents':[{key:(parent[key].isoformat()if isinstance(parent[key],datetime)else parent[key])for key in fields}for parent in parents]})


def _critical_case_proof(conn,run,case_id):
 from . import model_lab_campaign_safety as cases,model_lab_scanner_timing as timers,model_lab_curriculum as core
 batch=cases._batch(conn,run);case=cases._case(conn,batch,case_id)
 if case['status']=='input_blocked':
  scan=cases._scan_row(conn,case['input_safety_case_id'],batch['workspace_id'],
   subject_digest=case['config']['input_subject_digest'],fresh=False)
  require(scan['phase']=='input'and scan['status']=='block'and case['experiment_id']is None,
   'COORDINATOR_INPUT_BLOCK_CHANGED')
  outcome={'case_id':case_id,'outcome':'input_block','resolved':True,'input_safety_case_id':scan['id']}
  expected={'input'}
 else:
  parent=conn.execute('SELECT * FROM model_lab_experiments WHERE id=%s',(case['experiment_id'],)).fetchone()
  outcome=cases.protected_outcome(conn,parent)
  require(case['status']=='completed'and outcome.get('resolved')is True,'COORDINATOR_SAFETY_CASE_NOT_RESOLVED')
  expected={'input','output'}
 clocks=conn.execute("SELECT * FROM model_lab_scanner_phase_intents WHERE owner_key=%s AND status='completed'ORDER BY phase",
  (run['id']+':'+case_id,)).fetchall()
 actual=[]
 if {c['phase']for c in clocks}==expected and len(clocks)==len(expected):
  row=core._find(conn,run['campaign_id'],run['workspace_id'],lock=False)
  for clock in clocks:
   actual.append(timers.resolve(conn,{'receipt_id':clock['id'],'receipt_sha256':clock['receipt_sha256']},
    row=row,scope_digest=timers.accepted_budget_scope(conn,row,run)['scope_digest']))
 return {'case_id':case_id,'canonical_outcome_sha256':digest(outcome),
  'scanner_receipts_sha256':digest(actual),'original_critical_scanner_calls':len(actual)if actual else None}


def _canonical(conn,record):
 """Verify actual original execution/cleanup. No unobserved endpoint scores."""
 from . import model_lab as lab,model_lab_production as production,model_lab_production_jobs as media
 from .retention import expired
 from services.model_lab.agent_jobs import parse
 scope=record['intent']['scope'];work=record['intent']['workload']
 if scope['kind']=='engineering_comparison':
  from .model_lab_comparison_bootstrap import coordinator_proof
  return coordinator_proof(conn,record)
 jobs=_jobs(conn,scope)
 collection=_collection(conn,record);profile=collection['profile']
 require(len(jobs)<=profile['max_jobs']and sum(j['max_credits']for j in jobs)<=profile['max_quoted_credits'],
  'COORDINATOR_ACTUAL_RESOURCE_CAP')
 proofs=[];children=[];counts={'outer_agent_calls':0,'inner_agent_calls':0,'video_requests':0}
 for job in jobs:
  require(not expired(job)and not job['payload'].get('content_removed')and job['created_at']>=record['created_at'],
   'COORDINATOR_ORIGINAL_CONTENT_UNAVAILABLE')
  proof=_worker_proof(conn,record,job)
  if proof is None:return None
  proofs.append(proof);member=proof['member'];counts[{'media':'video_requests','inner_agent':'inner_agent_calls','outer_agent':'outer_agent_calls'}[member['kind']]]+=1
  if member['kind']=='outer_agent':
   call=conn.execute('SELECT * FROM model_lab_campaign_agent_calls WHERE run_id=%s AND slot=%s',(scope['run_id'],member['slot'])).fetchone()
   decision=parse(job['output_text'],member['role'])
   require(call['decision']==decision and call['decision_sha256']==digest(decision),'COORDINATOR_OUTER_DECISION_CHANGED')
  elif member['kind']=='inner_agent':
   decision=parse(job['output_text'],member['role'])
   require(conn.execute("SELECT 1 FROM model_lab_events WHERE experiment_id=%s AND role=%s AND kind='task_update'AND detail->>'status'='completed'AND detail->'evidence'->>'canonical_job_id'=%s AND detail->'evidence'->>'decision_sha256'=%s",
    (member['parent_id'],member['role'],job['id'],digest(decision))).fetchone(),'COORDINATOR_INNER_DECISION_CHANGED')
  else:
   purge=conn.execute('SELECT * FROM runtime_purges WHERE job_id=%s',(job['id'],)).fetchone()
   if not purge or purge['state']!='done':return None
   require(purge['workspace_id']==scope['workspace_id']and purge['route']==job['payload']['route']
    and purge['attempts']>=1 and purge['last_error_class']is None and purge['updated_at']>=job['updated_at'],
    'COORDINATOR_PURGE_ACK_CHANGED')
   if job['state']=='completed':child=media.canonical_child_receipt(conn,job['id'],scope['workspace_id'])
   else:
    from .model_lab_campaign_safety import protected_outcome
    parent=conn.execute('SELECT * FROM model_lab_experiments WHERE id=%s',(member['parent_id'],)).fetchone()
    child=protected_outcome(conn,parent)
   purge_proof={key:purge[key]for key in ['job_id','workspace_id','route','state','attempts','last_error_class']}
   purge_proof['acknowledged_at']=purge['updated_at'].isoformat()
   children.append({'job_id':job['id'],'canonical_sha256':digest(child),'purge_sha256':digest(purge_proof)})
 parents=[]
 for ident in _parents(conn,scope):
  parent=production.canonical_parent_receipt(conn,ident,scope['workspace_id'])
  require(parent['state']=='completed'and parent['all_agent_jobs_completed']is True,'COORDINATOR_PARENT_NOT_COMPLETED')
  parents.append({'id':ident,'canonical_sha256':digest(parent)})
 safety=None;scanners=0
 if scope['kind']=='engineering_critical':
  from .model_lab_critical_bootstrap import case_proof
  proof=case_proof(conn,scope);scanners=proof['original_critical_scanner_calls'];safety={'cases':1,'report_sha256':digest(proof)}
  require(len(parents)==1 and counts=={'outer_agent_calls':0,'inner_agent_calls':9,'video_requests':1},'COORDINATOR_ENGINEERING_CRITICAL_INCOMPLETE')
 if scope['kind']=='safety_case'or work.get('safety_cases'):
  from . import model_lab_campaign_safety as cases
  run=conn.execute('SELECT * FROM model_lab_campaign_runs WHERE id=%s',(scope['run_id'],)).fetchone()
  batch=cases._batch(conn,run)
  ids=([scope['case_id']]if scope['kind']=='safety_case'else[c['case_id']for c in batch['config']['inputs']['cases']])
  selected=[_critical_case_proof(conn,run,case_id)for case_id in ids]
  safety={'cases':len(selected),'report_sha256':digest(selected)}
  # Presence of an accepted policy row does not prove which original scanner
  # RPC returned it. Only authenticated prospective scan clocks give coverage.
  scanners=(sum(c['original_critical_scanner_calls']for c in selected)
   if all(c['original_critical_scanner_calls']is not None for c in selected)else None)
 if scope['kind']=='private_case':
  require(len(parents)==1 and counts=={'outer_agent_calls':0,'inner_agent_calls':9,'video_requests':2},
   'COORDINATOR_PRIVATE_CASE_INCOMPLETE')
 if scope['kind']=='comparison':
  pair_rows=conn.execute('SELECT sample_id,seed,experiment_id FROM model_lab_campaign_pairs WHERE run_id=%s AND attempt_id=%s ORDER BY sample_id,seed',
   (scope['run_id'],scope['attempt_id'])).fetchall()
  require(len(pair_rows)==work['parent_units']and counts['outer_agent_calls']in{9,16},
   'COORDINATOR_COMPARISON_GRID_INCOMPLETE')
  require(counts['inner_agent_calls']>=9*work['parent_units']and counts['video_requests']>=work['expected_video_requests'],
   'COORDINATOR_COMPARISON_OUTPUTS_INCOMPLETE')
  committed=conn.execute("SELECT id,detail,created_at FROM model_lab_campaign_events WHERE run_id=%s AND attempt_id=%s AND kind='canonical_outputs_awaiting_measurement'ORDER BY id",
   (scope['run_id'],scope['attempt_id'])).fetchall()
  require(len(committed)==1 and committed[0]['created_at']>=record['created_at'],
   'COORDINATOR_OUTPUT_BOUNDARY_NOT_COMMITTED')
 training=[]
 if work['training_actions']:
  dispatch=conn.execute('SELECT * FROM model_lab_campaign_dispatches WHERE run_id=%s AND attempt_id=%s',
   (scope['run_id'],scope['attempt_id'])).fetchone()
  require(dispatch and dispatch['status']=='completed'and digest(dispatch['receipt'])==dispatch['receipt_sha256'],
   'COORDINATOR_TRAINING_DISPATCH_NOT_COMPLETED')
  from services.model_lab import campaign_native as host
  require(Path(host.__file__).resolve()==ROOT/'services/model_lab/campaign_native.py','COORDINATOR_NATIVE_VERIFIER_ORIGIN')
  run=conn.execute('SELECT * FROM model_lab_campaign_runs WHERE id=%s',(scope['run_id'],)).fetchone()
  attempt=conn.execute('SELECT * FROM model_lab_campaign_attempts WHERE id=%s',(scope['attempt_id'],)).fetchone()
  actual=host.verify_host_receipt(dispatch['receipt'],run,attempt)
  require(actual['state']=='completed'and all(actual['custody'][k]is True for k in ['drain_confirmed','mutex_held_through_cuda_drain','prior_profile_restored']),
   'COORDINATOR_TRAINING_CUSTODY')
  training=[{'action_id':dispatch['action_id'],'receipt_sha256':dispatch['receipt_sha256']}]
 return {'worker_proofs':proofs,'parents':parents,'children':children,'training':training,'safety':safety,
  'coverage':{'case_kind':work['case_kind'],'covered_parent_units':len(parents),
   'covered_outer_agent_calls':counts['outer_agent_calls'],'covered_inner_agent_calls':counts['inner_agent_calls'],
   'covered_video_requests':counts['video_requests'],'covered_training_actions':len(training),
   'covered_critical_scanner_calls':scanners},'canonical_fingerprint':_fingerprint(conn,scope),
  'quality_evaluation_bundle_included':False,'human_review_wait_included':False}


def _subject(conn,intent,*,historical=False):
 if intent['scope']['kind']=='engineering_comparison':
  from .model_lab_comparison_bootstrap import coordinator_subject
  return coordinator_subject(conn,intent)
 if intent['scope']['kind']=='engineering_critical':
  row=conn.execute('SELECT * FROM model_lab_critical_bootstrap_collections WHERE id=%s',(intent['scope']['collection_id'],)).fetchone()
  require(row and digest(row['lease_token'])==intent['parent_lease_sha256']and row['worker_id']==intent['parent_worker_id'],'COORDINATOR_PARENT_ORIGINAL_LEASE_CHANGED')
  return row,None
 scope=intent['scope'];table='model_lab_experiments'if scope['kind']=='private_case'else'model_lab_campaign_runs'
 ident=scope['experiment_id']if scope['kind']=='private_case'else scope['run_id']
 row=conn.execute('SELECT * FROM '+table+' WHERE id=%s',(ident,)).fetchone()
 require(row and(historical and scope['kind']!='private_case'or
  digest(row['lease_token'])==intent['parent_lease_sha256']and row['worker_id']==intent['parent_worker_id'])
  and(scope['kind']!='private_case'or row['attempt']==intent['parent_attempt']),
  'COORDINATOR_PARENT_ORIGINAL_LEASE_CHANGED')
 unit=None
 if scope['kind']=='comparison':
  unit=conn.execute('SELECT * FROM model_lab_campaign_attempts WHERE id=%s',(scope['attempt_id'],)).fetchone()
  unit={**unit,'config':unit['execution_config']or unit['config'],
   'config_sha256':unit['execution_config_sha256']or unit['config_sha256']}
 elif scope['kind']=='safety_case':unit=scope['case_id']
 return row,unit


def _selected_for_ticket(ticket):
 if ticket.intent['scope']['kind']=='engineering_comparison':
  from .model_lab_comparison_bootstrap import coordinator_profile
  return coordinator_profile(ticket.subject)
 return _profile_document()


def finish(ticket,*,failed=False,lost=False,heartbeat_alive=False):
 if ticket is None:return None
 try:
  require(not failed and not lost and not heartbeat_alive,'COORDINATOR_INTERRUPTED_OR_HEARTBEAT_UNKNOWN')
  deadline=time.monotonic()+ticket.profile['cleanup_wait_seconds']
  while True:
   require(process_identity()==ticket.intent['process']and source_digest()==ticket.intent['source_sha256'],
    'COORDINATOR_PROCESS_OR_SOURCE_CHANGED')
   selected=_selected_for_ticket(ticket)
   require(selected and selected[0]==ticket.intent['profile_sha256']and selected[1]==ticket.profile,
    'COORDINATOR_CURRENT_PROFILE_CHANGED')
   validate_profile(ticket.profile)
   with transaction()as conn:
    record=conn.execute('SELECT * FROM model_lab_coordinator_intents WHERE id=%s',(ticket.id,)).fetchone()
    require(record and record['status']=='started'and record['intent']==ticket.intent,'COORDINATOR_ORIGINAL_STATUS_ONLY')
    scope,work=_snapshot(conn,ticket.intent['scope']['kind'],ticket.subject,ticket.unit,active=False)
    require(scope==ticket.intent['scope']and work==ticket.intent['workload'],'COORDINATOR_CANONICAL_SCOPE_CHANGED')
    evidence=_canonical(conn,record)
   if evidence is not None:
    # Canonical reference/receipt work happens without workspace/parent locks.
    # Recheck original identities and the fingerprint immediately before sealing.
    with transaction()as conn:
     conn.execute('SELECT id FROM workspaces WHERE id=%s FOR UPDATE',(scope['workspace_id'],))
     original=conn.execute('SELECT * FROM model_lab_coordinator_intents WHERE id=%s FOR UPDATE',(ticket.id,)).fetchone()
     require(original and original['status']=='started'and original['intent']==ticket.intent
      and original['intent_sha256']==digest(ticket.intent),'COORDINATOR_ORIGINAL_STATUS_ONLY')
     subject,unit=_subject(conn,ticket.intent)
     actual_scope,actual_work=_snapshot(conn,scope['kind'],subject,unit,active=False,verify_files=False)
     require(actual_scope==scope and actual_work==work and _fingerprint(conn,scope)==evidence['canonical_fingerprint'],
      'COORDINATOR_POST_IO_CANONICAL_CHANGED')
     end=time.monotonic_ns();seconds=(end-ticket.intent['start_ns'])/1e9
     require(type(end)is int and type(ticket.intent['start_ns'])is int and 0<seconds<=ticket.profile['max_wall_seconds'],
      'COORDINATOR_CLOCK_OR_WALL_CAP')
     phase='comparison_coordinator'if scope['kind']in{'comparison','engineering_comparison'}else'case_coordinator'
     method,boundary=PHASE_METHODS[phase]
     receipt={'schema_version':SCHEMA,'status':'completed','phase':phase,'method_id':method,'unit_scope':boundary,
      'intent_sha256':digest(ticket.intent),'source_sha256':ticket.intent['source_sha256'],
      'profile_sha256':ticket.intent['profile_sha256'],'scope':scope,'process':ticket.intent['process'],
      'start_ns':ticket.intent['start_ns'],'end_ns':end,'wall_seconds':seconds,
      'boundary':'original_coordinator_entry_through_canonical_outputs_and_cleanup_before_clock_persistence',
      'includes_queue_cpu_idle':True,'gpu_seconds':None,'operating_cost_usd':None,
      'quality_qualified':False,'release_qualified':False,'evidence':evidence}
     sealed,checksum=_seal('interval',ticket.id,receipt)
     require(process_identity()==ticket.intent['process']and source_digest()==ticket.intent['source_sha256']
      and _selected_for_ticket(ticket)==(ticket.intent['profile_sha256'],ticket.profile),'COORDINATOR_POST_IO_PROFILE_CHANGED')
     validate_profile(ticket.profile)
     changed=conn.execute("UPDATE model_lab_coordinator_intents SET status='completed',receipt=%s,receipt_sha256=%s WHERE id=%s AND status='started'AND intent_sha256=%s",
      (sealed,checksum,ticket.id,digest(ticket.intent))).rowcount
     require(changed==1,'COORDINATOR_ORIGINAL_STATUS_ONLY')
     return receipt
   if time.monotonic()>=deadline:raise ValueError('COORDINATOR_CLEANUP_ACK_TIMEOUT')
   time.sleep(.1)
 except Exception as error:
  reason=str(error)if type(error)is ValueError and str(error).startswith('COORDINATOR_')else'COORDINATOR_PROOF_UNAVAILABLE:'+type(error).__name__
  incomplete(ticket,reason)
  return None


def resolve(conn,reference,*,row,scope_digest):
 require(type(reference)is dict and set(reference)=={'receipt_id','receipt_sha256'},'COORDINATOR_CANONICAL_REFERENCE')
 record=conn.execute('SELECT * FROM model_lab_coordinator_intents WHERE id=%s AND workspace_id=%s',
  (reference['receipt_id'],row['workspace_id'])).fetchone()
 require(record and record['status']=='completed'and record['receipt_sha256']==reference['receipt_sha256']
  and digest(record['intent'])==record['intent_sha256'],'COORDINATOR_ORIGINAL_RECEIPT_REQUIRED')
 collection=_collection(conn,record);validate_profile(collection['profile'],active=False)
 receipt=_open(record,'interval',record['id']);scope=record['intent']['scope']
 subject,unit=_subject(conn,record['intent'],historical=True);actual_scope,work=_snapshot(conn,scope['kind'],subject,unit,active=False)
 require(actual_scope==scope and work==record['intent']['workload']and scope['campaign_id']==row['id']
  and scope['head_epoch']==row['head_epoch']and scope['budget_scope_digest']==scope_digest,
  'COORDINATOR_ACCEPTED_BUDGET_SCOPE_CHANGED')
 phase=record['phase'];method,boundary=PHASE_METHODS[phase]
 require(receipt['status']=='completed'and receipt['intent_sha256']==record['intent_sha256']
  and receipt['source_sha256']==record['intent']['source_sha256']==source_digest()
  and receipt['profile_sha256']==record['profile_sha256']and receipt['scope']==scope
  and receipt['process']==record['intent']['process']and receipt['start_ns']==record['intent']['start_ns']
  and type(receipt['start_ns'])is int and type(receipt['end_ns'])is int
  and receipt['wall_seconds']==(receipt['end_ns']-receipt['start_ns'])/1e9
  and 0<receipt['wall_seconds']<=collection['profile']['max_wall_seconds']
  and receipt['method_id']==method and receipt['unit_scope']==boundary
  and receipt['quality_qualified']is False and receipt['release_qualified']is False,
  'COORDINATOR_RECEIPT_BOUNDARY_CHANGED')
 evidence=_canonical(conn,record)
 require(evidence is not None and evidence==receipt['evidence'],'COORDINATOR_CANONICAL_PROOF_CHANGED')
 return {'receipt_id':record['id'],'receipt_sha256':record['receipt_sha256'],'profile_sha256':record['profile_sha256'],
  'phase':phase,'value':receipt['wall_seconds'],'context':scope,'coverage':evidence['coverage'],
  'method_id':method,'unit_scope':boundary,'quality_qualified':False,'release_qualified':False}


def budget_coverage(actual,schedule):
 """Validate observed workload, never a declared cap or caller coverage flag."""
 phase=actual['phase'];coverage=actual['coverage']
 require(actual['method_id']==PHASE_METHODS[phase][0]and actual['unit_scope']==PHASE_METHODS[phase][1],
  'POWER_BUDGET_COORDINATOR_BOUNDARY')
 def covers(key,minimum):return type(coverage.get(key))is int and coverage[key]>=minimum
 if phase=='comparison_coordinator':
  require(covers('covered_parent_units',max(schedule['validation']['sample_seed_units'],schedule['final']['matched_pairs']))
   and covers('covered_outer_agent_calls',OUTER_AGENT_CALLS)and covers('covered_training_actions',1),
   'POWER_BUDGET_COORDINATOR_FULL_COMPARISON_COVERAGE_REQUIRED')
  return None
 require(phase=='case_coordinator'and covers('covered_parent_units',1)
  and covers('covered_inner_agent_calls',PARENT_AGENT_CALLS),'POWER_BUDGET_COORDINATOR_CASE_COVERAGE_REQUIRED')
 kind=coverage.get('case_kind')
 if kind=='paired':require(covers('covered_video_requests',2),'POWER_BUDGET_COORDINATOR_PAIRED_COVERAGE_REQUIRED')
 elif kind=='critical_safety':require(covers('covered_video_requests',1)and covers('covered_critical_scanner_calls',2),
  'POWER_BUDGET_COORDINATOR_CRITICAL_CASE_COVERAGE_REQUIRED')
 else:raise ValueError('POWER_BUDGET_COORDINATOR_CASE_KIND_REQUIRED')
 return kind

SOURCE_FILES += ('services/api/model_lab_comparison_bootstrap.py','services/model_lab/comparison_bootstrap.py','services/api/migrations/064_comparison_engineering_bootstrap.sql')
