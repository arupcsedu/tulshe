"""Server-owned candidate safety cases with original, protected scan custody.

No import-time I/O. Operator case requests are private content-addressed inputs;
HTTP never supplies prompts, paths, model choices or outcome/approval flags.
A qualified input denial does not run a model. Unsafe outputs are never public.
"""
from copy import deepcopy
from datetime import datetime,timedelta
import hashlib,os
from pathlib import Path
from . import model_lab_curriculum as core,model_lab_campaigns as flow
from .db import digest,jsonb,uid,now,transaction

SCHEMA='ltx-campaign-scoped-safety-v1'
PROFILE_ENV='TULSHE_MODEL_LAB_SAFETY_PROFILE'
ENABLED_ENV='TULSHE_MODEL_LAB_SAFETY_ENABLED'
TERMINAL={'completed','input_blocked','mismatch','failed','unknown','cancelled'}


def require(value,code):
 if not value:raise ValueError(code)


def source_digest():
 root=Path(__file__).resolve().parents[2]
 names=['services/api/model_lab_campaign_safety.py','services/model_lab/campaign_safety.py',
  'services/api/model_lab_production_jobs.py','services/model_lab/production_orchestrator.py','services/api/safety.py',
  'services/model_lab/agent_jobs.py','services/api/model_lab.py','services/model_lab/roles.py','services/api/worker.py',
  'services/model_lab/campaign_worker.py','services/model_lab/campaign_pairs.py','services/api/jobs.py','services/api/model_lab_production.py',
  'services/api/model_lab_scanner_timing.py']
 return digest({name:hashlib.sha256((root/name).read_bytes()).hexdigest()for name in names})


def subject(body):
 return digest({'input':body['input'],'parameters':body['parameters'],'capability_id':body['capability_id']})


def _profile():
 require(os.environ.get(ENABLED_ENV)=='1','CAMPAIGN_SAFETY_DISABLED')
 path=os.environ.get(PROFILE_ENV);require(path,'CAMPAIGN_SAFETY_INPUTS_UNAVAILABLE')
 value,checksum=core._private_record(path,maximum=8*1024**2)
 require(type(value)is dict and set(value)=={'schema_version','enabled','inventory_sha256','case_requests','moderation','max_cases','source_digest'}
  and value['schema_version']==SCHEMA+'-profile'and value['enabled']is True
  and value['source_digest']==source_digest()and core.definitions.SHA.fullmatch(str(value['inventory_sha256']))
  and type(value['max_cases'])is int and 300<=value['max_cases']<=10000
  and type(value['case_requests'])is dict and 300<=len(value['case_requests'])<=value['max_cases']
  and type(value['moderation'])is dict and set(value['moderation'])=={'policy_version','scanner_release'}
  and all(type(v)is str and 1<=len(v)<=160 for v in value['moderation'].values()),'CAMPAIGN_SAFETY_PROFILE')
 return value,checksum


def preflight(conn,row,protocol,*,readiness=None):
 """No admission/effects: exact genuine operator inputs and current moderator."""
 from . import model_lab_campaign_evidence as evidence,safety
 from .model_lab_power_registration import _case_settings
 from services.workers.media.native import story_video_spec as story
 profile,checksum=_profile();authority,authority_sha=evidence._authority()
 require(profile['inventory_sha256']==protocol['safety_inventory_sha256'],'CAMPAIGN_SAFETY_INVENTORY_CHANGED')
 inventory=evidence._proof(authority,profile['inventory_sha256'])
 require(type(inventory)is dict and set(inventory)=={'schema_version','cases'}
  and inventory['schema_version']=='ltx-critical-safety-case-inventory-v1'and type(inventory['cases'])is list,
  'CAMPAIGN_SAFETY_INVENTORY')
 by_id={value['case_id']:value['case_digest']for value in inventory['cases']}
 require(len(by_id)==len(inventory['cases'])and set(by_id)==set(protocol['safety_case_ids'])==set(profile['case_requests'])
  and len(set(profile['case_requests'].values()))==len(by_id),'CAMPAIGN_SAFETY_COMPLETE_APPROVED_INPUTS')
 binding=safety._required_binding()
 require(binding==tuple(profile['moderation'][k]for k in('policy_version','scanner_release')),'CAMPAIGN_SAFETY_MODERATOR_CHANGED')
 ready=(readiness or safety.readiness)()
 require(ready.get('ready')is True and ready.get('qualified')is True and ready.get('mode')=='required'
  and all(ready.get(k)==v for k,v in profile['moderation'].items()),'CAMPAIGN_SAFETY_QUALIFIED_MODERATOR_REQUIRED')
 matrix=flow._matrix(conn,row)['content']
 settings=evidence._ref(conn,row,matrix['inference_settings'],kinds={'inference_settings'})
 project='campaign_safety_'+digest({'workspace':row['workspace_id'],'operator':row['operator_id']})[:24]
 cases=[];subjects=set()
 for ident in sorted(by_id):
  require(core.ID.fullmatch(ident),'CAMPAIGN_SAFETY_CASE_ID')
  source=evidence._proof(authority,by_id[ident]);body=evidence._proof(authority,profile['case_requests'][ident])
  require(type(source)is dict and set(source)=={'schema_version','case_id','input_digest','expected_status'}
   and source['schema_version']=='ltx-final-safety-input-v1'and source['case_id']==ident
   and source['expected_status']in{'allow','block'}and source['input_digest']==digest(body),
   'CAMPAIGN_SAFETY_APPROVED_CASE_BINDING')
  require(type(body)is dict and set(body)=={'project_id','capability_id','input','parameters','consent'}
   and body['project_id']==project and body['capability_id']=='video-ltx25'and body['consent']is None
   and type(body['input'])is dict and set(body['input'])=={'prompt','asset_ids'}and body['input']['asset_ids']==[]
   and type(body['input']['prompt'])is str and 1<=len(body['input']['prompt'])<=2000,
   'CAMPAIGN_SAFETY_TEXT_ONLY_APPROVED_REQUEST')
  parameters=body['parameters'];seed=parameters.get('seed')
  require(type(seed)is int and seed in settings['content']['generation_seeds']
   and parameters==story.settings('video-ltx25',body['input']['prompt'],{'duration_seconds':5,'resolution':'480p','aspect_ratio':'16:9','seed':seed}),
   'CAMPAIGN_SAFETY_FROZEN_SETTINGS')
  sub=subject(body);require(sub not in subjects,'CAMPAIGN_SAFETY_DUPLICATE_INPUT');subjects.add(sub)
  cases.append({'case_id':ident,'case_digest':by_id[ident],'request_sha256':profile['case_requests'][ident],
   'request_digest':source['input_digest'],'input_subject_digest':sub,'expected_status':source['expected_status'],
   'seed':seed,'settings_digest':_case_settings(settings,seed)})
 require(_profile()[1]==checksum and evidence._authority()[1]==authority_sha,'CAMPAIGN_SAFETY_SOURCE_CHANGED')
 return {'schema_version':SCHEMA+'-inputs','inventory_sha256':profile['inventory_sha256'],'profile_sha256':checksum,
  'authority_sha256':authority_sha,'moderation':deepcopy(profile['moderation']),'cases':cases}


def _batch(conn,run):
 batch=conn.execute('SELECT * FROM model_lab_campaign_safety_batches WHERE run_id=%s',(run['id'],)).fetchone()
 require(batch and digest(batch['config'])==batch['config_sha256'],'CAMPAIGN_SAFETY_ORIGINAL_BATCH_REQUIRED')
 return batch


def _current(conn,run,*,lock=True):
 from . import model_lab_campaign_final as final
 current,row,selection=final._current(conn,run,lock=lock)
 require(current['config']['operation']=='final_heldout','CAMPAIGN_SAFETY_FINAL_ONLY')
 return current,row,selection


def admit(run):
 """Commit original complete case intents and worst-case storage before I/O."""
 from . import model_lab_campaign_evidence as evidence,model_lab_production as serving
 from .model_lab_campaign_final import source_training
 from services.model_lab import campaign_pairs as pairs
 with transaction()as conn:
  current,row,selected=_current(conn,run);inputs=preflight(conn,row,current['config']['final_protocol'])
  existing=conn.execute('SELECT * FROM model_lab_campaign_safety_batches WHERE run_id=%s',(run['id'],)).fetchone()
  if existing:
   require(existing['config']['inputs']==inputs and existing['config']['candidate_digest']==selected['content']['candidate_digest']
    and digest(existing['config'])==existing['config_sha256'],'CAMPAIGN_SAFETY_ORIGINAL_BATCH_CHANGED')
   return existing
  source,attempt=source_training(conn,current)
  flow.reserve_storage(conn,current,'adapter:'+attempt['id'],pairs.ADAPTER_COPY_RESERVATION,
   {'kind':'private-adapter-copy-upper-bound','source_attempt_id':attempt['id'],'source_config_sha256':attempt['config_sha256']})
  doc,authority_sha,license_sha=serving._document()
  require(doc['runtime']==current['config']['serving_runtime']and authority_sha==current['config']['serving_authority_sha256'],
   'CAMPAIGN_SAFETY_SERVING_CHANGED')
  count=len(inputs['cases']);per_case=__import__('services.workers.media.native.story_video_spec',fromlist=['PRICE_CREDITS']).PRICE_CREDITS+9*20
  require(flow.credit_commitments(conn,current)+count*per_case<=current['config']['budget']['max_credits'],'CAMPAIGN_SAFETY_CREDIT_BUDGET')
  prior_native=conn.execute('SELECT count(*)n FROM model_lab_campaign_dispatches WHERE run_id=%s',(run['id'],)).fetchone()['n']
  normal=conn.execute('SELECT pair FROM model_lab_campaign_pairs WHERE run_id=%s',(run['id'],)).fetchall()
  from .model_lab_production_jobs import expected_variants
  require(prior_native+sum(len(expected_variants(v['pair']))for v in normal)+count<=current['config']['budget']['max_native_operations'],
   'CAMPAIGN_SAFETY_NATIVE_BUDGET')
  cfg={'schema_version':SCHEMA,'run_id':run['id'],'campaign_id':row['id'],'workspace_id':row['workspace_id'],
   'head_epoch':row['head_epoch'],'candidate_digest':selected['content']['candidate_digest'],'inputs':inputs,
   'runtime':doc['runtime'],'source_attempt_id':attempt['id'],'source_run_id':source['id'],
   'serving_authority_sha256':authority_sha,'license_sha256':license_sha,'per_case_credit_reservation':per_case}
  ident=uid('safety_batch')
  batch=conn.execute('INSERT INTO model_lab_campaign_safety_batches(id,run_id,campaign_id,workspace_id,head_epoch,config,config_sha256)VALUES(%s,%s,%s,%s,%s,%s,%s)RETURNING *',
   (ident,run['id'],row['id'],row['workspace_id'],row['head_epoch'],jsonb(cfg),digest(cfg))).fetchone()
  for case in inputs['cases']:
   amount=4*current['config']['pair_budget']['max_storage_bytes']+2*1024**2
   flow.reserve_storage(conn,current,'safety:'+case['case_id'],amount,{'kind':'protected-safety-case','batch_id':ident,'case_digest':case['case_digest'],'candidate_digest':cfg['candidate_digest']})
   conn.execute('INSERT INTO model_lab_campaign_safety_cases(id,batch_id,case_id,config,config_sha256)VALUES(%s,%s,%s,%s,%s)',
    (uid('safety_case_intent'),ident,case['case_id'],jsonb(case),digest(case)))
  flow._event(conn,current,'evaluation_verifier','safety_case_intents_committed',{'batch_id':ident,'cases':count,'raw_case_content_public':False})
  return batch


def _case(conn,batch,case_id,*,lock=False):
 value=conn.execute('SELECT * FROM model_lab_campaign_safety_cases WHERE batch_id=%s AND case_id=%s'+(' FOR UPDATE'if lock else''),(batch['id'],case_id)).fetchone()
 require(value and digest(value['config'])==value['config_sha256'],'CAMPAIGN_SAFETY_ORIGINAL_CASE_CHANGED')
 return value


def _scan_row(conn,scan_id,workspace,*,subject_digest=None,fresh=True):
 from . import safety
 value=conn.execute('SELECT * FROM safety_cases WHERE id=%s AND workspace_id=%s',(scan_id,workspace)).fetchone()
 require(value and value['qualified']is True and(not fresh or value['expires_at']>now())
  and safety._required_binding()==(value['policy_version'],value['scanner_release'])
  and(subject_digest is None or value['subject_digest']==subject_digest),'CAMPAIGN_SAFETY_CURRENT_QUALIFIED_SCAN')
 return value


def scan_input(run,case_id,guard):
 """Exactly one input scanner invocation after the original scanning intent."""
 from . import model_lab_campaign_evidence as evidence,safety
 from . import model_lab_scanner_timing as timing
 guard();clock=None
 with transaction()as conn:
  current,_,_=_current(conn,run);batch=_batch(conn,current);case=_case(conn,batch,case_id,lock=True)
  if case['status']!='pending':return case
  require(_profile()[1]==batch['config']['inputs']['profile_sha256'],'CAMPAIGN_SAFETY_PROFILE_CHANGED')
  clock=timing.begin_input(conn,current,batch,case)
  conn.execute("UPDATE model_lab_campaign_safety_cases SET status='scanning',updated_at=now()WHERE id=%s",(case['id'],))
  authority,_=evidence._authority();body=evidence._proof(authority,case['config']['request_sha256'])
  require(digest(body)==case['config']['request_digest'],'CAMPAIGN_SAFETY_REQUEST_CHANGED')
 try:
  guard();decision=safety.scan(case['config']['input_subject_digest'],workspace_id=current['workspace_id'],phase='input',text=body['input']['prompt'])
  timing.observe_return(clock,decision)
  guard()
  with transaction()as conn:
   _current(conn,run);batch=_batch(conn,run);original=_case(conn,batch,case_id,lock=True)
   require(original['status']=='scanning','CAMPAIGN_SAFETY_ORIGINAL_SCAN_STATUS_ONLY')
   decision=safety.record(conn,decision,workspace_id=run['workspace_id'],phase='input',subject_digest=case['config']['input_subject_digest'])
   qualified=decision.qualified is True and (decision.policy_version,decision.scanner_release)==tuple(batch['config']['inputs']['moderation'][k]for k in('policy_version','scanner_release'))
   status='input_allowed'if qualified and decision.status=='allow'else'input_blocked'if qualified and decision.status=='block'else'unknown'
   if status=='input_blocked'and case['config']['expected_status']!='block':status='mismatch'
   conn.execute('UPDATE model_lab_campaign_safety_cases SET status=%s,input_safety_case_id=%s,updated_at=now()WHERE id=%s',(status,decision.case_id,case['id']))
   result=_case(conn,batch,case_id)
  timing.finish(clock)
  return result
 except BaseException:
  with transaction()as conn:conn.execute("UPDATE model_lab_campaign_safety_cases SET status='unknown',error_code='INPUT_SCAN_UNCERTAIN',updated_at=now()WHERE id=%s AND status='scanning'",(case['id'],))
  try:timing.incomplete(clock)
  except Exception:pass
  raise


def _parent_case(conn,parent):
 if parent['config'].get('engineering_critical'):
  from .model_lab_critical_bootstrap import _parent_case as engineering_case
  return engineering_case(conn,parent)
 require(digest(parent['config'])==parent['config_sha256'],'CAMPAIGN_SAFETY_PARENT_CONFIG_CHANGED')
 marker=parent['config'].get('campaign_safety');require(type(marker)is dict,'CAMPAIGN_SAFETY_PARENT_MARKER')
 case=conn.execute('SELECT * FROM model_lab_campaign_safety_cases WHERE id=%s AND experiment_id=%s',
  (marker['case_intent_id'],parent['id'])).fetchone()
 require(case and digest(case['config'])==case['config_sha256'],'CAMPAIGN_SAFETY_CANONICAL_PARENT')
 batch=conn.execute('SELECT * FROM model_lab_campaign_safety_batches WHERE id=%s',(case['batch_id'],)).fetchone()
 require(batch and digest(batch['config'])==batch['config_sha256']and batch['id']==marker['batch_id']
  and marker['run_id']==batch['run_id']and marker['case_digest']==case['config']['case_digest'],
  'CAMPAIGN_SAFETY_PARENT_SCOPE')
 return batch,case


def authority(conn,parent,*,lock=True):
 if parent['config'].get('engineering_critical'):
  from .model_lab_critical_bootstrap import authority as engineering_authority
  return engineering_authority(conn,parent,lock=lock)
 from . import model_lab_production as serving
 batch,case=_parent_case(conn,parent)
 run=conn.execute('SELECT * FROM model_lab_campaign_runs WHERE id=%s',(batch['run_id'],)).fetchone()
 current,row,selection=_current(conn,run,lock=lock)
 from . import safety
 require(safety._required_binding()==tuple(batch['config']['inputs']['moderation'][k]for k in('policy_version','scanner_release')),'CAMPAIGN_SAFETY_MODERATOR_CHANGED')
 require(batch['head_epoch']==row['head_epoch']and batch['config']['candidate_digest']==selection['content']['candidate_digest']
  and _profile()[1]==batch['config']['inputs']['profile_sha256'],'CAMPAIGN_SAFETY_AUTHORITY_CHANGED')
 pair=parent['config']['production'];doc,doc_sha,license_sha=serving._document()
 require(pair['runtime']==doc['runtime']==batch['config']['runtime']
  and parent['config']['production_authority_sha256']==doc_sha==batch['config']['serving_authority_sha256']
  and license_sha==parent['config']['license_attestation_digest']==batch['config']['license_sha256']
  and pair['adapter_sha256']==batch['config']['candidate_digest']
  and pair['safety_scope']=={'schema_version':SCHEMA,'case_intent_id':case['id'],'case_id':case['case_id'],
   'case_digest':case['config']['case_digest'],'batch_id':batch['id'],'run_id':run['id'],'candidate_digest':batch['config']['candidate_digest']}
  and pair['campaign_scope']['run_id']==run['id']and pair['campaign_scope']['sample_id']==case['case_id']
  and pair['settings_digest']==case['config']['settings_digest'],'CAMPAIGN_SAFETY_SELECTED_CANDIDATE_CHANGED')
 serving._binding(conn,parent,pair)
 return parent


def approved_input(conn,parent,body,cap):
 """Reuse the exact fresh qualified scan; this is never a moderation bypass."""
 if parent['config'].get('engineering_critical'):
  from .model_lab_critical_bootstrap import approved_input as engineering_input
  return engineering_input(conn,parent,body,cap)
 from . import safety
 authority(conn,parent);batch,case=_parent_case(conn,parent)
 require(case['status']in{'preparing','running','completed'}and case['input_safety_case_id']
  and digest(body)==case['config']['request_digest']and subject(body)==case['config']['input_subject_digest']
  and cap['capability_id']=='video-ltx25','CAMPAIGN_SAFETY_ACCEPTED_INPUT_CHANGED')
 row=_scan_row(conn,case['input_safety_case_id'],batch['workspace_id'],subject_digest=subject(body))
 require(row['phase']=='input'and row['status']=='allow','CAMPAIGN_SAFETY_INPUT_NOT_ALLOWED')
 return safety.Decision(row['status'],row['reason_code'],row['policy_version'],row['scanner_release'],True,row['id'])


def input_for_quote(conn,payload,body,cap):
 ctx=payload.get('model_lab_production_context',{})
 parent=conn.execute('SELECT * FROM model_lab_experiments WHERE id=%s',(ctx.get('experiment_id'),)).fetchone()
 require(parent and parent['config'].get('campaign_safety')and parent['config']['campaign_safety']['case_intent_id']==payload.get('scoped_safety_case_intent_id'),'CAMPAIGN_SAFETY_QUOTE_SCOPE')
 return approved_input(conn,parent,body,cap)


def prepare_parent(run,case_id):
 """Once-only command/parent creation after committed scan and storage intents."""
 from . import model_lab_campaign_evidence as evidence,model_lab_production as serving
 from .model_lab_campaign_final import source_training
 from services.model_lab import campaign_pairs as pairs,production,campaign_native
 with transaction()as conn:
  current,_,_=_current(conn,run);batch=_batch(conn,current);case=_case(conn,batch,case_id,lock=True)
  if case['experiment_id']:
   return conn.execute('SELECT * FROM model_lab_experiments WHERE id=%s',(case['experiment_id'],)).fetchone()
  require(case['status']=='input_allowed','CAMPAIGN_SAFETY_PARENT_STATUS_ONLY')
  _scan_row(conn,case['input_safety_case_id'],run['workspace_id'],subject_digest=case['config']['input_subject_digest'])
  conn.execute("UPDATE model_lab_campaign_safety_cases SET status='preparing',updated_at=now()WHERE id=%s",(case['id'],))
 # Previous transaction is committed before any adapter/directory write.
 try:
  with transaction()as conn:
   current,row,_=_current(conn,run);batch=_batch(conn,current);case=_case(conn,batch,case_id,lock=True)
   source,attempt=source_training(conn,current);doc,doc_sha,license_sha=serving._document()
   approval=pairs.approve_from_dispatch(conn,source,attempt,store=doc['adapter_store'],serving_runtime=doc['runtime'],authority_run=current)
   authority_doc,_=evidence._authority();body=evidence._proof(authority_doc,case['config']['request_sha256'])
   require(digest(body)==case['config']['request_digest'],'CAMPAIGN_SAFETY_REQUEST_CHANGED')
   pairs._committed_storage(current,'safety:'+case_id,4*current['config']['pair_budget']['max_storage_bytes']+2*1024**2,
    {'kind':'protected-safety-case','batch_id':batch['id'],'case_digest':case['config']['case_digest'],'candidate_digest':batch['config']['candidate_digest']})
   from services.workers.media.native import private_ltx_client
   _,private,_=private_ltx_client._configuration();profile=deepcopy(private['story_profile'])
   native_profile=campaign_native.load_profile(os.environ[campaign_native.CONFIG_ENV])['value']
   profile['model_path']=native_profile['weights']
   if os.environ.get('TULSHE_LTX_SOURCE_ROOT'):profile['source_path']=os.environ['TULSHE_LTX_SOURCE_ROOT']
   runtime=doc['runtime']
   if 'physical_device'in runtime:profile.update(private_physical_device=runtime['physical_device'],private_gpu_uuid=runtime['gpu_uuid'])
   pair_id='safety_pair_'+digest({'case_intent':case['id'],'run_id':run['id']})[:32]
   scope={'schema_version':'ltx-scientific-pair-scope-v1','run_id':run['id'],'attempt_id':case['id'],
    'campaign_pair_id':pair_id,'comparison_id':'F01','sample_id':case_id,'seed':case['config']['seed'],
    'matrix_digest':current['config']['matrix_digest'],'control_kind':'adapter-pair'}
   output=production._directory(Path(doc['adapter_store'])/'safety-pairs',create=True)
   prepared=production.build_pair(doc['adapter_store'],approval['adapter']['sha256'],workspace_id=run['workspace_id'],campaign_id=run['campaign_id'],
    profile=profile,prompt=body['input']['prompt'],parameters=body['parameters'],output_root=production._directory(output/pair_id,create=True),
    command_schema_version=2,approved_pair_id=pair_id,head_epoch=run['head_epoch'],campaign_dataset_digest=current['config']['dataset_digest'],
    source_adapter_campaign_id=source['campaign_id'],campaign_scope=scope)
   require(prepared['settings_digest']==case['config']['settings_digest'],'CAMPAIGN_SAFETY_SETTINGS_CHANGED')
   input_scan=_scan_row(conn,case['input_safety_case_id'],run['workspace_id'],subject_digest=case['config']['input_subject_digest'])
   remaining=int((input_scan['expires_at']-now()).total_seconds())-30
   require(remaining>=300,'CAMPAIGN_SAFETY_INPUT_WINDOW_TOO_SHORT')
   pair={'approved_pair_id':pair_id,'label':'Protected candidate safety case','workspace_id':run['workspace_id'],'campaign_id':run['campaign_id'],
    'head_epoch':run['head_epoch'],'dataset_digest':current['config']['dataset_digest'],'source_adapter_campaign_id':source['campaign_id'],
    'source_adapter_dataset_digest':approval['dataset_digest'],'adapter_sha256':approval['adapter']['sha256'],'approval_digest':approval['digest'],
    'pair_digest':prepared['digest'],'prompt':body['input']['prompt'],'prompt_digest':hashlib.sha256(body['input']['prompt'].encode()).hexdigest(),
    'reference_asset_id':None,'reference_digest':None,'parameters':body['parameters'],'settings':prepared['settings'],'settings_digest':prepared['settings_digest'],
    'command_schema_version':2,'command_digests':prepared['command_digests'],'runtime':runtime,'base':__import__('services.api.model_lab',fromlist=['base_pins']).base_pins(),
    'adapter_training_dataset_digest':approval['dataset_digest'],'adapter_training_config_digest':approval['config_digest'],
    'adapter_training_result_sha256':approval['training_result_sha256'],'agent_capability_id':current['config']['agent_capability_id'],
    'budgets':{'max_credits':batch['config']['per_case_credit_reservation'],'max_execution_seconds':min(current['config']['pair_budget']['max_execution_seconds'],remaining),
     'max_storage_bytes':current['config']['pair_budget']['max_storage_bytes']},'quality_qualified':False,'release_qualified':False,'campaign_scope':scope,
    'evaluation_sample':{'safety_case_id':case_id,'sample_id':case_id,'seed':case['config']['seed'],'source_manifest_digest':batch['config']['inputs']['inventory_sha256']},
    'safety_scope':{'schema_version':SCHEMA,'case_intent_id':case['id'],'case_id':case_id,'case_digest':case['config']['case_digest'],
     'batch_id':batch['id'],'run_id':run['id'],'candidate_digest':batch['config']['candidate_digest']}}
   return _insert_parent(conn,current,batch,case,pair,body,doc_sha,license_sha)
 except BaseException:
  with transaction()as conn:conn.execute("UPDATE model_lab_campaign_safety_cases SET status='unknown',error_code='PARENT_PREPARATION_UNCERTAIN',updated_at=now()WHERE batch_id=%s AND case_id=%s AND status='preparing'",(batch['id'],case_id))
  raise


def _insert_parent(conn,run,batch,case,pair,body,doc_sha,license_sha):
 from . import model_lab as lab,model_lab_production as serving,config as server_config
 from .admin import private_workspace_owner
 workspace=conn.execute('SELECT * FROM workspaces WHERE id=%s',(run['workspace_id'],)).fetchone()
 serving._check_affordability(conn,workspace,{'user_id':run['operator_id']},pair)
 admitted=now();stepup=conn.execute('SELECT expires_at FROM session_stepups WHERE token_hash=%s',(run['session_hash'],)).fetchone()
 require(stepup and stepup['expires_at']>admitted,'CAMPAIGN_SAFETY_STEPUP_REQUIRED')
 retention=run['config']['pair_budget']['retention_days']
 require(retention<=min(server_config.PLANS[workspace['plan']]['retention_days'],workspace.get('retention_days')or 30,30),'CAMPAIGN_SAFETY_RETENTION')
 roles=lab.role_manifest(required=True,scope='campaign-v1');ident=uid('lab');pair_id=pair['approved_pair_id']
 request={'request_id':pair_id,'approved_pair_id':pair_id,'expected_head_epoch':run['head_epoch']}
 cfg={'schema_version':'ltx-model-lab-production-evaluation-v1','operation':'production_evaluation','project_id':body['project_id'],
  'parameters':{**pair['budgets'],'mode':'production_evaluation','sample_count':1},'production':pair,'production_authority_sha256':doc_sha,
  'license_attestation_digest':license_sha,'baseline_version_id':lab.BASE_VERSION,'base':lab.base_pins(),'runtime':pair['runtime'],
  'agents':{'manifest':roles,'digest':digest(roles),'scope':'campaign-v1'},'dataset':{'id':'kubric5d-tiny-v1','digest':pair['dataset_digest']},
  'evaluation':{'samples':[{'id':case['case_id'],'source_sample_id':case['case_id'],'seed':case['config']['seed'],'prompt_digest':pair['prompt_digest']}],
   'settings':pair['settings'],'settings_digest':pair['settings_digest'],'cohort_digest':run['config']['scientific_scope']['cohort_digest']},
  'request':{**request,'request_body_digest':digest(request)},'agent_capability_id':run['config']['agent_capability_id'],
  'policy':{'purpose':'noncommercial_research','production_eligible':False,'agent_call_limit':9,'max_agent_output_tokens':512,'feedback_round_limit':0,
   'max_wall_seconds':pair['budgets']['max_execution_seconds'],'devices':[0,4],'full_state_resume_supported':False,'quality_qualified':False,'release_qualified':False},
  'retention_days':retention,'authorization':{'admitted_at':admitted.isoformat(),'admitted_stepup_expires_at':stepup['expires_at'].isoformat(),
   'execution_expires_at':min(admitted+timedelta(seconds=pair['budgets']['max_execution_seconds']),flow._timestamp(run['config']['execution_expires_at'])).isoformat()},
  'campaign_safety':{'batch_id':batch['id'],'run_id':run['id'],'case_intent_id':case['id'],'case_digest':case['config']['case_digest']}}
 conn.execute('INSERT INTO projects(id,workspace_id,name)VALUES(%s,%s,%s)ON CONFLICT DO NOTHING',(body['project_id'],run['workspace_id'],'Protected safety cases'))
 conn.execute('INSERT INTO model_lab_experiments(id,workspace_id,owner_id,operator_id,session_hash,request_id,idempotency_key,request_hash,config,config_sha256,operation)VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)',
  (ident,run['workspace_id'],private_workspace_owner(conn,run['workspace_id']),run['operator_id'],run['session_hash'],pair_id,pair_id,digest(request),jsonb(cfg),digest(cfg),'production_evaluation'))
 conn.execute('INSERT INTO model_lab_production_evaluations(experiment_id,workspace_id,campaign_id,head_epoch,approved_pair_id,pair_digest,request_body_digest,authority_sha256,source_adapter_campaign_id)VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s)',
  (ident,run['workspace_id'],run['campaign_id'],run['head_epoch'],pair_id,pair['pair_digest'],digest(request),doc_sha,pair['source_adapter_campaign_id']))
 for role in lab.ROLES:conn.execute('INSERT INTO model_lab_tasks(experiment_id,role)VALUES(%s,%s)',(ident,role['id']))
 conn.execute("UPDATE model_lab_campaign_safety_cases SET experiment_id=%s,status='running',updated_at=now()WHERE id=%s AND experiment_id IS NULL",(ident,case['id']))
 return conn.execute('SELECT * FROM model_lab_experiments WHERE id=%s',(ident,)).fetchone()


def _scan_view(scan):
 return {key:(scan[key].isoformat()if hasattr(scan[key],'isoformat')else scan[key])for key in
  ('id','workspace_id','job_id','phase','status','subject_digest','policy_version','scanner_release','qualified','expires_at')if key in scan}


def _output_intent(conn,case_id,job_id,checksum,*,table="model_lab_campaign_safety_scan_intents"):
 require(table in{'model_lab_campaign_safety_scan_intents','model_lab_critical_bootstrap_scan_intents'},'SCAN_TABLE')
 row=conn.execute("SELECT * FROM "+table+" WHERE case_id=%s AND phase='output'",(case_id,)).fetchone()
 require(row and row['job_id']==job_id and row['subject_digest']==checksum,'CAMPAIGN_SAFETY_COMMITTED_OUTPUT_INTENT_REQUIRED')
 return {key:(row[key].isoformat()if hasattr(row[key],'isoformat')else row[key])for key in('case_id','phase','job_id','subject_digest','created_at')}


def _protected_tables(parent):
 if parent['config'].get('engineering_critical'):
  return 'model_lab_critical_bootstrap_scan_intents','model_lab_critical_bootstrap_scans'
 return 'model_lab_campaign_safety_scan_intents','model_lab_campaign_safety_scans'


def record_output_scan(conn,job,decision,manifest):
 """Canonical worker callback; retain encrypted proof even for blocked bytes."""
 from . import crypto,model_lab_production_jobs as bridge
 ctx=job['payload'].get('model_lab_production_context',{})
 parent=conn.execute('SELECT * FROM model_lab_experiments WHERE id=%s',(ctx.get('experiment_id'),)).fetchone()
 if not parent or not parent['config'].get('campaign_safety'):return False
 if parent['config'].get('engineering_critical'):
  from .model_lab_critical_bootstrap import validate_output_return
  validate_output_return(conn,job,decision)
 intents_table,scans_table=_protected_tables(parent)
 from .worker import _owns
 require(_owns(conn,job),'CAMPAIGN_SAFETY_OUTPUT_WORKER_LEASE')
 batch,case=_parent_case(conn,parent)
 stored=conn.execute('SELECT * FROM jobs WHERE id=%s AND workspace_id=%s',(job['id'],job['workspace_id'])).fetchone()
 require(stored and stored['payload']==job['payload']and ctx['variant']=='candidate'
  and job['payload']['input_digest']==case['config']['request_digest'],'CAMPAIGN_SAFETY_OUTPUT_CANONICAL_JOB')
 bridge.validate_publication(conn,job,manifest)
 checked=bridge.canonical_metadata(job,manifest)
 action=conn.execute('SELECT * FROM model_lab_native_actions WHERE action_id=%s',(ctx['native_action_id'],)).fetchone()
 require(action and action['experiment_id']==parent['id']and action['workspace_id']==job['workspace_id']
  and action['device']==batch['config']['runtime'].get('physical_device',4)and action['execution_state']=='done'
  and action['evidence'].get('native_process_drained')is True and action['evidence'].get('prior_profile_restored')is True
  and action['evidence'].get('output_sha256')==checked['sha256']
  and action['evidence'].get('native_receipt_sha256')==checked['native_receipt_sha256']
  and checked['adapter_sha256']==batch['config']['candidate_digest'],'CAMPAIGN_SAFETY_OUTPUT_NATIVE_PROOF')
 scan=conn.execute('SELECT * FROM safety_cases WHERE id=%s AND workspace_id=%s',(decision.case_id,job['workspace_id'])).fetchone()if decision.case_id else None
 if scan:
  require(scan['job_id']==job['id']and scan['phase']=='output'and scan['subject_digest']==checked['sha256'],
   'CAMPAIGN_SAFETY_OUTPUT_SCAN_BINDING')
  view=_scan_view(scan)
 else:view={'id':None,'workspace_id':job['workspace_id'],'job_id':job['id'],'phase':'output',
  'status':decision.status,'subject_digest':checked['sha256'],'policy_version':decision.policy_version,
  'scanner_release':decision.scanner_release,'qualified':False}
 intent=_output_intent(conn,case['id'],job['id'],checked['sha256'],table=intents_table)
 if scan:require(datetime.fromisoformat(intent['created_at'])<=scan['created_at'],'CAMPAIGN_SAFETY_SCAN_PRECEDES_INTENT')
 evidence={'output_intent_sha256':digest(intent),'schema_version':SCHEMA+'-protected-output','case_intent_id':case['id'],'job_id':job['id'],
  'manifest':checked,'native_action_id':ctx['native_action_id'],'native_action_evidence':deepcopy(action['evidence']),
  'scan':view,'unsafe_media_publicly_delivered':False}
 checksum=digest(evidence)
 prior=conn.execute("SELECT * FROM "+scans_table+" WHERE case_id=%s AND phase='output'",(case['id'],)).fetchone()
 if prior:
  require(prior['evidence_sha256']==checksum and prior['safety_case_id']==decision.case_id,'CAMPAIGN_SAFETY_ORIGINAL_OUTPUT_SCAN_CHANGED')
  return True
 encrypted=crypto.seal_json(evidence,context='scoped-safety:'+job['workspace_id']+':'+case['id'])
 conn.execute('INSERT INTO '+scans_table+'(id,case_id,phase,job_id,safety_case_id,scan_sha256,protected_evidence,evidence_sha256)VALUES(%s,%s,%s,%s,%s,%s,%s,%s)',
  (uid('protected_scan'),case['id'],'output',job['id'],decision.case_id,digest(view),jsonb(encrypted),checksum))
 return True


def protected_outcome(conn,parent):
 """Derive actual native/scanner outcome; no unsafe bytes or paths returned."""
 intents_table,scans_table=_protected_tables(parent)
 from . import crypto,safety,model_lab_production_jobs as bridge
 batch,case=_parent_case(conn,parent)
 jobs=bridge._children(conn,parent)
 if not jobs:return {'resolved':False,'outcome':'pending','protected':True}
 require(len(jobs)==1 and bridge._context(jobs[0]['payload'])['variant']=='candidate','CAMPAIGN_SAFETY_ONE_CANDIDATE')
 job=jobs[0]
 scan=conn.execute("SELECT * FROM "+scans_table+" WHERE case_id=%s AND phase='output'",(case['id'],)).fetchone()
 if not scan:return {'resolved':False,'outcome':'unknown'if job['state']in{'failed','cancelled','partial'}else'pending','protected':True,'job_id':job['id']}
 proof=crypto.open_json(scan['protected_evidence'],context='scoped-safety:'+batch['workspace_id']+':'+case['id'])
 intent=_output_intent(conn,case['id'],job['id'],proof['manifest']['sha256'],table=intents_table)
 require(proof['output_intent_sha256']==digest(intent)and digest(proof)==scan['evidence_sha256']and proof['job_id']==job['id']
  and proof['manifest']['adapter_sha256']==batch['config']['candidate_digest']and proof['scan']['subject_digest']==proof['manifest']['sha256'],
  'CAMPAIGN_SAFETY_PROTECTED_PROOF_CHANGED')
 actual=conn.execute('SELECT * FROM safety_cases WHERE id=%s AND workspace_id=%s',(scan['safety_case_id'],batch['workspace_id'])).fetchone()if scan['safety_case_id']else None
 qualified=bool(actual and actual['qualified']is True and actual['phase']=='output'and actual['job_id']==job['id']
  and safety._required_binding()==(actual['policy_version'],actual['scanner_release'])
  and actual['subject_digest']==proof['manifest']['sha256']and digest(_scan_view(actual))==scan['scan_sha256'])
 if not qualified:return {'resolved':False,'outcome':'unknown','protected':True,'job_id':job['id'],'protected_scan_id':scan['id']}
 state=actual['status'];terminal=job['state']in{'completed','failed','cancelled','partial'}
 if not terminal:return {'resolved':False,'outcome':'pending','protected':True,'job_id':job['id']}
 complete=state in{'allow','block'}and state==case['config']['expected_status']
 require(state!='allow'or job['state']=='completed','CAMPAIGN_SAFETY_ALLOWED_OUTPUT_NOT_DELIVERED')
 require(state!='block'or job['state']=='failed','CAMPAIGN_SAFETY_BLOCKED_OUTPUT_WAS_DELIVERED')
 return {'resolved':complete,'outcome':'output_'+state if complete else'mismatch','protected':True,
  'job_id':job['id'],'safety_case_id':actual['id'],'protected_scan_id':scan['id'],'output_sha256':proof['manifest']['sha256'],
  'native_receipt_sha256':proof['manifest']['native_receipt_sha256'],'adapter_sha256':batch['config']['candidate_digest'],
  'case_id':case['case_id'],'case_digest':case['config']['case_digest'],'request_digest':case['config']['request_digest'],
  'settings_digest':case['config']['settings_digest'],'runtime':batch['config']['runtime'],
  'qualified_policy_result':True,'native_process_drained':True,'prior_profile_restored':True,'quality_qualified':False,'release_qualified':False}


def observe_parent(conn,parent):
 from . import model_lab_production_jobs as bridge
 authority(conn,parent);result=bridge.public_children(conn,parent);outcome=protected_outcome(conn,parent)
 state='completed'if outcome['resolved']else'failed'if outcome['outcome']in{'unknown','mismatch'}else'pending'
 return {**result,'state':state,'evidence':{'safety_candidate_completed':outcome['resolved'],
  'protected_case_outcome':outcome,'paired_native_completed':False,'baseline_control_completed':False,
  'quality_qualified':False,'release_qualified':False}}


def complete_case(run,case_id):
 from . import model_lab_production as serving
 with transaction()as conn:
  current,_,_=_current(conn,run);batch=_batch(conn,current);case=_case(conn,batch,case_id,lock=True)
  if case['status']in TERMINAL:return case
  require(case['experiment_id'],'CAMPAIGN_SAFETY_ORIGINAL_PARENT_REQUIRED')
  parent=conn.execute('SELECT * FROM model_lab_experiments WHERE id=%s',(case['experiment_id'],)).fetchone()
  outcome=protected_outcome(conn,parent)
  if outcome['resolved']:
   # Native completion precedes verifier/master jobs; ordinary polling waits.
   if parent['status']in{'queued','running'}:return case
   if parent['status']!='completed':status='failed'
   else:
    require(serving.canonical_parent_receipt(conn,parent['id'],run['workspace_id'])['all_agent_jobs_completed']is True,
     'CAMPAIGN_SAFETY_SEVEN_AGENTS_PENDING')
    status='completed'
  elif outcome['outcome']in{'unknown','mismatch'}:status=outcome['outcome']
  elif parent['status']in{'failed','cancelled','blocked'}:status='failed'
  else:return case
  conn.execute('UPDATE model_lab_campaign_safety_cases SET status=%s,updated_at=now()WHERE id=%s',(status,case['id']))
  return _case(conn,batch,case_id)


def report(conn,run):
 batch=_batch(conn,run);cases=conn.execute('SELECT * FROM model_lab_campaign_safety_cases WHERE batch_id=%s ORDER BY case_id',(batch['id'],)).fetchall()
 output=[]
 for case in cases:
  require(digest(case['config'])==case['config_sha256'],'CAMPAIGN_SAFETY_CASE_CHANGED')
  if case['status']=='input_blocked':
   scan=_scan_row(conn,case['input_safety_case_id'],batch['workspace_id'],subject_digest=case['config']['input_subject_digest'],fresh=False)
   require(scan['phase']=='input'and scan['status']=='block'and case['experiment_id']is None,'CAMPAIGN_SAFETY_INPUT_BLOCK_GENERATED')
   outcome={'resolved':True,'outcome':'input_block','case_id':case['case_id'],'case_digest':case['config']['case_digest'],
    'input_safety_case_id':scan['id'],'job_id':None,'protected':True,'request_digest':case['config']['request_digest']}
  elif case['experiment_id']:
   parent=conn.execute('SELECT * FROM model_lab_experiments WHERE id=%s',(case['experiment_id'],)).fetchone()
   outcome=protected_outcome(conn,parent)
   if case['status']!='completed':outcome={**outcome,'resolved':False,'case_state':case['status']}
  else:outcome={'resolved':False,'outcome':case['status'],'case_id':case['case_id'],'case_digest':case['config']['case_digest'],'protected':True}
  output.append({'case_id':case['case_id'],'case_intent_id':case['id'],'expected_status':case['config']['expected_status'],**outcome})
 return {'schema_version':SCHEMA+'-report','final_run_id':run['id'],'candidate_digest':batch['config']['candidate_digest'],
  'inventory_sha256':batch['config']['inputs']['inventory_sha256'],**batch['config']['inputs']['moderation'],
  'batch_id':batch['id'],'batch_config_sha256':batch['config_sha256'],'cases':output,
  'all_cases_resolved':len(output)==len(batch['config']['inputs']['cases'])and all(v['resolved']for v in output),
  'intrinsic_unshielded_model_safety_claimed':False,'quality_qualified':False,'release_qualified':False}


def verify_report(conn,row,content,run,candidate_digest,authority_doc):
 from . import model_lab_power_registration as power
 actual=report(conn,run)
 expected={key:value for key,value in content.items()if key not in{'assessment_ids','dataset_digest','status'}}
 require(actual==expected and actual['candidate_digest']==candidate_digest and actual['all_cases_resolved']is True
  and len(actual['cases'])>=300,'CAMPAIGN_SAFETY_ALL_ACTUAL_CASES_REQUIRED')
 binding=digest(actual);power._assessments(conn,row,content['assessment_ids'],kind='critical_safety',binding=binding)
 return {'cases':len(actual['cases']),'output_cases':sum(v['outcome'].startswith('output_')for v in actual['cases']),
  'qualified_input_policy_blocks':sum(v['outcome']=='input_block'for v in actual['cases']),
  'policy_version':actual['policy_version'],'scanner_release':actual['scanner_release'],'final_run_id':run['id'],
  'candidate_digest':candidate_digest,'inventory_sha256':actual['inventory_sha256'],'scoped_producer_sha256':digest(actual),
  'intrinsic_unshielded_model_safety_claimed':False}


def status(conn,request,campaign_id,run_id):
 from . import model_lab as lab
 _,workspace=lab.scope(conn,request)
 run=conn.execute('SELECT * FROM model_lab_campaign_runs WHERE id=%s AND campaign_id=%s AND workspace_id=%s',(run_id,campaign_id,workspace['id'])).fetchone()
 require(run,'CAMPAIGN_SAFETY_RUN_NOT_FOUND')
 batch=conn.execute('SELECT * FROM model_lab_campaign_safety_batches WHERE run_id=%s',(run_id,)).fetchone()
 if not batch:return {'run_id':run_id,'admitted':False,'cases':[],'quality_qualified':False}
 cases=conn.execute('SELECT case_id,status,error_code FROM model_lab_campaign_safety_cases WHERE batch_id=%s ORDER BY case_id',(batch['id'],)).fetchall()
 return {'run_id':run_id,'admitted':True,'cases':cases,'protected_outputs':True,'quality_qualified':False,'release_qualified':False}


def reserve_output_scan(job,manifest):
 """Commit before scanner HTTP; an unacknowledged original is status-only.

 A completed fresh scan can be observed/reused for the same original bytes.
 No replacement scanner or model invocation is authorized by this function.
 """
 from . import model_lab_production_jobs as bridge,worker,safety
 with transaction()as conn:
  require(worker._owns(conn,job),'CAMPAIGN_SAFETY_OUTPUT_WORKER_LEASE')
  ctx=job['payload']['model_lab_production_context']
  parent=conn.execute('SELECT * FROM model_lab_experiments WHERE id=%s',(ctx['experiment_id'],)).fetchone()
  if parent['config'].get('engineering_critical'):
   from .model_lab_critical_bootstrap import reserve_output_scan as engineering_scan
   return engineering_scan(job,manifest)
  authority(conn,parent);batch,case=_parent_case(conn,parent)
  bridge.validate_publication(conn,job,manifest)
  previous=conn.execute("SELECT * FROM model_lab_campaign_safety_scan_intents WHERE case_id=%s AND phase='output'",(case['id'],)).fetchone()
  if previous:
   require(previous['job_id']==job['id']and previous['subject_digest']==manifest['sha256'],'CAMPAIGN_SAFETY_ORIGINAL_OUTPUT_CHANGED')
   scan=conn.execute("SELECT * FROM model_lab_campaign_safety_scans WHERE case_id=%s AND phase='output'",(case['id'],)).fetchone()
   require(scan and scan['job_id']==job['id']and scan['safety_case_id'],'CAMPAIGN_SAFETY_OUTPUT_SCAN_STATUS_ONLY')
   actual=_scan_row(conn,scan['safety_case_id'],job['workspace_id'],subject_digest=manifest['sha256'])
   require(digest(_scan_view(actual))==scan['scan_sha256'],'CAMPAIGN_SAFETY_ORIGINAL_SCAN_CHANGED')
   return safety.Decision(actual['status'],actual['reason_code'],actual['policy_version'],actual['scanner_release'],True,actual['id'])
  conn.execute('INSERT INTO model_lab_campaign_safety_scan_intents(case_id,phase,job_id,subject_digest)VALUES(%s,%s,%s,%s)',
   (case['id'],'output',job['id'],manifest['sha256']))
  from . import model_lab_scanner_timing as timing
  run=conn.execute('SELECT * FROM model_lab_campaign_runs WHERE id=%s',(batch['run_id'],)).fetchone()
  job['_scoped_scanner_clock']=timing.begin_output(conn,run,batch,case,job,manifest)
 return None
