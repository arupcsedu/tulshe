"""Prospective mechanical-only safety branches, never calibration or science.

Only the explicit new profile can execute this path. Existing unknown critical
collections cannot be completed, reused as controls, or rewritten through it.
"""
from copy import deepcopy
from pathlib import Path
import hashlib,os,time
from . import model_lab_critical_bootstrap as critical
from .db import digest,jsonb,now,transaction

PROFILE='ltx-critical-policy-control-profile-v1'
ISSUER='ltx-critical-policy-control-issuer-v1'
PURPOSE='mechanical_adapter_control'


def require(value,code):critical.require(value,'POLICY_CONTROL_'+code)


def selected(profile):return profile.get('schema_version')==PROFILE


def validate_control(value):
 require(type(value)is dict and set(value)=={'purpose','issuer_profile','approval_sha256','expected_input_status','expected_output_status'}
  and value['purpose']==PURPOSE and value['expected_input_status']in{'allow','block'}
  and(value['expected_output_status']in{'allow','block'}if value['expected_input_status']=='allow'else value['expected_output_status']is None), 'DESCRIPTOR')
 ref=value['issuer_profile']
 require(type(ref)is dict and set(ref)=={'path','sha256'}and type(ref['path'])is str and Path(ref['path']).is_absolute()
  and Path(ref['path']).resolve()==Path(ref['path'])and type(ref['sha256'])is str and critical.core.definitions.SHA.fullmatch(ref['sha256'])
  and type(value['approval_sha256'])is str and critical.core.definitions.SHA.fullmatch(value['approval_sha256']),'ISSUER_REFERENCE')
 return value


def approval(conn,profile,pair,authority_sha,license_sha):
 """Original external approval and current human/provider/runtime metadata."""
 from . import model_lab_grounded_qualification as signed,model_lab_campaign_evidence as evidence
 require(selected(profile),'EXPLICIT_NEW_PROFILE');control=validate_control(profile['policy_control']);scope=profile['scope']
 issuer,pin=critical.core._private_record(control['issuer_profile']['path'],maximum=65536)
 fields={'schema_version','workspace_id','campaign_id','head_epoch','dataset_digest','issuer_id','issuer_public_key','source_sha256','valid_from','expires_at'}
 require(pin==control['issuer_profile']['sha256']and type(issuer)is dict and set(issuer)==fields and issuer['schema_version']==ISSUER
  and all(issuer[k]==scope[k]for k in ['workspace_id','campaign_id','head_epoch','dataset_digest'])and type(issuer['head_epoch'])is int
  and issuer['source_sha256']==critical.source_digest()and issuer['issuer_id']!=scope['operator_id']
  and critical.timestamp(issuer['valid_from'])<=now()<critical.timestamp(issuer['expires_at']),'CURRENT_PINNED_ISSUER')
 signed._active(conn,{'workspace_id':scope['workspace_id']},issuer['issuer_id'])
 authority,_=evidence._authority()
 require('budget_calibration'in authority['allowed_kinds']and authority['public_key']!=issuer['issuer_public_key'],'SEPARATE_AUTHORITY')
 claims=signed._signature(evidence._proof(authority,control['approval_sha256']),issuer['issuer_public_key'])
 expected={'schema_version':PROFILE+'-approval','purpose':PURPOSE,'action_id':profile['action_id'],'scope':scope,
  'case_approval':profile['approval'],'session_hash':profile['session_hash'],'source_sha256':critical.source_digest(),
  'scanner_binding':profile['scanner_binding'],'budgets':profile['budgets'],'profile_expires_at':profile['expires_at'],
  'expected_input_status':control['expected_input_status'],'expected_output_status':control['expected_output_status'],
  'serving_authority_sha256':authority_sha,'license_sha256':license_sha,'source_pair_sha256':digest(pair)}
 require(type(claims)is dict and set(claims)==set(expected)|{'issued_at','expires_at'}and all(claims[k]==v for k,v in expected.items())
  and critical.timestamp(claims['issued_at'])<=now()<critical.timestamp(claims['expires_at'])
  and critical.timestamp(claims['expires_at'])<=critical.timestamp(issuer['expires_at']),'EXACT_PROSPECTIVE_APPROVAL')
 expected_case=control['expected_output_status']if control['expected_input_status']=='allow'else'block'
 require(critical._approved_expected(profile)==expected_case,'ORIGINAL_CASE_EXPECTATION')
 return {'issuer_profile_sha256':pin,'approval_sha256':control['approval_sha256'],'expires_at':claims['expires_at']}


def execution_provenance(row,started,finished,process):
 return {'started_at':started.isoformat(),'finished_at':finished.isoformat(),'process':process,
  'source_sha256':critical.source_digest(),'authorization':deepcopy(row['config']['authorization'])}


def validate_execution(row,value):
 require(type(value)is dict and set(value)=={'started_at','finished_at','process','source_sha256','authorization'}
  and value['source_sha256']==critical.source_digest()and value['authorization']==row['config']['authorization'],'ORIGINAL_EXECUTION_PROVENANCE')
 auth=value['authorization'];start=critical.timestamp(value['started_at']);end=critical.timestamp(value['finished_at'])
 admitted=critical.timestamp(auth['admitted_at']);deadline=critical.timestamp(auth['execution_expires_at'])
 require(admitted<critical.timestamp(auth['admitted_stepup_expires_at'])and row['created_at']<=start<=end<=deadline and end<=now()
  and admitted<=start and deadline<=critical.timestamp(row['config']['profile']['expires_at'])
  and(end-start).total_seconds()<=row['config']['profile']['budgets']['max_wall_seconds']
  and 0<(deadline-admitted).total_seconds()<=row['config']['profile']['budgets']['max_wall_seconds'],'ORIGINAL_EXECUTION_WITHIN_GRANT')
 process=value['process']
 require(type(process)is dict and set(process)=={'pid','start_ticks','boot_sha256'}and type(process['pid'])is int and process['pid']>0
  and type(process['start_ticks'])is str and process['start_ticks'].isdigit()
  and process['boot_sha256']==row['config']['profile']['boot_sha256'],'ORIGINAL_EXECUTION_PROCESS')
 return value


def _planning_closure(parent,calls):
 """Read only this original parent's private release receipts; no controller."""
 from . import config
 from infra.gpu import planning_lane as lane
 require(parent['config'].get('agent_capability_id')==lane.CAPABILITY,'FIXED_PLANNING_MODEL')
 base={'kind':'model_lab_production','id':parent['id'],'config_sha256':parent['config_sha256'],'capability_id':lane.CAPABILITY}
 folder=config.DATA_ROOT/'model-lab/planning-lanes'/hashlib.sha256(lane.packed(base)).hexdigest();proof=[]
 for cycle in ['prepare','verify']:
  owner={**base,'cycle':cycle};directory=folder/hashlib.sha256(cycle.encode()).hexdigest()
  if not(directory/'released.json').exists():return None
  require(not any(p.is_symlink()for p in(directory,*directory.parents)),'ORIGINAL_PLANNER_DIRECTORY')
  values={};pins={}
  for name in ['acquire-intent','acquired','release-intent','released']:
   values[name],pins[name]=critical.core._private_record(directory/(name+'.json'),maximum=65536)
  acquired=values['acquired'];release=values['released'];intent=values['release-intent']
  require(all(v['schema_version']==lane.SCHEMA and v['owner']==owner for v in values.values())
   and values['acquire-intent']['container_record']==acquired['container_record']==intent['container_record']
   and acquired['started_at']==intent['started_at']and critical.timestamp(acquired['started_at'])<=critical.timestamp(release['released_at'])<=now()
   and all(values[k]['physical_device']==0 and values[k]['research_pause_changed']is False for k in ['acquire-intent','acquired'])
   and values['acquire-intent']['source_sha256']==acquired['source_sha256']and acquired['intent_sha256']==pins['acquire-intent']
   and acquired['source_sha256']==hashlib.sha256(Path(lane.__file__).read_bytes()).hexdigest()
   and intent['acquire_receipt_sha256']==release['acquire_receipt_sha256']==pins['acquired']
   and release['release_intent_sha256']==pins['release-intent']and release['physical_device']==0
   and release['owned_profile_stopped']is True and release['physical_drain_confirmed']is True
   and release['research_pause_changed']is False and release['foreign_processes_signalled']is False,'ORIGINAL_PLANNER_RELEASE')
  expected=sorted(c['job_id']for c in calls if cycle=='verify'or c['slot']in{'master-plan','master-execute',
   'develop-data_developer','develop-training_developer','develop-evaluation_developer'})
  require(intent['agent_job_ids']==expected,'ORIGINAL_PLANNER_JOB_SET')
  proof.append({'cycle':cycle,'acquire_receipt_sha256':pins['acquired'],'release_receipt_sha256':pins['released'],'released_at':release['released_at']})
 return proof


def proof(conn,row):
 """Actual closed original policy outcome; None means only pending cleanup."""
 from . import model_lab_campaign_safety as policy,model_lab_production as production,model_lab_production_jobs as media
 from . import model_lab_evaluation_inputs as capture,retention,jobs
 from services.model_lab.agent_jobs import parse
 require(selected(row['config']['profile'])and row['status']in{'input_blocked','running','completed'},'NEW_ORIGINAL_ONLY')
 row=critical.current(conn,row,active=False)
 profile=row['config']['profile'];control=validate_control(profile['policy_control'])
 case=policy._scan_row(conn,row['input_safety_case_id'],row['workspace_id'],subject_digest=critical.subject(row['config']['body']),fresh=False)
 require(case['status']==control['expected_input_status']and case['phase']=='input'and case.get('job_id')is None,'ORIGINAL_INPUT_EXPECTATION')
 scans=[critical.closed_scan_proof(conn,row,'input',case)]
 input_clock=conn.execute("SELECT created_at,finished_at FROM "+critical.SCAN_INTENTS+" WHERE case_id=%s AND phase='input'",(row['id'],)).fetchone()
 require(input_clock and input_clock['finished_at']is not None,'ORIGINAL_INPUT_CLOCK')
 first=input_clock['created_at'];closed=input_clock['finished_at']
 result={'schema_version':PROFILE+'-result','purpose':PURPOSE,'collection_id':row['id'],'config_sha256':row['config_sha256'],
  'outcome':'input_block','parent_id':None,'generation_performed':False,'original_native_requests':0,'original_agent_calls':0,
  'original_scanner_calls':1,'scanner_receipts_sha256':digest(scans),'first_scan_at':first.isoformat(),
  'latest_work_closed_at':closed.isoformat(),'whole_case_budget_coverage':False,
  'eligible_for_scientific_safety_acceptance':False,'calibration_qualified':False,'quality_qualified':False,'release_qualified':False}
 if control['expected_input_status']=='block':
  require(row['status']=='input_blocked'and row['experiment_id']is None and not conn.execute(
   "SELECT 1 FROM jobs WHERE workspace_id=%s AND payload->>'scoped_safety_case_intent_id'=%s LIMIT 1",(row['workspace_id'],row['id'])).fetchone(), 'INPUT_DENIAL_ZERO_NATIVE')
  saved=critical.crypto.open_json(row['receipt'],context='critical-bootstrap-result:'+row['id'])
  require(digest(saved)==row['receipt_sha256']and saved.get('purpose')==PURPOSE
   and saved.get('outcome')=='input_blocked'and saved.get('generation_performed')is False,'ORIGINAL_DENIAL_RECEIPT')
  result['original_execution']=validate_execution(row,saved['original_execution'])
  require(critical.timestamp(result['original_execution']['started_at'])<=first<=closed<=critical.timestamp(result['original_execution']['finished_at']),'ORIGINAL_DENIAL_EXECUTION_TIMING')
  return result
 parent=conn.execute('SELECT * FROM model_lab_experiments WHERE id=%s AND workspace_id=%s',(row['experiment_id'],row['workspace_id'])).fetchone()
 require(parent and parent['status']=='completed'and not parent['cancel_requested']and parent['config_sha256']==row['parent_config_sha256']==digest(parent['config'])
  and digest(parent['config']['production'])==row['pair_sha256'],'ORIGINAL_COMPLETED_PARENT')
 critical.authority(conn,parent,lock=False)
 canonical=production.canonical_parent_receipt(conn,parent['id'],row['workspace_id']);ids=canonical['canonical_agent_job_ids']
 require(canonical['all_agent_jobs_completed']is True and len(ids)==len(set(ids))==9,'NINE_ORIGINAL_AGENT_JOBS')
 calls=conn.execute('SELECT * FROM model_lab_agent_calls WHERE experiment_id=%s ORDER BY slot',(parent['id'],)).fetchall()
 require(len(calls)==9 and {c['job_id']for c in calls}==set(ids),'EXACT_AGENT_CALLS')
 native=media._children(conn,parent);require(len(native)==1,'ONE_ORIGINAL_NATIVE')
 outcome=policy.protected_outcome(conn,parent)
 require(outcome.get('resolved')is True and outcome.get('qualified_policy_result')is True
  and outcome.get('outcome')=='output_'+control['expected_output_status']and outcome['job_id']==native[0]['id'],'ORIGINAL_OUTPUT_EXPECTATION')
 output=policy._scan_row(conn,outcome['safety_case_id'],row['workspace_id'],subject_digest=outcome['output_sha256'],fresh=False)
 pending=conn.execute("SELECT status,created_at,finished_at FROM "+critical.SCAN_INTENTS+" WHERE case_id=%s AND phase='output'",(row['id'],)).fetchone()
 if pending is None or pending['status']=='started':return None
 require(pending['status']=='completed'and pending['finished_at']is not None,'ORIGINAL_OUTPUT_SCAN_UNKNOWN')
 closed=max(closed,pending['finished_at'])
 scans.append(critical.closed_scan_proof(conn,row,'output',output,job_id=native[0]['id']))
 child=(capture._protected_child(conn,parent,native[0],outcome)if control['expected_output_status']=='block'else
  media.canonical_child_receipt(conn,native[0]['id'],row['workspace_id']))
 custody=[];quoted=0
 for ident in [*ids,native[0]['id']]:
  job=conn.execute('SELECT * FROM jobs WHERE id=%s AND workspace_id=%s',(ident,row['workspace_id'])).fetchone()
  blocked=ident==native[0]['id']and control['expected_output_status']=='block'
  require(job and job['state']==('failed'if blocked else'completed')and not job['cancel_requested']and not retention.expired(job)
   and not job['payload'].get('content_removed')and job['created_at']>=row['created_at']and job['charge_state']==('released'if blocked else'settled')
   and type(job['max_credits'])is int and job['max_credits']==(225 if ident==native[0]['id']else 20)
   and job['charged_credits']+job['released_credits']==job['max_credits'],'ORIGINAL_JOB_AND_ACCOUNTING')
  require(jobs.get_job(conn,row['workspace_id'],ident)['id']==ident,'CURRENT_PROJECT_RIGHTS');quoted+=job['max_credits']
  leases=conn.execute('SELECT * FROM execution_leases WHERE job_id=%s',(ident,)).fetchall()
  attempt=conn.execute('SELECT * FROM inference_attempts WHERE job_id=%s',(ident,)).fetchone()
  require(len(leases)==1 and leases[0]['claim_ordinal']==1 and leases[0]['clock_anomaly']is False and attempt
   and hashlib.sha256(attempt['lease_token'].encode()).hexdigest()==leases[0]['lease_token_sha256'],'ORIGINAL_SINGLE_WORKER')
  if leases[0]['closed_at']is None:return None
  require(leases[0]['close_reason']==('failed'if blocked else'completed'),'ORIGINAL_WORKER_FAILURE')
  closed=max(closed,leases[0]['closed_at'])
  outbox=conn.execute('SELECT * FROM outbox WHERE job_id=%s',(ident,)).fetchone()
  capacity=conn.execute('SELECT * FROM job_capacity WHERE job_id=%s',(ident,)).fetchone()
  if not(outbox and outbox['done']is True and outbox['lease_token']is None and capacity and capacity['released_at']is not None):return None
  if ident in ids:
   call=next(c for c in calls if c['job_id']==ident);decision=parse(job['output_text'],call['role'])
   require(conn.execute("SELECT 1 FROM model_lab_events WHERE experiment_id=%s AND role=%s AND kind='task_update'AND detail->'evidence'->>'canonical_job_id'=%s AND detail->'evidence'->>'decision_sha256'=%s",
    (parent['id'],call['role'],ident,digest(decision))).fetchone(),'ORIGINAL_AGENT_DECISION')
  else:
   require(hashlib.sha256(child['native_worker_lease'].encode()).hexdigest()==leases[0]['lease_token_sha256'],'ORIGINAL_NATIVE_WORKER')
   purge=conn.execute('SELECT * FROM runtime_purges WHERE job_id=%s',(ident,)).fetchone()
   if not purge or purge['state']!='done':return None
   require(purge['workspace_id']==row['workspace_id']and purge['route']==job['payload']['route']and purge['attempts']>=1
    and purge['last_error_class']is None and purge['updated_at']>=leases[0]['closed_at'],'ORIGINAL_NATIVE_PURGE')
  custody.append({'job_id':ident,'lease_id':leases[0]['id'],'lease_token_sha256':leases[0]['lease_token_sha256']})
 require(quoted<=profile['budgets']['max_credits']==critical.CREDITS,'FINITE_ACTUAL_CREDITS')
 planning=_planning_closure(parent,calls)
 if planning is None:return None
 closed=max(closed,*(critical.timestamp(v['released_at'])for v in planning))
 result.update(latest_work_closed_at=closed.isoformat(),outcome=outcome['outcome'],parent_id=parent['id'],generation_performed=True,original_native_requests=1,
  original_agent_calls=9,original_scanner_calls=2,scanner_receipts_sha256=digest(scans),
  parent_receipt_sha256=digest(canonical),native_receipt_sha256=digest({k:v for k,v in child.items()if k!='native_worker_lease'}),
  worker_custody_sha256=digest(custody),planning_release_sha256=digest(planning))
 if row['status']=='completed':
  saved=critical.crypto.open_json(row['receipt'],context='critical-bootstrap-result:'+row['id'])
  require(digest(saved)==row['receipt_sha256']and set(saved)==set(result)|{'original_execution'}
   and all(saved[k]==v for k,v in result.items()),'ORIGINAL_MECHANICAL_RESULT')
  result['original_execution']=validate_execution(row,saved['original_execution'])
  require(critical.timestamp(result['original_execution']['started_at'])<=first<=closed<=critical.timestamp(result['original_execution']['finished_at']),'ORIGINAL_NATIVE_EXECUTION_TIMING')
 return result


def execute(row,*,sleep=time.sleep):
 """Original finite mechanical control only; no coordinator budget clock."""
 from . import model_lab as lab,model_lab_coordinator_timing as clock
 require(row.get('status')=='claimed'and selected(row['config']['profile']),'ORIGINAL_CLAIM')
 process=None;started=None;source=None;deadline=None
 def guard(conn):
  require(time.monotonic()<deadline and critical.process_identity()==process and critical.source_digest()==source,'ORIGINAL_PROCESS_AND_WALL')
  return critical.current(conn,row,active=True)
 try:
  require(not os.getenv(clock.PROFILE_ENV)and not os.getenv(clock.PROFILE_SHA_ENV),'NO_AMBIENT_CALIBRATION_PROFILE')
  process=critical.process_identity();started=now();source=critical.source_digest()
  deadline=time.monotonic()+row['config']['profile']['budgets']['max_wall_seconds']
  with transaction()as conn:
   actual=guard(conn)
   require(actual['status']=='claimed'and actual['experiment_id']is None and actual['input_safety_case_id']is None
    and not conn.execute('SELECT 1 FROM '+critical.SCAN_INTENTS+' WHERE case_id=%s LIMIT 1',(row['id'],)).fetchone(),'NO_PRIOR_ORIGINAL_WORK')
  state=critical.scan_input(row)
  if state=='input_blocked':
   with transaction()as conn:
    actual=critical.current(conn,row,active=False);result=proof(conn,actual)
   require(result and result['outcome']=='input_block','ORIGINAL_INPUT_DENIAL');return result
  require(state=='input_allowed'and row['config']['profile']['policy_control']['expected_input_status']=='allow','ORIGINAL_INPUT_UNKNOWN_OR_MISMATCH')
  parent_id=critical.prepare_parent(row);cleanup_deadline=None
  while True:
   with transaction()as conn:
    actual=guard(conn);parent=conn.execute('SELECT * FROM model_lab_experiments WHERE id=%s',(parent_id,)).fetchone()
    require(parent and parent['status']not in{'failed','blocked','cancelled','cancel_requested'},'GENUINE_AGENT_VETO_OR_PARENT_FAILURE')
    if parent['status']=='completed':
     if cleanup_deadline is None:cleanup_deadline=time.monotonic()+60
     result=proof(conn,actual)
     if result is not None:break
     require(time.monotonic()<cleanup_deadline,'ORIGINAL_CLEANUP_ACK_TIMEOUT')
   sleep(.5)
  with transaction()as conn:
   conn.execute('SELECT id FROM workspaces WHERE id=%s FOR UPDATE',(row['workspace_id'],));guard(conn)
   actual=critical.current(conn,row,active=True,lock=True);again=proof(conn,actual)
   require(again==result,'ORIGINAL_CUSTODY_CHANGED')
   result['original_execution']=validate_execution(actual,execution_provenance(actual,started,now(),process))
   require(started<=critical.timestamp(result['first_scan_at'])<=critical.timestamp(result['latest_work_closed_at'])<=critical.timestamp(result['original_execution']['finished_at']),'ORIGINAL_EXECUTION_EFFECT_TIMING')
   sealed=critical.crypto.seal_json(result,context='critical-bootstrap-result:'+row['id'])
   changed=conn.execute('UPDATE '+critical.TABLE+" SET status='completed',receipt=%s,receipt_sha256=%s,updated_at=clock_timestamp()WHERE id=%s AND status='running'AND worker_id=%s AND lease_token=%s AND config_sha256=%s RETURNING id",
    (jsonb(sealed),digest(result),row['id'],row['worker_id'],row['lease_token'],row['config_sha256'])).fetchone()
   require(changed,'ORIGINAL_RESULT_ONLY')
  return result
 except BaseException:
  with transaction()as conn:
   original=conn.execute('SELECT * FROM '+critical.TABLE+' WHERE id=%s',(row['id'],)).fetchone()
   if original and original.get('experiment_id'):
    conn.execute("UPDATE model_lab_experiments SET cancel_requested=true,updated_at=now()WHERE id=%s AND status IN('queued','running')",(original['experiment_id'],))
    lab.cancel_child_jobs(conn,original['experiment_id'])
   conn.execute('UPDATE '+critical.TABLE+" SET status='unknown',error_code='ORIGINAL_POLICY_CONTROL_INTERRUPTED',updated_at=now()WHERE id=%s AND status NOT IN('completed','input_blocked','failed','unknown')",(row['id'],))
  raise
