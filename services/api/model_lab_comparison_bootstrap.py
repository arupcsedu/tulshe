"""Finite original full-comparison engineering admission, separate from science.

Only fixed repository adapters execute work. HTTP callers can select an opaque
server catalog ID; they cannot supply paths, scores, commands or approval flags.
No import starts a process, reads a dataset, opens a key or contacts a provider.
"""
from copy import deepcopy
from datetime import timedelta
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import time
from . import crypto, model_lab as lab, model_lab_curriculum as core
from . import model_lab_bootstrap_authority as shared
from .db import digest, jsonb, now, transaction, uid

ROOT=Path(__file__).resolve().parents[2]
SCHEMA='ltx-comparison-engineering-bootstrap-v1'
CATALOG_ENV='TULSHE_MODEL_LAB_COMPARISON_BOOTSTRAP_CATALOG_FILE'
SCOPE='engineering-calibration-v1'
SHA=re.compile(r'^[a-f0-9]{64}$')
SOURCES=('services/api/model_lab_comparison_bootstrap.py','services/api/model_lab_bootstrap_authority.py',
 'services/model_lab/comparison_bootstrap.py','services/model_lab/roles.py','services/api/model_lab.py',
 'services/api/model_lab_production.py','services/api/model_lab_production_jobs.py',
 'services/model_lab/production.py','services/model_lab/agent_jobs.py','services/model_lab/campaign_native.py',
 'services/model_lab/campaign_calibration.py','services/api/model_lab_engineering_calibration.py',
 'services/model_lab/planning.py','infra/gpu/planning_lane.py','services/model_lab/production_orchestrator.py',
 'services/api/model_lab_coordinator_timing.py','services/api/migrations/062_coordinator_clocks.sql',
 'services/api/migrations/064_comparison_engineering_bootstrap.sql')


def require(value,code): shared.require(value,'COMPARISON_'+code)


def source_digest():
 names=list(SOURCES)+['agents/model_lab_engineering_calibration_v1/'+r+'/SKILL.md'for r in lab.ROLE_IDS]
 return digest({n:hashlib.sha256((ROOT/n).read_bytes()).hexdigest()for n in names})


def validate_profile(p,*,active=True):
 require(type(p)is dict and set(p)=={'schema_version','action_id','scope','source_sha256','expires_at',
  'native','validation_import','budget_request_sha256','grid','pair_budget','limits','coverage_mode'},'PROFILE')
 require(p['schema_version']==SCHEMA+'-profile'and core.ID.fullmatch(str(p['action_id'])),'PROFILE')
 s=p['scope']; fields={'workspace_id','campaign_id','operator_id','head_epoch','campaign_config_sha256',
  'dataset_digest','budget_scope_digest','serving_authority_sha256','serving_runtime_sha256'}
 require(type(s)is dict and set(s)==fields and type(s['head_epoch'])is int and s['head_epoch']>0,'SCOPE')
 for k,v in s.items():
  if k=='head_epoch':continue
  require(type(v)is str and (SHA.fullmatch(v)if k.endswith(('_sha256','_digest'))else core.ID.fullmatch(v)),'SCOPE')
 require(p['source_sha256']==source_digest()and SHA.fullmatch(str(p['budget_request_sha256'])),'SOURCE')
 shared.grant(p,active=active)
 require(p['coverage_mode']in{'partial','full'},'COVERAGE_MODE')
 n=p['native'];require(type(n)is dict and set(n)=={'profile_path','profile_sha256','plan_path','plan_sha256','case_id','native_action_id'},'NATIVE_PROFILE')
 require(all(type(n[k])is str and SHA.fullmatch(n[k])for k in ['profile_sha256','plan_sha256'])
  and all(type(n[k])is str and core.ID.fullmatch(n[k])for k in ['case_id','native_action_id']),'NATIVE_PROFILE')
 for k in ['profile_path','plan_path']:
  require(type(n[k])is str and Path(n[k]).is_absolute()and Path(n[k]).resolve()==Path(n[k]),'NATIVE_PATH')
 ref=p['validation_import'];require(type(ref)is dict and set(ref)=={'evidence_id','digest'}and core.ID.fullmatch(str(ref['evidence_id']))and SHA.fullmatch(str(ref['digest'])),'VALIDATION_REFERENCE')
 grid=p['grid'];require(type(grid)is list and 1<=len(grid)<=9600,'GRID')
 keys=[]
 for c in grid:
  require(type(c)is dict and set(c)=={'sample_id','seed','prompt_sha256'}and re.fullmatch(r'scn09[6-7][0-9]{2}-cam(?:0[0-9]|1[0-5])',str(c['sample_id']))
   and type(c['seed'])is int and c['seed']in{42,43,44}and SHA.fullmatch(str(c['prompt_sha256'])),'GRID_CASE')
  keys.append((c['sample_id'],c['seed']))
 require(keys==sorted(set(keys)),'GRID_ORDER')
 b=p['pair_budget'];require(type(b)is dict and set(b)=={'max_credits','max_execution_seconds','max_storage_bytes','retention_days'},'PAIR_BUDGET')
 for key,lo,hi in [('max_credits',630,630),('max_execution_seconds',300,7200),('max_storage_bytes',1024**2,256*1024**2),('retention_days',1,30)]:
  shared.finite_cap(b[key],lo,hi,'PAIR_'+key)
 limits=p['limits'];require(type(limits)is dict and set(limits)=={'max_wall_seconds','max_credits','max_storage_bytes','max_native_operations'},'LIMITS')
 for key,lo,hi in [('max_wall_seconds',60,604800),('max_credits',1,100000000),('max_storage_bytes',1024**2,2*1024**4),('max_native_operations',3,20000)]:
  shared.finite_cap(limits[key],lo,hi,key)
 require(limits['max_credits']>=len(grid)*630+16*20 and limits['max_native_operations']>=2*len(grid)+1,'WHOLE_WORKLOAD_CAPS')
 return p


def _inputs(conn,p):
 """Metadata, current rights and exact plans only. No validation/test pixels."""
 from . import model_lab_campaign_evidence as evidence, model_lab_power_registration as power, model_lab_production as serving
 from services.model_lab import campaign_native as host, campaign_calibration
 from ml.ltx_lab import kubric_official as official
 row=shared.current_operator(conn,p['scope']);auth,authority_sha=evidence._authority()
 require('budget_calibration'in auth['allowed_kinds'],'CALIBRATION_AUTHORITY_REQUIRED')
 request=power._bound_request(auth,p['budget_request_sha256'])
 require(power._scope(request)==p['scope']['budget_scope_digest']and request['training']['manifest_digest']==p['scope']['dataset_digest'],'BUDGET_SCOPE')
 imported=evidence._ref(conn,row,p['validation_import'],kinds={'official_evaluation_import'})['content']
 require(imported['dataset_digest']==p['scope']['dataset_digest']and imported['official_split']=='validation'and imported['import_id']==request['evaluation']['import_id']
  and imported['manifest_digest']==request['evaluation']['manifest_digest'],'NO_SEALED_TEST_OR_DIFFERENT_IMPORT')
 from .model_lab_grounded_qualification import require_unreserved_groups,_source_groups
 groups=sorted({case['sample_id'].split('-')[0]for case in p['grid']})
 require_unreserved_groups(conn,row,imported,groups)
 source_fingerprints=_source_groups(row,imported,groups)
 root=Path(auth['dataset_roots']['official_evaluation'])
 manifest=official.verify_manifest(root,imported['import_id'],expected_manifest_digest=imported['manifest_digest'])
 rows=[json.loads(x)for x in official.read_private(root/manifest['evaluation']['records_file']).splitlines()]
 native=p['native'];loaded=host.load_profile(native['profile_path'])
 require(loaded['raw_sha256']==native['profile_sha256']and loaded['value']['dataset_digest']==p['scope']['dataset_digest']
  and loaded['value']['import_id']==request['training']['import_id'],'NATIVE_PIN')
 original=Path(loaded['value']['operation_root'])/native['native_action_id']
 require(not original.exists()and not original.is_symlink(),'NATIVE_ORIGINAL_STATUS_ONLY')
 selected=campaign_calibration.load_plan(loaded['value'],loaded['raw_sha256'],native['plan_path'],expected_plan_sha256=native['plan_sha256'],case_id=native['case_id'])
 config=selected['config'];require(config['recipe']['conditioning']=='text','FIRST_FRAME_ENGINEERING_NOT_SUPPORTED')
 caption='caption_'+config['recipe']['caption_style']; by_id={r['sample_id']:r for r in rows}
 expected=sorted((g+'-'+c,s)for g in request['validation_group_ids']for c in request['camera_ids']for s in request['generation_seeds'])
 selected_keys=[(c['sample_id'],c['seed'])for c in p['grid']]
 require(set(selected_keys)<=set(expected),'FROZEN_VALIDATION_GRID')
 full=selected_keys==expected and len(selected_keys)>=len(request['final_group_ids'])*len(request['camera_ids'])*len(request['generation_seeds'])
 require(p['coverage_mode']!='full'or full,'FULL_GRID_COVERAGE_REQUIRED')
 samples=[]
 for case in p['grid']:
  record=by_id.get(case['sample_id']);require(record and record['split']=='validation','VALIDATION_ONLY')
  prompt=record[caption];require(type(prompt)is str and 1<=len(prompt)<=2000 and hashlib.sha256(prompt.encode()).hexdigest()==case['prompt_sha256'],'PROMPT_CHANGED')
  samples.append({**case,'prompt':prompt})
 doc,serving_sha,license_sha=serving._document()
 require(serving_sha==p['scope']['serving_authority_sha256']and digest(doc['runtime'])==p['scope']['serving_runtime_sha256']
  and serving.runtime_device(doc['runtime'])==loaded['value']['device']and doc['runtime'].get('gpu_uuid')==loaded['value']['gpu_uuid'],'SERVING_RUNTIME')
 # Queue/model timeouts and accepted child ceilings are conservatively summed.
 required_wall=16*1080+loaded['value']['max_pipeline_wall_seconds']+len(samples)*(p['pair_budget']['max_execution_seconds']+60)+180
 required_storage=config['max_output_bytes']+loaded['value']['max_snapshot_bytes']+517*1024**2+len(samples)*(4*p['pair_budget']['max_storage_bytes']+2*1024**2)
 require(required_wall<=p['limits']['max_wall_seconds']and required_storage<=p['limits']['max_storage_bytes'],'FINITE_WHOLE_WORKLOAD')
 require(p['pair_budget']['retention_days']*86400>=p['limits']['max_wall_seconds'],'RETENTION_HORIZON')
 return {'schema_version':SCHEMA+'-inputs','authority_sha256':authority_sha,'dataset_digest':p['scope']['dataset_digest'],
  'validation_manifest_digest':imported['manifest_digest'],
  'validation_source_fingerprints':source_fingerprints,
  'native_config':config,'native_config_sha256':digest(config),'samples':samples,'grid_sha256':digest(samples),
  'required_wall_seconds':required_wall,'required_storage_bytes':required_storage,'full_grid':full,
  'required_validation_units':len(expected),'required_final_units':len(request['final_group_ids'])*len(request['camera_ids'])*len(request['generation_seeds']),
  'serving_runtime':doc['runtime'],'license_sha256':license_sha,'agent_manifest':lab.role_manifest(required=True,scope=SCOPE)}


def _load(row,*,active=True):
 attested=crypto.open_json(row['attestation'],context='comparison-bootstrap:'+row['id'])
 p=shared.private_profile(attested['path'],row['profile_sha256']);validate_profile(p,active=active)
 require(p==row['profile']and digest(row['config'])==row['config_sha256']and attested['profile']==p,'ORIGINAL_GRANT')
 return p,attested


def current(conn,row,*,lock=False,allow_terminal=False):
 if lock:conn.execute('SELECT id FROM workspaces WHERE id=%s FOR UPDATE',(row['workspace_id'],))
 stored=conn.execute('SELECT * FROM model_lab_comparison_bootstraps WHERE id=%s'+(' FOR UPDATE'if lock else''),(row['id'],)).fetchone()
 require(stored and stored['config_sha256']==row['config_sha256']and stored['lease_token']==row['lease_token']and stored['worker_id']==row['worker_id'],'ORIGINAL_RUN_LEASE')
 require(stored['status']in({'running','completed'}if allow_terminal else{'running'})and not stored['cancel_requested'],'ORIGINAL_STATUS_ONLY')
 require(allow_terminal and stored['status']=='completed'or stored['lease_until']>now(),'LEASE_EXPIRED')
 historical=allow_terminal and stored['status']=='completed'
 p,attested=_load(stored,active=not historical);_,session=shared.current_operator(conn,p['scope'],session_hash=stored['session_hash'],lock=lock,allow_expired_session=True)
 shared.private_profile(p['native']['profile_path'],p['native']['profile_sha256'])
 shared.private_profile(p['native']['plan_path'],p['native']['plan_sha256'])
 approved_inputs_current(conn,stored,p)
 workspace=conn.execute('SELECT * FROM workspaces WHERE id=%s',(stored['workspace_id'],)).fetchone()
 owners=conn.execute("SELECT u.id FROM memberships m JOIN users u ON u.id=m.user_id WHERE m.workspace_id=%s AND m.role='owner'AND u.deleted_at IS NULL ORDER BY u.id",(stored['workspace_id'],)).fetchall()
 from . import config
 require(workspace and workspace['plan']in config.PLANS and len(owners)==1 and owners[0]['id']==stored['owner_id']
  and not conn.execute("SELECT 1 FROM rights_withdrawals WHERE kind='account'AND subject_id=%s",(stored['owner_id'],)).fetchone(),'CURRENT_OWNER')
 horizon=min(config.PLANS[workspace['plan']]['retention_days'],workspace.get('retention_days')or config.PLANS[workspace['plan']]['retention_days'],p['pair_budget']['retention_days'])*86400
 require(horizon>=stored['config']['limits']['max_wall_seconds'],'CURRENT_RETENTION')
 fingerprints=stored['config']['inputs']['validation_source_fingerprints']
 require(type(fingerprints)is dict and fingerprints and not conn.execute('SELECT 1 FROM model_lab_metric_reserved_groups WHERE workspace_id=%s AND source_fingerprint=ANY(%s) LIMIT 1',
  (stored['workspace_id'],list(fingerprints.values()))).fetchone(),'CURRENT_METRIC_GROUP_DISJOINTNESS')
 require(session['stepup_expires_at'].isoformat()==attested['stepup_expires_at'],'ORIGINAL_STEPUP_CHANGED')
 require(historical or now()<shared.instant(stored['config']['execution_expires_at']),'GRANT_EXPIRED')
 from . import model_lab_production as serving,operations
 doc,doc_sha,license_sha=serving._document()
 require(doc_sha==p['scope']['serving_authority_sha256']and license_sha==stored['config']['inputs']['license_sha256']
  and doc['runtime']==stored['config']['inputs']['serving_runtime'],'CURRENT_LICENSE_RUNTIME')
 require(digest(lab.role_manifest(required=True,scope=SCOPE))==digest(stored['config']['inputs']['agent_manifest']),'ROLE_SOURCE_CHANGED')
 operations.assert_route(conn,{'capability_id':'video-ltx25','model_id':'Lightricks/LTX-2.5','provider':'local'},accepted=True)
 return stored


def approved_inputs_current(conn,row,p):
 """Metadata-only approval/revocation and isolation recheck, never pixels."""
 from . import model_lab_campaign_evidence as evidence,model_lab_power_registration as power
 campaign=shared.current_operator(conn,p['scope'])
 auth,pin=evidence._authority();require(pin==row['config']['inputs']['authority_sha256']and'budget_calibration'in auth['allowed_kinds'],'CURRENT_CALIBRATION_APPROVAL')
 request=power._bound_request(auth,p['budget_request_sha256'])
 require(power._scope(request)==p['scope']['budget_scope_digest'],'CURRENT_BUDGET_SCOPE')
 imported=evidence._ref(conn,campaign,p['validation_import'],kinds={'official_evaluation_import'})['content']
 require(imported['dataset_digest']==p['scope']['dataset_digest']and imported['official_split']=='validation'and imported['import_id']==request['evaluation']['import_id']
  and imported['manifest_digest']==row['config']['inputs']['validation_manifest_digest']==request['evaluation']['manifest_digest'],'CURRENT_VALIDATION_IMPORT')
 from .model_lab_grounded_qualification import require_unreserved_groups,_source_groups
 groups=sorted({c['sample_id'].split('-')[0]for c in row['config']['inputs']['samples']})
 require(_source_groups(campaign,imported,groups)==row['config']['inputs']['validation_source_fingerprints'],'CURRENT_VALIDATION_SOURCE')
 require_unreserved_groups(conn,campaign,imported,groups)


def grid_member(samples,sample):
 require(type(sample)is dict and sum(sample==c for c in samples)==1,'EXACT_APPROVED_GRID_MEMBER')


def grid_bijection(samples,observed):
 require(sorted(observed)==sorted((c['sample_id'],c['seed'],c['prompt_sha256'])for c in samples),'COORDINATOR_EXACT_GRID_BIJECTION')


def admit_from_profile(path,pin,*,session_hash,request_id,expected_head_epoch):
 """Local/opaque-catalog admission, no model/host/queue effect until commit."""
 p=shared.private_profile(path,pin);validate_profile(p)
 require(core.ID.fullmatch(str(request_id))and type(expected_head_epoch)is int and expected_head_epoch==p['scope']['head_epoch'],'ADMISSION_SCOPE')
 with transaction()as conn:
  conn.execute('SELECT id FROM workspaces WHERE id=%s FOR UPDATE',(p['scope']['workspace_id'],))
  _,session=shared.current_operator(conn,p['scope'],session_hash=session_hash,lock=True)
  old=conn.execute('SELECT * FROM model_lab_comparison_bootstraps WHERE workspace_id=%s AND operator_id=%s AND request_id=%s',
   (p['scope']['workspace_id'],p['scope']['operator_id'],request_id)).fetchone()
  if old:
   require(old['profile_sha256']==pin and old['session_hash']==session_hash,'IDEMPOTENCY_CONFLICT');return public(old)
  require(session['stepup_expires_at']>now(),'STRONG_AUTH_AT_ADMISSION')
  inputs=_inputs(conn,p)
  deadline=now()+timedelta(seconds=p['limits']['max_wall_seconds'])
  require(deadline<=shared.grant(p),'PROFILE_TOO_SHORT')
  from .admin import private_workspace_owner
  owner=private_workspace_owner(conn,p['scope']['workspace_id'])
  owner_key=digest({'campaign_id':p['scope']['campaign_id'],'head_epoch':p['scope']['head_epoch'],'action_id':p['action_id'],'native_action_id':p['native']['native_action_id']})
  require(not conn.execute('SELECT 1 FROM model_lab_comparison_bootstraps WHERE owner_key=%s',(owner_key,)).fetchone(),'ORIGINAL_STATUS_ONLY')
  require(not conn.execute("SELECT 1 FROM model_lab_comparison_bootstraps WHERE workspace_id=%s AND status IN('queued','running','uncertain')",(p['scope']['workspace_id'],)).fetchone(),'PRIOR_ENGINEERING_CUSTODY')
  workspace=conn.execute('SELECT * FROM workspaces WHERE id=%s',(p['scope']['workspace_id'],)).fetchone()
  from . import billing
  balances=billing.credits(conn,workspace['id'],workspace['plan'])
  valid_credits=sum(lot['available']for lot in balances['lots']if not lot.get('frozen',False)and(lot['expires_at']is None or lot['expires_at']>=deadline))
  require(valid_credits>=p['limits']['max_credits'],'COMPLETE_CREDIT_CEILING_THROUGH_GRANT')
  ident=uid('engineering_comparison');config={'schema_version':SCHEMA,'inputs':inputs,'limits':p['limits'],'pair_budget':p['pair_budget'],'scope':p['scope'],
   'execution_expires_at':deadline.isoformat(),'admitted_at':now().isoformat(),'engineering_only':True,'quality_qualified':False,'release_qualified':False}
  attested={'path':str(Path(path).absolute()),'profile':p,'stepup_expires_at':session['stepup_expires_at'].isoformat()}
  sealed=crypto.seal_json(attested,context='comparison-bootstrap:'+ident)
  row=conn.execute('INSERT INTO model_lab_comparison_bootstraps(id,owner_key,workspace_id,campaign_id,operator_id,owner_id,session_hash,head_epoch,request_id,profile_sha256,profile,attestation,config,config_sha256)VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)RETURNING *',
   (ident,owner_key,p['scope']['workspace_id'],p['scope']['campaign_id'],p['scope']['operator_id'],owner,session_hash,expected_head_epoch,request_id,pin,jsonb(p),jsonb(sealed),jsonb(config),digest(config))).fetchone()
  return public(row)


def public(row):
 return {k:row[k]for k in ['id','campaign_id','head_epoch','request_id','config_sha256','status','cancel_requested']}|{
  'schema_version':SCHEMA+'-status','planned_pairs':len(row['config']['inputs']['samples']),
  'full_grid_planned':row['config']['inputs']['full_grid'],'scientific_training_admitted':False,'quality_qualified':False,'release_qualified':False}


def claim(worker_id,collection_id=None):
 require(core.ID.fullmatch(str(worker_id))and(collection_id is None or core.ID.fullmatch(str(collection_id))),'WORKER_ID')
 with transaction()as conn:
  row=conn.execute("SELECT * FROM model_lab_comparison_bootstraps WHERE status='queued'AND cancel_requested=false AND(%s::text IS NULL OR id=%s)ORDER BY created_at,id FOR UPDATE SKIP LOCKED LIMIT 1",(collection_id,collection_id)).fetchone()
  if row is None:return None
  try:
   require(row['status']=='queued'and not row['worker_id']and not row['lease_token'],'ORIGINAL_STATUS_ONLY')
   require(now()+timedelta(seconds=row['config']['inputs']['required_wall_seconds'])<=shared.instant(row['config']['execution_expires_at']),'INSUFFICIENT_REMAINING_GRANT')
   row=conn.execute("UPDATE model_lab_comparison_bootstraps SET status='running',worker_id=%s,lease_token=%s,lease_until=clock_timestamp()+interval '120 seconds',started_at=clock_timestamp()WHERE id=%s RETURNING *",(worker_id,uid('engineering_lease'),row['id'])).fetchone()
   current(conn,row)
  except Exception as error:
   reason=str(error)if isinstance(error,ValueError)and str(error).startswith('BOOTSTRAP_')else'BOOTSTRAP_COMPARISON_PREFLIGHT_'+type(error).__name__
   receipt={'schema_version':SCHEMA+'-incomplete','reason_code':reason[:160],'native_started':False,'quality_qualified':False,'release_qualified':False}
   conn.execute("UPDATE model_lab_comparison_bootstraps SET status='incomplete',receipt=%s,receipt_sha256=%s,finished_at=clock_timestamp()WHERE id=%s AND status IN('queued','running')",
    (jsonb(crypto.seal_json(receipt,context='comparison-bootstrap-result:'+row['id'])),digest(receipt),row['id']))
   return None
  return row


def heartbeat(row):
 with transaction()as conn:
  current(conn,row)
  conn.execute("UPDATE model_lab_comparison_bootstraps SET lease_until=clock_timestamp()+interval '120 seconds'WHERE id=%s",(row['id'],))
  if row['carrier_id']:
   conn.execute("UPDATE model_lab_experiments SET lease_until=clock_timestamp()+interval '120 seconds'WHERE id=%s AND worker_id=%s AND lease_token=%s",(row['carrier_id'],row['worker_id'],row['lease_token']))


def child_delegation(conn,parent,stepup_expiry):
 try:
  require(parent.get('operation')in{'engineering_bootstrap','production_evaluation'}and parent['config'].get('operation')==parent['operation'],'TYPED_PARENT_OPERATION')
  marker=parent['config']['engineering_comparison'];row=conn.execute('SELECT * FROM model_lab_comparison_bootstraps WHERE id=%s',(marker['collection_id'],)).fetchone()
  require(row and row['profile_sha256']==marker['profile_sha256']and row['config_sha256']==marker['config_sha256'],'PARENT_GRANT_BINDING')
  current(conn,row)
  _,attested=_load(row)
  require(stepup_expiry.isoformat()==attested['stepup_expires_at']and parent['session_hash']==row['session_hash'],'PARENT_DELEGATION_PROVENANCE')
  auth=parent['config']['authorization'];require(set(auth)=={'admitted_at','admitted_stepup_expires_at','execution_expires_at'},'CHILD_AUTH_SCHEMA')
  admitted=shared.instant(auth['admitted_at']);deadline=shared.instant(auth['execution_expires_at'])
  require(shared.instant(row['config']['admitted_at'])<=admitted<=now()<deadline<=shared.instant(row['config']['execution_expires_at'])
   and auth['admitted_stepup_expires_at']==attested['stepup_expires_at'],'BOUNDED_CHILD_DELEGATION')
  if parent['operation']=='production_evaluation':require((deadline-admitted).total_seconds()<=row['config']['pair_budget']['max_execution_seconds'],'CHILD_WALL_CAP')
  authority(conn,parent,lock=False)
  return True
 except (ValueError,KeyError,TypeError,AttributeError):return False


def authority(conn,parent,*,lock=True):
 marker=parent['config'].get('engineering_comparison');require(type(marker)is dict and set(marker)=={'collection_id','profile_sha256','config_sha256'},'PARENT_MARKER')
 row=conn.execute('SELECT * FROM model_lab_comparison_bootstraps WHERE id=%s',(marker['collection_id'],)).fetchone();require(row,'PARENT_COLLECTION')
 current(conn,row,lock=lock)
 require(marker=={'collection_id':row['id'],'profile_sha256':row['profile_sha256'],'config_sha256':row['config_sha256']}
  and parent['workspace_id']==row['workspace_id']and parent['operator_id']==row['operator_id']
  and parent['owner_id']==row['owner_id']and parent['session_hash']==row['session_hash'],'PARENT_SCOPE')
 if parent['operation']=='engineering_bootstrap':require(parent['id']==row['carrier_id'],'CARRIER_ID')
 else:
  phase=conn.execute("SELECT * FROM model_lab_comparison_bootstrap_phases WHERE collection_id=%s AND experiment_id=%s AND kind='pair'",(row['id'],parent['id'])).fetchone()
  require(phase and phase['intent']['intent']['pair_sha256']==digest(parent['config']['production']),'ORIGINAL_PAIR')
  from . import model_lab_production as serving
  from services.model_lab import production
  pair=parent['config']['production'];serving._binding(conn,parent,pair)
  doc,doc_sha,license_sha=serving._document()
  require(doc_sha==parent['config']['production_authority_sha256']and license_sha==parent['config']['license_attestation_digest']
   and pair['runtime']==parent['config']['runtime']==row['config']['inputs']['serving_runtime'],'PARENT_RUNTIME_LICENSE')
  _,approval=production.resolve_private_adapter(doc['adapter_store'],pair['adapter_sha256'],workspace_id=row['workspace_id'],campaign_id=row['campaign_id'])
  native=conn.execute("SELECT * FROM model_lab_comparison_bootstrap_phases WHERE collection_id=%s AND kind='native'AND slot='training'AND status='completed'",(row['id'],)).fetchone()
  require(native,'ORIGINAL_TRAINING_REQUIRED')
  result=crypto.open_json(native['receipt'],context='comparison-bootstrap-phase:'+native['id'])
  p,_=_load(row)
  require(digest(result)==native['receipt_sha256']and approval['digest']==pair['approval_digest']
   and approval.get('source_kind')=='authenticated_host_engineering'
   and approval.get('engineering_lineage')=={'collection_id':row['id'],'config_sha256':row['config_sha256'],
    'profile_sha256':p['native']['profile_sha256'],'native_action_id':p['native']['native_action_id'],'host_result_sha256':digest(result)}
   and result['adapter_sha256']==pair['adapter_sha256']and approval['runtime_image_digest']==pair['runtime']['runtime_image_digest'],'ORIGINAL_HOST_ADAPTER_BINDING')
 return parent


def start_phase(row,slot,kind,intent):
 with transaction()as conn:
  current(conn,row,lock=True)
  require(not conn.execute('SELECT 1 FROM model_lab_comparison_bootstrap_phases WHERE collection_id=%s AND slot=%s',(row['id'],slot)).fetchone(),'ORIGINAL_PHASE_STATUS_ONLY')
  ident=uid('comparison_phase');body={'schema_version':SCHEMA+'-phase','collection_id':row['id'],'config_sha256':row['config_sha256'],'slot':slot,'kind':kind,'intent':intent}
  return conn.execute('INSERT INTO model_lab_comparison_bootstrap_phases(id,collection_id,slot,kind,intent,intent_sha256)VALUES(%s,%s,%s,%s,%s,%s)RETURNING *',(ident,row['id'],slot,kind,jsonb(body),digest(body))).fetchone()


def finish_phase(row,phase,receipt,*,completed=True):
 sealed=crypto.seal_json(receipt,context='comparison-bootstrap-phase:'+phase['id'])
 with transaction()as conn:
  current(conn,row)
  result=conn.execute("UPDATE model_lab_comparison_bootstrap_phases SET status=%s,receipt=%s,receipt_sha256=%s,finished_at=clock_timestamp()WHERE id=%s AND collection_id=%s AND status='started'AND intent_sha256=%s RETURNING id",('completed'if completed else'incomplete',jsonb(sealed),digest(receipt),phase['id'],row['id'],phase['intent_sha256'])).fetchone()
  require(result,'ORIGINAL_PHASE_STATUS_ONLY')


def reserve_storage(row,scope,amount):
 with transaction()as conn:
  current(conn,row,lock=True)
  old=conn.execute("SELECT * FROM model_lab_comparison_bootstrap_phases WHERE collection_id=%s AND slot=%s",(row['id'],'storage:'+scope)).fetchone()
  require(not old,'STORAGE_RESERVATION_STATUS_ONLY')
  used=conn.execute('SELECT reserved_storage FROM model_lab_comparison_bootstraps WHERE id=%s',(row['id'],)).fetchone()['reserved_storage']
  require(type(amount)is int and amount>0 and used+amount<=row['config']['limits']['max_storage_bytes'],'STORAGE_CAP')
  ident=uid('comparison_reservation');intent={'scope':scope,'bytes':amount};receipt={'reserved_bytes':amount,'not_observed_bytes':True}
  conn.execute('INSERT INTO model_lab_comparison_bootstrap_phases(id,collection_id,slot,kind,intent,intent_sha256,status,receipt,receipt_sha256,finished_at)VALUES(%s,%s,%s,\'storage\',%s,%s,\'completed\',%s,%s,clock_timestamp())',(ident,row['id'],'storage:'+scope,jsonb(intent),digest(intent),jsonb(crypto.seal_json(receipt,context='comparison-bootstrap-phase:'+ident)),digest(receipt)))
  conn.execute('UPDATE model_lab_comparison_bootstraps SET reserved_storage=reserved_storage+%s WHERE id=%s',(amount,row['id']))


def create_carrier(row):
 with transaction()as conn:
  row=current(conn,row,lock=True);require(row['carrier_id']is None,'CARRIER_STATUS_ONLY')
  ident=uid('engineering_agents');marker={'collection_id':row['id'],'profile_sha256':row['profile_sha256'],'config_sha256':row['config_sha256']}
  admitted=now();cfg={'schema_version':SCHEMA+'-agent-carrier','operation':'engineering_bootstrap','engineering_comparison':marker,
   'agents':{'scope':SCOPE,'manifest':row['config']['inputs']['agent_manifest'],'digest':digest(row['config']['inputs']['agent_manifest'])},
   'parameters':{'max_credits':320,'max_storage_bytes':1024**2,'max_execution_seconds':row['config']['limits']['max_wall_seconds'],'mode':'engineering_bootstrap','sample_count':1},
   'authorization':{'admitted_at':admitted.isoformat(),'admitted_stepup_expires_at':_load(row)[1]['stepup_expires_at'],'execution_expires_at':row['config']['execution_expires_at']},
   'policy':{'purpose':'noncommercial_engineering_calibration','production_eligible':False,'agent_call_limit':16,'max_wall_seconds':row['config']['limits']['max_wall_seconds'],'feedback_round_limit':2},
   'agent_capability_id':'text-qwen35-9b','dataset':{'id':'kubric5d-tiny-v1','digest':row['config']['scope']['dataset_digest']},
   'retention_days':row['config']['pair_budget']['retention_days'],
   'runtime':row['config']['inputs']['serving_runtime'],'base':lab.base_pins(),'evaluation':{'samples':[]}}
  carrier=conn.execute("INSERT INTO model_lab_experiments(id,workspace_id,owner_id,operator_id,session_hash,request_id,idempotency_key,request_hash,config,config_sha256,status,worker_id,lease_token,lease_until,attempt,operation)VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,'running',%s,%s,%s,1,'engineering_bootstrap')RETURNING *",
   (ident,row['workspace_id'],row['owner_id'],row['operator_id'],row['session_hash'],row['id']+':agents',row['id']+':agents',digest(marker),jsonb(cfg),digest(cfg),row['worker_id'],row['lease_token'],row['lease_until'])).fetchone()
  for role in lab.ROLES:conn.execute('INSERT INTO model_lab_tasks(experiment_id,role)VALUES(%s,%s)',(ident,role['id']))
  conn.execute('UPDATE model_lab_comparison_bootstraps SET carrier_id=%s WHERE id=%s',(ident,row['id']))
  row['carrier_id']=ident
  return row,carrier


def approve_host_adapter(row,result,guard):
 """Authenticate exact host-engineering evidence; never forge an old probe."""
 from .model_lab_engineering_calibration import verify_engineering_result
 from services.model_lab import production
 from services.workers.media.native import conditioned_ltx_profile as base
 p,_=_load(row);guard()
 verified=verify_engineering_result(result,profile_path=p['native']['profile_path'])
 require(verified['configuration']==row['config']['inputs']['native_config']and verified['engineering_only']is True,'EXACT_HOST_CONFIGURATION')
 root=production._directory(result['training_directory']);manifest,manifest_sha=production._json(root/'adapter.json');training,result_sha=production._json(root/'result.json')
 inspected=production.inspect_adapter(root/'adapter_model.safetensors',manifest)
 require(inspected['sha256']==result['adapter_sha256']and manifest['dataset_digest']==p['scope']['dataset_digest'],'HOST_ADAPTER_CHANGED')
 record={'schema_version':production.SCHEMA+'-adapter','workspace_id':row['workspace_id'],'campaign_id':row['campaign_id'],
  'adapter':inspected,'base':base.snapshot_manifest(),'dataset_digest':p['scope']['dataset_digest'],
  'config_digest':manifest['config_digest'],'records_digest':manifest['records_digest'],'recipe_digest':manifest['recipe_digest'],
  'training_result_sha256':result_sha,'native_intent_sha256':verified['intent_sha256'],
  'native_receipt_sha256':result['receipt_sha256'],'adapter_manifest_sha256':manifest_sha,
  'runtime_image_digest':row['config']['inputs']['serving_runtime']['runtime_image_digest'],
  'training_image_digest':result['image_digest'],'training_executor_digest':result['executor_digest'],'training_engine_digest':result['engine_digest'],
  'binding_source_digest':production.source_digest(),'adapter_strength':1.,'application':'additional-LoRA-in-both-stages',
  'private_evaluation_only':True,'native_serving_qualified':False,'quality_qualified':False,'public_release_approved':False,
  'source_kind':'authenticated_host_engineering','engineering_lineage':{'collection_id':row['id'],'config_sha256':row['config_sha256'],
   'profile_sha256':p['native']['profile_sha256'],'native_action_id':result['native_action_id'],'host_result_sha256':digest(result)}}
 record['digest']=production.digest(record)
 from . import model_lab_production as api
 doc,_,_=api._document();store=production._scope(doc['adapter_store'],row['workspace_id'],row['campaign_id'],create=True)
 parent=production._directory(store/'adapters',create=True);dest=parent/inspected['sha256']
 require(not dest.exists(),'NEW_HOST_ADAPTER_APPROVAL_STATUS_ONLY')
 temporary=production._directory(parent/('.new-'+secrets.token_hex(12)),create=True)
 import shutil
 try:
  for old,new in [('adapter_model.safetensors','adapter.safetensors'),('adapter.json','adapter.json')]:
   shutil.copyfile(root/old,temporary/new);(temporary/new).chmod(0o600)
  require(production._file(temporary/'adapter.safetensors',limit=production.MAX_ADAPTER_BYTES)[1]==inspected['sha256'],'ADAPTER_COPY_CHANGED')
  production._write(temporary/'approval.json',production.packed(record))
  require(verify_engineering_result(result,profile_path=p['native']['profile_path'])==verified,'HOST_PROOF_CHANGED')
  guard();temporary.rename(dest)
 except BaseException:shutil.rmtree(temporary);raise
 return record


def create_pair(row,sample,approval):
 """Fixed private native command builder, then canonical seven-role parent."""
 from services.model_lab import production,campaign_native
 from services.workers.media.native import private_ltx_client
 from . import model_lab_production as api
 with transaction()as conn:current(conn,row)
 grid_member(row['config']['inputs']['samples'],sample)
 p,_=_load(row);doc,doc_sha,license_sha=api._document();runtime=row['config']['inputs']['serving_runtime']
 _,private,_=private_ltx_client._configuration();native=campaign_native.load_profile(p['native']['profile_path'])['value']
 profile={**private['story_profile'],'model_path':native['weights']}
 if os.getenv('TULSHE_LTX_SOURCE_ROOT'):profile['source_path']=os.environ['TULSHE_LTX_SOURCE_ROOT']
 profile.update(private_physical_device=api.runtime_device(runtime),private_gpu_uuid=runtime['gpu_uuid'])
 slot=sample['sample_id']+':'+str(sample['seed']);pair_id='engineering_pair_'+digest({'run':row['id'],'slot':slot})[:32]
 transport={'schema_version':'ltx-scientific-pair-scope-v1','run_id':row['id'],'attempt_id':row['id'],
  'campaign_pair_id':pair_id,'comparison_id':'engineering-calibration','sample_id':sample['sample_id'],'seed':sample['seed'],
  'matrix_digest':row['config_sha256'],'control_kind':'adapter-pair'}
 params={'duration_seconds':5,'resolution':'480p','aspect_ratio':'16:9','seed':sample['seed'],'num_inference_steps':30}
 reserve_storage(row,'pair:'+slot,4*p['pair_budget']['max_storage_bytes']+2*1024**2)
 prepared=production.build_pair(doc['adapter_store'],approval['adapter']['sha256'],workspace_id=row['workspace_id'],campaign_id=row['campaign_id'],
  profile=profile,prompt=sample['prompt'],parameters=params,output_root=production._scope(doc['adapter_store'],row['workspace_id'],row['campaign_id']),
  command_schema_version=2,approved_pair_id=pair_id,head_epoch=row['head_epoch'],campaign_dataset_digest=p['scope']['dataset_digest'],
  source_adapter_campaign_id=row['campaign_id'],campaign_scope=transport)
 pair={'approved_pair_id':pair_id,'label':'Engineering '+sample['sample_id'],'workspace_id':row['workspace_id'],'campaign_id':row['campaign_id'],
  'head_epoch':row['head_epoch'],'dataset_digest':p['scope']['dataset_digest'],'source_adapter_campaign_id':row['campaign_id'],
  'source_adapter_dataset_digest':approval['dataset_digest'],'adapter_sha256':approval['adapter']['sha256'],'approval_digest':approval['digest'],
  'pair_digest':prepared['digest'],'prompt':sample['prompt'],'prompt_digest':sample['prompt_sha256'],'reference_asset_id':None,'reference_digest':None,
  'parameters':params,'settings':prepared['settings'],'settings_digest':prepared['settings_digest'],'command_schema_version':2,
  'command_digests':prepared['command_digests'],'budgets':{k:v for k,v in p['pair_budget'].items()if k!='retention_days'},
  'runtime':runtime,'base':lab.base_pins(),'adapter_training_dataset_digest':approval['dataset_digest'],
  'adapter_training_config_digest':approval['config_digest'],'adapter_training_result_sha256':approval['training_result_sha256'],
  'quality_qualified':False,'release_qualified':False,'agent_capability_id':'text-qwen35-9b','campaign_scope':transport,
  'evaluation_sample':{'source_manifest_digest':row['config']['inputs']['validation_manifest_digest'],'sample_id':sample['sample_id'],
   'group_id':sample['sample_id'].split('-')[0],'caption_style':row['config']['inputs']['native_config']['recipe']['caption_style'],'conditioning':'text','seed':sample['seed']},
  'budget_calibration_scope_digest':p['scope']['budget_scope_digest']}
 phase=start_phase(row,'pair:'+slot,'pair',{'sample':sample,'pair_sha256':digest(pair)})
 with transaction()as conn:
  current(conn,row,lock=True)
  workspace=conn.execute('SELECT * FROM workspaces WHERE id=%s',(row['workspace_id'],)).fetchone()
  api._check_affordability(conn,workspace,{'user_id':row['operator_id']},pair)
  ident=uid('lab');admitted=now();deadline=min(admitted+timedelta(seconds=pair['budgets']['max_execution_seconds']),shared.instant(row['config']['execution_expires_at']))
  _,attested=_load(row);marker={'collection_id':row['id'],'profile_sha256':row['profile_sha256'],'config_sha256':row['config_sha256']}
  roles=row['config']['inputs']['agent_manifest'];request={'request_id':pair_id,'approved_pair_id':pair_id,'expected_head_epoch':row['head_epoch']}
  cfg={'schema_version':api.SCHEMA,'operation':'production_evaluation','project_id':'engineering_pairs_'+digest({'workspace':row['workspace_id'],'operator':row['operator_id']})[:24],
   'parameters':{**pair['budgets'],'mode':'production_evaluation','sample_count':1},'production':pair,'engineering_comparison':marker,
   'production_authority_sha256':doc_sha,'license_attestation_digest':license_sha,'baseline_version_id':lab.BASE_VERSION,'base':lab.base_pins(),'runtime':runtime,
   'agents':{'scope':SCOPE,'manifest':roles,'digest':digest(roles)},'agent_capability_id':'text-qwen35-9b','dataset':{'id':'kubric5d-tiny-v1','digest':p['scope']['dataset_digest']},
   'evaluation':{'samples':[{'id':sample['sample_id'],'source_sample_id':sample['sample_id'],'seed':sample['seed'],'prompt_digest':sample['prompt_sha256']}],
    'settings':pair['settings'],'settings_digest':pair['settings_digest'],'cohort_digest':row['config']['inputs']['grid_sha256']},
   'request':{**request,'request_body_digest':digest(request)},
   'policy':{'purpose':'noncommercial_engineering_calibration','production_eligible':False,'agent_call_limit':9,'max_agent_output_tokens':512,
    'feedback_round_limit':0,'max_wall_seconds':pair['budgets']['max_execution_seconds'],'devices':[api.runtime_device(runtime)],'full_state_resume_supported':False,'quality_qualified':False,'release_qualified':False},
   'retention_days':p['pair_budget']['retention_days'],'authorization':{'admitted_at':admitted.isoformat(),'admitted_stepup_expires_at':attested['stepup_expires_at'],'execution_expires_at':deadline.isoformat()}}
  conn.execute('INSERT INTO projects(id,workspace_id,name)VALUES(%s,%s,%s)ON CONFLICT DO NOTHING',(cfg['project_id'],row['workspace_id'],'Engineering calibration paired outputs'))
  parent=conn.execute("INSERT INTO model_lab_experiments(id,workspace_id,owner_id,operator_id,session_hash,request_id,idempotency_key,request_hash,config,config_sha256,operation)VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,'production_evaluation')RETURNING *",
   (ident,row['workspace_id'],row['owner_id'],row['operator_id'],row['session_hash'],pair_id,pair_id,digest(request),jsonb(cfg),digest(cfg))).fetchone()
  conn.execute('INSERT INTO model_lab_production_evaluations(experiment_id,workspace_id,campaign_id,head_epoch,approved_pair_id,pair_digest,request_body_digest,authority_sha256,source_adapter_campaign_id)VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s)',
   (ident,row['workspace_id'],row['campaign_id'],row['head_epoch'],pair_id,pair['pair_digest'],digest(request),doc_sha,row['campaign_id']))
  for role in lab.ROLES:conn.execute('INSERT INTO model_lab_tasks(experiment_id,role)VALUES(%s,%s)',(ident,role['id']))
  conn.execute('UPDATE model_lab_comparison_bootstrap_phases SET experiment_id=%s WHERE id=%s AND status=\'started\'AND experiment_id IS NULL',(ident,phase['id']))
 return phase,parent


def wait_pair(row,phase,parent,guard,*,sleep=time.sleep):
 from . import model_lab_production as api,model_lab_production_jobs as media
 cleanup_deadline=None
 while True:
  guard()
  with transaction()as conn:
   stored=conn.execute('SELECT * FROM model_lab_experiments WHERE id=%s',(parent['id'],)).fetchone()
   require(stored and stored['config_sha256']==parent['config_sha256'],'ORIGINAL_PARENT_CHANGED')
   if stored['status']=='completed':
    if cleanup_deadline is None:cleanup_deadline=time.monotonic()+60
    receipt=api.canonical_parent_receipt(conn,stored['id'],row['workspace_id'])
    jobs=conn.execute("SELECT id FROM jobs WHERE workspace_id=%s AND payload->'model_lab_production_context'->>'experiment_id'=%s ORDER BY id",(row['workspace_id'],parent['id'])).fetchall()
    require(len(jobs)==2,'EXACT_PAIR')
    children=[media.canonical_child_receipt(conn,j['id'],row['workspace_id'])for j in jobs]
    require({c['variant']for c in children}=={'baseline','candidate'},'EXACT_PAIR')
    pending=False
    for child in children:
     leases=conn.execute('SELECT * FROM execution_leases WHERE job_id=%s',(child['id'],)).fetchall()
     purge=conn.execute('SELECT * FROM runtime_purges WHERE job_id=%s',(child['id'],)).fetchone()
     outbox=conn.execute('SELECT * FROM outbox WHERE job_id=%s',(child['id'],)).fetchone()
     require(len(leases)==1 and leases[0]['claim_ordinal']==1 and not leases[0]['clock_anomaly'],'ORIGINAL_WORKER_LEASE_CHANGED')
     if leases[0]['closed_at']is not None:require(leases[0]['close_reason']=='completed','ORIGINAL_WORKER_FAILED')
     worker=conn.execute('SELECT status FROM model_lab_coordinator_worker_receipts WHERE job_id=%s',(child['id'],)).fetchone()
     pending=pending or not(leases[0]['closed_at']is not None and purge and purge['state']=='done'and outbox and outbox['done']and outbox['lease_token']is None and worker and worker['status']=='completed')
    if not pending:return {'parent':receipt,'children':[{k:v for k,v in c.items()if k!='native_worker_lease'}for c in children]}
    require(time.monotonic()<cleanup_deadline,'ORIGINAL_WORKER_PURGE_ACK_TIMEOUT')
   require(stored['status']not in{'failed','blocked','cancelled','cancel_requested'},'ORIGINAL_PARENT_FAILED')
  sleep(.5)


def complete(row,receipt):
 sealed=crypto.seal_json(receipt,context='comparison-bootstrap-result:'+row['id'])
 with transaction()as conn:
  current(conn,row,lock=True)
  result=conn.execute("UPDATE model_lab_comparison_bootstraps SET status='completed',receipt=%s,receipt_sha256=%s,finished_at=clock_timestamp()WHERE id=%s AND status='running'AND lease_token=%s RETURNING id",(jsonb(sealed),digest(receipt),row['id'],row['lease_token'])).fetchone()
  require(result,'ORIGINAL_RESULT_STATUS_ONLY')
  conn.execute("UPDATE model_lab_experiments SET status='completed',finished_at=clock_timestamp(),lease_until=NULL WHERE id=%s AND lease_token=%s",(row['carrier_id'],row['lease_token']))


def incomplete(row,reason):
 """Mark uncertainty and cancel only original bound ordinary jobs; no replay."""
 value={'schema_version':SCHEMA+'-incomplete','reason':str(reason)[:200],'wall_seconds':None,'quality_qualified':False,'release_qualified':False}
 sealed=crypto.seal_json(value,context='comparison-bootstrap-result:'+row['id'])
 with transaction()as conn:
  conn.execute("UPDATE model_lab_comparison_bootstraps SET status='uncertain',receipt=%s,receipt_sha256=%s,finished_at=clock_timestamp()WHERE id=%s AND status='running'AND lease_token=%s",(jsonb(sealed),digest(value),row['id'],row['lease_token']))
  parents=[r['experiment_id']for r in conn.execute("SELECT experiment_id FROM model_lab_comparison_bootstrap_phases WHERE collection_id=%s AND experiment_id IS NOT NULL",(row['id'],)).fetchall()]
  if row.get('carrier_id'):parents.append(row['carrier_id'])
  for ident in parents:
   conn.execute("UPDATE model_lab_experiments SET cancel_requested=true,status=CASE WHEN status IN('queued','running')THEN'cancel_requested'ELSE status END WHERE id=%s AND status NOT IN('completed','failed','blocked','cancelled')",(ident,))
   lab.cancel_child_jobs(conn,ident)


def catalog():
 filename=os.getenv(CATALOG_ENV)
 if not filename:return {'schema_version':SCHEMA+'-catalog','profiles':[],'quality_qualified':False}
 value,_=core._private_record(filename)
 require(type(value)is dict and set(value)=={'schema_version','profiles'}and value['schema_version']==SCHEMA+'-catalog'
  and type(value['profiles'])is list and len(value['profiles'])<=32,'CATALOG')
 for item in value['profiles']:
  require(type(item)is dict and set(item)=={'id','path','sha256'}and core.ID.fullmatch(str(item['id']))and SHA.fullmatch(str(item['sha256'])),'CATALOG_ENTRY')
 require(len({p['id']for p in value['profiles']})==len(value['profiles']),'CATALOG_DUPLICATE')
 return value


def catalog_status(conn,workspace_id,operator_id):
 result=[]
 for entry in catalog()['profiles']:
  try:
   p=shared.private_profile(entry['path'],entry['sha256']);validate_profile(p)
   if p['scope']['workspace_id']!=workspace_id or p['scope']['operator_id']!=operator_id:continue
   shared.current_operator(conn,p['scope'])
   result.append({'id':entry['id'],'campaign_id':p['scope']['campaign_id'],'head_epoch':p['scope']['head_epoch'],
    'planned_pairs':len(p['grid']),'coverage_mode':p['coverage_mode'],'limits':deepcopy(p['limits']),
    'preflight_only':True,'profile_is_not_admission':True})
  except (ValueError,OSError,KeyError,TypeError):continue
 return {'schema_version':SCHEMA+'-catalog','profiles':result,'scientific_training_admitted':False,'quality_qualified':False,'release_qualified':False}


def admit_catalog(conn,user,workspace,body):
 require(type(body)is dict and set(body)=={'request_id','profile_id','expected_head_epoch'},'OPAQUE_ADMISSION_BODY')
 entries=[v for v in catalog()['profiles']if v['id']==body['profile_id']];require(len(entries)==1,'PROFILE_UNAVAILABLE')
 entry=entries[0];p=shared.private_profile(entry['path'],entry['sha256'])
 require(p['scope']['workspace_id']==workspace['id']and p['scope']['operator_id']==user['user_id'],'CATALOG_OPERATOR')
 # This adapter owns a separate transaction. Route callers must commit auth
 # reads first, rather than hold a workspace mutation lock around preflight.
 return admit_from_profile(entry['path'],entry['sha256'],session_hash=user['token_hash'],request_id=body['request_id'],expected_head_epoch=body['expected_head_epoch'])


def status(conn,workspace_id,operator_id,*,collection_id=None,request_id=None):
 require((collection_id is None)!=(request_id is None),'STATUS_ID')
 row=conn.execute('SELECT * FROM model_lab_comparison_bootstraps WHERE workspace_id=%s AND operator_id=%s AND '+('id=%s'if collection_id else'request_id=%s'),
  (workspace_id,operator_id,collection_id or request_id)).fetchone()
 require(row,'NOT_FOUND');result=public(row)
 if row['receipt']is not None:
  receipt=crypto.open_json(row['receipt'],context='comparison-bootstrap-result:'+row['id'])
  require(digest(receipt)==row['receipt_sha256'],'RESULT_CHANGED')
  result['observed_coverage']=receipt.get('coverage');result['coordinator_receipt']=receipt.get('coordinator_receipt')
  result['reason_code']=receipt.get('reason_code')
 return result


def cancel(conn,workspace_id,operator_id,collection_id):
 row=conn.execute('SELECT * FROM model_lab_comparison_bootstraps WHERE id=%s AND workspace_id=%s AND operator_id=%s FOR UPDATE',(collection_id,workspace_id,operator_id)).fetchone()
 require(row,'NOT_FOUND')
 if row['status']=='queued':
  receipt={'schema_version':SCHEMA+'-cancelled','started':False,'quality_qualified':False,'release_qualified':False}
  row=conn.execute("UPDATE model_lab_comparison_bootstraps SET status='cancelled',cancel_requested=true,receipt=%s,receipt_sha256=%s,finished_at=clock_timestamp()WHERE id=%s RETURNING *",
   (jsonb(crypto.seal_json(receipt,context='comparison-bootstrap-result:'+row['id'])),digest(receipt),row['id'])).fetchone()
 elif row['status']=='running':
  row=conn.execute('UPDATE model_lab_comparison_bootstraps SET cancel_requested=true WHERE id=%s RETURNING *',(row['id'],)).fetchone()
 return public(row)


def coordinator_snapshot(conn,subject,*,active,verify_files=True):
 row=conn.execute('SELECT * FROM model_lab_comparison_bootstraps WHERE id=%s',(subject['id'],)).fetchone()
 require(row and row['config_sha256']==subject['config_sha256']and row['worker_id']==subject['worker_id']and row['lease_token']==subject['lease_token'],'COORDINATOR_ORIGINAL')
 current(conn,row,allow_terminal=not active)
 n=len(row['config']['inputs']['samples']);scope={k:row[k]for k in ['workspace_id','operator_id','campaign_id','head_epoch','config_sha256']}|{
  'kind':'engineering_comparison','collection_id':row['id'],'budget_scope_digest':row['config']['scope']['budget_scope_digest']}
 return scope,{'case_kind':None,'max_jobs':16+11*n,'max_quoted_credits':320+630*n,
  'max_wall_seconds':row['config']['limits']['max_wall_seconds'],'accepted_credit_ceiling':row['config']['limits']['max_credits'],
  'parent_units':n,'expected_video_requests':2*n,'expected_inner_agent_calls':9*n,'outer_agent_call_ceiling':16,'training_actions':1,
  'grid_sha256':row['config']['inputs']['grid_sha256']}


def coordinator_profile(row):
 """Derive exact clock caps from the separately approved immutable grant."""
 from . import model_lab_coordinator_timing as timing
 with transaction()as conn:scope,work=coordinator_snapshot(conn,row,active=True)
 p,_=_load(row)
 profile={'schema_version':timing.SCHEMA+'-profile','scope':scope,'source_sha256':timing.source_digest(),
  'expires_at':p['expires_at'],'max_wall_seconds':work['max_wall_seconds'],'cleanup_wait_seconds':60,
  'max_jobs':work['max_jobs'],'max_quoted_credits':work['max_quoted_credits']}
 timing.validate_profile(profile)
 return digest(profile),profile


def coordinator_parents(conn,scope):
 return [r['experiment_id']for r in conn.execute("SELECT experiment_id FROM model_lab_comparison_bootstrap_phases WHERE collection_id=%s AND kind='pair'AND experiment_id IS NOT NULL ORDER BY slot",(scope['collection_id'],)).fetchall()]


def coordinator_subject(conn,intent):
 scope=intent['scope'];row=conn.execute('SELECT * FROM model_lab_comparison_bootstraps WHERE id=%s',(scope['collection_id'],)).fetchone()
 require(row and row['config_sha256']==scope['config_sha256']and digest(row['lease_token'])==intent['parent_lease_sha256']and row['worker_id']==intent['parent_worker_id'],'COORDINATOR_ORIGINAL_LEASE')
 return row,None


def outer_jobs(row):
 with transaction()as conn:
  return [{'id':r['id'],'parent_id':row['carrier_id'],'capability_id':r['payload']['capability_id'],'state':r['state']}for r in conn.execute('SELECT j.* FROM model_lab_agent_calls c JOIN jobs j ON j.id=c.job_id WHERE c.experiment_id=%s ORDER BY c.slot',(row['carrier_id'],)).fetchall()]


def coordinator_proof(conn,record):
 """Actual ACKs, original worker leases, all 16 decisions and signed training."""
 from . import model_lab_coordinator_timing as timing,model_lab_production as production,model_lab_production_jobs as media
 from .model_lab_engineering_calibration import verify_engineering_result
 from .retention import expired
 from services.model_lab.agent_jobs import parse
 scope=record['intent']['scope'];row,_=coordinator_subject(conn,record['intent']);work=record['intent']['workload']
 phases=conn.execute('SELECT * FROM model_lab_comparison_bootstrap_phases WHERE collection_id=%s ORDER BY slot',(row['id'],)).fetchall()
 require(all(p['status']=='completed'for p in phases)and len([p for p in phases if p['kind']=='pair'])==work['parent_units']
  and len([p for p in phases if p['kind']=='native'])==1 and len([p for p in phases if p['kind']=='boundary'])==1,'COORDINATOR_GRID_NOT_COMMITTED')
 jobs=timing._jobs(conn,scope);require(len(jobs)==work['max_jobs']and sum(j['max_credits']for j in jobs)<=work['max_quoted_credits'],'COORDINATOR_ACTUAL_CAPS')
 counts={'outer_agent_calls':0,'inner_agent_calls':0,'video_requests':0};proofs=[];children=[];slots=[];child_receipts={}
 for job in jobs:
  require(not expired(job)and job['created_at']>=record['created_at'],'COORDINATOR_ORIGINAL_CONTENT')
  proof=timing._worker_proof(conn,record,job)
  if proof is None:return None
  proofs.append(proof);member=proof['member'];counts[{'outer_agent':'outer_agent_calls','inner_agent':'inner_agent_calls','media':'video_requests'}[member['kind']]]+=1
  if member['kind']in{'outer_agent','inner_agent'}:
   decision=parse(job['output_text'],member['role']);require(decision['verdict']=='accept','COORDINATOR_GENUINE_AGENT_VETO')
   require(conn.execute("SELECT 1 FROM model_lab_events WHERE experiment_id=%s AND role=%s AND kind='task_update'AND detail->>'status'='completed'AND detail->'evidence'->>'canonical_job_id'=%s AND detail->'evidence'->>'decision_sha256'=%s",
    (member['parent_id'],member['role'],job['id'],digest(decision))).fetchone(),'COORDINATOR_DECISION_CHANGED')
   if member['kind']=='outer_agent':slots.append(member['slot'])
  else:
   purge=conn.execute('SELECT * FROM runtime_purges WHERE job_id=%s',(job['id'],)).fetchone()
   if not purge or purge['state']!='done':return None
   require(purge['workspace_id']==scope['workspace_id']and purge['route']==job['payload']['route']and purge['last_error_class']is None and purge['updated_at']>=job['updated_at'],'COORDINATOR_PURGE_CHANGED')
   child=media.canonical_child_receipt(conn,job['id'],scope['workspace_id']);child_receipts[job['id']]={k:v for k,v in child.items()if k!='native_worker_lease'}
   children.append({'job_id':job['id'],'canonical_sha256':digest(child),'purge_acknowledged_at':purge['updated_at'].isoformat()})
 from services.model_lab.comparison_bootstrap import OUTER_SLOTS
 require(sorted(slots)==sorted(OUTER_SLOTS)and counts=={'outer_agent_calls':16,'inner_agent_calls':9*work['parent_units'],'video_requests':2*work['parent_units']},'COORDINATOR_ACTUAL_FULL_CALL_COVERAGE')
 parents=[];observed=[];pair_summaries=[]
 for phase in [p for p in phases if p['kind']=='pair']:
  require(digest(phase['intent'])==phase['intent_sha256'],'COORDINATOR_PAIR_INTENT_CHANGED')
  sample=phase['intent']['intent']['sample'];expected=row['config']['inputs']['samples']
  grid_member(expected,sample)
  require(phase['slot']=='pair:'+sample['sample_id']+':'+str(sample['seed']),'COORDINATOR_PAIR_GRID_MEMBER')
  observed.append((sample['sample_id'],sample['seed'],sample['prompt_sha256']))
  ident=phase['experiment_id'];parent=production.canonical_parent_receipt(conn,ident,scope['workspace_id'])
  require(parent['state']=='completed'and parent['all_agent_jobs_completed'],'COORDINATOR_PARENT_NOT_COMPLETED')
  stored_parent=conn.execute('SELECT * FROM model_lab_experiments WHERE id=%s',(ident,)).fetchone();pair=stored_parent['config']['production']
  require(digest(stored_parent['config'])==stored_parent['config_sha256']and digest(pair)==phase['intent']['intent']['pair_sha256']
   and pair['prompt_digest']==sample['prompt_sha256']and pair['prompt']==sample['prompt']and pair['parameters']['seed']==sample['seed']
   and pair['evaluation_sample']['sample_id']==sample['sample_id'],'COORDINATOR_PAIR_BINDING_CHANGED')
  saved=crypto.open_json(phase['receipt'],context='comparison-bootstrap-phase:'+phase['id'])
  actual_children=sorted((c for c in child_receipts.values()if c['experiment_id']==ident),key=lambda c:c['id'])
  require(len(actual_children)==2 and {c['variant']for c in actual_children}=={'baseline','candidate'}
   and digest(saved)==phase['receipt_sha256']and saved=={'parent':parent,'children':actual_children},'COORDINATOR_PAIR_RECEIPT_CHANGED')
  pair_summaries.append({'sample_id':sample['sample_id'],'seed':sample['seed'],'parent_id':ident,'receipt_sha256':digest(saved)})
  parents.append({'id':ident,'canonical_sha256':digest(parent)})
 grid_bijection(row['config']['inputs']['samples'],observed)
 phase=next(p for p in phases if p['kind']=='native');native=crypto.open_json(phase['receipt'],context='comparison-bootstrap-phase:'+phase['id'])
 require(digest(native)==phase['receipt_sha256'],'COORDINATOR_NATIVE_CHANGED');profile,_=_load(row,active=row['status']!='completed')
 verified=verify_engineering_result(native,profile_path=profile['native']['profile_path'])
 require(verified['configuration']==row['config']['inputs']['native_config']and verified['engineering_only']is True
  and digest(phase['intent'])==phase['intent_sha256']and phase['created_at']>=record['created_at']
  and phase['intent']['intent']['native_action_id']==native['native_action_id']==profile['native']['native_action_id']
  and phase['intent']['intent']['config_sha256']==row['config']['inputs']['native_config_sha256']
  and phase['intent']['intent']['prospective']==verified['coverage']['prospective_calibration'],'COORDINATOR_TRAINING_CONFIG')
 boundary=next(p for p in phases if p['kind']=='boundary');saved=crypto.open_json(boundary['receipt'],context='comparison-bootstrap-phase:'+boundary['id'])
 require(boundary['slot']=='canonical-outputs'and digest(boundary['intent'])==boundary['intent_sha256']
  and boundary['intent']['intent']=={'training_sha256':digest(native),'pair_receipts_sha256':digest(pair_summaries)}
  and digest(saved)==boundary['receipt_sha256']and saved=={'actual_pairs':len(pair_summaries),'scientific_training_admitted':False,'quality_qualified':False,'release_qualified':False}
  and boundary['created_at']>=max(p['finished_at']for p in phases if p['kind']in{'native','pair'}),'COORDINATOR_OUTPUT_BOUNDARY_CHANGED')
 return {'worker_proofs':proofs,'parents':parents,'children':children,'training':[{'action_id':native['native_action_id'],'receipt_sha256':native['receipt_sha256']}],'safety':None,
  'coverage':{'case_kind':None,'covered_parent_units':len(parents),'covered_outer_agent_calls':counts['outer_agent_calls'],'covered_inner_agent_calls':counts['inner_agent_calls'],
   'covered_video_requests':counts['video_requests'],'covered_training_actions':1,'covered_critical_scanner_calls':0},
  'canonical_fingerprint':timing._fingerprint(conn,scope),'quality_evaluation_bundle_included':False,'human_review_wait_included':False}
