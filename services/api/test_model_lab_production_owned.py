"""Production admission/authority in nonce-owned PostgreSQL, no native process."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import secrets
import pytest
import psycopg
from psycopg import sql
from fastapi import HTTPException
from . import billing,db,model_lab as lab,model_lab_production as production
from .test_operations import environment
from .test_model_lab_curriculum_owned import owned,owned_boundary,create as campaign_create,imported_fixture,import_request
from .test_model_lab_cohorts_owned import advance


def private(path,value):
 path.write_text(json.dumps(value,sort_keys=True,separators=(',',':')));path.chmod(0o600);return path


@pytest.fixture
def approved(owned,request):
 env=owned;imported_fixture(env);campaign=campaign_create(env).json();assert import_request(env,campaign['id']).status_code==200
 options=getattr(request,'param',{})
 if not isinstance(options,dict):options={}
 settings={'pipeline':'ltx_pipelines.ti2vid_two_stages','stage_1':'joint-av','stage_1_steps':30,
  'stage_2':'video-refine-preserve-stage1-audio','precision':'bfloat16','adapter_strength':1.0}
 prompt='Original geometric character walks through an empty synthetic studio with a slow camera push.'
 runtime={'runtime_image_digest':'sha256:'+'a'*64,'executor_digest':'b'*64,'source_digest':'c'*64}
 pair={'id':'approved-pair-one','label':'Synthetic admission fixture, no generated videos','workspace_id':'workspaceA',
  'campaign_id':campaign['id'],'head_epoch':1,'dataset_digest':'b'*64,'source_adapter_campaign_id':campaign['id'],
  'source_adapter_dataset_digest':'b'*64,'adapter_sha256':'d'*64,'approval_digest':'e'*64,'pair_digest':'f'*64,
  'prompt':prompt,'prompt_digest':hashlib.sha256(prompt.encode()).hexdigest(),'reference_asset_id':None,'reference_digest':None,
  'parameters':{'duration_seconds':5,'resolution':'480p','aspect_ratio':'16:9','seed':42},'settings':settings,'settings_digest':db.digest(settings),
  'command_schema_version':2,'command_digests':{'baseline':'1'*64,'candidate':'2'*64},
  'budgets':{'max_credits':options.get('budget',2000),'max_execution_seconds':7200,'max_storage_bytes':128*1024**2}}
 if options.get('agent_scope'):
  pair.update(agent_scope=options['agent_scope'],agent_manifest_digest=db.digest(lab.role_manifest(required=True,scope=options['agent_scope'])))
 from services.workers.media.native import story_video_spec
 pair['parameters']=story_video_spec.settings('video-ltx25',prompt,pair['parameters'])
 license=private(env['tmp']/'noncommercial.json',{'purpose':'noncommercial_research','user_attested':True,
  'base_revision':lab.base.UPSTREAM_REVISION,'commercial_release_approved':False})
 document={'schema_version':production.SCHEMA,'enabled':True,'adapter_store':str(env['tmp']/'private-adapters'),
  'license_attestation':str(license),'runtime':runtime,'approved_pairs':[pair],'authority_source_digest':'9'*64}
 if options.get('agent_capability_id'):
  document['agent_capability_id']=options['agent_capability_id']
  from . import model_preparation
  env['monkeypatch'].setattr(model_preparation,'resolve',lambda *args:({'physical_device':0},'8'*64))
 path=private(env['tmp']/'production-authority.json',document)
 env['monkeypatch'].setenv('TULSHE_MODEL_LAB_PRODUCTION_CONFIG',str(path))
 env['monkeypatch'].setattr(production,'source_digest',lambda:'9'*64)
 native_expected=deepcopy(runtime)
 env['monkeypatch'].setattr(production,'native_readiness',lambda:{'available':True,**native_expected})
 from services.model_lab import production as adapters
 approval={'digest':'e'*64,'runtime_image_digest':runtime['runtime_image_digest'],'dataset_digest':'b'*64,'config_digest':'3'*64,
  'training_result_sha256':'4'*64,'private_evaluation_only':True,'public_release_approved':False}
 adapter_reads=[]
 def resolve(*args,**kwargs):adapter_reads.append((args,kwargs));return env['tmp']/'never-loaded.safetensors',deepcopy(approval)
 env['monkeypatch'].setattr(adapters,'resolve_private_adapter',resolve)
 with db.transaction()as conn:
  if options.get('credits',3000):billing.grant(conn,'workspaceA','allowance',options.get('credits',3000),'owned-approved-operation-funding')
  production.register_approved_pair(conn,pair['id'],workspace_id='workspaceA',operator_id='operator')
 return {'env':env,'campaign':campaign,'pair':pair,'path':path,'document':document,'approval':approval,'adapter_reads':adapter_reads}


def create(fixture,*,key='production-one',user='operator',**extra):
 env=fixture['env'];return env['client'].post('/v1/model-lab/production-evaluations',
  headers={**env['headers'](user),'Idempotency-Key':key},json={'request_id':key,'approved_pair_id':'approved-pair-one','expected_head_epoch':1,**extra})


def schema(fixture,user='operator'):
 env=fixture['env'];return env['client'].get('/v1/model-lab/production-evaluation/schema',headers=env['headers'](user))


def test_explicit_operation_is_separate_no_training_or_native_started(approved):
 response=create(approved);assert response.status_code==201,response.text
 value=response.json();assert value['operation']=='production_evaluation'
 assert value['candidate_version_id']is None and value['candidate_adapter_sha256']=='d'*64
 assert value['source_adapter_campaign_id']==approved['campaign']['id']
 assert value['config']['operation']=='production_evaluation'and value['config']['policy']['agent_call_limit']==9
 assert value['production_jobs']['jobs']=={}and len(value['agents'])==7
 assert all(m['status']=='unavailable'and m['qualified']is False for m in value['metrics'])
 assert all(m['candidate_version_id']is None for m in value['metrics'])
 assert value['release_gate']['qualified']is False and value['config']['production']['quality_qualified']is False
 assert 'private-adapters'not in response.text and 'license_attestation"'not in response.text
 with db.transaction()as conn:
  assert conn.execute('SELECT count(*)n FROM jobs').fetchone()['n']==0
  assert conn.execute('SELECT count(*)n FROM model_lab_native_actions').fetchone()['n']==0
  assert conn.execute('SELECT count(*)n FROM model_lab_versions').fetchone()['n']==0
  assert conn.execute('SELECT count(*)n FROM model_lab_production_evaluations').fetchone()['n']==1
  assert conn.execute('SELECT count(*)n FROM model_lab_curriculum_receipts').fetchone()['n']==1


def test_schema_exposes_only_current_scoped_approved_pair(approved):
 value=schema(approved).json();assert value['authorization']['can_create']and value['approved_pairs'][0]['id']=='approved-pair-one'
 assert 'prompt'not in value['approved_pairs'][0]and 'adapter_store'not in str(value)
 assert schema(approved,'owner').json()['authorization']['can_create']is False
 env=approved['env'];foreign=env['client'].get('/v1/model-lab/production-evaluation/schema',headers=env['headers']('other','workspaceB'))
 assert foreign.status_code==200 and foreign.json()['approved_pairs']==[]


@pytest.mark.parametrize('condition',['nonstaff','stepup','viewer'])
def test_admission_requires_current_staff_edit_and_fresh_stepup(approved,condition):
 env=approved['env'];user='owner'if condition=='nonstaff'else'operator'
 with db.transaction()as conn:
  if condition=='stepup':conn.execute("UPDATE session_stepups SET expires_at=now()WHERE token_hash IN(SELECT token_hash FROM sessions WHERE user_id='operator')")
  if condition=='viewer':conn.execute("UPDATE memberships SET role='viewer'WHERE user_id='operator'")
 assert create(approved,user=user).status_code==403


@pytest.mark.parametrize('extra',[{'path':'/weights'},{'variant':'candidate'},{'prompt':'User replacement'},
 {'max_credits':999999},{'operation':'train_evaluate'},{'steps':2},{'expected_head_epoch':True},{'approved_pair_id':'/tmp/pair.json'}])
def test_http_cannot_set_paths_prompts_native_variants_training_or_budget(approved,extra):
 assert create(approved,**extra).status_code==422


def test_exact_replay_lost_ack_and_status_only_after_authority_disabled(approved):
 first=create(approved);assert first.status_code==201
 with ThreadPoolExecutor(max_workers=4)as pool:values=list(pool.map(lambda _:create(approved),range(4)))
 assert all(v.status_code==201 and v.json()['id']==first.json()['id']for v in values)
 approved['document']['enabled']=False;private(approved['path'],approved['document'])
 assert create(approved).status_code==201
 env=approved['env'];recovered=env['client'].get('/v1/model-lab/experiments/by-request/production-one',headers=env['headers']('owner'))
 assert recovered.status_code==200 and recovered.json()['id']==first.json()['id']
 assert create(approved,key='new-after-disable').status_code==503
 assert create(approved,approved_pair_id='different').status_code==409
 assert env['client'].get('/v1/model-lab/experiments/'+first.json()['id'],headers=env['headers']('other','workspaceB')).status_code==404


def test_stale_current_head_rejected_before_adapter_read(approved):
 advance(approved['campaign']);approved['adapter_reads'].clear()
 response=create(approved);assert response.status_code==409 and response.json()['detail']['code']=='campaign_superseded'
 assert approved['adapter_reads']==[]and schema(approved).json()['approved_pairs']==[]


def test_body_epoch_and_approved_budget_cannot_be_silently_changed(approved):
 response=create(approved,expected_head_epoch=2);assert response.status_code==409 and response.json()['detail']['code']=='campaign_head_changed'
 approved['document']['approved_pairs'][0].update(id='new-insufficient-budget')
 approved['document']['approved_pairs'][0]['budgets']['max_credits']=500;private(approved['path'],approved['document'])
 with pytest.raises(HTTPException)as rejected,db.transaction()as conn:
  production.register_approved_pair(conn,'new-insufficient-budget',workspace_id='workspaceA',operator_id='operator')
 assert rejected.value.status_code==402 and rejected.value.detail['code']=='model_lab_production_budget'
 with db.transaction()as conn:assert conn.execute('SELECT count(*)n FROM model_lab_experiments').fetchone()['n']==0


@pytest.mark.parametrize('change',['source','native','license','adapter','command'])
def test_changed_source_runtime_rights_adapter_or_command_keeps_admission_closed(approved,change):
 if change=='source':approved['document']['authority_source_digest']='0'*64
 if change=='native':approved['document']['runtime']['executor_digest']='0'*64
 if change=='license':private(approved['env']['tmp']/'noncommercial.json',{'purpose':'commercial'})
 if change=='adapter':approved['approval']['digest']='0'*64
 if change=='command':approved['document']['approved_pairs'][0]['command_schema_version']=1
 private(approved['path'],approved['document'])
 assert create(approved).status_code==503


def test_live_authority_and_text_agent_fence_use_production_runtime(approved):
 env=approved['env'];response=create(approved);assert response.status_code==201
 row=lab.claim('production-worker');assert row and row['id']==response.json()['id']
 with db.transaction()as conn:
  assert lab.authority(conn,row)['operation']=='production_evaluation'
  assert production.authority_readonly(conn,row)
 approved['document']['enabled']=False;private(approved['path'],approved['document'])
 with pytest.raises(HTTPException)as error,db.transaction()as conn:lab.authority(conn,row)
 assert error.value.detail['code']=='model_lab_production_authority_changed'
 with db.transaction()as conn:assert production.authority_readonly(conn,row)is False


def test_source_adapter_lineage_is_separate_from_current_revision(approved):
 old=approved['campaign'];new=advance(old);env=approved['env'];imported_fixture(env);assert import_request(env,new['id'],key='import-second').status_code==200
 approved['document']['approved_pairs'][0].update(id='approved-pair-two',campaign_id=new['id'],head_epoch=2)
 private(approved['path'],approved['document'])
 with db.transaction()as conn:production.register_approved_pair(conn,'approved-pair-two',workspace_id='workspaceA',operator_id='operator')
 response=create(approved,approved_pair_id='approved-pair-two',expected_head_epoch=2);assert response.status_code==201,response.text
 pair=response.json()['config']['production'];assert pair['campaign_id']==new['id']and pair['source_adapter_campaign_id']==old['id']
 assert pair['adapter_training_dataset_digest']=='b'*64 and pair['quality_qualified']is False


def test_operation_and_parent_binding_are_immutable(approved):
 ident=create(approved).json()['id']
 for statement in ["UPDATE model_lab_experiments SET operation='train_evaluate'WHERE id=%s",
  "UPDATE model_lab_production_evaluations SET head_epoch=2 WHERE experiment_id=%s",
  "DELETE FROM model_lab_production_evaluations WHERE experiment_id=%s"]:
  with pytest.raises(Exception),db.transaction()as conn:conn.execute(statement,(ident,))
 with db.transaction()as conn:
  receipt=production.canonical_parent_receipt(conn,ident,'workspaceA')
  assert receipt['operation']=='production_evaluation'and receipt['request_body_digest']==db.digest({'request_id':'production-one','approved_pair_id':'approved-pair-one','expected_head_epoch':1})
  assert receipt['all_agent_jobs_completed']is False and receipt['quality_qualified']is False
  assert receipt['runtime']==approved['document']['runtime']


def test_revocation_retains_original_planned_production_action_for_cleanup(approved):
 create(approved);row=lab.claim('original-parent')
 with db.transaction()as conn:
  conn.execute("INSERT INTO model_lab_native_actions(action_id,experiment_id,attempt_id,workspace_id,device,lease_token)VALUES('planned-prod',%s,'planned-attempt','workspaceA',4,%s)",(row['id'],row['lease_token']))
  conn.execute("UPDATE users SET is_staff=false WHERE id='operator'")
  conn.execute("UPDATE model_lab_experiments SET lease_until=now()-interval '1 second'WHERE id=%s",(row['id'],))
 cleanup=lab.claim('cleanup-parent');assert cleanup and cleanup['cleanup_only']and cleanup['status']=='cancel_requested'
 with db.transaction()as conn:
  assert lab.cleanup_authority(conn,cleanup,'planned-prod')['id']==row['id']
  with pytest.raises(HTTPException):lab.authority(conn,cleanup)
 with pytest.raises(HTTPException):lab.finish_cleanup(cleanup)
 with pytest.raises(HTTPException):lab.reserve_native(cleanup,'replacement','replacement-attempt')


def test_real_api_parent_admits_one_normal_hold_then_cleans_queued_child_without_native(approved):
 """Join the real authority+job bridge; no native dispatch or generated media."""
 from . import billing,safety,jobs,model_lab_production_jobs as media
 from services.model_lab import worker as coordinator
 env=approved['env'];env['monkeypatch'].setenv('TULSHE_GPU_PROFILE','two-a100')
 env['monkeypatch'].setattr(safety,'scan',lambda *_a,**_k:safety.Decision('allow','explicit-synthetic-integration','policy-v1','scanner-v1',True))
 with db.transaction()as conn:billing.grant(conn,'workspaceA','allowance',3000,'owned-integration-credit')
 response=create(approved);assert response.status_code==201
 row=lab.claim('real-parent-cpu-only');assert row['id']==response.json()['id']
 with db.transaction()as conn:
  admitted=media.create_children(conn,row);assert set(admitted['jobs'])=={'baseline'}
  base=jobs.internal_job(conn,'workspaceA',admitted['jobs']['baseline']['id'])
  assert base['charge_state']=='reserved'and base['max_credits']==225
  assert media.child_live(conn,base['id'],base['payload'])
  assert media.observe(conn,row)['state']=='pending'
 from psycopg.errors import UniqueViolation
 with pytest.raises(UniqueViolation)as duplicate,db.transaction()as conn:
  conn.execute("INSERT INTO jobs(id,workspace_id,user_id,project_id,quote_id,idempotency_key,request_hash,payload,state,charge_state,max_credits)SELECT 'duplicate-variant',workspace_id,user_id,project_id,quote_id,'duplicate-variant',request_hash,payload,'queued','reserved',max_credits FROM jobs WHERE id=%s",(base['id'],))
 assert duplicate.value.diag.constraint_name=='model_lab_one_production_variant'
 public=env['client'].get('/v1/model-lab/experiments/'+row['id'],headers=env['headers']()).json()
 assert public['credit_usage']['admitted']==public['credit_usage']['held']==225
 cancelled=env['client'].post('/v1/model-lab/experiments/'+row['id']+'/cancel',headers=env['headers']('operator'),json={})
 assert cancelled.status_code==200
 approved['document']['enabled']=False;private(approved['path'],approved['document'])
 with db.transaction()as conn:conn.execute("UPDATE model_lab_experiments SET lease_until=now()-interval '1 second'WHERE id=%s",(row['id'],))
 cleanup=lab.claim('queued-child-cleanup');assert cleanup and cleanup['cleanup_only']
 coordinator.cleanup(cleanup)
 with db.transaction()as conn:
  assert conn.execute('SELECT status FROM model_lab_experiments WHERE id=%s',(row['id'],)).fetchone()['status']=='cancelled'
  assert conn.execute('SELECT execution_state FROM model_lab_native_actions WHERE experiment_id=%s',(row['id'],)).fetchone()['execution_state']=='done'
  base=jobs.internal_job(conn,'workspaceA',base['id'])
  assert base['state']=='cancelled'and base['charged_credits']==0 and base['released_credits']==225
  assert conn.execute('SELECT count(*)n FROM inference_attempts').fetchone()['n']==0


def test_registered_opaque_id_cannot_change_meaning_or_be_silently_adopted(approved):
 original=schema(approved).json()['approved_pairs'][0]
 assert original['pair_digest']=='f'*64 and original['adapter_sha256']=='d'*64
 approved['document']['approved_pairs'][0]['prompt']='A different original synthetic prompt.'
 approved['document']['approved_pairs'][0]['prompt_digest']=hashlib.sha256(approved['document']['approved_pairs'][0]['prompt'].encode()).hexdigest()
 private(approved['path'],approved['document'])
 assert schema(approved).json()['approved_pairs']==[]and create(approved).status_code==503
 with pytest.raises(HTTPException)as rejected,db.transaction()as conn:
  production.register_approved_pair(conn,'approved-pair-one',workspace_id='workspaceA',operator_id='operator')
 assert rejected.value.detail['code']=='model_lab_production_pair_immutable'
 with pytest.raises(Exception),db.transaction()as conn:
  conn.execute("UPDATE model_lab_production_pairs SET identity_sha256=%s",('0'*64,))
 approved['document']['approved_pairs'][0]['id']='new-opaque-pair';private(approved['path'],approved['document'])
 assert schema(approved).json()['approved_pairs']==[]
 with db.transaction()as conn:production.register_approved_pair(conn,'new-opaque-pair',workspace_id='workspaceA',operator_id='operator')
 assert schema(approved).json()['approved_pairs'][0]['id']=='new-opaque-pair'


def test_migration_054_preserves_existing_training_configuration_and_identity(owned):
 namespace='production_legacy_'+secrets.token_hex(8)
 with psycopg.connect(production.config.DATABASE_URL,autocommit=True)as conn:
  conn.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(namespace)))
  try:
   conn.execute(sql.SQL('SET search_path TO {}').format(sql.Identifier(namespace)))
   migrations=Path(lab.__file__).with_name('migrations')
   for path in sorted(migrations.glob('*.sql')):
    if path.name<'054_':conn.execute(path.read_text())
   conn.execute("INSERT INTO users(id,email,name,is_staff)VALUES('old-user','old@example.test','Old',true)")
   conn.execute("INSERT INTO workspaces(id,name,plan)VALUES('old-workspace','Old','creator')")
   conn.execute("INSERT INTO sessions(token_hash,user_id,csrf_token,expires_at)VALUES('old-session','old-user','old-csrf',now()+interval '1 day')")
   conn.execute("INSERT INTO model_lab_experiments(id,workspace_id,owner_id,operator_id,session_hash,request_id,idempotency_key,request_hash,config,config_sha256)VALUES('old-experiment','old-workspace','old-user','old-user','old-session','old-request','old-key','untouched-request','{\"parameters\":{\"max_credits\":500}}','untouched-config')")
   before=conn.execute('SELECT id,request_id,config,config_sha256,created_at FROM model_lab_experiments').fetchone()
   conn.execute((migrations/'054_production_evaluations.sql').read_text())
   assert conn.execute('SELECT id,request_id,config,config_sha256,created_at FROM model_lab_experiments').fetchone()==before
   assert conn.execute('SELECT operation FROM model_lab_experiments').fetchone()==('train_evaluate',)
   with pytest.raises(psycopg.errors.RaiseException):
    conn.execute("UPDATE model_lab_experiments SET operation='production_evaluation'WHERE id='old-experiment'")
  finally:conn.execute(sql.SQL('DROP SCHEMA {} CASCADE').format(sql.Identifier(namespace)))


@pytest.mark.parametrize('approved',[{'agent_capability_id':'text-qwen35-9b'}],indirect=True)
def test_private_parent_freezes_separate_nine_b_agent_without_pilot_runtime(approved):
 response=create(approved,key='private-nine-b')
 assert response.status_code==201,response.text
 with db.transaction()as conn:
  row=conn.execute('SELECT * FROM model_lab_experiments WHERE id=%s',(response.json()['id'],)).fetchone()
  assert row['config']['agent_capability_id']=='text-qwen35-9b'
  assert row['config']['production']['agent_capability_id']=='text-qwen35-9b'
  assert lab.agent_capability(row)=='text-qwen35-9b'
 assert set(row['config']['runtime'])==production.RUNTIME_FIELDS


@pytest.mark.parametrize('approved',[{'agent_capability_id':'text-qwen35-9b'}],indirect=True)
def test_missing_cold_planner_fails_before_parent_or_hold(approved):
 from . import model_preparation
 from .errors import fail
 approved['env']['monkeypatch'].setattr(model_preparation,'resolve',lambda *args:fail(503,'model_preparation_unavailable','Synthetic missing installed metadata.'))
 response=create(approved,key='missing-cold-planner')
 assert response.status_code==503,response.text
 with db.transaction()as conn:
  assert conn.execute('SELECT count(*)n FROM model_lab_experiments').fetchone()['n']==0
  assert conn.execute('SELECT count(*)n FROM jobs').fetchone()['n']==0
