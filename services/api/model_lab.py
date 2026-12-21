"""Workspace-scoped, immutable pilot model-lab control plane.

This module never runs a GPU or executes text supplied by an agent. Native
attempts remain fenced metadata for the reviewed executor/controller bridge.
"""
from copy import deepcopy
from datetime import datetime, timedelta
import re
from fastapi import HTTPException
from . import config, identity, operations, crypto
from .db import transaction, jsonb, uid, digest, audit, now
from .errors import fail
from . import model_lab_metrics as metrics
from services.workers.media.native import conditioned_ltx_profile as base

SCHEMA='ltx-model-lab-v1'
BASE_VERSION='ltx25-base-49b093a3'
DATASET_ID='ltx-original-shapes-v1'
ROLES=[{'id':key,'role':key,'label':label}for key,label in [
 ('data_developer','Data developer'),('training_developer','Training developer'),('evaluation_developer','Evaluation developer'),
 ('data_verifier','Data verifier'),('training_verifier','Training verifier'),('evaluation_verifier','Evaluation verifier'),('master','Master reviewer')]]
ROLE_IDS={r['id']for r in ROLES}
TERMINAL={'cancelled','completed','failed','blocked'}
DEFAULTS={'mode':'lora','dataset_id':DATASET_ID,'steps':2,'rank':2,'seed':42,'evaluation_seeds':[42,43],'sample_count':2,'learning_rate':0.0001,'batch_size':1,'gradient_accumulation_steps':1,'width':320,'height':320,'num_frames':17,'frame_rate':24,'max_execution_seconds':1800,'max_storage_bytes':1073741824,'max_credits':500}
BOUNDS={'steps':{'min':1,'max':4},'rank':{'options':[2,4]},'seed':{'options':[42]},'evaluation_seeds':{'options':[[42,43]]},'sample_count':{'options':[2,4]},'learning_rate':{'options':[0.00005,0.0001]},'batch_size':{'options':[1]},'gradient_accumulation_steps':{'options':[1]},'width':{'options':[320]},'height':{'options':[320]},'num_frames':{'options':[17]},'frame_rate':{'options':[24]},'max_execution_seconds':{'options':[1800]},'max_storage_bytes':{'options':[1073741824]},'max_credits':{'min':1,'max':500},'modes':[{'id':'lora','label':'Bounded LoRA','available':False},{'id':'reference_lora','label':'Reference LoRA','available':False},{'id':'full','label':'Full fine-tuning','available':False,'reason':'Full-state LTX training has not been qualified on the two-A100 deployment.'}]}
PIN_KEYS={'runtime_image_digest','executor_digest','evaluation_digest','dataset_digest','license_attestation_digest','rights_attestation_digest'}
ID=re.compile(r'^[A-Za-z0-9][A-Za-z0-9_.:-]{0,159}$')
SHA=re.compile(r'^[0-9a-f]{64}$')

def readiness():
 try:
  from services.model_lab.runtime import readiness as configured
  value=configured()
 except (ImportError,ValueError,OSError):return {'enabled':False,'reason':'The reviewed model-lab runtime and attestations have not been configured.','pins':{},'modes':{}}
 if type(value)is not dict:return {'enabled':False,'reason':'The model-lab readiness record is invalid.','pins':{},'modes':{}}
 return value

def runtime_pins(value):
 pins=value.get('pins',{})
 if type(pins)is not dict or not PIN_KEYS<=set(pins):fail(503,'model_lab_runtime_unavailable','A complete reviewed runtime, evaluation and rights record is required.')
 for key in PIN_KEYS:
  raw=pins[key]
  if not isinstance(raw,str)or not (SHA.fullmatch(raw)or key=='runtime_image_digest'and re.fullmatch(r'sha256:[0-9a-f]{64}',raw)):fail(503,'model_lab_runtime_unavailable','The reviewed model-lab runtime identity is invalid.')
 return {key:pins[key]for key in sorted(PIN_KEYS)}

def dataset_manifest():
 try:
  from ml.ltx_lab.dataset import dataset_manifest as configured
  return configured()
 except ImportError:
  return {'id':DATASET_ID,'digest':digest({'id':DATASET_ID,'schema':'pending-original-procedural-fixture-v1'}),'train':[],'eval':[],'rights':{'license':'CC0-1.0','status':'pending','purpose':'noncommercial-pilot'}}

def base_pins():
 return {**base.snapshot_manifest(),'native_source_revision':base.NATIVE_SOURCE_REVISION,'license':'LTX-2.x community / approved noncommercial pilot; no commercial release grant'}

def role_manifest(*,required=False,scope=None):
 try:
  from services.model_lab.roles import manifest
  rows=manifest()if scope is None else manifest(scope)
  if len(rows)!=7 or {r['id']for r in rows}!=ROLE_IDS or any(not SHA.fullmatch(r['skill_sha256'])for r in rows):raise ValueError('MODEL_LAB_ROLE_MANIFEST')
  return rows
 except (ImportError,OSError,ValueError):
  if required:fail(503,'model_lab_skills_unavailable','The seven reviewed application-agent skills must be installed before admission.')
  return [{**r,'skill_available':False}for r in deepcopy(ROLES)]

def candidate_id(row):
 if row.get('operation')in {'production_evaluation','engineering_bootstrap'}:return None
 return 'ltx25-candidate-'+row['id']

def scope(conn,request,*,write=False):
 user,workspace=identity.scoped(conn,request,write=write)
 if write:operations.staff_operator(conn,request)
 return user,workspace

def _authorization(conn,user,workspace):
 permitted=workspace['role']in {'owner','admin','editor'}and bool(user.get('is_staff'))
 reason=None
 if permitted:
  try:
   from .teams import require_stepup
   require_stepup(conn,user)
  except HTTPException:permitted=False;reason='Recent strong authentication is required.'
 else:reason='A current staff role and workspace editing permission are required.'
 available=readiness();enabled=available.get('enabled')is True
 return {'can_create':bool(permitted and enabled),'can_cancel':permitted,'can_review':permitted,'reason':reason or (None if enabled else available.get('reason','The native pilot is not ready.'))}

def public_versions(conn,workspace):
 return [{'id':BASE_VERSION,'label':'LTX 2.5 pinned base','kind':'baseline','state':'available','pins':base_pins()}]+[
  {**row,'label':'Experimental candidate '+row['experiment_id'][-8:]}for row in conn.execute('SELECT id,experiment_id,kind,state,pins,created_at FROM model_lab_versions WHERE workspace_id=%s ORDER BY created_at DESC LIMIT 100',(workspace,)).fetchall()]

def schema(conn,request):
 user,workspace=scope(conn,request);ready=readiness();manifest=dataset_manifest();bounds=deepcopy(BOUNDS)
 for mode in bounds['modes']:
  if mode['id']!='full':mode['available']=bool(ready.get('enabled')and ready.get('modes',{}).get(mode['id'])is True);mode['reason']=None if mode['available']else ready.get('reason','The reviewed native executor is not ready for this mode.')
 scenes=manifest.get('scenes',[]);train=[r for r in scenes if r['split']=='train'];evaluation=[r for r in scenes if r['split']=='evaluation']
 dataset={'id':DATASET_ID,'label':'Original procedural shapes pilot','digest':manifest['digest'],'split_digest':digest({'train':train,'eval':evaluation}),'counts':{'train':len(train),'evaluation':len(evaluation)},'rights':manifest.get('rights',{}),'train_eval_disjoint':bool(train and evaluation and not {r['scene_seed']for r in train}&{r['scene_seed']for r in evaluation}and not {r['character_id']for r in train}&{r['character_id']for r in evaluation}),'ready':bool(ready.get('enabled'))}
 return {'schema_version':SCHEMA,'authorization':_authorization(conn,user,workspace),'bounds':bounds,'defaults':deepcopy(DEFAULTS),'roles':role_manifest(),'metrics':deepcopy(metrics.DEFINITIONS),'versions':public_versions(conn,workspace['id']),'datasets':[dataset],'limitations':['Noncommercial original-synthetic pilot only; no automatic production deployment.','Full fine-tuning, full-state resume and perceptual quality are not qualified.','Credits are not an estimate of actual operating cost.','Unavailable metrics remain unavailable until independent evidence exists.']}

def validate_input(body):
 if type(body)is not dict or not set(body)<=(set(DEFAULTS)|{'request_id'}):fail(422,'model_lab_config_invalid','Unknown model-lab configuration fields.')
 result={**deepcopy(DEFAULTS),**deepcopy(body)}
 if not isinstance(result.get('request_id'),str)or not ID.fullmatch(result['request_id']):fail(422,'model_lab_request_invalid','Use a stable bounded request ID.')
 if result['mode']not in {'lora','reference_lora'}or result['dataset_id']!=DATASET_ID:fail(422,'model_lab_mode_unavailable','Only the reviewed original-data LoRA pilot is available.')
 for key,bound in BOUNDS.items():
  if key=='modes':continue
  value=result[key]
  expected_type=float if key=='learning_rate'else list if key=='evaluation_seeds'else int
  if type(value)is not expected_type or 'options'in bound and value not in bound['options']or 'min'in bound and not bound['min']<=value<=bound['max']:fail(422,'model_lab_bounds','The requested configuration exceeds the reviewed pilot bounds.')
 return result

def configuration(body,ready):
 params=validate_input(body);pins=runtime_pins(ready);manifest=dataset_manifest()
 if manifest.get('id')!=DATASET_ID or manifest.get('digest')!=pins['dataset_digest']:fail(503,'model_lab_dataset_changed','The reviewed original dataset identity changed.')
 settings={key:params[key]for key in ('width','height','num_frames','frame_rate','evaluation_seeds')}
 settings.update(conditioning_mode=params['mode'],sampler='8-step-unguided-video-only-Euler',generation_steps=8,
  objective='video-velocity-mse',objective_sigma=0.5,warmup_iterations=1)
 # Original generated fixture prompts are public, immutable evaluation inputs.
 samples=[];heldout=[r for r in manifest.get('scenes',[])if r['split']=='evaluation']
 if len(heldout)!=2:fail(503,'model_lab_dataset_changed','The original held-out cohort is incomplete.')
 for index in range(params['sample_count']):
  scene=heldout[index%2];seed=params['evaluation_seeds'][index//2]if params['sample_count']==4 else params['evaluation_seeds'][index%2]
  samples.append({'id':scene['sample_id']+'-seed-'+str(seed),'source_sample_id':scene['sample_id'],'scene_seed':scene['scene_seed'],'seed':seed,'prompt_digest':scene['prompt_digest']})
 evaluation={'samples':samples,'settings':settings,'settings_digest':digest(settings)};evaluation['cohort_digest']=digest({'dataset_digest':manifest['digest'],'samples':samples,'settings':settings})
 roles=role_manifest(required=True)
 return {'schema_version':SCHEMA,'parameters':{key:value for key,value in params.items()if key!='request_id'},'baseline_version_id':BASE_VERSION,'base':base_pins(),'runtime':pins,'agents':{'manifest':roles,'digest':digest(roles)},'dataset':{'id':DATASET_ID,'digest':manifest['digest'],'rights':manifest.get('rights',{})},'evaluation':evaluation,'policy':{'purpose':'noncommercial_research','production_eligible':False,'agent_call_limit':16,'max_agent_output_tokens':512,'feedback_round_limit':2,'max_wall_seconds':3600,'devices':[0,4],'full_state_resume_supported':False}}

def create(conn,request,body):
 user,workspace=scope(conn,request,write=True)
 from .admin import private_workspace_owner
 owner=private_workspace_owner(conn,workspace['id']);params=validate_input(body);key=request.headers.get('idempotency-key','')
 if not ID.fullmatch(key):fail(422,'idempotency_key_required','Use a stable bounded Idempotency-Key.')
 request_hash=digest({'workspace_id':workspace['id'],'parameters':params})
 conn.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s,0))',('model-lab:'+user['user_id']+':'+key,))
 prior=conn.execute('SELECT * FROM model_lab_experiments WHERE (operator_id=%s AND idempotency_key=%s) OR (workspace_id=%s AND request_id=%s) FOR UPDATE',(user['user_id'],key,workspace['id'],params['request_id'])).fetchall()
 if prior:
  if len(prior)!=1 or prior[0]['request_hash']!=request_hash or prior[0]['operator_id']!=user['user_id']or prior[0]['idempotency_key']!=key:fail(409,'idempotency_conflict','This request identity belongs to a different immutable experiment.')
  return public(conn,prior[0])
 ready=readiness()
 if ready.get('enabled')is not True or ready.get('modes',{}).get(params['mode'])is not True:fail(503,'model_lab_runtime_unavailable',ready.get('reason','The reviewed native pilot is not ready.'))
 value=configuration(params,ready);value['retention_days']=min(workspace.get('retention_days')or config.PLANS[workspace['plan']]['retention_days'],30);ident=uid('lab')
 stepup=conn.execute('SELECT expires_at FROM session_stepups WHERE token_hash=%s AND expires_at>clock_timestamp()',(user['token_hash'],)).fetchone()
 if not stepup:fail(403,'step_up_required','A current strong-authentication grant is required to delegate this bounded experiment.')
 admitted=now();value['authorization']={'admitted_at':admitted.isoformat(),'admitted_stepup_expires_at':stepup['expires_at'].isoformat(),'execution_expires_at':(admitted+timedelta(seconds=value['policy']['max_wall_seconds'])).isoformat()}
 row=conn.execute('INSERT INTO model_lab_experiments(id,workspace_id,owner_id,operator_id,session_hash,request_id,idempotency_key,request_hash,config,config_sha256) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *',(ident,workspace['id'],owner,user['user_id'],user['token_hash'],params['request_id'],key,request_hash,jsonb(value),digest(value))).fetchone()
 for role in ROLES:conn.execute('INSERT INTO model_lab_tasks(experiment_id,role) VALUES(%s,%s)',(ident,role['id']))
 event(conn,ident,'master','admitted',{'config_sha256':row['config_sha256']});audit(conn,workspace['id'],user['user_id'],'model_lab.created',ident,{'config_sha256':row['config_sha256']})
 return public(conn,row)

def event(conn,ident,role,kind,detail):
 conn.execute('INSERT INTO model_lab_events(experiment_id,role,kind,detail) VALUES(%s,%s,%s,%s)',(ident,role,kind,jsonb(detail)))

def _current(conn,ident,workspace):
 row=conn.execute('SELECT * FROM model_lab_experiments WHERE id=%s AND workspace_id=%s',(ident,workspace)).fetchone()
 if not row:fail(404,'model_lab_not_found','This experiment is unavailable in the current workspace.')
 return row

def release_gate(row,tasks,measurements,reviews,version):
 missing=['commercial_release_authorization','independent_perceptual_qualification']
 if row['status']!='completed':missing.append('completed_experiment')
 if not version:missing.append('actual_native_candidate')
 if any(task['status']!='completed'for task in tasks):missing.append('all_seven_agent_roles')
 for kind in ('quality','identity','motion','lip_sync','accessibility'):
  candidates=[r for r in reviews if r['kind']==kind and r['reviewer_id']!=row['operator_id']]
  if not candidates or candidates[-1]['decision']!='approve':missing.append('independent_'+kind+'_review')
 for metric in measurements:
  if metric['id']in {'identity_similarity','reference_similarity','motion_compliance','camera_compliance','temporal_consistency','prompt_adherence'}and(not metric['qualified']or metric['n']<metric['expected_n']):missing.append(metric['id'])
 return {'qualified':False,'production_eligible':False,'missing':missing,'reason':'This original-synthetic noncommercial pilot cannot authorize a commercial release.'}

def public(conn,row):
 tasks=conn.execute('SELECT role,status,summary,evidence,native_action_id,native_phase,updated_at FROM model_lab_tasks WHERE experiment_id=%s',(row['id'],)).fetchall()
 events=conn.execute('SELECT id,role,kind,detail,created_at FROM model_lab_events WHERE experiment_id=%s ORDER BY id',(row['id'],)).fetchall()
 records=[r['measurement']for r in conn.execute('SELECT measurement FROM model_lab_measurements WHERE experiment_id=%s ORDER BY sample_id,variant,metric_id',(row['id'],)).fetchall()]
 reviews=conn.execute('SELECT id,reviewer_id,kind,decision,evidence_id,config_sha256,created_at FROM model_lab_reviews WHERE experiment_id=%s ORDER BY created_at,id',(row['id'],)).fetchall()
 version=conn.execute('SELECT id,kind,state,pins FROM model_lab_versions WHERE experiment_id=%s',(row['id'],)).fetchone()
 agent_calls=conn.execute('SELECT c.id,c.slot,c.role,c.round,c.quote_id,c.job_id,c.credits,j.state,j.charge_state,j.charged_credits,j.released_credits FROM model_lab_agent_calls c LEFT JOIN jobs j ON j.id=c.job_id WHERE c.experiment_id=%s ORDER BY c.created_at,c.id',(row['id'],)).fetchall()
 summaries=metrics.aggregate(row['config'],records,candidate_id(row))
 agents=[{**role,**next((t for t in tasks if t['role']==role['id']),{'status':'pending','summary':'','evidence':{}}),'feedback':[e for e in events if e['role']==role['id']]}for role in ROLES]
 from . import model_lab_artifacts
 artifact_rows=model_lab_artifacts.public(row,conn=conn)if row['created_at']+timedelta(days=row['config'].get('retention_days',30))>now()else[]
 result={key:row[key]for key in ('id','request_id','status','config','config_sha256','cancel_requested','attempt','recovery_required','error_code','created_at','updated_at','finished_at')}|{'operation':row.get('operation','train_evaluate'),'baseline_version_id':BASE_VERSION,'candidate_version_id':version['id']if version else None,'agents':agents,'metrics':summaries,'measurements':records,'reviews':reviews,'decisions':[e for e in events if e['kind']=='master_decision'],'events':events,'agent_calls':agent_calls,'artifacts':artifact_rows,'credit_usage':{'ceiling':row['config']['parameters']['max_credits'],'admitted':sum(c['credits']for c in agent_calls),'charged':sum(c['charged_credits']or 0 for c in agent_calls),'held':sum(max(0,c['credits']-(c['charged_credits']or 0)-(c['released_credits']or 0))for c in agent_calls if c['job_id']),'operating_cost_usd':None},'release_gate':release_gate(row,tasks,summaries,reviews,version),'cost_status':'Credits are tracked separately; actual operating cost is unavailable without an approved cost source.'}
 if row.get('operation')=='production_evaluation':
  from . import model_lab_production_jobs
  result['production_jobs']=model_lab_production_jobs.public_children(conn,row)
  result['candidate_adapter_sha256']=row['config']['production']['adapter_sha256']
  result['source_adapter_campaign_id']=row['config']['production']['source_adapter_campaign_id']
  media_jobs=result['production_jobs']['jobs'].values()
  media_admitted=conn.execute("SELECT coalesce(sum(max_credits),0)n FROM jobs WHERE workspace_id=%s AND payload->>'internal_purpose'='model_lab_production'AND payload->'model_lab_production_context'->>'experiment_id'=%s",(row['workspace_id'],row['id'])).fetchone()['n']
  result['credit_usage']['admitted']+=media_admitted
  result['credit_usage']['charged']+=sum(j['charged_credits']for j in media_jobs)
  result['credit_usage']['held']+=sum(max(0,j['max_credits']-j['charged_credits']-j['released_credits'])for j in model_lab_production_jobs._children(conn,row)if j['charge_state']=='reserved')
  result['release_gate']={'qualified':False,'production_eligible':False,'missing':['curriculum_technique_matrix','qualified_primary_metric','independent_quality_reviews','release_rights'],
   'reason':'Private serving engineering qualification does not perform training, qualify model quality, close the curriculum or authorize release.'}
 from .model_lab_phase_timing import public_summary
 result['phase_timings']=public_summary(conn,row)
 return result

def artifact(conn,request,ident,filename):
 user,workspace=scope(conn,request);row=_current(conn,ident,workspace['id'])
 if user['user_id']not in {row['operator_id'],row['owner_id']}:operations.staff_operator(conn,request)
 if row['created_at']+timedelta(days=min(row['config'].get('retention_days',30),workspace.get('retention_days')or config.PLANS[workspace['plan']]['retention_days']))<=now():fail(404,'model_lab_artifact_unavailable','The workspace retention period for this artifact ended.')
 owners=conn.execute("SELECT m.user_id FROM memberships m JOIN users u ON u.id=m.user_id WHERE m.workspace_id=%s AND m.role='owner' AND u.deleted_at IS NULL",(workspace['id'],)).fetchall()
 if len(owners)!=1 or row['owner_id']!=owners[0]['user_id']:fail(404,'model_lab_artifact_unavailable','The original private model owner changed.')
 if conn.execute("SELECT 1 FROM rights_withdrawals WHERE kind='account' AND subject_id=%s",(row['owner_id'],)).fetchone():fail(404,'model_lab_artifact_unavailable','The original private model rights were withdrawn.')
 from . import model_lab_artifacts
 return model_lab_artifacts.read(row,filename,conn=conn)

def get(conn,request,ident=None,*,request_id=None):
 _,workspace=scope(conn,request)
 if request_id:
  row=conn.execute('SELECT * FROM model_lab_experiments WHERE workspace_id=%s AND request_id=%s',(workspace['id'],request_id)).fetchone()
  if not row:fail(404,'model_lab_not_found','No experiment has been recorded for this request in the current workspace.')
 else:row=_current(conn,ident,workspace['id'])
 return public(conn,row)

def listing(conn,request,limit=25):
 _,workspace=scope(conn,request)
 rows=conn.execute('SELECT * FROM model_lab_experiments WHERE workspace_id=%s ORDER BY created_at DESC,id DESC LIMIT %s',(workspace['id'],limit)).fetchall()
 return {'experiments':[public(conn,row)for row in rows],'next_cursor':None}

def cancel(conn,request,ident):
 user,workspace=scope(conn,request,write=True);row=_current(conn,ident,workspace['id'])
 if row['status']in TERMINAL:return public(conn,row)
 state='cancelled'if row['status']=='queued'else'cancel_requested'
 conn.execute("UPDATE model_lab_experiments SET cancel_requested=true,status=%s,updated_at=now(),finished_at=CASE WHEN %s='cancelled' THEN now() ELSE finished_at END WHERE id=%s",(state,state,ident))
 cancel_child_jobs(conn,ident)
 event(conn,ident,'master','cancel_requested',{'user_id':user['user_id']});audit(conn,workspace['id'],user['user_id'],'model_lab.cancel_requested',ident)
 return public(conn,_current(conn,ident,workspace['id']))

def review(conn,request,ident,body):
 user,workspace=scope(conn,request,write=True);row=_current(conn,ident,workspace['id'])
 if set(body)!={'kind','decision','evidence_id','notes'}or body['kind']not in {'quality','identity','motion','lip_sync','accessibility','release'}or body['decision']not in {'approve','reject'}or not isinstance(body['evidence_id'],str)or not ID.fullmatch(body['evidence_id'])or not isinstance(body['notes'],str)or not 10<=len(body['notes'])<=4000:fail(422,'model_lab_review_invalid','A review needs a supported decision, evidence ID and substantive notes.')
 prior=conn.execute('SELECT id,decision,notes_ciphertext FROM model_lab_reviews WHERE experiment_id=%s AND reviewer_id=%s AND kind=%s AND evidence_id=%s',(ident,user['user_id'],body['kind'],body['evidence_id'])).fetchone()
 if prior:
  if prior['decision']!=body['decision']or crypto.open_json(prior['notes_ciphertext'],context='model-lab-review:'+prior['id'])!={'notes':body['notes']}:fail(409,'model_lab_review_conflict','This review evidence ID already has a different immutable decision.')
 else:
  review_id=uid('lreview');cipher=crypto.seal_json({'notes':body['notes']},context='model-lab-review:'+review_id)
  conn.execute('INSERT INTO model_lab_reviews(id,experiment_id,reviewer_id,kind,decision,evidence_id,notes_ciphertext,config_sha256) VALUES(%s,%s,%s,%s,%s,%s,%s,%s)',(review_id,ident,user['user_id'],body['kind'],body['decision'],body['evidence_id'],jsonb(cipher),row['config_sha256']))
  event(conn,ident,'master','human_review',{'review_id':review_id,'kind':body['kind'],'decision':body['decision']})
 return public(conn,row)

def delegation_valid(value,current_stepup_expiry,*,at=None,max_seconds=3600):
 try:
  if type(value)is not dict or set(value)!={'admitted_at','admitted_stepup_expires_at','execution_expires_at'}:return False
  admitted=datetime.fromisoformat(value['admitted_at']);original=datetime.fromisoformat(value['admitted_stepup_expires_at']);deadline=datetime.fromisoformat(value['execution_expires_at']);at=at or now()
  return bool(type(max_seconds)is int and 1<=max_seconds<=7200 and all(x.tzinfo is not None for x in(admitted,original,deadline,current_stepup_expiry,at))and current_stepup_expiry==original and original>admitted and admitted<=at<deadline and 0<(deadline-admitted).total_seconds()<=max_seconds)
 except (ValueError,TypeError,KeyError,AttributeError):return False

def execution_delegation_valid(conn,row,current_stepup_expiry,*,max_seconds=3600):
 if 'private_video_preview'in row.get('config',{}):
  from . import model_lab_private_video_preview as preview
  return preview.child_delegation(conn,row,current_stepup_expiry)
 # The separately approved engineering service grant never renews step-up.
 if row.get('config',{}).get('engineering_qualification'):
  from . import model_lab_qualification_enrollment as enrollment
  return enrollment.child_delegation(conn,row,current_stepup_expiry)
 if row.get('config',{}).get('engineering_comparison'):
  from . import model_lab_comparison_bootstrap as bootstrap
  return bootstrap.child_delegation(conn,row,current_stepup_expiry)
 return delegation_valid(row['config'].get('authorization'),current_stepup_expiry,max_seconds=max_seconds)

def authority(conn,row,*,allow_cancel=False):
 # Match identity.scoped(write=True) and canonical job admission lock ordering.
 conn.execute('SELECT id FROM workspaces WHERE id=%s FOR UPDATE',(row['workspace_id'],)).fetchone()
 current=conn.execute("""SELECT e.*,p.expires_at AS delegation_stepup_expires_at FROM model_lab_experiments e JOIN users u ON u.id=e.operator_id
 JOIN sessions s ON s.token_hash=e.session_hash AND s.user_id=u.id JOIN session_stepups p ON p.token_hash=s.token_hash
 JOIN memberships m ON m.workspace_id=e.workspace_id AND m.user_id=u.id
 WHERE e.id=%s AND e.lease_token=%s AND e.worker_id=%s AND e.lease_until>clock_timestamp()
 AND e.status IN ('running','cancel_requested') AND u.is_staff=true AND u.deleted_at IS NULL
 AND s.revoked_at IS NULL AND (s.expires_at>clock_timestamp() OR e.config ? 'engineering_comparison' OR e.config ? 'engineering_qualification')
 AND m.role IN ('owner','admin','editor') FOR UPDATE OF e""",(row['id'],row['lease_token'],row['worker_id'])).fetchone()
 if not current:fail(409,'model_lab_lease_lost','This experiment no longer has current execution authority.')
 if not execution_delegation_valid(conn,current,current.pop('delegation_stepup_expires_at'),max_seconds=7200 if current.get('operation')=='production_evaluation'else 3600):fail(409,'model_lab_delegation_changed','The bounded execution delegation expired or its original strong-authentication record changed.')
 if current['cancel_requested']and not allow_cancel:fail(409,'model_lab_cancelled','Cancellation was requested; only status recovery and cleanup are allowed.')
 if digest(current['config'])!=current['config_sha256']:fail(409,'model_lab_config_changed','The immutable experiment identity is invalid.')
 from .admin import private_workspace_owner
 if private_workspace_owner(conn,current['workspace_id'])!=current['owner_id']:fail(409,'model_lab_owner_changed','The experiment workspace owner changed.')
 if current.get('operation')=='engineering_bootstrap':
  from . import model_lab_comparison_bootstrap
  model_lab_comparison_bootstrap.authority(conn,current)
 elif current.get('operation')=='production_evaluation':
  from . import model_lab_production
  model_lab_production.authority(conn,current)
 else:
  ready=readiness()
  if ready.get('enabled')is not True or runtime_pins(ready)!=current['config']['runtime']:fail(409,'model_lab_runtime_changed','The reviewed runtime, dataset or rights record changed.')
 if digest(role_manifest(required=True,scope=current['config']['agents'].get('scope')))!=current['config']['agents']['digest']:fail(409,'model_lab_skills_changed','The reviewed application-agent skills changed after admission.')
 operations.assert_route(conn,{'capability_id':base.CAPABILITY_ID,'model_id':base.MODEL_ID,'provider':'local'},accepted=True)
 return current

PLAN_CLAIM_READY="""(status<>'queued' OR cancel_requested OR config->>'perceived_plan_required' IS DISTINCT FROM 'true'
 OR EXISTS(SELECT 1 FROM model_lab_metric_executions p WHERE p.workspace_id=model_lab_experiments.workspace_id
 AND p.status='completed' AND p.intent->>'purpose'='prospective_plan_custody'
 AND p.intent->>'experiment_id'=model_lab_experiments.id
 AND p.intent->>'experiment_config_sha256'=model_lab_experiments.config_sha256))"""


def require_perceived_plan(conn,row):
 """Actual new numeric SCI parents need protected prework, never policy cases."""
 cfg=row.get('config',{})
 if cfg.get('perceived_plan_required')is not True or not cfg.get('campaign_pair')or any(cfg.get(k)for k in ['engineering_comparison','engineering_critical','engineering_qualification']):return
 from .model_lab_perceived_plans import require_before_work
 return require_before_work(conn,row)


def claim(worker_id,lease_seconds=120):
 if not isinstance(worker_id,str)or not ID.fullmatch(worker_id)or type(lease_seconds)is not int or not 30<=lease_seconds<=300:raise ValueError('MODEL_LAB_WORKER_LEASE')
 with transaction()as conn:
  row=conn.execute("SELECT * FROM model_lab_experiments WHERE operation!='engineering_bootstrap' AND status IN ('queued','running','cancel_requested') AND (lease_until IS NULL OR lease_until<clock_timestamp()) AND "+PLAN_CLAIM_READY+" ORDER BY created_at,id LIMIT 1").fetchone()
  if not row:return None
  conn.execute('SELECT id FROM workspaces WHERE id=%s FOR UPDATE',(row['workspace_id'],)).fetchone()
  row=conn.execute("SELECT * FROM model_lab_experiments WHERE id=%s AND operation!='engineering_bootstrap' AND status IN ('queued','running','cancel_requested') AND (lease_until IS NULL OR lease_until<clock_timestamp()) AND "+PLAN_CLAIM_READY+" FOR UPDATE SKIP LOCKED",(row['id'],)).fetchone()
  if not row:return None
  if row['status']=='queued'and not row['cancel_requested']and row['config'].get('perceived_plan_required')is True:
   try:require_perceived_plan(conn,row)
   except (ValueError,OSError,KeyError,TypeError,HTTPException):
    conn.execute("UPDATE model_lab_experiments SET status='blocked',error_code='model_lab_prospective_plan_invalid',finished_at=now(),updated_at=now()WHERE id=%s",(row['id'],))
    event(conn,row['id'],'master','prospective_plan_blocked',{'native_started':False,'agent_jobs_started':False})
    return None
  recovering=row['status']!='queued'
  token=uid('ll')
  row=conn.execute("UPDATE model_lab_experiments SET status=CASE WHEN cancel_requested THEN 'cancel_requested' ELSE 'running' END,worker_id=%s,lease_token=%s,lease_until=clock_timestamp()+%s*interval '1 second',attempt=attempt+1,recovery_required=%s,updated_at=now() WHERE id=%s RETURNING *",(worker_id,token,lease_seconds,recovering,row['id'])).fetchone()
  if row['cancel_requested']and not row['cleanup_only']and conn.execute("SELECT 1 FROM model_lab_native_actions WHERE experiment_id=%s AND(execution_state IN ('preparing','running','uncertain','restoring')OR(%s AND execution_state='planned'))",(row['id'],row.get('operation')=='production_evaluation')).fetchone():
   row=conn.execute('UPDATE model_lab_experiments SET cleanup_only=true WHERE id=%s RETURNING *',(row['id'],)).fetchone()
   event(conn,row['id'],'master','cleanup_only_recovery',{'code':'cancellation_requested','no_new_compute':True})
   cancel_child_jobs(conn,row['id'])
  try:
   if row['cleanup_only']:cleanup_authority(conn,row)
   else:authority(conn,row,allow_cancel=True)
  except HTTPException as error:
   unresolved=conn.execute("SELECT 1 FROM model_lab_native_actions WHERE experiment_id=%s AND workspace_id=%s AND(execution_state IN ('preparing','running','uncertain','restoring')OR(%s AND execution_state='planned'))",(row['id'],row['workspace_id'],row.get('operation')=='production_evaluation')).fetchone()
   if unresolved:
    row=conn.execute("UPDATE model_lab_experiments SET status='cancel_requested',cancel_requested=true,cleanup_only=true,error_code=%s,updated_at=now() WHERE id=%s RETURNING *",(error.detail.get('code','model_lab_authority_changed'),row['id'])).fetchone()
    event(conn,row['id'],'master','cleanup_only_recovery',{'code':error.detail.get('code','model_lab_authority_changed'),'no_new_compute':True})
    cancel_child_jobs(conn,row['id'])
    return row
   conn.execute("UPDATE model_lab_experiments SET status='blocked',error_code=%s,finished_at=now(),updated_at=now(),lease_until=NULL WHERE id=%s",(error.detail.get('code','model_lab_authority_changed'),row['id']))
   cancel_child_jobs(conn,row['id'])
   event(conn,row['id'],'master','authority_blocked',{'code':error.detail.get('code','model_lab_authority_changed')});return None
  event(conn,row['id'],'master','lease_claimed',{'attempt':row['attempt'],'recovery_required':recovering})
  return row

def heartbeat(row,lease_seconds=120):
 if type(lease_seconds)is not int or not 30<=lease_seconds<=300:raise ValueError('MODEL_LAB_WORKER_LEASE')
 with transaction()as conn:
  current=cleanup_authority(conn,row)if row.get('cleanup_only')else authority(conn,row,allow_cancel=True)
  return conn.execute("UPDATE model_lab_experiments SET lease_until=clock_timestamp()+%s*interval '1 second',updated_at=now() WHERE id=%s RETURNING *",(lease_seconds,current['id'])).fetchone()

def cleanup_authority(conn,row,action_id=None):
 """Lease-only authority for GET recovery/restoration, never new model work.

 User revocation must stop publication without stranding an occupied GPU. This
 cannot reserve a call/native action, register a candidate or complete a role.
 """
 conn.execute('SELECT id FROM workspaces WHERE id=%s FOR UPDATE',(row['workspace_id'],)).fetchone()
 current=conn.execute("SELECT * FROM model_lab_experiments WHERE id=%s AND workspace_id=%s AND worker_id=%s AND lease_token=%s AND lease_until>clock_timestamp() AND status='cancel_requested' AND cancel_requested=true AND cleanup_only=true FOR UPDATE",(row['id'],row['workspace_id'],row['worker_id'],row['lease_token'])).fetchone()
 if not current or current['config_sha256']!=row['config_sha256']or digest(current['config'])!=current['config_sha256']:fail(409,'model_lab_cleanup_lease_lost','Only the current fenced cleanup worker may recover this existing operation.')
 actions=conn.execute('SELECT * FROM model_lab_native_actions WHERE experiment_id=%s AND workspace_id=%s'+(' AND action_id=%s'if action_id else''),(row['id'],row['workspace_id'],action_id)if action_id else(row['id'],row['workspace_id'])).fetchall()
 selected_device=4
 if current.get('operation')=='production_evaluation':
  from .model_lab_production import runtime_device
  selected_device=runtime_device(current['config']['runtime'])
 if not actions or any(action['device']!=selected_device for action in actions):fail(409,'model_lab_cleanup_scope','Cleanup is restricted to the original recorded native operation.')
 return current

def finish_cleanup(row):
 with transaction()as conn:
  cleanup_authority(conn,row)
  if conn.execute("SELECT 1 FROM model_lab_native_actions WHERE experiment_id=%s AND execution_state<>'done'",(row['id'],)).fetchone():fail(409,'model_lab_native_unresolved','Restore and confirm every original native operation before completing cleanup.')
  # Existing canonical jobs still use their normal cancellation/settlement
  # machinery. Never publish or charge them through a cleanup shortcut.
  cancel_child_jobs(conn,row['id'])
  conn.execute("UPDATE model_lab_experiments SET status='cancelled',finished_at=now(),updated_at=now(),lease_until=NULL WHERE id=%s",(row['id'],))
  event(conn,row['id'],'master','cleanup_finished',{'no_new_compute':True,'no_publication':True})

def cancel_child_jobs(conn,experiment_id):
 count=conn.execute("UPDATE jobs SET cancel_requested=true,updated_at=now() WHERE id IN (SELECT job_id FROM model_lab_agent_calls WHERE experiment_id=%s) AND state NOT IN ('completed','partial','failed','cancelled')",(experiment_id,)).rowcount
 from . import model_lab_production_jobs
 model_lab_production_jobs.cancel_for_experiment(conn,experiment_id)
 return count

def _bounded_metadata(value):
 import json
 if type(value)is not dict or len(json.dumps(value,allow_nan=False))>32768:raise ValueError('MODEL_LAB_EVIDENCE_BOUNDS')
 return value

def record_task(row,role,status,summary='',feedback=None,evidence=None,*,round=0,artifact=None):
 if role not in ROLE_IDS or status not in {'running','completed','failed','blocked','cancelled'}or not isinstance(summary,str)or len(summary)>1000 or type(round)is not int or not 0<=round<=2:raise ValueError('MODEL_LAB_TASK_SCHEMA')
 detail=_bounded_metadata({'round':round,'status':status,'summary':summary,'feedback':feedback or {},'evidence':evidence or {},'artifact':artifact or {}})
 with transaction()as conn:
  authority(conn,row,allow_cancel=status in {'cancelled','blocked'})
  if status=='completed':
   job_id=(evidence or{}).get('canonical_job_id')
   proof=conn.execute("SELECT 1 FROM model_lab_agent_calls c JOIN jobs j ON j.id=c.job_id WHERE c.experiment_id=%s AND c.role=%s AND c.round=%s AND c.job_id=%s AND j.state='completed' AND j.workspace_id=%s AND j.user_id=%s",(row['id'],role,round,job_id,row['workspace_id'],row['operator_id'])).fetchone()
   if not proof:fail(409,'model_lab_agent_receipt_missing','A completed agent role requires its actual completed canonical model-job receipt.')
  conn.execute('UPDATE model_lab_tasks SET status=%s,summary=%s,evidence=%s,updated_at=now() WHERE experiment_id=%s AND role=%s',(status,summary,jsonb(evidence or{}),row['id'],role))
  event(conn,row['id'],role,'task_update',detail)
 return detail

def record_measurements(row,records):
 if not isinstance(records,list)or len(records)>256:raise ValueError('MODEL_LAB_MEASUREMENT_BOUNDS')
 checked=[metrics.validate(record,row['config'],candidate_id(row))for record in records]
 with transaction()as conn:
  authority(conn,row)
  for record in checked:
   prior=conn.execute('SELECT measurement_sha256 FROM model_lab_measurements WHERE experiment_id=%s AND sample_id=%s AND variant=%s AND metric_id=%s',(row['id'],record['sample_id'],record['variant'],record['metric_id'])).fetchone()
   if prior and prior['measurement_sha256']!=digest(record):fail(409,'model_lab_measurement_immutable','A per-sample measurement cannot be overwritten.')
   if not prior:conn.execute('INSERT INTO model_lab_measurements(experiment_id,sample_id,variant,metric_id,measurement,measurement_sha256) VALUES(%s,%s,%s,%s,%s,%s)',(row['id'],record['sample_id'],record['variant'],record['metric_id'],jsonb(record),digest(record)))
 return len(checked)

def agent_call_intent(conn,row,slot,role,round,body_hash):
 """Use in the SAME transaction as canonical quote/admit/bind; never retry POST."""
 if not isinstance(slot,str)or not ID.fullmatch(slot)or role not in ROLE_IDS or type(round)is not int or not 0<=round<=2 or not isinstance(body_hash,str)or not SHA.fullmatch(body_hash):raise ValueError('MODEL_LAB_AGENT_INTENT')
 authority(conn,row)
 require_perceived_plan(conn,row)
 prior=conn.execute('SELECT * FROM model_lab_agent_calls WHERE experiment_id=%s AND slot=%s FOR UPDATE',(row['id'],slot)).fetchone()
 if prior:
  if prior['body_hash']!=body_hash or prior['role']!=role or prior['round']!=round:fail(409,'model_lab_agent_intent_conflict','This agent slot already has a different immutable request.')
  return prior
 count=conn.execute('SELECT count(*) n FROM model_lab_agent_calls WHERE experiment_id=%s',(row['id'],)).fetchone()['n']
 if count>=row['config']['policy']['agent_call_limit']:fail(409,'model_lab_agent_budget_exhausted','The bounded number of agent calls has been reached.')
 return conn.execute('INSERT INTO model_lab_agent_calls(id,experiment_id,slot,role,round,body_hash) VALUES(%s,%s,%s,%s,%s,%s) RETURNING *',(uid('lcall'),row['id'],slot,role,round,body_hash)).fetchone()

def agent_capability(row):
 value=row['config'].get('agent_capability_id','text-qwen38-27b-64k-bf16')
 if value!='text-qwen38-27b-64k-bf16'and not(row.get('operation')in {'production_evaluation','engineering_bootstrap'}and value=='text-qwen35-9b'):
  raise ValueError('MODEL_LAB_AGENT_CAPABILITY')
 return value

def agent_route_valid(row,payload):
 try:cap=agent_capability(row)
 except(ValueError,TypeError,KeyError):return False
 routes={'native-sglang-text-64k-bf16'}if cap=='text-qwen38-27b-64k-bf16'else{'native-vllm-text','native-dedicated-text'}
 return payload.get('capability_id')==cap and payload.get('route')in routes and payload.get('mode')=='text'

def agent_call_bind(conn,row,slot,quote_id,job_id,credits):
 authority(conn,row)
 prior=conn.execute('SELECT * FROM model_lab_agent_calls WHERE experiment_id=%s AND slot=%s FOR UPDATE',(row['id'],slot)).fetchone()
 if not prior:fail(409,'model_lab_agent_intent_missing','Reserve the immutable agent intent before admission.')
 if type(credits)is not int or credits<0:raise ValueError('MODEL_LAB_AGENT_CREDITS')
 if prior['job_id']:
  if (prior['quote_id'],prior['job_id'],prior['credits'])!=(quote_id,job_id,credits):fail(409,'model_lab_agent_intent_conflict','Observe the original agent job; replacement admission is forbidden.')
  return prior
 job=conn.execute('SELECT * FROM jobs WHERE id=%s AND workspace_id=%s AND quote_id=%s',(job_id,row['workspace_id'],quote_id)).fetchone()
 if not job or job['user_id']!=row['operator_id']or job['max_credits']!=credits:fail(409,'model_lab_agent_scope','The canonical agent job does not match this workspace, operator or price.')
 payload=job['payload'];expected={'experiment_id':row['id'],'slot':slot,'role':prior['role'],'round':prior['round'],'config_sha256':row['config_sha256']}
 from services.workers.gpu_policy import physical_device
 try:device=physical_device(payload)
 except ValueError:device=None
 if payload.get('internal_purpose')!='model_lab'or payload.get('model_lab_context')!=expected or not agent_route_valid(row,payload)or device!=0 or type(payload.get('parameters',{}).get('max_output_tokens'))is not int or not 1<=payload['parameters']['max_output_tokens']<=512:fail(409,'model_lab_agent_scope','Only the frozen local text-agent route and bounded output may be bound to this experiment.')
 used=conn.execute('SELECT coalesce(sum(credits),0) total FROM model_lab_agent_calls WHERE experiment_id=%s',(row['id'],)).fetchone()['total']
 if row.get('operation')=='production_evaluation':
  used+=conn.execute("SELECT coalesce(sum(max_credits),0)n FROM jobs WHERE workspace_id=%s AND payload->>'internal_purpose'='model_lab_production'AND payload->'model_lab_production_context'->>'experiment_id'=%s",(row['workspace_id'],row['id'])).fetchone()['n']
 if used+credits>row['config']['parameters']['max_credits']:fail(402,'model_lab_agent_budget_exhausted','This admission exceeds the experiment credit ceiling.')
 return conn.execute('UPDATE model_lab_agent_calls SET quote_id=%s,job_id=%s,credits=%s WHERE id=%s RETURNING *',(quote_id,job_id,credits,prior['id'])).fetchone()

def calls(conn,row):
 authority(conn,row,allow_cancel=True)
 return conn.execute('SELECT c.*,j.state,j.charge_state,j.charged_credits,j.released_credits FROM model_lab_agent_calls c LEFT JOIN jobs j ON j.id=c.job_id WHERE c.experiment_id=%s ORDER BY c.created_at,c.id',(row['id'],)).fetchall()

def child_live(conn,job_id,payload):
 """Read-only parent fence for canonical worker cancellation and publication.

 Deliberately takes no locks: the canonical worker already owns its own job and
 workspace ordering. This is never an admission or execution authorization API.
 """
 if not isinstance(job_id,str)or not ID.fullmatch(job_id)or type(payload)is not dict or payload.get('internal_purpose')!='model_lab':return False
 context=payload.get('model_lab_context')
 if type(context)is not dict or set(context)!={'experiment_id','slot','role','round','config_sha256'}or context.get('role')not in ROLE_IDS or type(context.get('round'))is not int or not 0<=context['round']<=2:return False
 if any(not isinstance(context[k],str)or not ID.fullmatch(context[k])for k in ('experiment_id','slot'))or not isinstance(context['config_sha256'],str)or not SHA.fullmatch(context['config_sha256']):return False
 row=conn.execute("""SELECT e.*,c.slot AS child_slot,c.role AS child_role,c.round AS child_round,
 j.payload AS child_payload,j.workspace_id AS child_workspace,j.user_id AS child_operator,
 j.max_credits AS child_max_credits,c.credits AS child_credits,p.expires_at AS child_stepup_expiry,
 w.plan AS workspace_plan,w.retention_days AS workspace_retention_days
 FROM model_lab_agent_calls c JOIN model_lab_experiments e ON e.id=c.experiment_id
 JOIN jobs j ON j.id=c.job_id JOIN users u ON u.id=e.operator_id
 JOIN sessions s ON s.token_hash=e.session_hash AND s.user_id=u.id
 JOIN session_stepups p ON p.token_hash=s.token_hash
 JOIN memberships m ON m.workspace_id=e.workspace_id AND m.user_id=u.id
 JOIN workspaces w ON w.id=e.workspace_id
 WHERE c.job_id=%s AND c.experiment_id=%s AND e.status='running' AND e.cancel_requested=false
 AND e.cleanup_only=false AND e.lease_token IS NOT NULL AND e.lease_until>clock_timestamp()
 AND u.is_staff=true AND u.deleted_at IS NULL AND s.revoked_at IS NULL AND (s.expires_at>clock_timestamp() OR e.config ? 'engineering_comparison' OR e.config ? 'engineering_qualification')
 AND m.role IN ('owner','admin','editor')""",(job_id,context['experiment_id'])).fetchone()
 if not row:return False
 expected={'experiment_id':row['id'],'slot':row['child_slot'],'role':row['child_role'],'round':row['child_round'],'config_sha256':row['config_sha256']}
 actual=row['child_payload']
 if context!=expected or actual.get('model_lab_context')!=expected or actual.get('internal_purpose')!='model_lab'or row['child_workspace']!=row['workspace_id']or row['child_operator']!=row['operator_id']or row['child_max_credits']!=row['child_credits']:return False
 if any(actual.get(key)!=payload.get(key)for key in ('capability_id','mode','route','parameters'))or not agent_route_valid(row,actual):return False
 if type(actual.get('parameters',{}).get('max_output_tokens'))is not int or not 1<=actual['parameters']['max_output_tokens']<=512:return False
 if digest(row['config'])!=row['config_sha256']or not execution_delegation_valid(conn,row,row['child_stepup_expiry'],max_seconds=7200 if row.get('operation')=='production_evaluation'else 3600):return False
 if row['workspace_plan']not in config.PLANS or row['workspace_retention_days']is not None and row['workspace_retention_days']<1:return False
 owners=conn.execute("SELECT u.id FROM memberships m JOIN users u ON u.id=m.user_id WHERE m.workspace_id=%s AND m.role='owner' AND u.deleted_at IS NULL ORDER BY u.id",(row['workspace_id'],)).fetchall()
 if len(owners)!=1 or owners[0]['id']!=row['owner_id']or conn.execute("SELECT 1 FROM rights_withdrawals WHERE kind='account' AND subject_id=%s",(row['owner_id'],)).fetchone():return False
 try:
  if row.get('operation')=='engineering_bootstrap':
   from . import model_lab_comparison_bootstrap
   if not model_lab_comparison_bootstrap.authority(conn,row,lock=False):return False
  elif row.get('operation')=='production_evaluation':
   from . import model_lab_production
   if not model_lab_production.authority_readonly(conn,row):return False
  else:
   available=readiness()
   if available.get('enabled')is not True or runtime_pins(available)!=row['config']['runtime']:return False
  if digest(role_manifest(required=True,scope=row['config']['agents'].get('scope')))!=row['config']['agents']['digest']:return False
  operations.assert_route(conn,{'capability_id':base.CAPABILITY_ID,'model_id':base.MODEL_ID,'provider':'local'},accepted=True)
 except (HTTPException,ValueError,OSError,KeyError,TypeError):return False
 return True

def decide(row,decision,reason,evidence=None,*,round=0):
 if decision not in {'proceed','revise','block','complete','cancel'}or not isinstance(reason,str)or not 1<=len(reason)<=1000 or type(round)is not int or not 0<=round<=2:raise ValueError('MODEL_LAB_DECISION_SCHEMA')
 with transaction()as conn:
  authority(conn,row,allow_cancel=decision in {'block','cancel'})
  event(conn,row['id'],'master','master_decision',_bounded_metadata({'decision':decision,'reason':reason,'evidence':evidence or{},'round':round}))

def reserve_native(row,action_id,attempt_id,device=4):
 if not all(isinstance(item,str)and ID.fullmatch(item)for item in(action_id,attempt_id))or type(device)is not int or device!=4:raise ValueError('MODEL_LAB_NATIVE_SCOPE')
 with transaction()as conn:
  authority(conn,row)
  require_perceived_plan(conn,row)
  from . import capacity
  capacity.lock(conn)
  prior=conn.execute('SELECT * FROM model_lab_native_actions WHERE action_id=%s OR (experiment_id=%s AND attempt_id=%s) FOR UPDATE',(action_id,row['id'],attempt_id)).fetchall()
  if prior:
   if len(prior)!=1 or prior[0]['experiment_id']!=row['id']or prior[0]['action_id']!=action_id or prior[0]['attempt_id']!=attempt_id:fail(409,'model_lab_native_conflict','The native intent belongs to another operation.')
   return prior[0]
  _native_device_free(conn,device)
  if conn.execute("SELECT 1 FROM model_lab_native_actions WHERE experiment_id=%s AND execution_state IN ('planned','preparing','running','uncertain','restoring')",(row['id'],)).fetchone():fail(409,'model_lab_native_unresolved','Recover the existing native attempt; a replacement attempt is forbidden.')
  value=conn.execute('INSERT INTO model_lab_native_actions(action_id,experiment_id,attempt_id,workspace_id,device,lease_token) VALUES(%s,%s,%s,%s,%s,%s) RETURNING *',(action_id,row['id'],attempt_id,row['workspace_id'],device,row['lease_token'])).fetchone()
  event(conn,row['id'],'training_developer','native_intent_reserved',{'action_id':action_id,'attempt_id':attempt_id,'device':device})
  return value

def _native_device_free(conn,device,*,action_id=None):
 if conn.execute("SELECT 1 FROM model_lab_native_actions WHERE device=%s AND execution_state IN ('preparing','running','uncertain','restoring') AND (%s::text IS NULL OR action_id<>%s) LIMIT 1",(device,action_id,action_id)).fetchone()or conn.execute("SELECT 1 FROM native_training_actions WHERE device=%s AND execution_state IN ('preparing','running','uncertain') LIMIT 1",(device,)).fetchone():fail(409,'model_lab_native_busy','The selected GPU is reserved by another native operation; no new native intent was admitted.')
 from . import capacity
 from services.workers.gpu_policy import physical_device
 if capacity.device_unavailable(device):fail(409,'model_lab_native_busy','The selected GPU is fenced for maintenance or recovery; no native intent was admitted.')
 for item in conn.execute("SELECT payload FROM jobs WHERE state NOT IN ('completed','partial','failed','cancelled')").fetchall():
  try:occupied=physical_device(item['payload'])==device
  except ValueError:occupied=True
  if occupied:fail(409,'model_lab_native_busy','An admitted workload is using the selected GPU; no native intent was admitted.')

def native_state(row,action_id,state,evidence=None,*,cleanup_only=False):
 if state not in {'preparing','running','uncertain','restoring','done'}:raise ValueError('MODEL_LAB_NATIVE_STATE')
 with transaction()as conn:
  if cleanup_only:
   if state not in {'uncertain','restoring','done'}:fail(409,'model_lab_cleanup_compute_forbidden','Cleanup cannot prepare or start a native operation.')
   cleanup_authority(conn,row,action_id)
  else:authority(conn,row,allow_cancel=state in {'uncertain','restoring','done'})
  prior=conn.execute('SELECT * FROM model_lab_native_actions WHERE action_id=%s AND experiment_id=%s FOR UPDATE',(action_id,row['id'])).fetchone()
  if not prior:fail(404,'model_lab_native_not_found','No native intent was reserved for this experiment.')
  if state=='preparing':
   from . import capacity
   capacity.lock(conn);_native_device_free(conn,prior['device'],action_id=action_id)
  transitions={'planned':{'preparing','uncertain','done'},'preparing':{'running','uncertain','restoring'},'running':{'uncertain','restoring'},'uncertain':{'uncertain','restoring'},'restoring':{'done','uncertain'},'done':{'done'}}
  if state not in transitions[prior['execution_state']]:fail(409,'model_lab_native_transition','Native custody cannot move backwards or resubmit an uncertain attempt.')
  if state=='restoring'and ((evidence or{}).get('native_confirmed')is not True or not SHA.fullmatch(str((evidence or{}).get('receipt_sha256','')))):fail(409,'model_lab_native_receipt_missing','Restoration requires the verified drained native terminal receipt.')
  detail=_bounded_metadata(evidence or{})
  value=conn.execute('UPDATE model_lab_native_actions SET execution_state=%s,lease_token=%s,evidence=%s,updated_at=now() WHERE action_id=%s RETURNING *',(state,row['lease_token'],jsonb(detail),action_id)).fetchone()
  event(conn,row['id'],'training_developer','native_state',{'action_id':action_id,'from':prior['execution_state'],'state':state,'cleanup_only':cleanup_only,'evidence':detail})
  return value

def register_candidate(row,pins):
 if type(pins)is not dict or not {'adapter_sha256','runtime_image_digest','executor_digest','native_action_id'}<=set(pins)or not SHA.fullmatch(str(pins['adapter_sha256'])):raise ValueError('MODEL_LAB_CANDIDATE_PINS')
 with transaction()as conn:
  authority(conn,row)
  action=conn.execute("SELECT * FROM model_lab_native_actions WHERE action_id=%s AND experiment_id=%s AND execution_state='done'",(pins['native_action_id'],row['id'])).fetchone()
  if not action:fail(409,'model_lab_native_incomplete','A candidate requires a confirmed native operation from this experiment.')
  if action['evidence'].get('native_confirmed')is not True or action['evidence'].get('adapter_sha256')!=pins['adapter_sha256']:fail(409,'model_lab_candidate_receipt_missing','Candidate identity must match the confirmed native adapter receipt.')
  if any(pins[k]!=row['config']['runtime'][k]for k in ('runtime_image_digest','executor_digest')):fail(409,'model_lab_native_changed','The candidate runtime differs from the frozen experiment.')
  value={**pins,'base_checkpoint_digest':base.CHECKPOINT_DIGEST,'config_sha256':row['config_sha256'],'production_eligible':False}
  existing=conn.execute('SELECT * FROM model_lab_versions WHERE experiment_id=%s',(row['id'],)).fetchone()
  if existing:
   if existing['pins_sha256']!=digest(value):fail(409,'model_lab_candidate_immutable','This experiment already has a different immutable candidate.')
   return existing
  return conn.execute("INSERT INTO model_lab_versions(id,workspace_id,experiment_id,kind,state,pins,pins_sha256) VALUES(%s,%s,%s,'candidate','experimental',%s,%s) RETURNING *",(candidate_id(row),row['workspace_id'],row['id'],jsonb(value),digest(value))).fetchone()

def finish(row,status,error_code=None):
 if status not in TERMINAL or error_code is not None and(not isinstance(error_code,str)or not ID.fullmatch(error_code)):raise ValueError('MODEL_LAB_FINISH_SCHEMA')
 with transaction()as conn:
  current=authority(conn,row,allow_cancel=status in {'cancelled','blocked','failed'})
  if current.get('operation')=='production_evaluation'and status!='completed':
   from . import model_lab_production_jobs
   children=model_lab_production_jobs.public_children(conn,current)['jobs']
   pending=any(j['state']not in config.TERMINAL for j in children.values())or conn.execute("SELECT 1 FROM model_lab_native_actions WHERE experiment_id=%s AND execution_state<>'done'",(row['id'],)).fetchone()
   if pending:
    cancel_child_jobs(conn,row['id'])
    conn.execute("UPDATE model_lab_experiments SET status='cancel_requested',cancel_requested=true,cleanup_only=true,error_code=%s,updated_at=now(),lease_until=NULL WHERE id=%s",(error_code or 'model_lab_production_cleanup_required',row['id']))
    event(conn,row['id'],'master','cleanup_only_recovery',{'code':error_code,'no_new_compute':True,'operation':'production_evaluation'})
    return
  unresolved=conn.execute("SELECT 1 FROM model_lab_native_actions WHERE experiment_id=%s AND execution_state IN ('preparing','running','uncertain','restoring')",(row['id'],)).fetchone()
  if unresolved and status in {'completed','cancelled'}:fail(409,'model_lab_native_unresolved','An unresolved native attempt must remain fenced until status recovery confirms custody.')
  if status=='completed':
   if current['cancel_requested']:fail(409,'model_lab_cancelled','A cancelled experiment cannot publish a candidate.')
   if conn.execute("SELECT 1 FROM model_lab_tasks WHERE experiment_id=%s AND status<>'completed'",(row['id'],)).fetchone():fail(409,'model_lab_agents_incomplete','All seven actual agent roles must finish before completion.')
   if current.get('operation')=='production_evaluation':
    from . import model_lab_production_jobs
    evidence=model_lab_production_jobs.observe(conn,current)
    base_only=current['config'].get('production',{}).get('campaign_scope',{}).get('control_kind')=='base-only'
    expected_flag='safety_candidate_completed'if current['config'].get('campaign_safety')else'baseline_control_completed'if base_only else'paired_native_completed'
    if evidence.get('state')!='completed'or evidence.get('evidence',{}).get(expected_flag)is not True:fail(409,'model_lab_production_incomplete','Both original canonical media jobs require verified completed native production receipts.')
   elif not conn.execute('SELECT 1 FROM model_lab_versions WHERE experiment_id=%s',(row['id'],)).fetchone():fail(409,'model_lab_native_incomplete','A completed experiment requires its actual native-trained candidate version.')
  else:cancel_child_jobs(conn,row['id'])
  conn.execute('UPDATE model_lab_experiments SET status=%s,error_code=%s,finished_at=now(),updated_at=now(),lease_until=NULL WHERE id=%s',(status,error_code,row['id']))
  event(conn,row['id'],'master','finished',{'status':status,'error_code':error_code})
