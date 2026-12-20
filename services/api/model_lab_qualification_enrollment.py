"""Original issuer-approved qualification enrollment, independent of science.

An immutable staged protocol reserves source/case slots first. This finite
engineering grant creates real ordinary paired parents one at a time and binds
their exact configs to those slots in the same transaction, before any jobs.
It neither raises the ordinary private-authority catalog cap nor rotates it.
"""
from copy import deepcopy
from datetime import timedelta
import hashlib
import os
from pathlib import Path
import time
from . import crypto,model_lab as lab,model_lab_curriculum as core,model_lab_bootstrap_authority as shared
from .db import digest,jsonb,now,transaction,uid

ROOT=Path(__file__).resolve().parents[2]
SCHEMA='ltx-qualification-native-enrollment-v1'
BASELINE_PROFILE_SCHEMA='ltx-qualification-baseline-only-profile-v2'
CATALOG_ENV='TULSHE_MODEL_LAB_QUALIFICATION_ENROLLMENT_CATALOG_FILE'
TABLE='model_lab_qualification_collections'
PAIRS='model_lab_qualification_pairs'
SCOPE='engineering-calibration-v1'


def require(value,code):shared.require(value,'QUALIFICATION_'+code)


def writer(conn):
 from .operations import assert_writer
 assert_writer(conn)


def native_variants(profile):
 """The new explicit baseline profile never changes the default pair."""
 if profile.get('schema_version')==BASELINE_PROFILE_SCHEMA:
  control=profile.get('native_control')
  require(type(control)is dict and set(control)=={'kind','optimizer_executed'}and control['kind']=='baseline-only'
   and control['optimizer_executed']is False,'BASELINE_CONTROL_PROFILE')
  return ('baseline',)
 require(profile.get('schema_version')==SCHEMA+'-profile'and'native_control'not in profile,'PROFILE_CONTROL')
 return ('baseline','candidate')


def source_digest():
 from .model_lab_comparison_bootstrap import SOURCES
 names=set(SOURCES)|{'services/api/model_lab_qualification_enrollment.py','services/model_lab/qualification_enrollment.py',
  'services/api/model_lab_grounded_qualification.py','services/api/migrations/066_grounded_metric_preregistration.sql',
  'services/api/migrations/067_qualification_native_enrollment.sql'}
 names|={'agents/model_lab_engineering_calibration_v1/'+r+'/SKILL.md'for r in lab.ROLE_IDS}
 return digest({n:hashlib.sha256((ROOT/n).read_bytes()).hexdigest()for n in sorted(names)})


def validate_profile(p,*,active=True):
 fields={'schema_version','action_id','source_sha256','scope','preregistration','source_pair_id','host_profile','prompts','pair_budget','limits','expires_at'}
 require(type(p)is dict and set(p)==fields|({'native_control'}if p.get('schema_version')==BASELINE_PROFILE_SCHEMA else set()),'PROFILE')
 variants=native_variants(p);credits=225*len(variants)+9*20
 require(core.ID.fullmatch(str(p['action_id']))and p['source_sha256']==source_digest(),'SOURCE')
 shared.grant(p,active=active)
 fields={'workspace_id','campaign_id','operator_id','head_epoch','campaign_config_sha256','dataset_digest','serving_authority_sha256','serving_runtime_sha256'}
 s=p['scope'];require(type(s)is dict and set(s)==fields and type(s['head_epoch'])is int and s['head_epoch']>0,'SCOPE')
 for key,value in s.items():
  if key!='head_epoch':require(type(value)is str and(core.definitions.SHA.fullmatch(value)if key.endswith(('_digest','_sha256'))else core.ID.fullmatch(value)),'SCOPE')
 ref=p['preregistration'];require(type(ref)is dict and set(ref)=={'id','content_sha256'}and core.ID.fullmatch(str(ref['id']))and core.definitions.SHA.fullmatch(str(ref['content_sha256'])),'PREREGISTRATION')
 host=p['host_profile'];require(type(host)is dict and set(host)=={'path','sha256'}and type(host['path'])is str and Path(host['path']).is_absolute()
  and Path(host['path']).resolve()==Path(host['path'])and core.definitions.SHA.fullmatch(str(host['sha256'])),'HOST_PROFILE')
 require(core.ID.fullmatch(str(p['source_pair_id']))and type(p['prompts'])is list and 1<=len(p['prompts'])<=2000,'PROMPTS')
 keys=[]
 for item in p['prompts']:
  require(type(item)is dict and set(item)=={'sample_id','seed','prompt'}and type(item['sample_id'])is str
   and __import__('re').fullmatch(r'scn09[6-7][0-9]{2}-cam(?:0[0-9]|1[0-5])',item['sample_id'])
   and type(item['seed'])is int and item['seed']in{42,43,44}and type(item['prompt'])is str and 1<=len(item['prompt'])<=2000 and'\0'not in item['prompt'],'PROMPT')
  item['prompt'].encode('utf-8',errors='strict');keys.append((item['sample_id'],item['seed']))
 require(keys==sorted(set(keys)),'PROMPT_ORDER')
 b=p['pair_budget'];require(type(b)is dict and set(b)=={'max_credits','max_execution_seconds','max_storage_bytes','retention_days'},'PAIR_BUDGET')
 for key,lo,hi in [('max_credits',credits,credits),('max_execution_seconds',300,7200),('max_storage_bytes',1024**2,256*1024**2),('retention_days',1,30)]:shared.finite_cap(b[key],lo,hi,'QUALIFICATION_PAIR_'+key)
 limits=p['limits'];require(type(limits)is dict and set(limits)=={'max_wall_seconds','max_credits','max_storage_bytes','max_native_operations','max_active_parents'},'LIMITS')
 for key,lo,hi in [('max_wall_seconds',60,604800),('max_credits',1,10000000),('max_storage_bytes',1024**2,2*1024**4),('max_native_operations',len(variants),4000),('max_active_parents',1,1)]:shared.finite_cap(limits[key],lo,hi,'QUALIFICATION_'+key)
 n=len(keys);require(limits['max_credits']>=credits*n and limits['max_native_operations']>=len(variants)*n
  and limits['max_wall_seconds']>=n*(b['max_execution_seconds']+60)+120
  and limits['max_storage_bytes']>=n*(4*b['max_storage_bytes']+2*1024**2)
  and b['retention_days']*86400>=limits['max_wall_seconds'],'WHOLE_WORKLOAD_CAPS')
 return p


def _inputs(conn,p):
 from . import model_lab_grounded_qualification as q,model_lab_campaign_evidence as evidence,model_lab_production as serving
 campaign=shared.current_operator(conn,p['scope'])
 ledger,issuer,issuer_sha=q.profile_for_preregistration(conn,campaign,p['preregistration']['id'])
 require(ledger['content_sha256']==p['preregistration']['content_sha256']and ledger['operator_id']==p['scope']['operator_id'],'ORIGINAL_PREREGISTRATION')
 protocol=ledger['content']['protocol'];require(q._timestamp(protocol['expires_at'])>now(),'PREREGISTRATION_EXPIRED')
 imported=evidence._ref(conn,campaign,ledger['content']['official_import'],kinds={'official_evaluation_import'})['content']
 training=evidence._imported(conn,campaign)
 require(imported['official_split']=='validation'and imported['dataset_digest']==issuer['dataset_digest']==p['scope']['dataset_digest']==training['manifest_digest'],'CURRENT_TRAINING_VALIDATION_BINDING')
 groups=sorted(protocol['calibration_groups']+protocol['assessment_groups']);source=q._source_groups(campaign,imported,groups)
 require(source==ledger['content']['source_fingerprints'],'PREREGISTERED_SOURCES')
 require(not conn.execute('SELECT 1 FROM model_lab_metric_enrollments WHERE preregistration_id=%s LIMIT 1',(ledger['id'],)).fetchone(),'ORIGINAL_ENROLLMENT_STATUS_ONLY')
 doc,doc_sha,license_sha=serving._document();require(doc_sha==p['scope']['serving_authority_sha256']and digest(doc['runtime'])==p['scope']['serving_runtime_sha256']and serving.runtime_device(doc['runtime'])==0,'APPROVED_GPU0_RUNTIME')
 from services.model_lab import campaign_native
 host=campaign_native.load_profile(p['host_profile']['path'])
 require(host['raw_sha256']==p['host_profile']['sha256']and host['value']['device']==0 and host['value']['gpu_uuid']==doc['runtime']['gpu_uuid']
  and host['value']['dataset_digest']==p['scope']['dataset_digest'],'APPROVED_EXISTING_WEIGHTS')
 candidates=[v for v in doc['approved_pairs']if v['id']==p['source_pair_id']and v['workspace_id']==p['scope']['workspace_id']]
 require(len(candidates)==1,'EXISTING_APPROVED_SOURCE_PAIR')
 original=serving._resolved_pair(conn,candidates[0],doc,lock=False);serving._registered_pair(conn,original)
 require(original['campaign_id']==campaign['id']and original['dataset_digest']==p['scope']['dataset_digest']and original.get('reference_asset_id')is None,'EXISTING_SOURCE_SCOPE')
 slots=[]
 for item in p['prompts']:
  cases=[c for c in protocol['cases']if c['sample_id']==item['sample_id']and c['seed']==item['seed']]
  require(len(cases)==len(native_variants(p))and {c['variant']for c in cases}==set(native_variants(p)),'COMPLETE_FROZEN_NATIVE_SLOTS')
  expected=deepcopy(original['settings']);expected['parameters']['seed']=item['seed'];settings_sha=digest(expected)
  prompt_sha=hashlib.sha256(item['prompt'].encode()).hexdigest()
  require(all(c['dataset_sha256']==p['scope']['dataset_digest']and c['prompt_sha256']==prompt_sha and c['settings_sha256']==settings_sha
   and c['group_id']==item['sample_id'].split('-')[0]for c in cases),'FROZEN_SLOT_BINDING')
  slots.append({**item,'prompt_sha256':prompt_sha,'settings_sha256':settings_sha,'case_ids':sorted(c['id']for c in cases)})
 require(sorted(c for s in slots for c in s['case_ids'])==sorted(c['id']for c in protocol['cases']),'COMPLETE_PROTOCOL_GRID')
 return {'schema_version':SCHEMA+'-inputs','issuer_profile_sha256':issuer_sha,'preregistration_sha256':ledger['content_sha256'],
  'validation_import':ledger['content']['official_import'],'validation_manifest_digest':imported['manifest_digest'],'source_fingerprints':source,
  'dataset_digest':p['scope']['dataset_digest'],'source_pair':original,'source_pair_sha256':digest(original),'source_document_pair_sha256':digest(candidates[0]),'runtime':doc['runtime'],
  'native_variants':list(native_variants(p)),
  'approval_expires_at':min(q._timestamp(protocol['expires_at']),q._timestamp(issuer['expires_at'])).isoformat(),
  'license_sha256':license_sha,'slots':slots,'grid_sha256':digest(slots),'agent_manifest':lab.role_manifest(required=True,scope=SCOPE)}


def _load(row,*,active=True):
 attested=crypto.open_json(row['attestation'],context='qualification-enrollment:'+row['id'])
 p=shared.private_profile(attested['path'],row['profile_sha256']);validate_profile(p,active=active)
 require(p==row['profile']==attested['profile']and digest(row['config'])==row['config_sha256'],'ORIGINAL_GRANT')
 return p,attested


def current(conn,row,*,lock=False,allow_terminal=False):
 if lock:conn.execute('SELECT id FROM workspaces WHERE id=%s FOR UPDATE',(row['workspace_id'],))
 stored=conn.execute('SELECT * FROM '+TABLE+' WHERE id=%s'+(' FOR UPDATE'if lock else''),(row['id'],)).fetchone()
 require(stored and stored['worker_id']==row['worker_id']and stored['lease_token']==row['lease_token']and stored['config_sha256']==row['config_sha256'],'ORIGINAL_WORKER')
 historical=allow_terminal and stored['status']=='completed'
 require((stored['status']=='running'or historical)and not stored['cancel_requested']and(historical or stored['lease_until']>now()),'ORIGINAL_STATUS_ONLY')
 p,attested=_load(stored,active=not historical)
 shared.private_profile(p['host_profile']['path'],p['host_profile']['sha256'])
 campaign,session=shared.current_operator(conn,p['scope'],session_hash=stored['session_hash'],lock=lock,allow_expired_session=True)
 require(session['stepup_expires_at'].isoformat()==attested['stepup_expires_at']and(historical or now()<shared.instant(stored['config']['execution_expires_at'])),'ORIGINAL_AUTH_PROVENANCE')
 from . import config,model_lab_grounded_qualification as q,model_lab_campaign_evidence as evidence,model_lab_production as serving,operations
 owners=conn.execute("SELECT u.id FROM memberships m JOIN users u ON u.id=m.user_id WHERE m.workspace_id=%s AND m.role='owner'AND u.deleted_at IS NULL ORDER BY u.id",(stored['workspace_id'],)).fetchall()
 workspace=conn.execute('SELECT * FROM workspaces WHERE id=%s',(stored['workspace_id'],)).fetchone()
 require(workspace and workspace['plan']in config.PLANS and len(owners)==1 and owners[0]['id']==stored['owner_id']and not conn.execute("SELECT 1 FROM rights_withdrawals WHERE kind='account'AND subject_id=%s",(stored['owner_id'],)).fetchone(),'CURRENT_OWNER')
 require(min(config.PLANS[workspace['plan']]['retention_days'],workspace.get('retention_days')or config.PLANS[workspace['plan']]['retention_days'],p['pair_budget']['retention_days'])*86400>=p['limits']['max_wall_seconds'],'CURRENT_RETENTION')
 ledger,issuer,issuer_sha=q.profile_for_preregistration(conn,campaign,stored['preregistration_id'])
 require(issuer_sha==stored['config']['inputs']['issuer_profile_sha256']and ledger['content_sha256']==stored['config']['inputs']['preregistration_sha256']
  and ledger['content']['source_fingerprints']==stored['config']['inputs']['source_fingerprints']and(historical or q._timestamp(ledger['content']['protocol']['expires_at'])>now()),'CURRENT_ISSUER_PROTOCOL')
 imported=evidence._ref(conn,campaign,stored['config']['inputs']['validation_import'],kinds={'official_evaluation_import'})['content']
 require(imported['dataset_digest']==p['scope']['dataset_digest']==evidence._imported(conn,campaign)['manifest_digest']
  and q._source_groups(campaign,imported,sorted(stored['config']['inputs']['source_fingerprints']))==stored['config']['inputs']['source_fingerprints'],'CURRENT_SOURCE_ISOLATION')
 doc,doc_sha,license_sha=serving._document()
 require(doc_sha==p['scope']['serving_authority_sha256']and license_sha==stored['config']['inputs']['license_sha256']and doc['runtime']==stored['config']['inputs']['runtime'],'CURRENT_RUNTIME_LICENSE')
 original=stored['config']['inputs']['source_pair'];candidates=[v for v in doc['approved_pairs']if v['id']==p['source_pair_id']and v['workspace_id']==stored['workspace_id']]
 require(len(candidates)==1 and digest(candidates[0])==stored['config']['inputs']['source_document_pair_sha256']
  and digest(original)==stored['config']['inputs']['source_pair_sha256'],'CURRENT_EXISTING_ADAPTER_PAIR')
 serving._registered_pair(conn,original)
 require(lab.role_manifest(required=True,scope=SCOPE)==stored['config']['inputs']['agent_manifest'],'CURRENT_SKILLS')
 operations.assert_route(conn,{'capability_id':'video-ltx25','model_id':'Lightricks/LTX-2.5','provider':'local'},accepted=True)
 return stored


def admit_from_profile(path,pin,*,session_hash,request_id,expected_head_epoch):
 p=shared.private_profile(path,pin);validate_profile(p)
 require(core.ID.fullmatch(str(request_id))and type(expected_head_epoch)is int and expected_head_epoch==p['scope']['head_epoch'],'ADMISSION_SCOPE')
 with transaction()as conn:
  conn.execute('SET TRANSACTION READ ONLY')
  shared.current_operator(conn,p['scope'],session_hash=session_hash)
  old=conn.execute('SELECT * FROM '+TABLE+' WHERE workspace_id=%s AND operator_id=%s AND request_id=%s',(p['scope']['workspace_id'],p['scope']['operator_id'],request_id)).fetchone()
  if old:
   require(old['profile_sha256']==pin and old['session_hash']==session_hash,'IDEMPOTENCY_CONFLICT');return public(old)
 # Full adapter/host preflight runs without workspace/parent mutation locks.
 with transaction()as conn:
  conn.execute('SET TRANSACTION READ ONLY');inputs=_inputs(conn,p)
 with transaction()as conn:
  conn.execute('SELECT id FROM workspaces WHERE id=%s FOR UPDATE',(p['scope']['workspace_id'],))
  writer(conn)
  _,session=shared.current_operator(conn,p['scope'],session_hash=session_hash,lock=True)
  old=conn.execute('SELECT * FROM '+TABLE+' WHERE workspace_id=%s AND operator_id=%s AND request_id=%s',(p['scope']['workspace_id'],p['scope']['operator_id'],request_id)).fetchone()
  if old:
   require(old['profile_sha256']==pin and old['session_hash']==session_hash,'IDEMPOTENCY_CONFLICT');return public(old)
  require(session['stepup_expires_at']>now(),'STRONG_AUTH_AT_ADMISSION')
  require(not conn.execute('SELECT 1 FROM '+TABLE+' WHERE preregistration_id=%s',(p['preregistration']['id'],)).fetchone(),'ORIGINAL_COHORT_STATUS_ONLY')
  require(not conn.execute("SELECT 1 FROM "+TABLE+" WHERE workspace_id=%s AND status IN('queued','running','uncertain')",(p['scope']['workspace_id'],)).fetchone(),'PRIOR_QUALIFICATION_CUSTODY')
  deadline=now()+timedelta(seconds=p['limits']['max_wall_seconds'])
  require(deadline<=shared.grant(p)and deadline<=shared.instant(inputs['approval_expires_at']),'PROFILE_OR_ISSUER_TOO_SHORT')
  from .admin import private_workspace_owner
  from . import billing,config
  owner=private_workspace_owner(conn,p['scope']['workspace_id']);workspace=conn.execute('SELECT * FROM workspaces WHERE id=%s',(p['scope']['workspace_id'],)).fetchone()
  require(min(config.PLANS[workspace['plan']]['retention_days'],workspace.get('retention_days')or config.PLANS[workspace['plan']]['retention_days'],p['pair_budget']['retention_days'])*86400>=p['limits']['max_wall_seconds'],'RETENTION_HORIZON')
  balances=billing.credits(conn,workspace['id'],workspace['plan']);available=sum(l['available']for l in balances['lots']if not l.get('frozen',False)and(l['expires_at']is None or l['expires_at']>=deadline))
  require(available>=p['limits']['max_credits'],'COMPLETE_CREDITS_THROUGH_GRANT')
  ident=uid('qualification');cfg={'schema_version':SCHEMA,'inputs':inputs,'scope':p['scope'],'limits':p['limits'],'pair_budget':p['pair_budget'],
   'execution_expires_at':deadline.isoformat(),'admitted_at':now().isoformat(),'scientific_training_admitted':False,'quality_qualified':False,'release_qualified':False}
  attested={'path':str(Path(path).absolute()),'profile':p,'stepup_expires_at':session['stepup_expires_at'].isoformat()}
  row=conn.execute('INSERT INTO '+TABLE+'(id,owner_key,workspace_id,campaign_id,operator_id,owner_id,session_hash,head_epoch,preregistration_id,request_id,profile_sha256,profile,attestation,config,config_sha256)VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)RETURNING *',
   (ident,digest({'preregistration_id':p['preregistration']['id']}),p['scope']['workspace_id'],p['scope']['campaign_id'],p['scope']['operator_id'],owner,session_hash,expected_head_epoch,p['preregistration']['id'],request_id,pin,jsonb(p),jsonb(crypto.seal_json(attested,context='qualification-enrollment:'+ident)),jsonb(cfg),digest(cfg))).fetchone()
  # Recheck every mutable metadata authority under the same workspace lock.
  # No adapter/model/native/provider bytes are reopened in this transaction.
  _admission_metadata(conn,row,p,inputs)
  return public(row)


def _admission_metadata(conn,row,p,inputs):
 from . import model_lab_grounded_qualification as q,model_lab_campaign_evidence as evidence,model_lab_production as serving
 require(_load(row)[0]==p,'CURRENT_ORIGINAL_PROFILE')
 shared.private_profile(p['host_profile']['path'],p['host_profile']['sha256'])
 campaign=shared.current_operator(conn,p['scope'])
 ledger,issuer,issuer_sha=q.profile_for_preregistration(conn,campaign,row['preregistration_id'])
 require(issuer_sha==inputs['issuer_profile_sha256']and ledger['content_sha256']==inputs['preregistration_sha256']
  and ledger['content']['source_fingerprints']==inputs['source_fingerprints'],'CURRENT_STAGED_PROTOCOL')
 require(not conn.execute('SELECT 1 FROM model_lab_metric_enrollments WHERE preregistration_id=%s LIMIT 1',(ledger['id'],)).fetchone(),'ORIGINAL_ENROLLMENT_STATUS_ONLY')
 imported=evidence._ref(conn,campaign,inputs['validation_import'],kinds={'official_evaluation_import'})['content']
 require(imported['dataset_digest']==p['scope']['dataset_digest']==evidence._imported(conn,campaign)['manifest_digest']
  and q._source_groups(campaign,imported,sorted(inputs['source_fingerprints']))==inputs['source_fingerprints'],'CURRENT_TRAINING_VALIDATION_BINDING')
 doc,doc_sha,license_sha=serving._document();candidates=[v for v in doc['approved_pairs']if v['id']==p['source_pair_id']and v['workspace_id']==row['workspace_id']]
 require(doc_sha==p['scope']['serving_authority_sha256']and license_sha==inputs['license_sha256']and doc['runtime']==inputs['runtime']
  and len(candidates)==1 and digest(candidates[0])==inputs['source_document_pair_sha256'],'CURRENT_SOURCE_METADATA')
 serving._registered_pair(conn,inputs['source_pair'])
 require(lab.role_manifest(required=True,scope=SCOPE)==inputs['agent_manifest'],'CURRENT_ROLE_METADATA')


def public(row):
 return {k:row[k]for k in ['id','campaign_id','head_epoch','preregistration_id','request_id','config_sha256','status','cancel_requested']}|{
  'schema_version':SCHEMA+'-status','planned_pairs':len(row['config']['inputs']['slots']),'max_active_parents':1,
  'qualified_metric_issued':False,'scientific_training_admitted':False,'quality_qualified':False,'release_qualified':False}


def claim(worker_id,collection_id=None):
 require(core.ID.fullmatch(str(worker_id))and(collection_id is None or core.ID.fullmatch(str(collection_id))),'WORKER')
 with transaction()as conn:
  writer(conn)
  row=conn.execute('SELECT * FROM '+TABLE+" WHERE status='queued'AND cancel_requested=false AND(%s::text IS NULL OR id=%s)ORDER BY created_at,id LIMIT 1 FOR UPDATE SKIP LOCKED",(collection_id,collection_id)).fetchone()
  if row is None:return None
  try:
   required=len(row['config']['inputs']['slots'])*(row['config']['pair_budget']['max_execution_seconds']+60)+120
   require(now()+timedelta(seconds=required)<=shared.instant(row['config']['execution_expires_at']),'INSUFFICIENT_REMAINING_GRANT')
   row=conn.execute('UPDATE '+TABLE+" SET status='running',worker_id=%s,lease_token=%s,lease_until=clock_timestamp()+interval '120 seconds',started_at=clock_timestamp()WHERE id=%s RETURNING *",(worker_id,uid('qualification_lease'),row['id'])).fetchone()
   current(conn,row)
  except Exception as error:
   code=str(error)if isinstance(error,ValueError)and str(error).startswith('BOOTSTRAP_')else'BOOTSTRAP_QUALIFICATION_PREFLIGHT_'+type(error).__name__
   _terminal(conn,row,'incomplete',{'schema_version':SCHEMA+'-incomplete','reason_code':code[:160],'native_started':False,'qualified_metric_issued':False})
   return None
  return row


def heartbeat(row):
 with transaction()as conn:
  current(conn,row);conn.execute('UPDATE '+TABLE+" SET lease_until=clock_timestamp()+interval '120 seconds'WHERE id=%s",(row['id'],))


def child_delegation(conn,parent,stepup_expiry):
 try:
  require(parent.get('operation')=='production_evaluation'and parent['config'].get('operation')=='production_evaluation','TYPED_PARENT_OPERATION')
  require({'engineering_comparison','engineering_critical','engineering_qualification'}&set(parent['config'])=={'engineering_qualification'}
   and not({'campaign_pair','campaign_safety'}&set(parent['config'])),'EXCLUSIVE_PARENT_SCOPE')
  marker=parent['config']['engineering_qualification'];row=conn.execute('SELECT * FROM '+TABLE+' WHERE id=%s',(marker['collection_id'],)).fetchone()
  require(row and marker=={'collection_id':row['id'],'profile_sha256':row['profile_sha256'],'config_sha256':row['config_sha256']},'PARENT_GRANT')
  current(conn,row);_,attested=_load(row);auth=parent['config']['authorization']
  require(set(auth)=={'admitted_at','admitted_stepup_expires_at','execution_expires_at'}and parent['session_hash']==row['session_hash']
   and auth['admitted_stepup_expires_at']==stepup_expiry.isoformat()==attested['stepup_expires_at'],'ORIGINAL_STEPUP_PROVENANCE')
  admitted=shared.instant(auth['admitted_at']);deadline=shared.instant(auth['execution_expires_at'])
  require(shared.instant(row['config']['admitted_at'])<=admitted<=now()<deadline<=shared.instant(row['config']['execution_expires_at'])
   and 0<(deadline-admitted).total_seconds()<=row['config']['pair_budget']['max_execution_seconds'],'BOUNDED_PARENT_DELEGATION')
  authority(conn,parent,lock=False)
  return True
 except (ValueError,TypeError,KeyError,AttributeError):return False


def authority(conn,parent,*,lock=True):
 require(parent.get('operation')=='production_evaluation'and parent['config'].get('operation')=='production_evaluation'
  and {'engineering_comparison','engineering_critical','engineering_qualification'}&set(parent['config'])=={'engineering_qualification'}
  and not({'campaign_pair','campaign_safety'}&set(parent['config'])),'EXCLUSIVE_PARENT_SCOPE')
 marker=parent['config'].get('engineering_qualification');require(type(marker)is dict and set(marker)=={'collection_id','profile_sha256','config_sha256'},'PARENT_MARKER')
 row=conn.execute('SELECT * FROM '+TABLE+' WHERE id=%s',(marker['collection_id'],)).fetchone();require(row,'PARENT_COLLECTION')
 current(conn,row,lock=lock)
 return _parent_binding(conn,parent,row)


def _parent_binding(conn,parent,row):
 require(digest(parent['config'])==parent['config_sha256'],'ORIGINAL_PARENT_CONFIG')
 marker=parent['config']['engineering_qualification']
 require(marker=={'collection_id':row['id'],'profile_sha256':row['profile_sha256'],'config_sha256':row['config_sha256']}
  and parent['workspace_id']==row['workspace_id']and parent['operator_id']==row['operator_id']and parent['owner_id']==row['owner_id']and parent['session_hash']==row['session_hash'],'PARENT_SCOPE')
 phase=conn.execute('SELECT * FROM '+PAIRS+' WHERE collection_id=%s AND experiment_id=%s',(row['id'],parent['id'])).fetchone();pair=parent['config']['production']
 require(phase and phase['status']in{'queued','completed'}and digest(pair)==phase['pair_sha256']and digest(phase['intent'])==phase['intent_sha256'],'ORIGINAL_PAIR')
 slot=phase['intent']['slot'];scope=pair.get('campaign_scope')
 require(phase['intent']['schema_version']==SCHEMA+'-pair-intent'and phase['intent']['collection_id']==row['id']
  and phase['intent']['config_sha256']==row['config_sha256']and sum(slot==s for s in row['config']['inputs']['slots'])==1
  and phase['slot']==slot['sample_id']+':'+str(slot['seed'])and pair['settings_digest']==slot['settings_sha256']
  and type(scope)is dict and scope['run_id']==scope['attempt_id']==row['id']and scope['matrix_digest']==row['config_sha256']
  and scope['sample_id']==slot['sample_id']and scope['seed']==slot['seed'],'ORIGINAL_FROZEN_NATIVE_SLOT')
 source=row['config']['inputs']['source_pair'];variants=native_variants(row['profile'])
 from .model_lab_production_jobs import expected_variants
 require(tuple(expected_variants(pair))==variants and set(pair['command_digests'])==set(variants)
  and (pair.get('baseline_authorization_handle_only')is True if variants==('baseline',)else'baseline_authorization_handle_only'not in pair),'EXACT_NATIVE_CONTROL')
 require(all(pair[k]==source[k]for k in ['adapter_sha256','approval_digest','source_adapter_campaign_id','source_adapter_dataset_digest','runtime'])
  and pair['prompt_digest']==phase['intent']['slot']['prompt_sha256']and pair['parameters']['seed']==phase['intent']['slot']['seed'],'EXISTING_ADAPTER_AND_SLOT')
 from . import model_lab_production as serving
 serving._binding(conn,parent,pair)
 enrolled=conn.execute('SELECT case_id,experiment_config_sha256 FROM model_lab_metric_enrollments WHERE preregistration_id=%s AND experiment_id=%s',(row['preregistration_id'],parent['id'])).fetchall()
 require(sorted(v['case_id']for v in enrolled)==phase['intent']['slot']['case_ids']and all(v['experiment_config_sha256']==parent['config_sha256']for v in enrolled),'PREWORK_REAL_PARENT_ENROLLMENT')
 return parent


def canonical_qualification_scope(conn,parent):
 """Read-only original067 grant/slot/source proof for its actual variants."""
 require(parent.get('operation')=='production_evaluation'and parent['config'].get('operation')=='production_evaluation'
  and {'engineering_comparison','engineering_critical','engineering_qualification'}&set(parent['config'])=={'engineering_qualification'}
  and not({'campaign_pair','campaign_safety'}&set(parent['config'])),'BASELINE_CONTROL_SCOPE')
 marker=parent['config']['engineering_qualification']
 row=conn.execute('SELECT * FROM '+TABLE+' WHERE id=%s',(marker['collection_id'],)).fetchone()
 require(row and row['profile']['schema_version']in{SCHEMA+'-profile',BASELINE_PROFILE_SCHEMA},'EXPLICIT_QUALIFICATION_GRANT')
 variants=native_variants(row['profile'])
 current(conn,row,allow_terminal=True)
 _parent_binding(conn,parent,row)
 phase=conn.execute('SELECT * FROM '+PAIRS+' WHERE collection_id=%s AND experiment_id=%s',(row['id'],parent['id'])).fetchone()
 require(parent['status']=='completed'and phase['status']=='completed','COMPLETED_BASELINE_CONTROL')
 saved=crypto.open_json(phase['receipt'],context='qualification-enrollment-pair:'+phase['id'])
 require(digest(saved)==phase['receipt_sha256']and saved['parent']['id']==parent['id']
  and saved['parent']['config_sha256']==parent['config_sha256']and len(saved['children'])==len(variants)
  and {v['variant']for v in saved['children']}==set(variants),'ORIGINAL_QUALIFICATION_RECEIPT')
 return {'evaluation_split':'validation','official_evaluation_manifest_digest':row['config']['inputs']['validation_manifest_digest'],
  'preregistration_id':row['preregistration_id'],'engineering_collection_id':row['id'],'engineering_phase_id':phase['id'],
  'native_control':'baseline-only'if variants==('baseline',)else'adapter-pair','optimizer_executed':False,'original_receipt_sha256':phase['receipt_sha256']}


def canonical_control_scope(conn,parent):
 """Only the explicit new baseline profile can supply a baseline-only shape."""
 proven=canonical_qualification_scope(conn,parent)
 require(proven['native_control']=='baseline-only','EXPLICIT_BASELINE_GRANT')
 return proven


def start_pair(row,slot):
 require(sum(slot==v for v in row['config']['inputs']['slots'])==1,'EXACT_SLOT')
 with transaction()as conn:
  writer(conn)
  stored=current(conn,row,lock=True)
  require(not conn.execute('SELECT 1 FROM '+PAIRS+" WHERE collection_id=%s AND status IN('started','queued')",(row['id'],)).fetchone(),'ONE_ACTIVE_PARENT')
  name=slot['sample_id']+':'+str(slot['seed'])
  require(not conn.execute('SELECT 1 FROM '+PAIRS+' WHERE collection_id=%s AND slot=%s',(row['id'],name)).fetchone(),'ORIGINAL_PAIR_STATUS_ONLY')
  amount=4*row['config']['pair_budget']['max_storage_bytes']+2*1024**2
  require(stored['reserved_storage']+amount<=row['config']['limits']['max_storage_bytes'],'STORAGE_CAP')
  ident=uid('qualification_pair');intent={'schema_version':SCHEMA+'-pair-intent','collection_id':row['id'],'config_sha256':row['config_sha256'],'slot':slot,'reserved_storage_bytes':amount}
  phase=conn.execute('INSERT INTO '+PAIRS+'(id,collection_id,slot,intent,intent_sha256)VALUES(%s,%s,%s,%s,%s)RETURNING *',(ident,row['id'],name,jsonb(intent),digest(intent))).fetchone()
  conn.execute('UPDATE '+TABLE+' SET reserved_storage=reserved_storage+%s WHERE id=%s',(amount,row['id']))
  return phase


def create_parent(row,phase,guard):
 """Real command factory outside locks, atomic real parent/slot enrollment."""
 from services.model_lab import production,campaign_native
 from services.workers.media.native import private_ltx_client
 from . import model_lab_production as serving,model_lab_grounded_qualification as q
 guard();p,_=_load(row);slot=phase['intent']['slot'];source=row['config']['inputs']['source_pair'];runtime=row['config']['inputs']['runtime']
 require(sum(slot==s for s in row['config']['inputs']['slots'])==1,'EXACT_SLOT')
 with transaction()as conn:
  conn.execute('SET TRANSACTION READ ONLY')
  original=conn.execute('SELECT * FROM '+PAIRS+' WHERE id=%s AND collection_id=%s',(phase['id'],row['id'])).fetchone()
  require(original and original['status']=='started'and original['experiment_id']is None and original['intent']==phase['intent']
   and digest(original['intent'])==original['intent_sha256']==phase['intent_sha256']
   and original['slot']==slot['sample_id']+':'+str(slot['seed'])
   and original['intent']['reserved_storage_bytes']==4*p['pair_budget']['max_storage_bytes']+2*1024**2,'ORIGINAL_RESERVED_PHASE_REQUIRED')
 host=campaign_native.load_profile(p['host_profile']['path']);require(host['raw_sha256']==p['host_profile']['sha256'],'HOST_PROFILE_CHANGED')
 _,private,_=private_ltx_client._configuration();profile={**private['story_profile'],'model_path':host['value']['weights'],
  'private_physical_device':0,'private_gpu_uuid':runtime['gpu_uuid']}
 if os.getenv('TULSHE_LTX_SOURCE_ROOT'):profile['source_path']=os.environ['TULSHE_LTX_SOURCE_ROOT']
 pair_id='qualification_pair_'+digest({'collection':row['id'],'slot':phase['slot']})[:32]
 transport={'schema_version':'ltx-scientific-pair-scope-v1','run_id':row['id'],'attempt_id':row['id'],'campaign_pair_id':pair_id,
  'comparison_id':'metric-qualification','sample_id':slot['sample_id'],'seed':slot['seed'],'matrix_digest':row['config_sha256'],'control_kind':'base-only'if native_variants(p)==('baseline',)else'adapter-pair'}
 parameters={'duration_seconds':5,'resolution':'480p','aspect_ratio':'16:9','seed':slot['seed']}
 doc,doc_sha,license_sha=serving._document()
 prepared=production.build_pair(doc['adapter_store'],source['adapter_sha256'],workspace_id=row['workspace_id'],campaign_id=row['campaign_id'],
  profile=profile,prompt=slot['prompt'],parameters=parameters,output_root=production._scope(doc['adapter_store'],row['workspace_id'],row['campaign_id']),
  command_schema_version=2,approved_pair_id=pair_id,head_epoch=row['head_epoch'],campaign_dataset_digest=p['scope']['dataset_digest'],
  source_adapter_campaign_id=source['source_adapter_campaign_id'],campaign_scope=transport)
 require(prepared['settings_digest']==slot['settings_sha256']and set(prepared['command_digests'])==set(native_variants(p)),'FROZEN_NATIVE_SETTINGS')
 pair={**deepcopy(source),'approved_pair_id':pair_id,'label':'Staged metric qualification '+slot['sample_id'],
  'pair_digest':prepared['digest'],'prompt':slot['prompt'],'prompt_digest':slot['prompt_sha256'],'reference_asset_id':None,'reference_digest':None,
  'parameters':parameters,'settings':prepared['settings'],'settings_digest':prepared['settings_digest'],'command_schema_version':2,
  'command_digests':prepared['command_digests'],'budgets':{k:v for k,v in p['pair_budget'].items()if k!='retention_days'},
  'runtime':runtime,'base':lab.base_pins(),'agent_capability_id':'text-qwen35-9b','campaign_scope':transport,
  'quality_qualified':False,'release_qualified':False,
  'evaluation_sample':{'source_manifest_digest':row['config']['inputs']['validation_manifest_digest'],'sample_id':slot['sample_id'],
   'group_id':slot['sample_id'].split('-')[0],'caption_style':'structured','conditioning':'text','seed':slot['seed']}}
 if native_variants(p)==('baseline',):pair['baseline_authorization_handle_only']=True
 else:pair.pop('baseline_authorization_handle_only',None)
 for key in ['agent_scope','agent_manifest_digest','budget_calibration_scope_digest']:pair.pop(key,None)
 guard()
 with transaction()as conn:
  current(conn,row,lock=True)
  writer(conn)
  original=conn.execute('SELECT * FROM '+PAIRS+' WHERE id=%s AND collection_id=%s FOR UPDATE',(phase['id'],row['id'])).fetchone()
  require(original and original['status']=='started'and original['experiment_id']is None and original['intent']==phase['intent']and digest(original['intent'])==original['intent_sha256'],'ORIGINAL_PAIR_STATUS_ONLY')
  workspace=conn.execute('SELECT * FROM workspaces WHERE id=%s',(row['workspace_id'],)).fetchone();serving._check_affordability(conn,workspace,{'user_id':row['operator_id']},pair)
  ident=uid('lab');admitted=now();deadline=min(admitted+timedelta(seconds=p['pair_budget']['max_execution_seconds']),shared.instant(row['config']['execution_expires_at']))
  require((deadline-admitted).total_seconds()>=p['pair_budget']['max_execution_seconds']-1,'PARENT_GRANT_TOO_SHORT')
  roles=row['config']['inputs']['agent_manifest'];marker={'collection_id':row['id'],'profile_sha256':row['profile_sha256'],'config_sha256':row['config_sha256']}
  request={'request_id':pair_id,'approved_pair_id':pair_id,'expected_head_epoch':row['head_epoch']}
  cfg={'schema_version':'ltx-model-lab-production-evaluation-v1','operation':'production_evaluation','engineering_qualification':marker,
   'project_id':'qualification_'+digest({'workspace':row['workspace_id'],'operator':row['operator_id']})[:24],
   'parameters':{**pair['budgets'],'mode':'production_evaluation','sample_count':1},'production':pair,
   'production_authority_sha256':doc_sha,'license_attestation_digest':license_sha,'baseline_version_id':lab.BASE_VERSION,'base':lab.base_pins(),'runtime':runtime,
   'agents':{'scope':SCOPE,'manifest':roles,'digest':digest(roles)},'agent_capability_id':'text-qwen35-9b','dataset':{'id':'kubric5d-tiny-v1','digest':p['scope']['dataset_digest']},
   'evaluation':{'samples':[{'id':slot['sample_id'],'source_sample_id':slot['sample_id'],'seed':slot['seed'],'prompt_digest':slot['prompt_sha256']}],
    'settings':pair['settings'],'settings_digest':pair['settings_digest'],'cohort_digest':row['config']['inputs']['grid_sha256']},
   'request':{**request,'request_body_digest':digest(request)},'retention_days':p['pair_budget']['retention_days'],
   'policy':{'purpose':'noncommercial_engineering_calibration','production_eligible':False,'agent_call_limit':9,'max_agent_output_tokens':512,
    'feedback_round_limit':0,'max_wall_seconds':p['pair_budget']['max_execution_seconds'],'devices':[0],'full_state_resume_supported':False,'quality_qualified':False,'release_qualified':False},
   'authorization':{'admitted_at':admitted.isoformat(),'admitted_stepup_expires_at':_load(row)[1]['stepup_expires_at'],'execution_expires_at':deadline.isoformat()}}
  conn.execute('INSERT INTO projects(id,workspace_id,name)VALUES(%s,%s,%s)ON CONFLICT DO NOTHING',(cfg['project_id'],row['workspace_id'],'Staged metric qualification engineering'))
  parent=conn.execute("INSERT INTO model_lab_experiments(id,workspace_id,owner_id,operator_id,session_hash,request_id,idempotency_key,request_hash,config,config_sha256,operation)VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,'production_evaluation')RETURNING *",
   (ident,row['workspace_id'],row['owner_id'],row['operator_id'],row['session_hash'],pair_id,pair_id,digest(request),jsonb(cfg),digest(cfg))).fetchone()
  conn.execute('INSERT INTO model_lab_production_evaluations(experiment_id,workspace_id,campaign_id,head_epoch,approved_pair_id,pair_digest,request_body_digest,authority_sha256,source_adapter_campaign_id)VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s)',
   (ident,row['workspace_id'],row['campaign_id'],row['head_epoch'],pair_id,pair['pair_digest'],digest(request),doc_sha,source['source_adapter_campaign_id']))
  for role in lab.ROLES:conn.execute('INSERT INTO model_lab_tasks(experiment_id,role)VALUES(%s,%s)',(ident,role['id']))
  campaign=shared.current_operator(conn,p['scope'])
  bindings=[{'case_id':case_id,'experiment_id':ident,'experiment_config_sha256':parent['config_sha256']}for case_id in slot['case_ids']]
  q.bind_parents(conn,campaign,row['preregistration_id'],bindings)
  conn.execute('UPDATE '+PAIRS+" SET status='queued',experiment_id=%s,pair_sha256=%s WHERE id=%s",(ident,digest(pair),phase['id']))
  return parent


def wait_parent(row,parent,guard,*,sleep=time.sleep):
 from . import model_lab_production as serving,model_lab_production_jobs as media
 cleanup_deadline=None
 while True:
  guard()
  with transaction()as conn:
   stored=conn.execute('SELECT * FROM model_lab_experiments WHERE id=%s',(parent['id'],)).fetchone()
   require(stored and stored['config_sha256']==parent['config_sha256'],'ORIGINAL_PARENT_CHANGED')
   require(stored['status']not in{'failed','blocked','cancelled','cancel_requested'},'GENUINE_PARENT_FAILURE_OR_VETO')
   if stored['status']=='completed':
    if cleanup_deadline is None:cleanup_deadline=time.monotonic()+60
    canonical=serving.canonical_parent_receipt(conn,stored['id'],row['workspace_id'])
    require(canonical['all_agent_jobs_completed']is True,'NINE_GENUINE_AGENT_JOBS')
    agent_ids=canonical['canonical_agent_job_ids']
    children=conn.execute("SELECT id FROM jobs WHERE workspace_id=%s AND payload->>'internal_purpose'='model_lab_production'AND payload->'model_lab_production_context'->>'experiment_id'=%s ORDER BY id",(row['workspace_id'],parent['id'])).fetchall()
    expected=media.expected_variants(stored['config']['production'])
    require(tuple(expected)==native_variants(row['profile'])and len(children)==len(expected)and len(set(agent_ids))==9,'EXACT_ORIGINAL_JOB_SET')
    pending=False;proof=[]
    for ident in [*agent_ids,*(c['id']for c in children)]:
     job=conn.execute('SELECT * FROM jobs WHERE id=%s',(ident,)).fetchone()
     require(job and job['state']=='completed'and not job['cancel_requested']and job['charge_state']=='settled'
      and job['charged_credits']+job['released_credits']==job['max_credits'],'ORIGINAL_SETTLED_JOB')
     leases=conn.execute('SELECT * FROM execution_leases WHERE job_id=%s',(ident,)).fetchall()
     require(len(leases)==1 and leases[0]['claim_ordinal']==1 and not leases[0]['clock_anomaly'],'ORIGINAL_SINGLE_CLAIM')
     if leases[0]['closed_at']is not None:require(leases[0]['close_reason']=='completed','ORIGINAL_WORKER_FAILED')
     outbox=conn.execute('SELECT * FROM outbox WHERE job_id=%s',(ident,)).fetchone()
     capacity=conn.execute('SELECT * FROM job_capacity WHERE job_id=%s',(ident,)).fetchone()
     pending=pending or not(leases[0]['closed_at']is not None and outbox and outbox['done']and outbox['lease_token']is None and capacity and capacity['released_at']is not None)
     if ident in {c['id']for c in children}:
      purge=conn.execute('SELECT * FROM runtime_purges WHERE job_id=%s',(ident,)).fetchone()
      pending=pending or not(purge and purge['state']=='done'and purge['last_error_class']is None and purge['updated_at']>=job['updated_at'])
      proof.append({k:v for k,v in media.canonical_child_receipt(conn,ident,row['workspace_id']).items()if k!='native_worker_lease'})
    require({v['variant']for v in proof}==set(expected),'EXACT_ORIGINAL_NATIVE_VARIANTS')
    if not pending:return {'parent':canonical,'children':proof,'qualified_metric_issued':False,'quality_qualified':False,'release_qualified':False}
    require(time.monotonic()<cleanup_deadline,'ORIGINAL_CLEANUP_ACK_TIMEOUT')
  sleep(.5)


def finish_pair(row,phase,receipt):
 with transaction()as conn:
  writer(conn)
  current(conn,row)
  changed=conn.execute('UPDATE '+PAIRS+" SET status='completed',receipt=%s,receipt_sha256=%s,finished_at=clock_timestamp()WHERE id=%s AND collection_id=%s AND status='queued'AND intent_sha256=%s RETURNING id",
   (jsonb(crypto.seal_json(receipt,context='qualification-enrollment-pair:'+phase['id'])),digest(receipt),phase['id'],row['id'],phase['intent_sha256'])).fetchone()
  require(changed,'ORIGINAL_PAIR_STATUS_ONLY')


def _terminal(conn,row,status,receipt):
 writer(conn)
 changed=conn.execute('UPDATE '+TABLE+' SET status=%s,receipt=%s,receipt_sha256=%s,finished_at=clock_timestamp()WHERE id=%s AND status IN(\'queued\',\'running\')AND(%s::text<>\'completed\'OR(worker_id=%s AND lease_token=%s AND lease_until>clock_timestamp()AND(config->>\'execution_expires_at\')::timestamptz>clock_timestamp()))RETURNING id',
  (status,jsonb(crypto.seal_json(receipt,context='qualification-enrollment-result:'+row['id'])),digest(receipt),row['id'],status,row.get('worker_id'),row.get('lease_token'))).fetchone()
 require(changed,'ORIGINAL_RESULT_STATUS_ONLY')


def complete(row):
 with transaction()as conn:
  current(conn,row,lock=True)
  phases=conn.execute('SELECT * FROM '+PAIRS+' WHERE collection_id=%s ORDER BY slot',(row['id'],)).fetchall()
  slots=row['config']['inputs']['slots'];native_count=0;agent_count=0;expected=sorted((s['sample_id'],s['seed'],s['prompt_sha256'],s['case_ids'])for s in slots);actual=[];receipts=[]
  require(len(phases)==len(slots)and all(p['status']=='completed'for p in phases),'COMPLETE_FROZEN_COHORT_REQUIRED')
  for phase in phases:
   slot=phase['intent']['slot'];actual.append((slot['sample_id'],slot['seed'],slot['prompt_sha256'],slot['case_ids']))
   require(digest(phase['intent'])==phase['intent_sha256'],'ORIGINAL_PAIR_INTENT')
   saved=crypto.open_json(phase['receipt'],context='qualification-enrollment-pair:'+phase['id'])
   require(digest(saved)==phase['receipt_sha256'],'ORIGINAL_PAIR_RECEIPT')
   parent=conn.execute('SELECT * FROM model_lab_experiments WHERE id=%s',(phase['experiment_id'],)).fetchone();authority(conn,parent,lock=False)
   require(parent['status']=='completed'and saved['parent']['id']==parent['id']and saved['parent']['config_sha256']==parent['config_sha256'],'ORIGINAL_COMPLETED_PARENT')
   variants=native_variants(row['profile'])
   require(len(saved['children'])==len(variants)and {v['variant']for v in saved['children']}==set(variants)
    and saved['parent']['all_agent_jobs_completed']is True and len(set(saved['parent']['canonical_agent_job_ids']))==9,'OBSERVED_ORIGINAL_JOB_COUNTS')
   native_count+=len(saved['children']);agent_count+=len(set(saved['parent']['canonical_agent_job_ids']))
   receipts.append({'sample_id':slot['sample_id'],'seed':slot['seed'],'parent_id':parent['id'],'receipt_sha256':phase['receipt_sha256']})
  require(sorted(actual)==expected,'EXACT_FROZEN_COHORT_BIJECTION')
  result={'schema_version':SCHEMA+'-result','preregistration_id':row['preregistration_id'],'completed_pairs':len(phases),
   'completed_native_requests':native_count,'completed_agent_calls':agent_count,'original_parent_receipts_sha256':digest(receipts),
   'qualified_metric_issued':False,'scientific_training_admitted':False,'quality_qualified':False,'release_qualified':False,
   'next_required':'Original decode/annotation acquisition, independent reference humans and issuer applicability evaluation.'}
  _terminal(conn,row,'completed',result);return result


def incomplete(row,reason_code):
 receipt={'schema_version':SCHEMA+'-incomplete','reason_code':str(reason_code)[:160],'qualified_metric_issued':False,'quality_qualified':False,'release_qualified':False}
 with transaction()as conn:
  stored=conn.execute('SELECT * FROM '+TABLE+' WHERE id=%s AND worker_id=%s AND lease_token=%s',(row['id'],row['worker_id'],row['lease_token'])).fetchone()
  require(stored and stored['status']=='running','ORIGINAL_RESULT_STATUS_ONLY')
  _terminal(conn,stored,'uncertain',receipt)
  parents=conn.execute('SELECT experiment_id FROM '+PAIRS+' WHERE collection_id=%s AND experiment_id IS NOT NULL',(row['id'],)).fetchall()
  for value in parents:
   conn.execute("UPDATE model_lab_experiments SET cancel_requested=true,status=CASE WHEN status IN('queued','running')THEN'cancel_requested'ELSE status END WHERE id=%s AND status NOT IN('completed','failed','blocked','cancelled')",(value['experiment_id'],))
   lab.cancel_child_jobs(conn,value['experiment_id'])


def catalog():
 filename=os.getenv(CATALOG_ENV)
 if not filename:return {'schema_version':SCHEMA+'-catalog','profiles':[]}
 value,_=core._private_record(filename)
 require(type(value)is dict and set(value)=={'schema_version','profiles'}and value['schema_version']==SCHEMA+'-catalog'
  and type(value['profiles'])is list and len(value['profiles'])<=32,'CATALOG')
 for entry in value['profiles']:require(type(entry)is dict and set(entry)=={'id','path','sha256'}and core.ID.fullmatch(str(entry['id']))and core.definitions.SHA.fullmatch(str(entry['sha256'])),'CATALOG_ENTRY')
 require(len({p['id']for p in value['profiles']})==len(value['profiles']),'CATALOG_DUPLICATE')
 return value


def catalog_status(conn,workspace_id,operator_id):
 profiles=[]
 for entry in catalog()['profiles']:
  try:
   p=shared.private_profile(entry['path'],entry['sha256']);validate_profile(p)
   if p['scope']['workspace_id']!=workspace_id or p['scope']['operator_id']!=operator_id:continue
   shared.current_operator(conn,p['scope'])
   profiles.append({'id':entry['id'],'campaign_id':p['scope']['campaign_id'],'head_epoch':p['scope']['head_epoch'],
    'planned_pairs':len(p['prompts']),'max_active_parents':1,'limits':deepcopy(p['limits']),
    'preflight_only':True,'profile_is_not_admission':True,'qualified_metric_issued':False})
  except (ValueError,OSError,KeyError,TypeError):continue
 return {'schema_version':SCHEMA+'-catalog','profiles':profiles,'qualified_metric_issued':False,'scientific_training_admitted':False,'quality_qualified':False,'release_qualified':False}


def admit_catalog(conn,user,workspace,body):
 require(type(body)is dict and set(body)=={'request_id','profile_id','expected_head_epoch'},'OPAQUE_ADMISSION')
 entries=[v for v in catalog()['profiles']if v['id']==body['profile_id']];require(len(entries)==1,'PROFILE_UNAVAILABLE')
 entry=entries[0];p=shared.private_profile(entry['path'],entry['sha256'])
 require(p['scope']['workspace_id']==workspace['id']and p['scope']['operator_id']==user['user_id'],'CATALOG_OPERATOR')
 return admit_from_profile(entry['path'],entry['sha256'],session_hash=user['token_hash'],request_id=body['request_id'],expected_head_epoch=body['expected_head_epoch'])


def status(conn,workspace_id,operator_id,*,collection_id=None,request_id=None):
 require((collection_id is None)!=(request_id is None),'STATUS_ID')
 row=conn.execute('SELECT * FROM '+TABLE+' WHERE workspace_id=%s AND operator_id=%s AND '+('id=%s'if collection_id else'request_id=%s'),(workspace_id,operator_id,collection_id or request_id)).fetchone();require(row,'NOT_FOUND')
 result=public(row)
 if row['receipt']is not None:
  saved=crypto.open_json(row['receipt'],context='qualification-enrollment-result:'+row['id']);require(digest(saved)==row['receipt_sha256'],'RESULT_CHANGED')
  result['completed_pairs']=saved.get('completed_pairs');result['reason_code']=saved.get('reason_code')
 return result


def cancel(conn,workspace_id,operator_id,collection_id):
 row=conn.execute('SELECT * FROM '+TABLE+' WHERE id=%s AND workspace_id=%s AND operator_id=%s FOR UPDATE',(collection_id,workspace_id,operator_id)).fetchone();require(row,'NOT_FOUND')
 if row['status']=='queued':
  conn.execute('UPDATE '+TABLE+' SET cancel_requested=true WHERE id=%s',(row['id'],))
  _terminal(conn,row,'cancelled',{'schema_version':SCHEMA+'-cancelled','native_started':False,'qualified_metric_issued':False})
  row=conn.execute('SELECT * FROM '+TABLE+' WHERE id=%s',(row['id'],)).fetchone()
 elif row['status']=='running':row=conn.execute('UPDATE '+TABLE+' SET cancel_requested=true WHERE id=%s RETURNING *',(row['id'],)).fetchone()
 return public(row)
