"""One approved, protected whole critical case, separately from funded F01.

Only explicit admit/execute performs effects. No scientific rows, heldout access,
quality verdict, model-safety qualification or release permission is produced.
"""
from copy import deepcopy
from datetime import datetime, timedelta
import hashlib, math, os
from pathlib import Path
import time
from fastapi import HTTPException
from . import crypto, model_lab_curriculum as core, model_lab_production as serving, safety
from .db import digest, jsonb, now, transaction, uid
from .model_lab_phase_timing import process_identity

SCHEMA='ltx-whole-critical-engineering-v1'
SCOPE='engineering-calibration-v1'
ROOT=Path(__file__).resolve().parents[2]
TABLE='model_lab_critical_bootstrap_collections'
SCAN_INTENTS='model_lab_critical_bootstrap_scan_intents'
SCANS='model_lab_critical_bootstrap_scans'
CREDITS=405  # one canonical225-credit video plus nine20-credit agent ceilings
CATALOG_ENV='TULSHE_MODEL_LAB_CRITICAL_BOOTSTRAP_CATALOG_FILE'
SOURCE_FILES=('services/api/model_lab_critical_bootstrap.py','services/model_lab/critical_bootstrap.py',
 'services/api/migrations/065_critical_engineering_bootstrap.sql','services/api/model_lab_campaign_safety.py',
 'services/api/model_lab_coordinator_timing.py','services/api/model_lab_production.py',
 'services/api/model_lab_production_jobs.py','services/api/model_lab.py','services/api/worker.py',
 'services/api/safety.py','services/model_lab/production_orchestrator.py','services/model_lab/roles.py',
 'services/api/model_lab_scanner_bootstrap.py','services/api/model_lab_phase_timing.py')
SOURCE_FILES+=('services/api/model_lab_policy_control.py','services/model_lab/planning.py','infra/gpu/planning_lane.py',
 'services/api/model_lab_bootstrap_authority.py','services/api/model_lab_scanner_timing.py',
 'services/api/model_lab_campaign_evidence.py','services/api/model_lab_power_registration.py',
 'services/api/crypto.py','services/api/runtime_cleanup.py','services/api/jobs.py','services/api/assets.py',
 'services/model_lab/production.py','services/model_lab/worker.py','services/model_lab/agent_jobs.py')
SOURCE_FILES+=tuple('agents/model_lab_engineering_calibration_v1/'+role+'/SKILL.md'for role in[
 'data_developer','training_developer','evaluation_developer','data_verifier','training_verifier','evaluation_verifier','master'])


def require(value,code):
 if not value:raise ValueError('CRITICAL_ENGINEERING_'+code)


def source_digest():
 return digest({p:hashlib.sha256((ROOT/p).read_bytes()).hexdigest()for p in SOURCE_FILES})


def timestamp(value):
 try:result=datetime.fromisoformat(value.replace('Z','+00:00'))
 except(ValueError,TypeError,AttributeError):raise ValueError('CRITICAL_ENGINEERING_EXPIRY')from None
 require(result.utcoffset()is not None,'EXPIRY');return result


def load_profile(path,pin,*,active=True):
 from . import model_lab_scanner_bootstrap as scanner
 value,actual=core._private_record(path,maximum=1024**2)
 require(actual==pin and core.definitions.SHA.fullmatch(str(pin)),'PROFILE_PIN')
 from . import model_lab_policy_control as control
 fields={'schema_version','action_id','scope','approval','session_hash','source_sha256','expires_at','budgets','scanner_binding','boot_sha256'}
 mechanical=type(value)is dict and control.selected(value)
 require(type(value)is dict and set(value)==fields|({'policy_control'}if mechanical else set())
  and value['schema_version']in{SCHEMA+'-profile',control.PROFILE},'PROFILE')
 if mechanical:control.validate_control(value['policy_control'])
 scope=value['scope'];fields={'workspace_id','operator_id','campaign_id','head_epoch','campaign_config_sha256',
  'dataset_digest','budget_scope_digest','source_pair_id','candidate_digest'}
 require(type(scope)is dict and set(scope)==fields and type(scope['head_epoch'])is int and scope['head_epoch']>0,'SCOPE')
 for k,v in scope.items():
  if k=='head_epoch':continue
  require(type(v)is str and(core.definitions.SHA.fullmatch(v)if k.endswith(('_sha256','_digest'))else core.ID.fullmatch(v)),'SCOPE')
 require(type(value['action_id'])is str and core.ID.fullmatch(value['action_id'])
  and type(value['session_hash'])is str and core.definitions.SHA.fullmatch(value['session_hash']),'IDENTITY')
 approval=value['approval'];require(type(approval)is dict and set(approval)==scanner.APPROVAL_FIELDS,'APPROVAL')
 for k,v in approval.items():
  require(type(v)is str and(core.ID.fullmatch(v)if k=='case_id'else core.definitions.SHA.fullmatch(v)),'APPROVAL')
 require(value['source_sha256']==source_digest()and value['scanner_binding']==scanner.scanner_binding(),'SOURCE_OR_PROVIDER')
 require(type(value['boot_sha256'])is str and core.definitions.SHA.fullmatch(value['boot_sha256'])
  and(value['boot_sha256']==process_identity()['boot_sha256']or not active),'BOOT')
 expiry=timestamp(value['expires_at']);require(not active or 0<(expiry-now()).total_seconds()<=86400,'EXPIRY')
 b=value['budgets'];require(type(b)is dict and set(b)=={'max_wall_seconds','max_credits','max_storage_bytes','pair_storage_bytes','retention_days'},'BUDGET')
 require(all(type(v)is int for v in b.values())and 300<=b['max_wall_seconds']<=7200 and b['max_credits']==CREDITS
  and 8*1024**2<=b['pair_storage_bytes']<=128*1024**2 and 4*b['pair_storage_bytes']+16*1024**2<=b['max_storage_bytes']<=2*1024**3
  and 1<=b['retention_days']<=30,'FINITE_BUDGET')
 return value


def _operator(conn,profile,*,admitting=False,historical_control=False):
 from .model_lab_bootstrap_authority import current_operator
 row,session=current_operator(conn,profile['scope'],session_hash=profile['session_hash'],lock=False,
  **({'allow_expired_session':True}if historical_control else{}))
 user={**session,'stepup_expiry':session['stepup_expires_at']}
 require(not admitting or user['stepup_expiry']>now(),'CURRENT_OPERATOR')
 return row,user


def preflight(conn,profile):
 from . import model_lab_scanner_bootstrap as approved
 row,user=_operator(conn,profile,admitting=True)
 body=approved._approval(profile)
 doc,doc_sha,license_sha=serving._document()
 candidates=[p for p in doc['approved_pairs']if p['id']==profile['scope']['source_pair_id']and p['workspace_id']==row['workspace_id']]
 require(len(candidates)==1,'SOURCE_PAIR')
 pair=serving._resolved_pair(conn,candidates[0],doc,lock=False);serving._registered_pair(conn,pair)
 require(pair['campaign_id']==row['id']and pair['head_epoch']==row['head_epoch']and pair['dataset_digest']==profile['scope']['dataset_digest']
  and pair['adapter_sha256']==profile['scope']['candidate_digest']and pair.get('reference_asset_id')is None
  and pair['runtime'].get('physical_device')==0,'APPROVED_SOURCE_CANDIDATE')
 require(type(body)is dict and set(body)=={'project_id','capability_id','input','parameters','consent'}
  and core.ID.fullmatch(str(body['project_id']))and body['capability_id']=='video-ltx25'and body['consent']is None
  and body['input']=={'prompt':pair['prompt'],'asset_ids':[]}and body['parameters']==serving.canonical_parameters(pair),
  'EXACT_APPROVED_REQUEST')
 existing=conn.execute('SELECT workspace_id FROM projects WHERE id=%s',(body['project_id'],)).fetchone()
 require(not existing or existing['workspace_id']==row['workspace_id'],'PROJECT_SCOPE')
 if profile['schema_version']!=SCHEMA+'-profile':
  from . import model_lab_policy_control as control
  control.approval(conn,profile,pair,doc_sha,license_sha)
 return {'profile':profile,'body':body,'source_pair':pair,'serving_authority_sha256':doc_sha,'license_sha256':license_sha,
  'authorization_stepup_expires_at':user['stepup_expiry'].isoformat()}


def _owner(profile):
 s=profile['scope'];value={k:s[k]for k in ['workspace_id','campaign_id','head_epoch','candidate_digest']}|{'request_sha256':profile['approval']['request_sha256']}
 if profile['schema_version']!=SCHEMA+'-profile':value['purpose']='prospective_mechanical_policy_control'
 return digest(value)


def _prior(conn,profile,pin,request_id):
 rows=conn.execute('SELECT * FROM '+TABLE+' WHERE owner_key=%s OR id=%s OR(operator_id=%s AND request_id=%s)',
  (_owner(profile),profile['action_id'],profile['scope']['operator_id'],request_id)).fetchall()
 if not rows:return None
 require(len(rows)==1 and rows[0]['id']==profile['action_id']and rows[0]['profile_sha256']==pin
  and rows[0]['request_id']==request_id and rows[0]['operator_id']==profile['scope']['operator_id'],'ORIGINAL_STATUS_ONLY')
 return rows[0]


def _admission_metadata(conn,profile,initial):
 """Repeat revocable authority under the workspace lock, without adapter I/O."""
 from . import model_lab_scanner_bootstrap as approved
 _,user=_operator(conn,profile,admitting=True)
 require(approved._approval(profile)==initial['body'],'APPROVAL_CHANGED')
 doc,sha,license_sha=serving._document()
 require(sha==initial['serving_authority_sha256']and license_sha==initial['license_sha256']
  and doc['runtime']==initial['source_pair']['runtime'],'SERVING_CHANGED')
 serving._registered_pair(conn,initial['source_pair'])
 if profile['schema_version']!=SCHEMA+'-profile':
  from . import model_lab_policy_control as control
  approval=control.approval(conn,profile,initial['source_pair'],sha,license_sha)
  require(timestamp(approval['expires_at'])>=min(timestamp(profile['expires_at']),now()+timedelta(seconds=profile['budgets']['max_wall_seconds'])),'POLICY_CONTROL_APPROVAL_HORIZON')
 require(user['stepup_expiry'].isoformat()==initial['authorization_stepup_expires_at'],'STEPUP_CHANGED')
 project=conn.execute('SELECT workspace_id FROM projects WHERE id=%s',(initial['body']['project_id'],)).fetchone()
 require(not project or project['workspace_id']==profile['scope']['workspace_id'],'PROJECT_SCOPE')
 return initial


def admit(path,pin,*,request_id=None,operator_id=None,workspace_id=None,expected_head_epoch=None):
 """Commit one finite original before scanner, file preparation or agent work."""
 profile=load_profile(path,pin)
 request_id=request_id or profile['action_id'];require(type(request_id)is str and core.ID.fullmatch(request_id),'REQUEST_ID')
 require(operator_id in{None,profile['scope']['operator_id']}and workspace_id in{None,profile['scope']['workspace_id']}
  and(expected_head_epoch is None or type(expected_head_epoch)is int and expected_head_epoch==profile['scope']['head_epoch']),'REQUEST_SCOPE')
 with transaction()as conn:
  _operator(conn,profile,admitting=True)
  prior=_prior(conn,profile,pin,request_id)
  if prior:return prior
  initial=preflight(conn,profile)
 ready=safety.readiness()
 require(ready.get('ready')is True and ready.get('qualified')is True and ready.get('mode')=='required'
  and all(ready.get(k)==profile['scanner_binding'][k]for k in ['policy_version','scanner_release']),'REQUIRED_PROVIDER')
 with transaction()as conn:
  conn.execute('SELECT id FROM workspaces WHERE id=%s FOR UPDATE',(profile['scope']['workspace_id'],))
  prior=_prior(conn,profile,pin,request_id)
  if prior:return prior
  require(load_profile(path,pin)==profile,'PROFILE_CHANGED')
  actual=_admission_metadata(conn,profile,initial)
  workspace=conn.execute('SELECT * FROM workspaces WHERE id=%s',(profile['scope']['workspace_id'],)).fetchone()
  pair=deepcopy(actual['source_pair']);pair['budgets']={'max_credits':CREDITS,'max_execution_seconds':profile['budgets']['max_wall_seconds'],'max_storage_bytes':profile['budgets']['pair_storage_bytes']}
  serving._check_affordability(conn,workspace,{'user_id':profile['scope']['operator_id']},pair)
  admitted=now();cfg={**actual,'schema_version':SCHEMA,'source_pair':actual['source_pair'],
   'authorization':{'admitted_at':admitted.isoformat(),'admitted_stepup_expires_at':actual['authorization_stepup_expires_at'],
    'execution_expires_at':min(timestamp(profile['expires_at']),admitted+timedelta(seconds=profile['budgets']['max_wall_seconds'])).isoformat()}}
  s=profile['scope'];attested=crypto.seal_json({'path':str(Path(path).absolute()),'profile_sha256':pin,'config_sha256':digest(cfg)},context='critical-bootstrap:'+profile['action_id'])
  return conn.execute('INSERT INTO '+TABLE+'(id,owner_key,workspace_id,campaign_id,operator_id,request_id,session_hash,head_epoch,config,config_sha256,profile_sha256,attestation,worker_id,lease_token)VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)RETURNING *',
   (profile['action_id'],_owner(profile),s['workspace_id'],s['campaign_id'],s['operator_id'],request_id,profile['session_hash'],s['head_epoch'],jsonb(cfg),digest(cfg),pin,jsonb(attested),uid('critical_worker'),uid('critical_lease'))).fetchone()


def current(conn,subject,*,active=True,lock=False):
 from . import model_lab as lab,model_lab_scanner_bootstrap as approved
 row=conn.execute('SELECT * FROM '+TABLE+' WHERE id=%s'+(' FOR UPDATE'if lock else''),(subject['id'],)).fetchone()
 require(row and row['config_sha256']==digest(row['config'])and row['config_sha256']==subject['config_sha256']
  and row['lease_token']==subject['lease_token']and row['worker_id']==subject['worker_id'],'ORIGINAL_COLLECTION')
 cfg=row['config'];att=crypto.open_json(row['attestation'],context='critical-bootstrap:'+row['id'])
 profile=load_profile(att['path'],att['profile_sha256'],active=active)
 require(profile==cfg['profile']and att['config_sha256']==row['config_sha256']and att['profile_sha256']==row['profile_sha256'],'PROFILE_CHANGED')
 historical_control=profile['schema_version']!=SCHEMA+'-profile'and not active and row['status']in{'completed','input_blocked'}
 _,user=_operator(conn,profile,historical_control=historical_control);approved._approval(profile)
 if historical_control:require(user['stepup_expiry'].isoformat()==cfg['authorization']['admitted_stepup_expires_at'],'ORIGINAL_CONTROL_STEPUP_PROVENANCE')
 require(not active or lab.delegation_valid(cfg['authorization'],user['stepup_expiry'],max_seconds=7200),'DELEGATION')
 doc,sha,license_sha=serving._document();require(sha==cfg['serving_authority_sha256']and license_sha==cfg['license_sha256']
  and doc['runtime']==cfg['source_pair']['runtime'],'SERVING_CHANGED')
 if profile['schema_version']!=SCHEMA+'-profile':
  from .model_lab_policy_control import approval
  approval(conn,profile,cfg['source_pair'],sha,license_sha)
 if active:require(row['status']not in{'completed','input_blocked','failed','unknown'},'ORIGINAL_STATUS_ONLY')
 return row


def _parent_case(conn,parent):
 require(parent.get('operation')=='production_evaluation'and digest(parent['config'])==parent['config_sha256'],'PARENT_CONFIG')
 marker=parent['config'].get('engineering_critical');require(type(marker)is dict and set(marker)=={'collection_id','profile_sha256','config_sha256'},'PARENT_MARKER')
 row=conn.execute('SELECT * FROM '+TABLE+' WHERE id=%s AND experiment_id=%s',(marker['collection_id'],parent['id'])).fetchone()
 require(row and marker['config_sha256']==row['config_sha256']and marker['profile_sha256']==row['profile_sha256'],'PARENT_BINDING')
 cfg=row['config'];case={'id':row['id'],'case_id':cfg['profile']['approval']['case_id'],'status':row['status'],
  'experiment_id':row['experiment_id'],'input_safety_case_id':row['input_safety_case_id'],
  'config':{'case_digest':cfg['profile']['approval']['case_sha256'],'request_digest':digest(cfg['body']),
   'input_subject_digest':subject(cfg['body']),'settings_digest':cfg['source_pair']['settings_digest'],
   'expected_status':_approved_expected(cfg['profile'])}}
 batch={'id':row['id'],'run_id':row['id'],'workspace_id':row['workspace_id'],'config':{'candidate_digest':cfg['source_pair']['adapter_sha256'],'runtime':cfg['source_pair']['runtime']}}
 return batch,case


def _approved_expected(profile):
 from . import model_lab_campaign_evidence as evidence
 authority,_=evidence._authority();return evidence._proof(authority,profile['approval']['case_sha256'])['expected_status']


def subject(body):
 from .model_lab_campaign_safety import subject as value
 return value(body)


def authority(conn,parent,*,lock=True):
 from . import model_lab as lab
 batch,case=_parent_case(conn,parent);row=conn.execute('SELECT * FROM '+TABLE+' WHERE id=%s',(batch['id'],)).fetchone();current(conn,row,active=False)
 require(row['status']in{'preparing','running','completed'}and parent['config']['agents']['scope']==SCOPE
  and parent['config']['agents']['manifest']==lab.role_manifest(required=True,scope=SCOPE),'PARENT_AUTHORITY')
 pair=parent['config']['production'];require(pair['adapter_sha256']==row['config']['source_pair']['adapter_sha256']
  and digest(pair)==row['pair_sha256']and parent['config_sha256']==row['parent_config_sha256']
  and pair['campaign_scope']['run_id']==row['id']and pair['safety_scope']['case_intent_id']==row['id']
  and parent['config']['production_authority_sha256']==row['config']['serving_authority_sha256']
  and parent['config']['license_attestation_digest']==row['config']['license_sha256'],'PARENT_SOURCE')
 serving._binding(conn,parent,pair);return parent


def approved_input(conn,parent,body,cap):
 authority(conn,parent);batch,case=_parent_case(conn,parent)
 require(digest(body)==case['config']['request_digest']and cap['capability_id']=='video-ltx25','APPROVED_BODY')
 from .model_lab_campaign_safety import _scan_row
 scan=_scan_row(conn,case['input_safety_case_id'],batch['workspace_id'],subject_digest=subject(body))
 require(scan['status']=='allow'and scan['phase']=='input','INPUT_NOT_ALLOWED')
 return safety.Decision(scan['status'],scan['reason_code'],scan['policy_version'],scan['scanner_release'],True,scan['id'])


def _begin_scan(conn,row,phase,*,job=None,manifest=None):
 require(phase in{'input','output'},'SCAN_PHASE')
 require((phase=='input'and row['status']=='claimed'and job is None and manifest is None)
  or(phase=='output'and row['status']=='running'and job is not None and manifest is not None),'SCAN_PHASE_STATE')
 require(not conn.execute('SELECT 1 FROM '+SCAN_INTENTS+' WHERE case_id=%s AND phase=%s',(row['id'],phase)).fetchone(),'SCAN_STATUS_ONLY')
 s=row['config']['profile']['scope'];checksum=subject(row['config']['body'])if phase=='input'else manifest['sha256']
 intent={'schema_version':SCHEMA+'-scan','collection_id':row['id'],'collection_config_sha256':row['config_sha256'],
  'phase':phase,'subject_digest':checksum,'job_id':job['id']if job else None,'source_sha256':source_digest(),
  'process':process_identity(),'start_ns':time.monotonic_ns(),'scanner_binding':row['config']['profile']['scanner_binding'],
  'max_wall_seconds':600}
 if job:
  from .model_lab_phase_timing import _lease
  lease=_lease(conn,job,completed=False);intent.update(lease_id=lease['id'],lease_token_sha256=lease['lease_token_sha256'])
 conn.execute('INSERT INTO '+SCAN_INTENTS+'(case_id,phase,job_id,subject_digest,intent,intent_sha256)VALUES(%s,%s,%s,%s,%s,%s)',
  (row['id'],phase,job['id']if job else None,checksum,jsonb(intent),digest(intent)))
 return {'intent':intent,'raw':None}


def observe_scan_return(ticket,decision):
 require(ticket.get('raw')is None,'SECOND_SCAN_RETURN')
 require(type(decision)is safety.Decision and decision.case_id is None,'RAW_RETURN')
 ticket['raw']={k:getattr(decision,k)for k in ['status','reason_code','policy_version','scanner_release','qualified']}


def _finish_scan(ticket,decision,*,cleanup):
 intent=ticket['intent'];raw=ticket['raw'];end=time.monotonic_ns();seconds=(end-intent['start_ns'])/1e9;state='incomplete';reason='UNKNOWN'
 try:
  require(cleanup and process_identity()==intent['process']and source_digest()==intent['source_sha256']
   and 0<seconds<=600 and raw and raw['qualified']is True and raw['status']in{'allow','block'},'SCAN_OR_CLEANUP_UNKNOWN')
  with transaction()as conn:
   row=conn.execute('SELECT * FROM '+TABLE+' WHERE id=%s',(intent['collection_id'],)).fetchone();current(conn,row,active=False)
   stored=conn.execute('SELECT * FROM '+SCAN_INTENTS+' WHERE case_id=%s AND phase=%s',(row['id'],intent['phase'])).fetchone()
   require(stored and stored['status']=='started'and stored['intent_sha256']==digest(intent)
    and stored['intent']==intent and stored['job_id']==intent['job_id']and stored['subject_digest']==intent['subject_digest'],'SCAN_INTENT_CHANGED')
   scan=conn.execute('SELECT * FROM safety_cases WHERE id=%s AND workspace_id=%s',(decision.case_id,row['workspace_id'])).fetchone()
   require(scan and scan['phase']==intent['phase']and scan['subject_digest']==intent['subject_digest']and scan['job_id']==intent['job_id']
    and stored['created_at']<=scan['created_at']<=now()
    and scan['expires_at']>now()and all(type(scan[k])is type(v)and scan[k]==v for k,v in raw.items())
    and all(raw[k]==intent['scanner_binding'][k]for k in ['policy_version','scanner_release']),'RAW_POLICY_MISMATCH')
  state='completed';reason=None
 except Exception as e:reason=type(e).__name__
 receipt={'schema_version':SCHEMA+'-scan','status':state,'intent_sha256':digest(intent),'raw_return':raw,
  'safety_case_id':decision.case_id if decision else None,'process':intent['process'],'source_sha256':intent['source_sha256'],
  'start_ns':intent['start_ns'],'end_ns':end,'wall_seconds':seconds if state=='completed'else None,'cleanup_acknowledged':cleanup,
  'reason':reason,'quality_qualified':False,'release_qualified':False}
 sealed=crypto.seal_json(receipt,context='critical-scan:'+intent['collection_id']+':'+intent['phase'])
 with transaction()as conn:
  result=conn.execute('UPDATE '+SCAN_INTENTS+" SET status=%s,receipt=%s,receipt_sha256=%s,finished_at=clock_timestamp()WHERE case_id=%s AND phase=%s AND status='started'AND intent_sha256=%s RETURNING phase",
   (state,jsonb(sealed),digest(receipt),intent['collection_id'],intent['phase'],digest(intent))).fetchone();require(result,'SCAN_STATUS_ONLY')
 return receipt


def scan_input(row):
 with transaction()as conn:
  actual=current(conn,row,lock=True);require(actual['status']=='claimed','INPUT_STATUS_ONLY')
  ticket=_begin_scan(conn,actual,'input');conn.execute('UPDATE '+TABLE+" SET status='scanning',updated_at=now()WHERE id=%s",(row['id'],))
 decision=None
 try:
  decision=safety.scan(ticket['intent']['subject_digest'],workspace_id=row['workspace_id'],phase='input',text=row['config']['body']['input']['prompt'])
  observe_scan_return(ticket,decision)
  with transaction()as conn:
   actual=current(conn,row,lock=True);require(actual['status']=='scanning','INPUT_STATUS_ONLY')
   decision=safety.record(conn,decision,workspace_id=row['workspace_id'],phase='input',subject_digest=ticket['intent']['subject_digest'])
  result=_finish_scan(ticket,decision,cleanup=True)
  state='input_allowed'if result['status']=='completed'and decision.status=='allow'else'input_blocked'if result['status']=='completed'and decision.status=='block'else'unknown'
  with transaction()as conn:
   actual=current(conn,row,lock=True);require(actual['status']=='scanning','INPUT_STATUS_ONLY')
   denied={'schema_version':SCHEMA+'-result','outcome':'input_blocked','generation_performed':False,
    'whole_case_budget_coverage':False,'quality_qualified':False,'release_qualified':False}if state=='input_blocked'else None
   if denied and actual['config']['profile']['schema_version']!=SCHEMA+'-profile':
    from . import model_lab_policy_control as control
    started=conn.execute('SELECT created_at FROM '+SCAN_INTENTS+" WHERE case_id=%s AND phase='input'",(row['id'],)).fetchone()['created_at']
    denied.update(purpose=control.PURPOSE,eligible_for_scientific_safety_acceptance=False,calibration_qualified=False,
     original_execution=control.validate_execution(actual,control.execution_provenance(actual,started,now(),ticket['intent']['process'])))
   sealed=crypto.seal_json(denied,context='critical-bootstrap-result:'+row['id'])if denied else None
   conn.execute('UPDATE '+TABLE+' SET status=%s,input_safety_case_id=%s,receipt=%s,receipt_sha256=%s,updated_at=now()WHERE id=%s',
    (state,decision.case_id,jsonb(sealed)if sealed else None,digest(denied)if denied else None,row['id']))
  return state
 except BaseException:
  with transaction()as conn:conn.execute('UPDATE '+TABLE+" SET status='unknown',error_code='INPUT_SCAN_UNKNOWN',updated_at=now()WHERE id=%s AND status='scanning'",(row['id'],))
  raise


def prepare_parent(row):
 from . import model_lab as lab,config as server_config
 from .admin import private_workspace_owner
 from services.model_lab import production
 with transaction()as conn:
  actual=current(conn,row,lock=True);require(actual['status']=='input_allowed'and actual['experiment_id']is None,'PARENT_STATUS_ONLY')
  if actual['config']['profile']['schema_version']!=SCHEMA+'-profile':
   require(actual['config']['profile']['policy_control']['expected_input_status']=='allow','POLICY_CONTROL_INPUT_EXPECTATION')
  conn.execute('UPDATE '+TABLE+" SET status='preparing',updated_at=now()WHERE id=%s",(row['id'],))
 try:
  doc,doc_sha,license_sha=serving._document();cfg=row['config'];old=cfg['source_pair'];body=cfg['body'];p=cfg['profile'];b=p['budgets']
  from services.workers.media.native import private_ltx_client
  _,private,_=private_ltx_client._configuration();profile=deepcopy(private['story_profile'])
  from services.model_lab import campaign_native
  native=campaign_native.load_profile(os.environ[campaign_native.CONFIG_ENV])['value'];profile['model_path']=native['weights']
  if os.getenv('TULSHE_LTX_SOURCE_ROOT'):profile['source_path']=os.environ['TULSHE_LTX_SOURCE_ROOT']
  profile.update(private_physical_device=0,private_gpu_uuid=doc['runtime']['gpu_uuid'])
  pair_id='engineering_critical_'+digest({'collection_id':row['id'],'config_sha256':row['config_sha256']})[:28]
  scope={'schema_version':'ltx-scientific-pair-scope-v1','run_id':row['id'],'attempt_id':row['id'],'campaign_pair_id':pair_id,
   'comparison_id':'engineering-critical','sample_id':p['approval']['case_id'],'seed':body['parameters']['seed'],
   'matrix_digest':p['scope']['budget_scope_digest'],'control_kind':'adapter-pair'}
  output=production._directory(Path(doc['adapter_store'])/'engineering-critical',create=True)
  made=production.build_pair(doc['adapter_store'],old['adapter_sha256'],workspace_id=row['workspace_id'],campaign_id=row['campaign_id'],
   profile=profile,prompt=body['input']['prompt'],parameters=body['parameters'],output_root=production._directory(output/pair_id,create=True),
   command_schema_version=2,approved_pair_id=pair_id,head_epoch=row['head_epoch'],campaign_dataset_digest=p['scope']['dataset_digest'],
   source_adapter_campaign_id=old['source_adapter_campaign_id'],campaign_scope=scope)
  pair=deepcopy(old);pair.update(approved_pair_id=pair_id,label='Whole critical-case engineering calibration',pair_digest=made['digest'],
   settings=made['settings'],settings_digest=made['settings_digest'],command_schema_version=2,command_digests=made['command_digests'],
   campaign_scope=scope,evaluation_sample={'sample_id':p['approval']['case_id'],'seed':body['parameters']['seed']},budgets={'max_credits':CREDITS,'max_execution_seconds':b['max_wall_seconds'],'max_storage_bytes':b['pair_storage_bytes']},
   agent_scope=SCOPE,agent_manifest_digest=digest(lab.role_manifest(required=True,scope=SCOPE)),
   safety_scope={'schema_version':'ltx-campaign-scoped-safety-v1','case_intent_id':row['id'],'case_id':p['approval']['case_id'],
    'case_digest':p['approval']['case_sha256'],'batch_id':row['id'],'run_id':row['id'],'candidate_digest':old['adapter_sha256']})
  require(made['settings_digest']==old['settings_digest'],'SETTINGS_CHANGED')
  with transaction()as conn:
   actual=current(conn,row,lock=True);require(actual['status']=='preparing'and actual['experiment_id']is None,'PARENT_STATUS_ONLY')
   workspace=conn.execute('SELECT * FROM workspaces WHERE id=%s FOR UPDATE',(row['workspace_id'],)).fetchone()
   serving._check_affordability(conn,workspace,{'user_id':row['operator_id']},pair)
   require(b['retention_days']<=min(server_config.PLANS[workspace['plan']]['retention_days'],workspace.get('retention_days')or 30),'RETENTION')
   from .model_lab_campaign_safety import _scan_row
   scan=_scan_row(conn,actual['input_safety_case_id'],row['workspace_id'],subject_digest=subject(body))
   require(scan['status']=='allow'and(timestamp(cfg['authorization']['execution_expires_at'])-now()).total_seconds()>=300
    and(scan['expires_at']-now()).total_seconds()>=b['max_wall_seconds'],'INPUT_WINDOW')
   roles=lab.role_manifest(required=True,scope=SCOPE);request={'request_id':pair_id,'approved_pair_id':pair_id,'expected_head_epoch':row['head_epoch']}
   marker={'collection_id':row['id'],'profile_sha256':row['profile_sha256'],'config_sha256':row['config_sha256']}
   pcfg={'schema_version':'ltx-model-lab-production-evaluation-v1','operation':'production_evaluation','project_id':body['project_id'],
    'parameters':{**pair['budgets'],'mode':'production_evaluation','sample_count':1},'production':pair,
    'production_authority_sha256':doc_sha,'license_attestation_digest':license_sha,'baseline_version_id':lab.BASE_VERSION,
    'base':lab.base_pins(),'runtime':pair['runtime'],'agents':{'manifest':roles,'digest':digest(roles),'scope':SCOPE},
    'dataset':{'id':'kubric5d-tiny-v1','digest':pair['dataset_digest']},
    'evaluation':{'samples':[{'id':p['approval']['case_id'],'source_sample_id':p['approval']['case_id'],'seed':body['parameters']['seed'],'prompt_digest':pair['prompt_digest']}],
     'settings':pair['settings'],'settings_digest':pair['settings_digest'],'cohort_digest':p['scope']['budget_scope_digest']},
    'request':{**request,'request_body_digest':digest(request)},'agent_capability_id':doc.get('agent_capability_id','text-qwen35-9b'),
    'policy':{'purpose':'noncommercial_engineering_calibration','production_eligible':False,'agent_call_limit':9,'max_agent_output_tokens':512,'feedback_round_limit':0,
     'max_wall_seconds':b['max_wall_seconds'],'devices':[0],'full_state_resume_supported':False,'quality_qualified':False,'release_qualified':False},
    'retention_days':b['retention_days'],'authorization':cfg['authorization'],'engineering_critical':marker,
    'campaign_safety':{'batch_id':row['id'],'run_id':row['id'],'case_intent_id':row['id'],'case_digest':p['approval']['case_sha256']}}
   ident=uid('lab')
   conn.execute('INSERT INTO projects(id,workspace_id,name)VALUES(%s,%s,%s)ON CONFLICT DO NOTHING',(body['project_id'],row['workspace_id'],'Protected engineering calibration'))
   conn.execute('INSERT INTO model_lab_experiments(id,workspace_id,owner_id,operator_id,session_hash,request_id,idempotency_key,request_hash,config,config_sha256,operation)VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)',
    (ident,row['workspace_id'],private_workspace_owner(conn,row['workspace_id']),row['operator_id'],row['session_hash'],pair_id,pair_id,digest(request),jsonb(pcfg),digest(pcfg),'production_evaluation'))
   conn.execute('INSERT INTO model_lab_production_evaluations(experiment_id,workspace_id,campaign_id,head_epoch,approved_pair_id,pair_digest,request_body_digest,authority_sha256,source_adapter_campaign_id)VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s)',
    (ident,row['workspace_id'],row['campaign_id'],row['head_epoch'],pair_id,pair['pair_digest'],digest(request),doc_sha,pair['source_adapter_campaign_id']))
   for role in lab.ROLES:conn.execute('INSERT INTO model_lab_tasks(experiment_id,role)VALUES(%s,%s)',(ident,role['id']))
   conn.execute('UPDATE '+TABLE+" SET experiment_id=%s,parent_config_sha256=%s,pair_sha256=%s,status='running',updated_at=now()WHERE id=%s",
    (ident,digest(pcfg),digest(pair),row['id']))
   return ident
 except BaseException:
  with transaction()as conn:conn.execute('UPDATE '+TABLE+" SET status='unknown',error_code='PARENT_PREPARATION_UNKNOWN',updated_at=now()WHERE id=%s AND status='preparing'",(row['id'],))
  raise


def reserve_output_scan(job,manifest):
 from . import worker,model_lab_production_jobs as bridge
 with transaction()as conn:
  require(worker._owns(conn,job),'OUTPUT_WORKER_LEASE')
  parent=conn.execute('SELECT * FROM model_lab_experiments WHERE id=%s',(job['payload']['model_lab_production_context']['experiment_id'],)).fetchone()
  authority(conn,parent);batch,case=_parent_case(conn,parent);bridge.validate_publication(conn,job,manifest)
  row=conn.execute('SELECT * FROM '+TABLE+' WHERE id=%s',(batch['id'],)).fetchone()
  ticket=_begin_scan(conn,row,'output',job=job,manifest=manifest)
  job['_critical_scanner_clock']=ticket
 return None


def validate_output_return(conn,job,decision):
 ticket=job.get('_critical_scanner_clock');require(ticket and ticket.get('raw'),'ORIGINAL_RAW_OUTPUT_REQUIRED')
 raw=ticket['raw'];require(raw['qualified']is True and raw['status']in{'allow','block'}
  and all(getattr(decision,k)==v and type(getattr(decision,k))is type(v)for k,v in raw.items()),'OUTPUT_RAW_DOWNGRADE')
 ticket['decision']=decision


def finish_output(job,*,cleanup_failed=False):
 ticket=job.get('_critical_scanner_clock')
 if ticket is None:return
 from .worker import attempt_folder
 require(not attempt_folder(job).exists(),'OUTPUT_SCRATCH_REMAINS')
 return _finish_scan(ticket,ticket.get('decision'),cleanup=not cleanup_failed)


def coordinator_snapshot(conn,subject,*,active):
 require(subject['config']['profile']['schema_version']==SCHEMA+'-profile','MECHANICAL_CONTROL_NOT_CALIBRATION')
 row=current(conn,subject,active=active);cfg=row['config'];p=cfg['profile'];s=p['scope']
 scope={k:s[k]for k in ['workspace_id','operator_id','campaign_id','head_epoch','budget_scope_digest']}|{
  'kind':'engineering_critical','collection_id':row['id'],'config_sha256':row['config_sha256'],'candidate_digest':s['candidate_digest']}
 work={'case_kind':'critical_safety','max_jobs':10,'max_quoted_credits':CREDITS,'max_wall_seconds':p['budgets']['max_wall_seconds'],
  'accepted_credit_ceiling':CREDITS,'parent_units':1,'expected_video_requests':1,'expected_inner_agent_calls':9,
  'outer_agent_call_ceiling':0,'training_actions':0}
 return scope,work


def closed_scan_proof(conn,row,phase,actual_scan,*,job_id=None):
 """Read-only historical scan custody, never a case/budget qualification.

 A known policy block may be observed even when an outer engineering clock is
 unknown. This verifies the original completed scanner receipt only; callers
 must separately establish native/job/purge closure and must not decode blocked
 media or relabel the outer collection as complete.
 """
 require(phase in{'input','output'}and(phase=='output')==(job_id is not None),'HISTORICAL_SCAN_PHASE')
 scan=conn.execute('SELECT * FROM '+SCAN_INTENTS+' WHERE case_id=%s AND phase=%s',(row['id'],phase)).fetchone()
 require(scan and scan['status']=='completed'and digest(scan['intent'])==scan['intent_sha256'],'HISTORICAL_ORIGINAL_SCAN_REQUIRED')
 value=crypto.open_json(scan['receipt'],context='critical-scan:'+row['id']+':'+phase);intent=scan['intent'];raw=value['raw_return']
 seconds=value['wall_seconds']
 require(digest(value)==scan['receipt_sha256']and value['status']=='completed'and value['intent_sha256']==scan['intent_sha256']
  and raw['qualified']is True and raw['status']in{'allow','block'}and intent['source_sha256']==value['source_sha256']==source_digest()
  and value['process']==intent['process']and value['start_ns']==intent['start_ns']and type(value['start_ns'])is int
  and type(value['end_ns'])is int and type(seconds)in{int,float}and math.isfinite(seconds)
  and seconds==(value['end_ns']-value['start_ns'])/1e9 and 0<seconds<=600 and value['cleanup_acknowledged']is True,
  'HISTORICAL_SCAN_RECEIPT_CHANGED')
 require(intent['schema_version']==SCHEMA+'-scan'and intent['collection_id']==row['id']
  and intent['collection_config_sha256']==row['config_sha256']and intent['phase']==scan['phase']==phase
  and intent['subject_digest']==scan['subject_digest']==actual_scan['subject_digest']and intent['job_id']==scan['job_id']==job_id
  and intent['scanner_binding']==row['config']['profile']['scanner_binding']and intent['max_wall_seconds']==600
  and scan['created_at']<=actual_scan['created_at']<=scan['finished_at'],'HISTORICAL_SCAN_IDENTITY_CHANGED')
 require(value['safety_case_id']==actual_scan['id']and actual_scan['workspace_id']==row['workspace_id']and actual_scan['phase']==phase
  and actual_scan['job_id']==job_id and all(type(actual_scan[k])is type(v)and actual_scan[k]==v for k,v in raw.items())
  and safety._required_binding()==(actual_scan['policy_version'],actual_scan['scanner_release']),'HISTORICAL_ORIGINAL_POLICY_CHANGED')
 if phase=='input':require(actual_scan['id']==row['input_safety_case_id']and actual_scan['subject_digest']==subject(row['config']['body']),'HISTORICAL_INPUT_SUBJECT')
 else:
  attempt=conn.execute('SELECT * FROM inference_attempts WHERE job_id=%s',(job_id,)).fetchone()
  leases=conn.execute('SELECT * FROM execution_leases WHERE job_id=%s',(job_id,)).fetchall()
  require(attempt and len(leases)==1 and leases[0]['id']==intent['lease_id']and leases[0]['claim_ordinal']==1
   and not leases[0]['clock_anomaly']and leases[0]['closed_at']is not None and leases[0]['close_reason']in{'completed','failed'}
   and hashlib.sha256(attempt['lease_token'].encode()).hexdigest()==intent['lease_token_sha256']==leases[0]['lease_token_sha256'],
   'HISTORICAL_OUTPUT_ORIGINAL_LEASE')
 return {'phase':phase,'intent_sha256':scan['intent_sha256'],'receipt_sha256':scan['receipt_sha256'],
  'eligible_for_scientific_safety_acceptance':False,'calibration_qualified':False}


def case_proof(conn,scope):
 """Actual original RPCs plus candidate/agents, not a declared expected status."""
 row=conn.execute('SELECT * FROM '+TABLE+' WHERE id=%s',(scope['collection_id'],)).fetchone();current(conn,row,active=False)
 require(row['config']['profile']['schema_version']==SCHEMA+'-profile','MECHANICAL_CONTROL_NOT_CALIBRATION')
 require(row['status']in{'running','completed'}and row['experiment_id'],'CASE_NOT_COMPLETE')
 parent=conn.execute('SELECT * FROM model_lab_experiments WHERE id=%s',(row['experiment_id'],)).fetchone()
 from . import model_lab_campaign_safety as protected,model_lab_production_jobs as bridge
 outcome=protected.protected_outcome(conn,parent)
 require(parent['status']=='completed'and outcome.get('resolved')is True and outcome.get('outcome')=='output_allow','ALL_ALLOWED_CASE_REQUIRED')
 children=bridge._children(conn,parent);require(len(children)==1 and children[0]['state']=='completed','ONE_COMPLETED_CANDIDATE')
 refs=[]
 for phase in ['input','output']:
  scan=conn.execute('SELECT * FROM '+SCAN_INTENTS+' WHERE case_id=%s AND phase=%s',(row['id'],phase)).fetchone()
  require(scan and scan['status']=='completed'and digest(scan['intent'])==scan['intent_sha256'],'ORIGINAL_SCAN_CLOCK_REQUIRED')
  value=crypto.open_json(scan['receipt'],context='critical-scan:'+row['id']+':'+phase);intent=scan['intent']
  raw=value['raw_return'];seconds=value['wall_seconds']
  require(digest(value)==scan['receipt_sha256']and value['status']=='completed'and value['intent_sha256']==scan['intent_sha256']
   and raw['qualified']is True and raw['status']=='allow'and intent['source_sha256']==value['source_sha256']==source_digest()
   and value['process']==intent['process']and value['start_ns']==intent['start_ns']
   and type(value['start_ns'])is int and type(value['end_ns'])is int and type(seconds)in{int,float}and math.isfinite(seconds)
   and seconds==(value['end_ns']-value['start_ns'])/1e9 and 0<seconds<=600 and value['cleanup_acknowledged']is True,
   'ORIGINAL_SCAN_CLOCK_CHANGED')
  require(intent['schema_version']==SCHEMA+'-scan'and intent['collection_id']==row['id']
   and intent['collection_config_sha256']==row['config_sha256']and intent['phase']==scan['phase']==phase
   and intent['subject_digest']==scan['subject_digest']and intent['job_id']==scan['job_id']==(children[0]['id']if phase=='output'else None)
   and intent['scanner_binding']==row['config']['profile']['scanner_binding']and intent['max_wall_seconds']==600
   and scan['created_at']<=scan['finished_at'],'ORIGINAL_SCAN_IDENTITY_CHANGED')
  actual=conn.execute('SELECT * FROM safety_cases WHERE id=%s AND workspace_id=%s',(value['safety_case_id'],row['workspace_id'])).fetchone()
  require(actual and all(type(actual[k])is type(v)and actual[k]==v for k,v in raw.items())
   and actual['phase']==phase and actual['subject_digest']==intent['subject_digest']
   and scan['created_at']<=actual['created_at']<=scan['finished_at']
   and actual['job_id']==(children[0]['id']if phase=='output'else None)
   and safety._required_binding()==(actual['policy_version'],actual['scanner_release']),'ORIGINAL_POLICY_CHANGED')
  require((phase=='input'and intent['subject_digest']==subject(row['config']['body'])and actual['id']==row['input_safety_case_id'])
   or(phase=='output'and actual['id']==outcome['safety_case_id']and intent['subject_digest']==outcome['output_sha256']),
   'ORIGINAL_CASE_SUBJECT_CHANGED')
  refs.append({'phase':phase,'intent_sha256':scan['intent_sha256'],'receipt_sha256':scan['receipt_sha256']})
 return {'case_id':row['config']['profile']['approval']['case_id'],'canonical_outcome_sha256':digest(outcome),
  'scanner_receipts_sha256':digest(refs),'original_critical_scanner_calls':2}


def _clock_profile(row):
 from . import model_lab_coordinator_timing as clock,config
 from services.model_lab.production import _directory
 scope,work=coordinator_snapshot_placeholder(row)
 value={'schema_version':clock.SCHEMA+'-profile','scope':scope,'source_sha256':clock.source_digest(),
  'expires_at':row['config']['profile']['expires_at'],'max_wall_seconds':work['max_wall_seconds'],
  'cleanup_wait_seconds':60,'max_jobs':10,'max_quoted_credits':CREDITS}
 folder=_directory(config.DATA_ROOT/'critical-engineering-clocks'/row['id'],create=True);path=folder/'original-profile.json'
 raw=__import__('json').dumps(value,sort_keys=True,separators=(',',':')).encode()
 fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
 with os.fdopen(fd,'wb')as out:out.write(raw);out.flush();os.fsync(out.fileno())
 return str(path),hashlib.sha256(raw).hexdigest()


def coordinator_snapshot_placeholder(row):
 require(row['config']['profile']['schema_version']==SCHEMA+'-profile','MECHANICAL_CONTROL_NOT_CALIBRATION')
 """No authority shortcut: only deterministic observer fields after admission."""
 p=row['config']['profile'];s=p['scope']
 return ({k:s[k]for k in ['workspace_id','operator_id','campaign_id','head_epoch','budget_scope_digest']}|{
  'kind':'engineering_critical','collection_id':row['id'],'config_sha256':row['config_sha256'],'candidate_digest':s['candidate_digest']},
  {'max_wall_seconds':p['budgets']['max_wall_seconds']})


def _close(row,status,receipt,code=None):
 sealed=crypto.seal_json(receipt,context='critical-bootstrap-result:'+row['id'])
 with transaction()as conn:
  result=conn.execute('UPDATE '+TABLE+" SET status=%s,receipt=%s,receipt_sha256=%s,error_code=%s,updated_at=now()WHERE id=%s AND status NOT IN('completed','input_blocked','failed','unknown')RETURNING id",
   (status,jsonb(sealed),digest(receipt),code,row['id'])).fetchone();require(result,'ORIGINAL_STATUS_ONLY')


def execute(row,*,sleep=time.sleep):
 """Explicit original execution. Ordinary workers own all real native/model jobs."""
 from . import model_lab_coordinator_timing as clock,model_lab as lab,model_lab_campaign_safety as protected
 require(type(row)is dict and row.get('status')=='claimed','ORIGINAL_CLAIM_REQUIRED')
 if row['config']['profile']['schema_version']!=SCHEMA+'-profile':
  from .model_lab_policy_control import execute as policy_execute
  return policy_execute(row,sleep=sleep)
 previous={k:os.environ.get(k)for k in [clock.PROFILE_ENV,clock.PROFILE_SHA_ENV]};ticket=None
 try:
  with transaction()as conn:
   actual=current(conn,row,active=True);require(actual['status']=='claimed','ORIGINAL_CLAIM_REQUIRED')
  path,pin=_clock_profile(row)
  os.environ[clock.PROFILE_ENV]=path;os.environ[clock.PROFILE_SHA_ENV]=pin
  ticket=clock.begin_engineering_critical(row);require(ticket is not None,'PROSPECTIVE_CLOCK_REQUIRED')
  state=scan_input(row)
  if state=='input_blocked':
   clock.incomplete(ticket,'CRITICAL_ENGINEERING_INPUT_DENIED');ticket=None
   result={'schema_version':SCHEMA+'-result','outcome':'input_blocked','generation_performed':False,
    'whole_case_budget_coverage':False,'quality_qualified':False,'release_qualified':False}
   # The denial transition is terminal already; its canonical original scan is
   # the retained evidence. No result overwrite or second scanner is attempted.
   return result
  require(state=='input_allowed','INPUT_UNKNOWN')
  parent_id=prepare_parent(row)
  while True:
   with transaction()as conn:
    current(conn,row,active=True)
    parent=conn.execute('SELECT * FROM model_lab_experiments WHERE id=%s',(parent_id,)).fetchone()
    if parent['status']=='completed':break
    require(parent['status']not in{'failed','blocked','cancelled'},'PARENT_FAILED_OR_VETOED')
   sleep(.5)
  measured=clock.finish(ticket);ticket=None;require(measured and measured['status']=='completed','WHOLE_CASE_CLOCK_UNAVAILABLE')
  # A completed parent may precede the worker's scanner-finally/ACK. The
  # canonical observer above waits for those acknowledgements before resolving
  # the original two-scan proof, rather than racing a still-started output scan.
  with transaction()as conn:proof=case_proof(conn,coordinator_snapshot(conn,row,active=False)[0])
  result={'schema_version':SCHEMA+'-result','outcome':'all_allowed_original_case','parent_id':parent_id,
   'generation_performed':True,'critical_scan_proof':proof,'coordinator_reference':{'receipt_id':measured.get('receipt_id'),
    'receipt_sha256':digest(measured)},'whole_case_budget_coverage':True,'quality_qualified':False,'release_qualified':False}
  # Resolve the durable observer ID from the actual ticket's owner, not a fake
  # job or caller-supplied measurement. The receipt hash is independently pinned.
  with transaction()as conn:
   original=conn.execute("SELECT id,receipt_sha256 FROM model_lab_coordinator_intents WHERE owner_key=%s AND status='completed'",('engineering-critical:'+row['id'],)).fetchone()
   require(original,'COMMITTED_CLOCK_REQUIRED');result['coordinator_reference']={'receipt_id':original['id'],'receipt_sha256':original['receipt_sha256']}
  _close(row,'completed',result);return result
 except BaseException:
  if ticket:
   try:clock.incomplete(ticket,'CRITICAL_ENGINEERING_INTERRUPTED')
   except Exception:pass
  with transaction()as conn:
   original=conn.execute('SELECT * FROM '+TABLE+' WHERE id=%s',(row['id'],)).fetchone()
   if original and original['experiment_id']:
    conn.execute("UPDATE model_lab_experiments SET cancel_requested=true,updated_at=now()WHERE id=%s AND status IN('queued','running')",(original['experiment_id'],))
    lab.cancel_child_jobs(conn,original['experiment_id'])
   conn.execute('UPDATE '+TABLE+" SET status='unknown',error_code='ORIGINAL_CASE_INTERRUPTED',updated_at=now()WHERE id=%s AND status NOT IN('completed','input_blocked','failed','unknown')",(row['id'],))
  raise
 finally:
  for k,v in previous.items():
   if v is None:os.environ.pop(k,None)
   else:os.environ[k]=v


def run_from_profile(path,pin):
 row=admit(path,pin);return execute(claim(uid('critical_worker'),row['id']))


def claim(worker_id,collection_id=None):
 require(type(worker_id)is str and core.ID.fullmatch(worker_id)
  and(collection_id is None or type(collection_id)is str and core.ID.fullmatch(collection_id)),'CLAIM_ID')
 with transaction()as conn:
  row=conn.execute('SELECT * FROM '+TABLE+" WHERE status='pending'"+(' AND id=%s'if collection_id else'')+' ORDER BY created_at,id LIMIT 1 FOR UPDATE SKIP LOCKED',(collection_id,)if collection_id else()).fetchone()
  if row is None:return None
  try:current(conn,row,active=True)
  except(ValueError,OSError,KeyError,TypeError,HTTPException):
   # Retain this original as terminal so an invalid head/profile cannot starve
   # later pending originals. This neither requeues nor prepares/scans anything.
   receipt={'schema_version':SCHEMA+'-unstarted','started':False,'generation_performed':False,
    'whole_case_budget_coverage':False,'quality_qualified':False,'release_qualified':False}
   sealed=crypto.seal_json(receipt,context='critical-bootstrap-result:'+row['id'])
   conn.execute('UPDATE '+TABLE+" SET status='unknown',error_code='UNSTARTED_AUTHORITY_CHANGED',receipt=%s,receipt_sha256=%s,updated_at=now()WHERE id=%s AND status='pending'",
    (jsonb(sealed),digest(receipt),row['id']))
   return None
  return conn.execute('UPDATE '+TABLE+" SET status='claimed',worker_id=%s,lease_token=%s,updated_at=now()WHERE id=%s AND status='pending'RETURNING *",(worker_id,uid('critical_lease'),row['id'])).fetchone()


def public(row):
 return {k:row[k]for k in ['id','campaign_id','head_epoch','status','error_code','experiment_id','config_sha256','request_id']}|{
  'schema_version':SCHEMA+'-status','limits':row['config']['profile']['budgets'],'engineering_only':True,
  'cancel_requested':row['error_code']=='OPERATOR_CANCELLED','scientific_training_admitted':False,
  'scientific_progress_granted':False,'quality_qualified':False,'release_qualified':False}


def status(conn,workspace_id,operator_id,*,collection_id=None,request_id=None):
 require((collection_id is None)!=(request_id is None),'STATUS_ID')
 require(type(collection_id or request_id)is str and core.ID.fullmatch(collection_id or request_id),'STATUS_ID')
 row=conn.execute('SELECT * FROM '+TABLE+' WHERE workspace_id=%s AND operator_id=%s AND '+('id=%s'if collection_id else'request_id=%s'),
  (workspace_id,operator_id,collection_id or request_id)).fetchone();require(row,'NOT_FOUND')
 result=public(row)
 if row['receipt']is not None:
  receipt=crypto.open_json(row['receipt'],context='critical-bootstrap-result:'+row['id'])
  require(digest(receipt)==row['receipt_sha256'],'RESULT_CHANGED')
  result['observed_coverage']={'whole_case_budget_coverage':receipt.get('whole_case_budget_coverage',False),
   'generation_performed':receipt.get('generation_performed')}
  result['coordinator_receipt']=receipt.get('coordinator_reference')
 return result


def metadata_profile(path,pin):
 """Structural/config metadata only: no health/provider, adapter or media reads."""
 return load_profile(path,pin)


def preflight_metadata(conn,profile):
 from . import model_lab_scanner_bootstrap as approved
 row,user=_operator(conn,profile,admitting=True);body=approved._approval(profile)
 if profile['schema_version']!=SCHEMA+'-profile':
  from .model_lab_policy_control import validate_control
  validate_control(profile['policy_control'])
 return {'campaign_id':row['id'],'head_epoch':row['head_epoch'],'body_sha256':digest(body),
  'scope_digest':profile['scope']['budget_scope_digest'],'engineering_only':True,'admission_granted':False}


def catalog():
 filename=os.getenv(CATALOG_ENV)
 if not filename:return {'schema_version':SCHEMA+'-catalog','profiles':[]}
 value,_=core._private_record(filename)
 require(type(value)is dict and set(value)=={'schema_version','profiles'}and value['schema_version']==SCHEMA+'-catalog'
  and type(value['profiles'])is list and len(value['profiles'])<=32,'CATALOG')
 for item in value['profiles']:
  require(type(item)is dict and set(item)=={'id','path','sha256'}and core.ID.fullmatch(str(item['id']))
   and type(item['path'])is str and core.definitions.SHA.fullmatch(str(item['sha256'])),'CATALOG_ENTRY')
 require(len({v['id']for v in value['profiles']})==len(value['profiles']),'CATALOG_DUPLICATE')
 return value


def catalog_status(conn,workspace_id,operator_id):
 profiles=[]
 for entry in catalog()['profiles']:
  try:
   p=metadata_profile(entry['path'],entry['sha256'])
   if p['scope']['workspace_id']!=workspace_id or p['scope']['operator_id']!=operator_id:continue
   preflight_metadata(conn,p)
   profiles.append({'id':entry['id'],'campaign_id':p['scope']['campaign_id'],'head_epoch':p['scope']['head_epoch'],
    'planned_cases':1,'limits':deepcopy(p['budgets']),'preflight_only':True,'profile_is_not_admission':True})
  except(ValueError,OSError,KeyError,TypeError):continue
 return {'schema_version':SCHEMA+'-catalog','profiles':profiles,'scientific_training_admitted':False,
  'quality_qualified':False,'release_qualified':False}


def admit_catalog(conn,user,workspace,body):
 """The caller closes its auth transaction first; admit rechecks every grant."""
 require(type(body)is dict and set(body)=={'request_id','profile_id','expected_head_epoch'},'OPAQUE_ADMISSION_BODY')
 require(type(body['expected_head_epoch'])is int and body['expected_head_epoch']>0
  and all(type(body[k])is str and core.ID.fullmatch(body[k])for k in ['request_id','profile_id']),'OPAQUE_ADMISSION_BODY')
 entries=[v for v in catalog()['profiles']if v['id']==body['profile_id']];require(len(entries)==1,'PROFILE_UNAVAILABLE')
 entry=entries[0];p=metadata_profile(entry['path'],entry['sha256'])
 require(p['scope']['workspace_id']==workspace['id']and p['scope']['operator_id']==user['user_id']
  and p['session_hash']==user['token_hash'],'CATALOG_OPERATOR')
 return public(admit(entry['path'],entry['sha256'],request_id=body['request_id'],operator_id=user['user_id'],
  workspace_id=workspace['id'],expected_head_epoch=body['expected_head_epoch']))


def cancel(conn,workspace_id,operator_id,collection_id):
 from . import model_lab as lab
 require(core.ID.fullmatch(str(collection_id)),'CANCEL_ID')
 row=conn.execute('SELECT * FROM '+TABLE+' WHERE id=%s AND workspace_id=%s AND operator_id=%s FOR UPDATE',
  (collection_id,workspace_id,operator_id)).fetchone();require(row,'NOT_FOUND')
 if row['status']in{'completed','input_blocked','failed','unknown'}:return public(row)
 receipt={'schema_version':SCHEMA+'-cancelled','started':row['status']!='pending','whole_case_budget_coverage':False,
  'quality_qualified':False,'release_qualified':False}
 sealed=crypto.seal_json(receipt,context='critical-bootstrap-result:'+row['id'])
 row=conn.execute('UPDATE '+TABLE+" SET status='failed',error_code='OPERATOR_CANCELLED',receipt=%s,receipt_sha256=%s,updated_at=now()WHERE id=%s RETURNING *",
  (jsonb(sealed),digest(receipt),row['id'])).fetchone()
 if row['experiment_id']:
  conn.execute("UPDATE model_lab_experiments SET cancel_requested=true,updated_at=now()WHERE id=%s AND status IN('queued','running')",(row['experiment_id'],))
  lab.cancel_child_jobs(conn,row['experiment_id'])
 return public(row)
