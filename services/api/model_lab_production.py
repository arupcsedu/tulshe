"""Explicit, server-approved paired private serving qualification.

HTTP accepts three bounded identifiers. Operator files and adapter paths stay
private. This operation runs no optimizer, qualifies no quality metric and
cannot close the dataset curriculum or authorize release.
"""
from copy import deepcopy
from datetime import timedelta
import hashlib
import os
from pathlib import Path
import re

from fastapi import HTTPException
from . import config, model_lab as lab, model_lab_curriculum as curriculum
from .db import audit,digest,jsonb,now,uid
from .errors import fail

SCHEMA='ltx-model-lab-production-authority-v1'
OPERATION='production_evaluation'
PAIR_FIELDS={'id','label','workspace_id','campaign_id','head_epoch','dataset_digest',
 'source_adapter_campaign_id','source_adapter_dataset_digest','adapter_sha256','approval_digest','pair_digest','prompt','prompt_digest',
 'reference_asset_id','reference_digest','parameters','settings','settings_digest','budgets','command_schema_version','command_digests'}
RUNTIME_FIELDS={'runtime_image_digest','executor_digest','source_digest'}
PRIVATE_AGENT_SCOPE='private-serving-v1'
PRIVATE_PREVIEW_AGENT_SCOPE='private-preview-v1'
PRIVATE_AGENT_FIELDS={'agent_scope','agent_manifest_digest'}


def agent_configuration(pair):
 """Only a fresh server-approved ordinary private pair can select this scope."""
 scoped=bool(PRIVATE_AGENT_FIELDS&set(pair))
 if scoped:
  if(not PRIVATE_AGENT_FIELDS<=set(pair)or pair['agent_scope']not in{PRIVATE_AGENT_SCOPE,PRIVATE_PREVIEW_AGENT_SCOPE}
   or {'evaluation_sample','campaign_scope','campaign_pair','campaign_safety'}&set(pair)
   or not lab.SHA.fullmatch(str(pair['agent_manifest_digest']))):raise ValueError('PRODUCTION_PRIVATE_AGENT_SCOPE')
  if pair['agent_scope']==PRIVATE_PREVIEW_AGENT_SCOPE and 'preview_scope'not in pair:raise ValueError('PRODUCTION_PRIVATE_PREVIEW_SCOPE')
  roles=lab.role_manifest(required=True,scope=pair['agent_scope'])
  if digest(roles)!=pair['agent_manifest_digest']:raise ValueError('PRODUCTION_PRIVATE_AGENT_MANIFEST_CHANGED')
  return {'scope':pair['agent_scope'],'manifest':roles,'digest':digest(roles)}
 roles=lab.role_manifest(required=True)
 return {'manifest':roles,'digest':digest(roles)}


def runtime_device(runtime):
 if type(runtime)is not dict or set(runtime)not in (RUNTIME_FIELDS,RUNTIME_FIELDS|{'physical_device','gpu_uuid'}):raise ValueError('PRODUCTION_RUNTIME_DEVICE')
 device=runtime.get('physical_device',4)
 if type(device)is not int or device not in{0,4}:raise ValueError('PRODUCTION_RUNTIME_DEVICE')
 if 'physical_device'in runtime and not re.fullmatch(r'GPU-[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}',str(runtime['gpu_uuid'])):raise ValueError('PRODUCTION_RUNTIME_UUID')
 return device


def canonical_parameters(pair):
 from services.workers.media.native import story_video_spec
 return story_video_spec.settings('video-ltx25',pair['prompt'],pair['parameters'])


def source_digest():
 root=Path(__file__).resolve().parents[2]
 names=['services/api/model_lab.py','services/api/model_lab_artifacts.py','services/api/model_lab_api.py','services/api/model_lab_production.py','services/api/model_lab_production_jobs.py',
  'services/api/model_lab_curriculum.py','services/api/model_lab_revisions.py','services/api/jobs.py','services/api/worker.py','services/api/assets.py','services/api/runtime_cleanup.py',
  'services/model_lab/orchestrator.py','services/model_lab/production_orchestrator.py','services/model_lab/worker.py',
  'services/model_lab/agent_jobs.py','services/model_lab/roles.py','services/model_lab/production.py',
  'services/api/model_lab_phase_timing.py','services/api/execution_accounting.py','services/api/crypto.py','services/api/safety.py']
 names += ['agents/model_lab_private_serving_v1/'+role+'/SKILL.md'for role in sorted(lab.ROLE_IDS)]
 names += ['services/api/model_lab_coordinator_timing.py','services/api/migrations/062_coordinator_clocks.sql']
 names += ['services/api/model_lab_critical_bootstrap.py','services/model_lab/critical_bootstrap.py',
  'services/api/migrations/065_critical_engineering_bootstrap.sql','services/api/model_lab_bootstrap_authority.py']
 names += ['services/api/model_lab_comparison_bootstrap.py','services/model_lab/comparison_bootstrap.py',
  'services/api/migrations/064_comparison_engineering_bootstrap.sql']
 names += ['services/api/model_lab_qualification_enrollment.py','services/model_lab/qualification_enrollment.py','services/api/migrations/067_qualification_native_enrollment.sql']
 names += ['services/api/model_lab_policy_control.py','services/api/model_lab_grounded_qualification.py',
  'services/api/model_lab_perceived_qualification.py','services/api/model_lab_perceived_reviews.py','services/api/model_lab_endpoint_protocol.py']
 names += ['services/api/model_lab_perceived_plans.py','services/model_lab/campaign_pairs.py']
 names += ['agents/model_lab_engineering_calibration_v1/'+role+'/SKILL.md'for role in sorted(lab.ROLE_IDS)]
 names += ['services/api/model_lab_private_video_preview.py','services/api/migrations/068_private_video_previews.sql']
 names += ['agents/model_lab_private_preview_v1/'+role+'/SKILL.md'for role in sorted(lab.ROLE_IDS)]
 names += ['services/model_lab/preview_decisions.py']
 return digest({name:hashlib.sha256((root/name).read_bytes()).hexdigest()for name in names})


def native_readiness():
 from services.workers.media.native import private_ltx_client
 return private_ltx_client.readiness()


def _document():
 supplied=os.environ.get('TULSHE_MODEL_LAB_PRODUCTION_CONFIG')
 if not supplied:raise ValueError('PRODUCTION_AUTHORITY_UNAVAILABLE')
 value,checksum=curriculum._private_record(supplied)
 if (set(value)not in ({'schema_version','enabled','adapter_store','license_attestation','runtime','approved_pairs','authority_source_digest'},{'schema_version','enabled','adapter_store','license_attestation','runtime','approved_pairs','authority_source_digest','agent_capability_id'})
  or value['schema_version']!=SCHEMA or value['enabled']is not True or value['authority_source_digest']!=source_digest()
  or type(value['adapter_store'])is not str or not Path(value['adapter_store']).is_absolute()
  or type(value['runtime'])is not dict or set(value['runtime'])not in (RUNTIME_FIELDS,RUNTIME_FIELDS|{'physical_device','gpu_uuid'})
  or type(value['approved_pairs'])is not list or not 1<=len(value['approved_pairs'])<=16):raise ValueError('PRODUCTION_AUTHORITY_INVALID')
 if value.get('agent_capability_id','text-qwen38-27b-64k-bf16')not in{'text-qwen38-27b-64k-bf16','text-qwen35-9b'}:raise ValueError('PRODUCTION_AGENT_CAPABILITY')
 native=native_readiness();runtime=value['runtime']
 device=runtime_device(runtime)
 if (type(native)is not dict or native.get('available')is not True or any(runtime[k]!=native.get(k)for k in RUNTIME_FIELDS)
  or not lab.SHA.fullmatch(str(runtime['executor_digest']))or not lab.SHA.fullmatch(str(runtime['source_digest']))
  or not re.fullmatch(r'sha256:[0-9a-f]{64}',str(runtime['runtime_image_digest']))):raise ValueError('PRODUCTION_NATIVE_CHANGED')
 if 'physical_device'in runtime and(native.get('physical_device')!=device or native.get('physical_uuid',native.get('gpu_uuid'))!=runtime['gpu_uuid']):raise ValueError('PRODUCTION_NATIVE_DEVICE_CHANGED')
 license_record,license_sha=curriculum._private_record(value['license_attestation'])
 if (license_record.get('purpose')!='noncommercial_research'or license_record.get('user_attested')is not True
  or license_record.get('base_revision')!=lab.base.UPSTREAM_REVISION
  or license_record.get('commercial_release_approved')is not False):raise ValueError('PRODUCTION_NONCOMMERCIAL_ATTESTATION')
 ids=set()
 for pair in value['approved_pairs']:
  _pair_shape(pair)
  if pair['id']in ids:raise ValueError('PRODUCTION_PAIR_DUPLICATE')
  ids.add(pair['id'])
 return value,checksum,license_sha


def _pair_shape(pair):
 if(type(pair)is not dict or not PAIR_FIELDS<=set(pair)<=PAIR_FIELDS|{'evaluation_sample','campaign_scope','budget_calibration_scope_digest'}|PRIVATE_AGENT_FIELDS
  or any(type(pair[k])is not str or not curriculum.ID.fullmatch(pair[k])for k in ['id','workspace_id','campaign_id','source_adapter_campaign_id'])
  or type(pair['head_epoch'])is not int or not 1<=pair['head_epoch']<=2**63-1
  or type(pair['label'])is not str or not 1<=len(pair['label'])<=160
  or any(not lab.SHA.fullmatch(str(pair[k]))for k in ['dataset_digest','source_adapter_dataset_digest','adapter_sha256','approval_digest','pair_digest','prompt_digest','settings_digest'])
  or type(pair['prompt'])is not str or not 1<=len(pair['prompt'])<=2000
  or hashlib.sha256(pair['prompt'].encode()).hexdigest()!=pair['prompt_digest']
  or pair['reference_asset_id']is not None and(type(pair['reference_asset_id'])is not str or not lab.ID.fullmatch(pair['reference_asset_id']))
  or (pair['reference_asset_id']is None)!=(pair['reference_digest']is None)
  or pair['reference_digest']is not None and not lab.SHA.fullmatch(str(pair['reference_digest']))
  or canonical_parameters(pair)!=canonical_parameters({'prompt':pair['prompt'],'parameters':{'duration_seconds':5,'resolution':'480p','aspect_ratio':'16:9','seed':pair['parameters'].get('seed')if 'campaign_scope'in pair else 42}})
  or type(pair['settings'])is not dict or digest(pair['settings'])!=pair['settings_digest']
  or type(pair['command_schema_version'])is not int or pair['command_schema_version']!=2
  or type(pair['command_digests'])is not dict or set(pair['command_digests'])!={'baseline','candidate'}
  or any(not lab.SHA.fullmatch(str(v))for v in pair['command_digests'].values())
  or pair['settings'].get('pipeline')!='ltx_pipelines.ti2vid_two_stages'
  or pair['settings'].get('stage_1')!='joint-av'or pair['settings'].get('stage_1_steps')!=30
  or pair['settings'].get('stage_2')!='video-refine-preserve-stage1-audio'
  or pair['settings'].get('precision')!='bfloat16'or type(pair['settings'].get('adapter_strength'))is not float or pair['settings']['adapter_strength']!=1.0
  or type(pair['budgets'])is not dict or set(pair['budgets'])!={'max_credits','max_execution_seconds','max_storage_bytes'}
  or type(pair['budgets']['max_credits'])is not int or not 1<=pair['budgets']['max_credits']<=100000
  or type(pair['budgets']['max_execution_seconds'])is not int or not 300<=pair['budgets']['max_execution_seconds']<=7200
  or type(pair['budgets']['max_storage_bytes'])is not int or not 1024**2<=pair['budgets']['max_storage_bytes']<=2*1024**3):raise ValueError('PRODUCTION_PAIR_INVALID')

 if 'budget_calibration_scope_digest'in pair and(type(pair['budget_calibration_scope_digest'])is not str or not lab.SHA.fullmatch(pair['budget_calibration_scope_digest'])):raise ValueError('PRODUCTION_CALIBRATION_SCOPE')
 if 'campaign_scope'in pair and 'evaluation_sample'not in pair:raise ValueError('PRODUCTION_EVALUATION_SCOPE')
 if 'campaign_scope'in pair:
  from services.workers.media.native.private_ltx_profile import campaign_scope
  campaign_scope(pair['campaign_scope'],seed=pair['parameters']['seed'])
  if(pair['campaign_scope']['control_kind']!='adapter-pair'or pair['campaign_scope']['sample_id']!=pair['evaluation_sample']['sample_id']):raise ValueError('PRODUCTION_EVALUATION_SCOPE')
 if 'evaluation_sample'in pair:
  sample=pair['evaluation_sample']
  if(type(sample)is not dict or set(sample)!={'source_manifest_digest','sample_id','group_id','caption_style','conditioning','seed'}
   or not lab.SHA.fullmatch(str(sample['source_manifest_digest']))
   or not re.fullmatch(r'scn[0-9]{5}-cam[0-9]{2}',str(sample['sample_id']))
   or sample['group_id']!=sample['sample_id'].split('-')[0]
   or sample['caption_style']not in{'minimal','structured'}or sample['conditioning']not in{'text','first_frame'}
   or type(sample['seed'])is not int or sample['seed']!=pair['parameters']['seed']):raise ValueError('PRODUCTION_EVALUATION_SAMPLE')
 if PRIVATE_AGENT_FIELDS&set(pair):agent_configuration(pair)


def _resolved_pair(conn,pair,document,*,lock):
 row=curriculum._find(conn,pair['campaign_id'],pair['workspace_id'])if lock else conn.execute(
  'SELECT c.*,h.campaign_id AS current_campaign_id,h.epoch AS current_head_epoch,(SELECT max(n.revision)FROM model_lab_campaigns n WHERE n.workspace_id=c.workspace_id AND n.dataset_id=c.dataset_id)AS latest_revision FROM model_lab_campaigns c LEFT JOIN model_lab_curriculum_heads h ON h.workspace_id=c.workspace_id AND h.dataset_id=c.dataset_id WHERE c.id=%s AND c.workspace_id=%s',
  (pair['campaign_id'],pair['workspace_id'])).fetchone()
 if(not row or row['dataset_id']!='kubric5d-tiny-v1'or row['id']!=row['current_campaign_id']or row['head_epoch']!=row['current_head_epoch']
  or row['head_epoch']!=pair['head_epoch']or row['revision']!=row['latest_revision']):
  if lock:fail(409,'campaign_superseded','This approved pair belongs to an archived or changed campaign head.')
  raise ValueError('PRODUCTION_CAMPAIGN_SUPERSEDED')
 if lock:curriculum.require_current(conn,row)
 imported=[r['content']for r in curriculum._receipts(conn,row['id'])if r['kind']=='dataset_import'and r['source']=='importer'and r['content'].get('status')=='verified']
 if len(imported)!=1 or imported[0]['manifest_digest']!=pair['dataset_digest']:raise ValueError('PRODUCTION_DATASET_CHANGED')
 if pair['reference_asset_id']is not None:
  from . import assets
  from services.workers.media.native.story_video_spec import MAX_SOURCE_BYTES
  reference=assets.get_asset(conn,pair['workspace_id'],pair['reference_asset_id'])
  if(reference['status']!='ready'or not reference['mime_type'].startswith('image/')or reference['checksum']!=pair['reference_digest']
   or not 0<reference['size_bytes']<=MAX_SOURCE_BYTES):raise ValueError('PRODUCTION_REFERENCE_CHANGED')
  with assets.plaintext(reference)as path:
   with path.open('rb')as stream:observed=hashlib.file_digest(stream,'sha256').hexdigest()
  if observed!=pair['reference_digest']:raise ValueError('PRODUCTION_REFERENCE_CHANGED')
 source=conn.execute('SELECT id FROM model_lab_campaigns WHERE id=%s AND workspace_id=%s',(pair['source_adapter_campaign_id'],pair['workspace_id'])).fetchone()
 if not source:raise ValueError('PRODUCTION_ADAPTER_LINEAGE')
 from services.model_lab import production
 _,approval=production.resolve_private_adapter(document['adapter_store'],pair['adapter_sha256'],workspace_id=pair['workspace_id'],campaign_id=pair['source_adapter_campaign_id'])
 if(approval['digest']!=pair['approval_digest']or approval['dataset_digest']!=pair['source_adapter_dataset_digest']or approval['runtime_image_digest']!=document['runtime']['runtime_image_digest']
  or approval['private_evaluation_only']is not True or approval['public_release_approved']is not False):raise ValueError('PRODUCTION_ADAPTER_CHANGED')
 safe={**deepcopy(pair),'approved_pair_id':pair['id'],'runtime':deepcopy(document['runtime']),'base':lab.base_pins(),
  'adapter_training_dataset_digest':approval['dataset_digest'],'adapter_training_config_digest':approval['config_digest'],
  'adapter_training_result_sha256':approval['training_result_sha256'],'quality_qualified':False,'release_qualified':False}
 if 'agent_capability_id'in document:safe['agent_capability_id']=document['agent_capability_id']
 safe.pop('id');return safe


def _registered_pair(conn,pair):
 record=conn.execute('SELECT * FROM model_lab_production_pairs WHERE workspace_id=%s AND approved_pair_id=%s',(pair['workspace_id'],pair['approved_pair_id'])).fetchone()
 if not record or record['identity_sha256']!=digest(pair):raise ValueError('PRODUCTION_PAIR_NOT_REGISTERED_OR_CHANGED')
 return record


def register_approved_pair(conn,approved_pair_id,*,workspace_id,operator_id):
 """Trusted local registration, never an HTTP approval or native launch.

 The opaque ID is permanently bound to the complete verified safe pair meaning,
 including runtime, historical adapter, controls, references and budgets. A
 changed private configuration requires a new ID rather than reusing UI consent.
 """
 if type(approved_pair_id)is not str or not curriculum.ID.fullmatch(approved_pair_id):raise ValueError('PRODUCTION_PAIR_ID')
 conn.execute('SELECT id FROM workspaces WHERE id=%s FOR UPDATE',(workspace_id,)).fetchone()
 document,_,_=_document()
 pairs=[p for p in document['approved_pairs']if p['id']==approved_pair_id and p['workspace_id']==workspace_id]
 if len(pairs)!=1:raise ValueError('PRODUCTION_PAIR_UNAVAILABLE')
 curriculum._operator_campaign(conn,pairs[0]['campaign_id'],workspace_id,operator_id)
 pair=_resolved_pair(conn,pairs[0],document,lock=True);checksum=digest(pair)
 from . import model_lab_production_jobs
 if pair['budgets']['max_credits']<model_lab_production_jobs.estimated_pair_credits(pair)+9*20:
  fail(402,'model_lab_production_budget','The approved ceiling must cover both media prices and all nine bounded agent calls.')
 prior=conn.execute('SELECT * FROM model_lab_production_pairs WHERE workspace_id=%s AND approved_pair_id=%s',(workspace_id,approved_pair_id)).fetchone()
 if prior:
  if prior['identity_sha256']!=checksum:fail(409,'model_lab_production_pair_immutable','A different approved pair requires a new immutable opaque ID.')
  return {k:prior[k]for k in ['workspace_id','approved_pair_id','identity_sha256','pair_digest','campaign_id','head_epoch']}
 conn.execute('INSERT INTO model_lab_production_pairs(workspace_id,approved_pair_id,identity_sha256,pair_digest,campaign_id,head_epoch,operator_id)VALUES(%s,%s,%s,%s,%s,%s,%s)',
  (workspace_id,approved_pair_id,checksum,pair['pair_digest'],pair['campaign_id'],pair['head_epoch'],operator_id))
 audit(conn,workspace_id,operator_id,'model_lab.production_pair_registered',approved_pair_id,{'identity_sha256':checksum,'pair_digest':pair['pair_digest'],'head_epoch':pair['head_epoch']})
 return {'workspace_id':workspace_id,'approved_pair_id':approved_pair_id,'identity_sha256':checksum,'pair_digest':pair['pair_digest'],'campaign_id':pair['campaign_id'],'head_epoch':pair['head_epoch']}



def planning_preflight(conn,workspace,capability_id):
 """Validate the selected cold planner's installed metadata; never starts it."""
 if capability_id!='text-qwen35-9b':return None # Legacy production retains its existing readiness contract.
 from . import model_preparation
 profile,inventory_sha=model_preparation.resolve(conn,workspace,capability_id)
 if profile['physical_device']!=0:raise ValueError('PRODUCTION_PLANNER_DEVICE')
 return {'capability_id':capability_id,'inventory_sha256':inventory_sha,'profile_digest':digest(profile)}

def schema(conn,request):
 user,workspace=lab.scope(conn,request);authorization=curriculum._authorization(conn,user,workspace)
 result={'schema_version':'ltx-production-evaluation-ui-v1','authorization':{'can_create':False,'reason':authorization['reason']},
  'approved_pairs':[],'limitations':['Private serving engineering qualification only. No training runs, curriculum completion, quality approval or release authorization.']}
 try:
  document,_,_=_document()
  planning_preflight(conn,workspace,document.get('agent_capability_id','text-qwen38-27b-64k-bf16'))
  for pair in document['approved_pairs']:
   if pair['workspace_id']!=workspace['id']:continue
   try:_registered_pair(conn,_resolved_pair(conn,pair,document,lock=False))
   except(HTTPException,OSError,ValueError,KeyError,TypeError):continue
   result['approved_pairs'].append({k:pair[k]for k in ['id','label','campaign_id','head_epoch','parameters','budgets','pair_digest','adapter_sha256','source_adapter_campaign_id']}|{'quality_qualified':False})
  result['authorization']={'can_create':bool(authorization['can_setup']and result['approved_pairs']),
   'reason':authorization['reason']or(None if result['approved_pairs']else'No current server-approved private serving pair is available.')}
 except(HTTPException,OSError,ValueError,KeyError,TypeError,ImportError):
  result['authorization']['reason']=authorization['reason']or'The reviewed private serving runtime or approval is unavailable or changed.'
 return result


def get_pair(conn,row):
 if row.get('operation')!=OPERATION or row['config'].get('operation')!=OPERATION:raise ValueError('PRODUCTION_OPERATION_SCOPE')
 return deepcopy(row['config']['production'])


def _binding(conn,row,pair):
 if 'private_video_preview'in row['config']:
  from . import model_lab_private_video_preview as preview
  return preview.binding(conn,row,pair)
 binding=conn.execute('SELECT * FROM model_lab_production_evaluations WHERE experiment_id=%s',(row['id'],)).fetchone()
 expected={'workspace_id':row['workspace_id'],'campaign_id':pair['campaign_id'],'head_epoch':pair['head_epoch'],
  'approved_pair_id':pair['approved_pair_id'],'pair_digest':pair['pair_digest'],
  'request_body_digest':row['config']['request']['request_body_digest'],
  'authority_sha256':row['config']['production_authority_sha256'],'source_adapter_campaign_id':pair['source_adapter_campaign_id']}
 request={'request_id':row['request_id'],'approved_pair_id':pair['approved_pair_id'],'expected_head_epoch':pair['head_epoch']}
 if(not binding or any(binding[k]!=v for k,v in expected.items())or digest(request)!=expected['request_body_digest']):raise ValueError('PRODUCTION_PARENT_BINDING')
 return binding


def _matches(conn,row,*,lock):
 if 'private_video_preview'in row['config']:
  from . import model_lab_private_video_preview as preview
  return preview.authority(conn,row,lock=lock)
 markers={'engineering_critical','engineering_comparison','engineering_qualification'}&set(row['config'])
 if markers:
  if len(markers)!=1 or row.get('operation')!=OPERATION:raise ValueError('PRODUCTION_ENGINEERING_MARKER')
  if 'engineering_qualification'in markers:
   from .model_lab_qualification_enrollment import authority as engineering_authority
  elif 'engineering_critical'in markers:
   from .model_lab_critical_bootstrap import authority as engineering_authority
  else:
   from .model_lab_comparison_bootstrap import authority as engineering_authority
  return engineering_authority(conn,row,lock=lock)
 if row['config'].get('agents',{}).get('scope')==PRIVATE_AGENT_SCOPE and{'campaign_safety','campaign_pair'}&set(row['config']):
  raise ValueError('PRODUCTION_PRIVATE_AGENT_SCOPE')
 if row['config'].get('campaign_safety'):
  from .model_lab_campaign_safety import authority as scoped_authority
  return scoped_authority(conn,row,lock=lock)
 if row['config'].get('campaign_pair'):
  from services.model_lab.campaign_pairs import authority as campaign_authority
  return campaign_authority(conn,row,lock=lock)
 pair=get_pair(conn,row);document,authority_sha,license_sha=_document()
 _binding(conn,row,pair)
 if row['config']['agents'].get('scope')!=pair.get('agent_scope'):raise ValueError('PRODUCTION_PRIVATE_AGENT_SCOPE')
 if pair.get('agent_scope')==PRIVATE_AGENT_SCOPE and row['config']['agents']!=agent_configuration(pair):raise ValueError('PRODUCTION_PRIVATE_AGENT_MANIFEST_CHANGED')
 if digest(lab.role_manifest(required=True,scope=row['config']['agents'].get('scope')))!=row['config']['agents']['digest']:raise ValueError('PRODUCTION_AGENT_SKILLS_CHANGED')
 if authority_sha!=row['config']['production_authority_sha256']or license_sha!=row['config']['license_attestation_digest']:raise ValueError('PRODUCTION_AUTHORITY_CHANGED')
 matches=[p for p in document['approved_pairs']if p['id']==pair['approved_pair_id']and p['workspace_id']==row['workspace_id']]
 if len(matches)!=1 or _resolved_pair(conn,matches[0],document,lock=lock)!=pair:raise ValueError('PRODUCTION_PAIR_CHANGED')
 _registered_pair(conn,pair)
 return row


def authority(conn,row):
 try:return _matches(conn,row,lock=True)
 except(HTTPException,OSError,ValueError,KeyError,TypeError,ImportError):fail(409,'model_lab_production_authority_changed','The current head, approved pair, source, adapter or runtime changed. Only original status recovery and cleanup remain allowed.')


def authority_readonly(conn,row):
 try:
  if digest(row['config'])!=row['config_sha256']:return False
  _matches(conn,row,lock=False);return True
 except(HTTPException,OSError,ValueError,KeyError,TypeError,ImportError):return False


def _check_affordability(conn,workspace,user,pair):
 """Fail before agent work using the ordinary credit admission semantics.

 The caller already owns the workspace mutation lock through lab.scope. This
 creates no escrow or hold: each later canonical child still rechecks its own
 price, balances and current controls at ordinary admission.
 """
 from . import billing,model_lab_production_jobs
 required=pair['budgets']['max_credits']
 member=conn.execute('SELECT role,daily_spend_ceiling FROM memberships WHERE workspace_id=%s AND user_id=%s',
  (workspace['id'],user['user_id'])).fetchone()
 if not member or member['role']not in {'owner','admin','editor'}:
  fail(403,'permission_denied','Workspace access changed before the private evaluation could be admitted.')
 daily=conn.execute("SELECT coalesce(sum(max_credits-released_credits),0)n FROM jobs WHERE workspace_id=%s AND created_at>=date_trunc('day',now())",(workspace['id'],)).fetchone()['n']
 if daily+required>workspace['spend_ceiling']:
  fail(429,'spend_ceiling','The complete private evaluation exceeds the remaining workspace daily spending limit.')
 child_maximum=max(20,model_lab_production_jobs.estimated_pair_credits(pair)//len(model_lab_production_jobs.expected_variants(pair)))
 if child_maximum>workspace['per_job_spend_ceiling']:
  fail(429,'spend_ceiling','A fixed media child exceeds the workspace per-job spending limit.')
 monthly=conn.execute("SELECT coalesce(sum(max_credits-released_credits),0)n FROM jobs WHERE workspace_id=%s AND created_at>=date_trunc('month',now())",(workspace['id'],)).fetchone()['n']
 if monthly+required>workspace['monthly_spend_ceiling']:
  fail(429,'spend_ceiling','The complete private evaluation exceeds the remaining workspace monthly spending limit.')
 if member['daily_spend_ceiling']is not None:
  spent=conn.execute("SELECT coalesce(sum(max_credits-released_credits),0)n FROM jobs WHERE workspace_id=%s AND user_id=%s AND created_at>=date_trunc('day',now())",(workspace['id'],user['user_id'])).fetchone()['n']
  if spent+required>member['daily_spend_ceiling']:
   fail(429,'member_spend_ceiling','The complete private evaluation exceeds your remaining daily workspace spending limit.')
 if billing.credits(conn,workspace['id'],workspace['plan'])['available_credits']<required:
  fail(402,'insufficient_credits','Your eligible available balance cannot fund the complete private evaluation.',required_credits=required)


def create(conn,request,body):
 user,workspace=lab.scope(conn,request,write=True)
 if(type(body)is not dict or set(body)!={'request_id','approved_pair_id','expected_head_epoch'}
  or any(type(body[k])is not str or not curriculum.ID.fullmatch(body[k])for k in ['request_id','approved_pair_id'])
  or type(body['expected_head_epoch'])is not int or not 1<=body['expected_head_epoch']<=2**63-1):fail(422,'model_lab_production_request_invalid','Use only a stable request ID, approved pair ID and expected current head epoch.')
 key=request.headers.get('idempotency-key','')
 if not curriculum.ID.fullmatch(key):fail(422,'idempotency_key_required','Use a stable bounded Idempotency-Key.')
 conn.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s,0))',('model-lab:'+user['user_id']+':'+key,))
 request_hash=digest({'workspace_id':workspace['id'],'operation':OPERATION,'body':body})
 prior=conn.execute('SELECT * FROM model_lab_experiments WHERE(operator_id=%s AND idempotency_key=%s)OR(workspace_id=%s AND request_id=%s)FOR UPDATE',(user['user_id'],key,workspace['id'],body['request_id'])).fetchall()
 if prior:
  if len(prior)!=1 or prior[0]['request_hash']!=request_hash or prior[0]['operator_id']!=user['user_id']or prior[0]['idempotency_key']!=key:fail(409,'idempotency_conflict','This request belongs to a different immutable model-lab operation.')
  return lab.public(conn,prior[0])
 try:
  document,authority_sha,license_sha=_document()
  pairs=[p for p in document['approved_pairs']if p['id']==body['approved_pair_id']and p['workspace_id']==workspace['id']]
  if len(pairs)!=1:fail(404,'model_lab_production_pair_unavailable','This approved pair is unavailable in the current workspace.')
  if pairs[0]['head_epoch']!=body['expected_head_epoch']:fail(409,'campaign_head_changed','The expected campaign epoch changed. Refresh approved pairs before continuing.')
  pair=_resolved_pair(conn,pairs[0],document,lock=True)
  _registered_pair(conn,pair)
 except HTTPException:raise
 except(OSError,ValueError,KeyError,TypeError,ImportError):fail(503,'model_lab_production_unavailable','The reviewed private serving runtime, source, adapter or approval is unavailable or changed.')
 return admit_pair(conn,user,workspace,body,key,request_hash,pair,authority_sha,license_sha,document)


def admit_pair(conn,user,workspace,body,key,request_hash,pair,authority_sha,license_sha,document,*,preview_marker=None,preview_decision_profiles=None):
 """One atomic original admission; custom requests add their immutable068 grant."""
 if preview_marker is not None:
  from . import model_lab_private_video_preview as preview
  try:preview.assert_decision_profiles(preview_decision_profiles)
  except(HTTPException,OSError,ValueError,KeyError,TypeError,ImportError):
   fail(503,'model_lab_private_preview_unavailable','The registered planning or closing decision profile is unavailable or changed before admission.')
 planning_preflight(conn,workspace,document.get('agent_capability_id','text-qwen38-27b-64k-bf16'))
 from .admin import private_workspace_owner
 from . import model_lab_production_jobs
 if pair['budgets']['max_credits']<model_lab_production_jobs.estimated_pair_credits(pair)+9*20:
  fail(402,'model_lab_production_budget','The server-approved ceiling must cover both ordinary media prices and all nine bounded agent admissions before execution.')
 _check_affordability(conn,workspace,user,pair)
 if preview_marker is not None:
  from . import safety,operations,jobs
  cap=model_lab_production_jobs._cap({'config':{'parameters':pair['budgets']}},pair,'baseline')
  operations.assert_route(conn,cap)
  decision=safety.check_input(conn,workspace['id'],{'input':{'prompt':pair['prompt'],'asset_ids':[]},'parameters':pair['parameters']},cap)
  if decision.status!='allow':return jobs.SafetyInputDenied(decision).response()
 owner=private_workspace_owner(conn,workspace['id']);agents=agent_configuration(pair)
 settings=pair['settings'];sample={'id':'production-pair-seed-42','source_sample_id':'production-pair','seed':42,'prompt_digest':pair['prompt_digest']}
 if pair.get('evaluation_sample'):sample={'id':pair['evaluation_sample']['sample_id'],'source_sample_id':pair['evaluation_sample']['sample_id'],'seed':pair['parameters']['seed'],'prompt_digest':pair['prompt_digest']}
 budgets=deepcopy(pair['budgets']);admitted=now()
 stepup=conn.execute('SELECT expires_at FROM session_stepups WHERE token_hash=%s AND expires_at>clock_timestamp()',(user['token_hash'],)).fetchone()
 if not stepup:fail(403,'step_up_required','A current strong-authentication grant is required for the bounded private evaluation.')
 value={'schema_version':'ltx-model-lab-production-evaluation-v1','operation':OPERATION,
  'project_id':'labprod_'+digest({'workspace':workspace['id'],'operator':user['user_id']})[:32],
  'parameters':{**budgets,'mode':'production_evaluation','sample_count':1},'production':pair,
  'production_authority_sha256':authority_sha,'license_attestation_digest':license_sha,
  'baseline_version_id':lab.BASE_VERSION,'base':lab.base_pins(),'runtime':pair['runtime'],
  'agents':agents,'dataset':{'id':'kubric5d-tiny-v1','digest':pair['dataset_digest']},
  'evaluation':{'samples':[sample],'settings':settings,'settings_digest':pair['settings_digest'],'cohort_digest':digest({'pair_digest':pair['pair_digest'],'sample':sample})},
  'request':{**deepcopy(body),'request_body_digest':digest(body)},
  'policy':{'purpose':'noncommercial_research','production_eligible':False,'agent_call_limit':9,'max_agent_output_tokens':512,'feedback_round_limit':0,
   'max_wall_seconds':budgets['max_execution_seconds'],'devices':[0,4],'full_state_resume_supported':False,'quality_qualified':False,'release_qualified':False},
  'retention_days':min(workspace.get('retention_days')or config.PLANS[workspace['plan']]['retention_days'],30),
  'authorization':{'admitted_at':admitted.isoformat(),'admitted_stepup_expires_at':stepup['expires_at'].isoformat(),
   'execution_expires_at':(admitted+timedelta(seconds=budgets['max_execution_seconds'])).isoformat()}}
 if 'agent_capability_id'in document:value['agent_capability_id']=document['agent_capability_id']
 if preview_marker is not None:
  value['private_video_preview']=deepcopy(preview_marker)
  value[preview.DECISION_FIELD]=deepcopy(preview_decision_profiles)
  value['policy']['devices']=[runtime_device(pair['runtime'])]
 ident=uid('lab')
 conn.execute('INSERT INTO projects(id,workspace_id,name)VALUES(%s,%s,%s)ON CONFLICT(id)DO NOTHING',(value['project_id'],workspace['id'],'Private production evaluation'))
 row=conn.execute('INSERT INTO model_lab_experiments(id,workspace_id,owner_id,operator_id,session_hash,request_id,idempotency_key,request_hash,config,config_sha256,operation)VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)RETURNING *',
  (ident,workspace['id'],owner,user['user_id'],user['token_hash'],body['request_id'],key,request_hash,jsonb(value),digest(value),OPERATION)).fetchone()
 conn.execute('INSERT INTO model_lab_production_evaluations(experiment_id,workspace_id,campaign_id,head_epoch,approved_pair_id,pair_digest,request_body_digest,authority_sha256,source_adapter_campaign_id)VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s)',
  (ident,workspace['id'],pair['campaign_id'],pair['head_epoch'],pair['approved_pair_id'],pair['pair_digest'],digest(body),authority_sha,pair['source_adapter_campaign_id']))
 if preview_marker is not None:
  from . import model_lab_private_video_preview as preview
  preview.record(conn,row)
 for role in lab.ROLES:conn.execute('INSERT INTO model_lab_tasks(experiment_id,role)VALUES(%s,%s)',(ident,role['id']))
 lab.event(conn,ident,'master','admitted',{'operation':OPERATION,'config_sha256':row['config_sha256'],'pair_digest':pair['pair_digest']})
 audit(conn,workspace['id'],user['user_id'],'model_lab.production_evaluation_created',ident,{'pair_digest':pair['pair_digest'],'head_epoch':pair['head_epoch']})
 return lab.public(conn,row)


def canonical_parent_receipt(conn,experiment_id,workspace_id):
 row=conn.execute('SELECT * FROM model_lab_experiments WHERE id=%s AND workspace_id=%s AND operation=%s',(experiment_id,workspace_id,OPERATION)).fetchone()
 if not row or digest(row['config'])!=row['config_sha256']:raise ValueError('PRODUCTION_PARENT_UNAVAILABLE')
 pair=get_pair(conn,row);_binding(conn,row,pair)
 calls=conn.execute("SELECT c.job_id,c.role,j.state FROM model_lab_agent_calls c LEFT JOIN jobs j ON j.id=c.job_id WHERE c.experiment_id=%s ORDER BY c.created_at,c.id",(row['id'],)).fetchall()
 completed=conn.execute("SELECT role FROM model_lab_tasks WHERE experiment_id=%s AND status='completed'ORDER BY role",(row['id'],)).fetchall()
 ids=[c['job_id']for c in calls if c['job_id']]
 return {'schema_version':'ltx-model-lab-production-parent-v1','id':row['id'],'workspace_id':workspace_id,'state':row['status'],'operation':OPERATION,
  'request_id':row['request_id'],'request_body_digest':row['config']['request']['request_body_digest'],'config_sha256':row['config_sha256'],
  'authority_sha256':row['config']['production_authority_sha256'],
  **{k:pair[k]for k in ['approved_pair_id','campaign_id','head_epoch','pair_digest','source_adapter_campaign_id','source_adapter_dataset_digest','adapter_sha256','approval_digest','prompt_digest','reference_digest','settings_digest']},
  **pair['runtime'],'runtime':deepcopy(pair['runtime']),
  **({'campaign_scope':deepcopy(pair['campaign_scope'])}if 'campaign_scope'in pair else{}),
  **({'evaluation_sample':deepcopy(pair['evaluation_sample'])}if 'evaluation_sample'in pair else{}),
  'agent_roles_complete':[c['role']for c in completed],'canonical_agent_job_ids':ids,
  'all_agent_jobs_completed':len(ids)==9 and len(calls)==9 and all(c['state']=='completed'for c in calls)and len(completed)==7,
  'quality_qualified':False,'release_qualified':False}
