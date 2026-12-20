"""Disposable SQL campaign contracts. Synthetic evidence never admits a GPU."""
from copy import deepcopy
from concurrent.futures import ThreadPoolExecutor
import pytest
from fastapi import HTTPException
from . import db,model_lab_campaigns as flow,model_lab_curriculum as core
from .test_operations import environment
from .test_model_lab_curriculum_owned import owned,owned_boundary,create as campaign_create,imported_fixture,import_request

@pytest.fixture
def campaign(owned):
 env=owned;imported_fixture(env);row=campaign_create(env).json()
 assert import_request(env,row['id']).status_code==200
 return env,row

@pytest.fixture
def ready(campaign,monkeypatch):
 env,row=campaign
 matrix={'full_training_input_snapshot_bytes':1024,'pair_budget':{'max_execution_seconds':300,'max_storage_bytes':8*1024**2,'retention_days':1},'dataset_digest':'b'*64,'matrix_digest':'c'*64,'execution_envelope':{'physical_devices':[0]},
  'campaign_budget':{'max_wall_seconds':7200,'max_native_operations':60,'max_storage_bytes':24*1024**3,'max_credits':2000},
  'comparisons':[{'id':name,'techniques':['T2'],'recipe_digest':letter*64,
   'native_config':{'synthetic_cpu_fixture':True,'physical_device':0,'steps':4,'max_wall_seconds':300,'max_output_bytes':1024**3},
   'inference_schedule':[{'sample_id':'synthetic-scene','variant':variant,'seed':42,'settings_digest':'d'*64}for variant in('baseline','candidate')],
   'selected_from_validation':None}for name,letter in [('S00','a'),('S02','e')]]}
 from . import model_lab_production
 monkeypatch.setattr(model_lab_production,'planning_preflight',lambda *a,**k:None)
 monkeypatch.setattr(flow,'_matrix',lambda conn,value:{'content':deepcopy(matrix),'content_sha256':db.digest(matrix)})
 monkeypatch.setattr(flow,'scientific_scope',lambda *a,**k:{'synthetic_cpu_scope':True})
 monkeypatch.setattr(core,'require_training_ready',lambda *a,**k:{'runtime':{'runtime_image_digest':'sha256:'+'1'*64,'executor_digest':'2'*64,'engine_digest':'3'*64}})
 monkeypatch.setattr(flow,'dispatch_profile',lambda:{'value':{'device':0,'executor_digest':'2'*64,'engine_digest':'3'*64,'max_steps':2000,'max_wall_seconds':7200,'max_output_bytes':256*1024**3,'max_snapshot_bytes':256*1024**3},'image':{'image_digest':'sha256:'+'1'*64},'raw_sha256':'9'*64})
 return env,row,matrix

def body(matrix,request='run-one',comparison='S00'):
 return {'request_id':request,'matrix_digest':matrix['matrix_digest'],'comparison_ids':[comparison],'device':0,
  'budget':{'max_wall_seconds':1800,'max_native_operations':4,'max_storage_bytes':4*1024**3,'max_credits':1000}}

def post(env,row,value,key=None):
 return env['client'].post('/v1/model-lab/curriculum/campaigns/'+row['id']+'/runs',
  headers={**env['headers']('operator'),'Idempotency-Key':key or value['request_id']},json=value)

def test_real_missing_human_metric_matrix_never_dispatches(campaign):
 env,row=campaign
 response=env['client'].get('/v1/model-lab/curriculum/campaigns/'+row['id']+'/execution',headers=env['headers']('operator'))
 assert response.status_code==200,response.text
 assert response.json()['ready']is False and response.json()['source_review_counts']['approve']==0
 denied=post(env,row,body({'matrix_digest':'c'*64}))
 assert denied.status_code==409
 with db.transaction()as conn:
  assert conn.execute('SELECT count(*)n FROM model_lab_campaign_runs').fetchone()['n']==0
  assert conn.execute('SELECT count(*)n FROM model_lab_campaign_dispatches').fetchone()['n']==0

def test_concurrent_idempotent_admission_and_status_only_lookup(ready):
 env,row,matrix=ready;value=body(matrix)
 with ThreadPoolExecutor(max_workers=3)as pool:results=list(pool.map(lambda _:post(env,row,value),range(3)))
 assert all(r.status_code==202 for r in results),[r.text for r in results]
 ident=results[0].json()['id'];assert {r.json()['id']for r in results}=={ident}
 lookup=env['client'].get('/v1/model-lab/curriculum/campaigns/'+row['id']+'/runs/by-request/run-one',headers=env['headers']('operator'))
 assert lookup.status_code==200 and lookup.json()['id']==ident
 assert post(env,row,{**value,'device':4}).status_code==409
 assert post(env,row,body(matrix,'new-request')).status_code==409
 with db.transaction()as conn:
  assert conn.execute('SELECT count(*)n FROM model_lab_campaign_runs').fetchone()['n']==1
  assert conn.execute('SELECT count(*)n FROM model_lab_campaign_attempts').fetchone()['n']==1
  assert conn.execute('SELECT count(*)n FROM model_lab_campaign_reservations').fetchone()['n']==1
  assert conn.execute('SELECT count(*)n FROM jobs').fetchone()['n']==0

def test_frozen_cumulative_budget_cannot_reset_for_disjoint_subsets(ready):
 env,row,matrix=ready;first=body(matrix);first['budget']['max_credits']=1200
 assert post(env,row,first).status_code==202
 other=body(matrix,'second','S02');other['budget']['max_credits']=1200
 response=post(env,row,other);assert response.status_code==409 and response.json()['detail']['code']=='model_lab_campaign_cumulative_budget'

def test_narrow_request_counts_training_and_both_inference_calls(ready):
 env,row,matrix=ready;value=body(matrix);value['budget']['max_native_operations']=2
 assert post(env,row,value).status_code==409

def test_expired_coordinator_becomes_uncertain_without_new_native(ready):
 env,row,matrix=ready;ident=post(env,row,body(matrix)).json()['id']
 leased=flow.claim('synthetic-coordinator');assert leased['id']==ident
 with db.transaction()as conn:conn.execute("UPDATE model_lab_campaign_runs SET lease_until=now()-interval '1 second'WHERE id=%s",(ident,))
 assert flow.claim('replacement')is None
 with db.transaction()as conn:
  assert conn.execute('SELECT status FROM model_lab_campaign_runs WHERE id=%s',(ident,)).fetchone()['status']=='uncertain'
  assert conn.execute('SELECT count(*)n FROM model_lab_campaign_dispatches').fetchone()['n']==0

def test_native_intent_burns_original_and_cancellation_retains_status_only(ready):
 env,row,matrix=ready;ident=post(env,row,body(matrix)).json()['id'];leased=flow.claim('synthetic-coordinator')
 with db.transaction()as conn:attempt=conn.execute('SELECT * FROM model_lab_campaign_attempts WHERE run_id=%s',(ident,)).fetchone()
 reserved=flow.reserve_native(leased,attempt);assert reserved['native_action_id']
 with pytest.raises(HTTPException):flow.reserve_native(leased,attempt)
 response=env['client'].post('/v1/model-lab/curriculum/campaigns/'+row['id']+'/runs/'+ident+'/cancel',headers=env['headers']('operator'),json={})
 assert response.status_code==200
 assert flow.finish(leased,'cancelled')
 with db.transaction()as conn:
  assert conn.execute('SELECT status FROM model_lab_campaign_runs WHERE id=%s',(ident,)).fetchone()['status']=='uncertain'
  assert conn.execute('SELECT count(*)n FROM model_lab_campaign_dispatches').fetchone()['n']==1


def test_storage_commitments_are_durable_nonrefundable_and_idempotent(ready):
 env,row,matrix=ready;ident=post(env,row,body(matrix)).json()['id'];leased=flow.claim('synthetic-coordinator')
 with db.transaction()as conn:
  first=flow.reserve_storage(conn,leased,'original-output',3*1024**3,{'synthetic_cpu':'original'})
 with db.transaction()as conn:
  assert flow.reserve_storage(conn,leased,'original-output',3*1024**3,{'synthetic_cpu':'original'})['id']==first['id']
 with pytest.raises(ValueError,match='CUMULATIVE_STORAGE'):
  with db.transaction()as conn:flow.reserve_storage(conn,leased,'another-output',2*1024**3,{'synthetic_cpu':'second'})
 assert flow.finish(leased,'failed',error_code='SYNTHETIC_EXPECTED_FAILURE')
 with db.transaction()as conn:
  assert conn.execute('SELECT sum(bytes)n FROM model_lab_campaign_storage_reservations WHERE run_id=%s',(ident,)).fetchone()['n']==3*1024**3


def test_resume_never_replays_original_native_or_resets_deadline(ready):
 env,row,matrix=ready;ident=post(env,row,body(matrix)).json()['id'];leased=flow.claim('synthetic-coordinator')
 with db.transaction()as conn:
  attempt=conn.execute('SELECT * FROM model_lab_campaign_attempts WHERE run_id=%s',(ident,)).fetchone()
 reserved=flow.reserve_native(leased,attempt)
 assert flow.finish(leased,'blocked',error_code='CAMPAIGN_TYPED_EVALUATION_REQUIRED')
 response=env['client'].post('/v1/model-lab/curriculum/campaigns/'+row['id']+'/runs/'+ident+'/resume',
  headers=env['headers']('operator'),json={'expected_config_sha256':leased['config_sha256']})
 assert response.status_code==409
 with db.transaction()as conn:
  assert conn.execute('SELECT count(*)n FROM model_lab_campaign_dispatches WHERE run_id=%s',(ident,)).fetchone()['n']==1
  current=conn.execute('SELECT * FROM model_lab_campaign_runs WHERE id=%s',(ident,)).fetchone()
  assert current['config']==leased['config'] and current['status']=='uncertain'


def test_validation_cannot_spend_earmarked_final_budget(ready):
 env,row,matrix=ready
 matrix['validation_budget']={**matrix['campaign_budget'],'max_credits':999}
 response=post(env,row,body(matrix));assert response.status_code==409
 with db.transaction()as conn:assert conn.execute('SELECT count(*)n FROM model_lab_campaign_runs').fetchone()['n']==0


def test_final_exposure_and_storage_are_visible_before_sealed_import_callback(ready,monkeypatch,tmp_path):
 """Synthetic final identity only; real SQL commits, zero heldout/media reads."""
 from . import model_lab_campaign_final as final,model_lab_campaign_evidence as evidence
 from services.model_lab import campaign_native
 from ml.ltx_lab import kubric_official as official
 env,row,matrix=ready;request=body(matrix);request['budget']['max_storage_bytes']=22*1024**3
 ident=post(env,row,request).json()['id'];leased=flow.claim('synthetic-final-coordinator')
 groups=['scn'+str(i).zfill(5)for i in range(9800,10000)]
 cohort_digest='7'*64;inventory_digest='6'*64
 inventory={'dataset_digest':'b'*64,'official_split':'test','inventory_digest':inventory_digest,
  'publisher_inventory':{'group_ids':groups,'source':{'sha256':official.SPLITS['test']['sha256']},'media_accessed':False}}
 ref={'evidence_id':'synthetic-test-inventory','digest':db.digest(inventory)}
 with db.transaction()as conn:
  campaign=core._find(conn,row['id'],'workspaceA')
  conn.execute('INSERT INTO model_lab_final_cohorts(campaign_id,workspace_id,dataset_id,head_epoch,dataset_manifest_digest,split_sha256,cohort_digest,group_records,groups_digest)VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s)',
   (row['id'],'workspaceA',campaign['dataset_id'],1,'b'*64,inventory_digest,cohort_digest,db.jsonb([]),db.digest([])))
  conn.execute('INSERT INTO model_lab_scientific_records(id,campaign_id,workspace_id,head_epoch,kind,slot,authority_sha256,envelope_sha256,content,content_sha256,operator_id)VALUES(%s,%s,%s,1,%s,%s,%s,%s,%s,%s,%s)',
   (ref['evidence_id'],row['id'],'workspaceA','official_evaluation_inventory','test','a'*64,'d'*64,db.jsonb(inventory),ref['digest'],'operator'))
 synthetic={**leased,'config':{**leased['config'],'operation':'final_heldout','inventory_reference':ref,'cohort_digest':cohort_digest}}
 monkeypatch.setattr(final,'_current',lambda *args:(synthetic,campaign,{'content_sha256':'5'*64}))
 monkeypatch.setattr(evidence,'_authority',lambda:({'dataset_roots':{'official_evaluation':str(tmp_path)}},'a'*64))
 ffmpeg=tmp_path/'ffmpeg';ffprobe=tmp_path/'ffprobe';ffmpeg.write_bytes(b'synthetic');ffprobe.write_bytes(b'synthetic')
 monkeypatch.setenv(campaign_native.CONFIG_ENV,'synthetic-private')
 monkeypatch.setattr(campaign_native,'load_profile',lambda *args:{'value':{'ffmpeg':str(ffmpeg),'dataset_root':str(tmp_path),'import_id':'synthetic','dataset_digest':'b'*64}})
 calls=[]
 def importer(*args,**kwargs):
  calls.append(True)
  with db.transaction()as observer:
   assert observer.execute('SELECT count(*)n FROM model_lab_heldout_exposures WHERE campaign_id=%s',(row['id'],)).fetchone()['n']==200
   assert observer.execute("SELECT count(*)n FROM model_lab_scientific_records WHERE campaign_id=%s AND kind='heldout_read_admission'",(row['id'],)).fetchone()['n']==1
   assert observer.execute("SELECT bytes FROM model_lab_campaign_storage_reservations WHERE run_id=%s AND scope='final-sealed-import'",(ident,)).fetchone()['bytes']==official.CAPS['retained_bytes']
  kwargs['authorize_test'](official_evaluation_manifest_digest=inventory_digest,group_ids=groups)
  raise ValueError('SYNTHETIC_IMPORT_STOP_BEFORE_READ')
 with pytest.raises(ValueError,match='SYNTHETIC_IMPORT_STOP_BEFORE_READ'):final.open_heldout(synthetic,lambda:True,importer=importer)
 assert calls==[True]
 with pytest.raises(ValueError):final.open_heldout(synthetic,lambda:True,importer=importer)
 assert calls==[True]
 with db.transaction()as conn:
  assert conn.execute('SELECT count(*)n FROM model_lab_heldout_exposures WHERE campaign_id=%s',(row['id'],)).fetchone()['n']==200
