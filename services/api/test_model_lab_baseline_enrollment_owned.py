"""PREPARED original baseline constructor/SQL enrollment; root alone runs PG.

Synthetic issuer/native/profile seams cannot qualify a model or a method. Real
factory transactions, canonical slot binding, wallet checks and immutable067
rows are exercised in an owned disposable schema, with no source/media/GPU.
"""
from copy import deepcopy
from datetime import timedelta
import hashlib
import pytest
from . import billing,db,model_lab_qualification_enrollment as enroll,model_lab_grounded_qualification as q
from .test_operations import environment
from .test_model_lab_curriculum_owned import owned,owned_boundary,create


@pytest.fixture
def constructor(owned,monkeypatch):
 from services.model_lab.test_production_orchestrator import row as ordinary
 from services.model_lab import production,campaign_native
 from services.workers.media.native import private_ltx_client
 monkeypatch.delenv('TULSHE_WRITER_FENCE_REQUIRED',raising=False)
 response=create(owned);assert response.status_code==201,response.text
 with db.transaction()as conn:
  campaign=conn.execute('SELECT * FROM model_lab_campaigns WHERE id=%s',(response.json()['id'],)).fetchone()
  token=conn.execute("SELECT token_hash FROM sessions WHERE user_id='operator'").fetchone()['token_hash']
 source=ordinary()['config']['production'];source.update(workspace_id='workspaceA',campaign_id=campaign['id'],head_epoch=campaign['head_epoch'],
  source_adapter_campaign_id=campaign['id'],
  runtime={'physical_device':0,'gpu_uuid':'synthetic-gpu-uuid'},pair_digest='a'*64)
 settings={'synthetic_frozen_settings':True};prompt='Original synthetic SQL engineering fixture, no native generation.'
 slot={'sample_id':'scn09600-cam00','seed':42,'prompt':prompt,'prompt_sha256':hashlib.sha256(prompt.encode()).hexdigest(),
  'settings_sha256':db.digest(settings),'case_ids':['synthetic-baseline-slot']}
 case={'id':slot['case_ids'][0],'sample_id':slot['sample_id'],'group_id':'scn09600','seed':42,'variant':'baseline',
  'dataset_sha256':'b'*64,'prompt_sha256':slot['prompt_sha256'],'prompt_plan_sha256':'f'*64,
  'settings_sha256':slot['settings_sha256'],'split':'calibration','control':'ordinary_generated_video'}
 protocol={'schema_version':q.PREREG,'evaluation_manifest_sha256':'c'*64,'expires_at':(db.now()+timedelta(hours=2)).isoformat(),'cases':[case]}
 content={'protocol':protocol,'source_fingerprints':{'scn09600':'d'*64}}
 profile={'schema_version':enroll.BASELINE_PROFILE_SCHEMA,'native_control':{'kind':'baseline-only','optimizer_executed':False},
  'scope':{'dataset_digest':'b'*64},'host_profile':{'path':'/tmp/synthetic-unused-host-profile','sha256':'e'*64},
  'pair_budget':{'max_credits':405,'max_execution_seconds':300,'max_storage_bytes':1024**2,'retention_days':1}}
 cfg={'inputs':{'source_pair':source,'runtime':source['runtime'],'agent_manifest':enroll.lab.role_manifest(required=True,scope=enroll.SCOPE),
  'slots':[slot],'validation_manifest_digest':'c'*64,'grid_sha256':db.digest([slot])},'pair_budget':profile['pair_budget'],
  'limits':{'max_storage_bytes':8*1024**2,'max_credits':405,'max_native_operations':1,'max_active_parents':1},
  'execution_expires_at':(db.now()+timedelta(hours=1)).isoformat()}
 with db.transaction()as conn:
  ledger=conn.execute('''INSERT INTO model_lab_metric_preregistrations(id,workspace_id,campaign_id,head_epoch,operator_id,dataset_digest,
   protocol_sha256,issuer_profile_sha256,content,content_sha256)VALUES('synthetic-baseline-protocol','workspaceA',%s,%s,'operator',%s,%s,%s,%s,%s)RETURNING *''',
   (campaign['id'],campaign['head_epoch'],'b'*64,'c'*64,'d'*64,db.jsonb(content),db.digest(content))).fetchone()
  conn.execute('''INSERT INTO model_lab_metric_reserved_groups(preregistration_id,workspace_id,dataset_digest,source_fingerprint,group_id,split)
   VALUES('synthetic-baseline-protocol','workspaceA',%s,%s,'scn09600','calibration')''',('b'*64,'d'*64))
  row=conn.execute('''INSERT INTO model_lab_qualification_collections(id,owner_key,workspace_id,campaign_id,operator_id,owner_id,session_hash,
   head_epoch,preregistration_id,request_id,profile_sha256,profile,attestation,config,config_sha256)
   VALUES('synthetic-baseline-original','synthetic-baseline-original','workspaceA',%s,'operator','owner',%s,%s,'synthetic-baseline-protocol',
   'synthetic-baseline-original',%s,%s,'{}',%s,%s)RETURNING *''',
   (campaign['id'],token,campaign['head_epoch'],'a'*64,db.jsonb(profile),db.jsonb(cfg),db.digest(cfg))).fetchone()
  conn.execute("UPDATE model_lab_qualification_collections SET status='running',worker_id='original-worker',lease_token='original-token',lease_until=now()+interval '1 hour',started_at=clock_timestamp() WHERE id=%s",(row['id'],))
  row=conn.execute('SELECT * FROM '+enroll.TABLE+' WHERE id=%s',(row['id'],)).fetchone()
  intent={'schema_version':enroll.SCHEMA+'-pair-intent','collection_id':row['id'],'config_sha256':row['config_sha256'],
   'slot':slot,'reserved_storage_bytes':4*profile['pair_budget']['max_storage_bytes']+2*1024**2}
  phase=conn.execute('''INSERT INTO model_lab_qualification_pairs(id,collection_id,slot,intent,intent_sha256)
   VALUES('synthetic-baseline-phase',%s,'scn09600-cam00:42',%s,%s)RETURNING *''',(row['id'],db.jsonb(intent),db.digest(intent))).fetchone()
 monkeypatch.setattr(enroll,'_load',lambda *a,**k:(profile,{'stepup_expires_at':(db.now()+timedelta(minutes=4)).isoformat()}))
 monkeypatch.setattr(enroll,'current',lambda conn,subject,**k:subject)
 monkeypatch.setattr(campaign_native,'load_profile',lambda *a:{'raw_sha256':'e'*64,'value':{'weights':'synthetic-unused-weights'}})
 monkeypatch.setattr(private_ltx_client,'_configuration',lambda:(None,{'story_profile':{}},None))
 monkeypatch.setattr(production,'_scope',lambda *a,**k:'synthetic-unused-output')
 def build(*a,**k):
  assert k['campaign_scope']['control_kind']=='base-only'
  return {'settings_digest':slot['settings_sha256'],'settings':settings,'digest':'a'*64,'command_digests':{'baseline':'e'*64}}
 monkeypatch.setattr(production,'build_pair',build)
 from . import model_lab_production as serving
 monkeypatch.setattr(serving,'_document',lambda:({'adapter_store':'synthetic-unused-store'},'a'*64,'b'*64))
 monkeypatch.setattr(enroll.shared,'current_operator',lambda *a,**k:campaign)
 # Only original issuer source is inert; bind_parents and its actual queued
 # parent/no-prior-job/slot/config/server-clock SQL checks remain production.
 monkeypatch.setattr(q,'issuer_profile',lambda *a:({'synthetic_issuer':True},'d'*64))
 monkeypatch.setattr(q,'_ledger',lambda *a:ledger)
 monkeypatch.setattr(q,'profile_for_preregistration',lambda *a:(ledger,{'synthetic_issuer':True},'d'*64),raising=False)
 return row,phase,ledger


@pytest.mark.parametrize('credits',[404,405])
def test_owned_atomic_single_baseline_binding_before_any_job_with_real_credit_check(constructor,credits):
 row,phase,ledger=constructor
 with db.transaction()as conn:billing.grant(conn,'workspaceA','allowance',credits,'synthetic-baseline-budget',db.now()+timedelta(hours=2))
 if credits==404:
  from fastapi import HTTPException
  with pytest.raises(HTTPException)as error:enroll.create_parent(row,phase,lambda:True)
  assert error.value.status_code==402
 else:
  parent=enroll.create_parent(row,phase,lambda:True);pair=parent['config']['production']
  assert pair['baseline_authorization_handle_only']is True and set(pair['command_digests'])=={'baseline'}
  assert pair['budgets']['max_credits']==405 and parent['config']['policy']['agent_call_limit']==9
  with db.transaction()as conn:
   enrolled=conn.execute('SELECT * FROM model_lab_metric_enrollments WHERE preregistration_id=%s',(ledger['id'],)).fetchall()
   assert len(enrolled)==1 and enrolled[0]['variant']=='baseline'and enrolled[0]['experiment_id']==parent['id']
   assert enrolled[0]['experiment_config_sha256']==parent['config_sha256']and enrolled[0]['created_at']>ledger['created_at']
   assert conn.execute('SELECT count(*)n FROM model_lab_tasks WHERE experiment_id=%s',(parent['id'],)).fetchone()['n']==7
 with db.transaction()as conn:
  assert conn.execute('SELECT count(*)n FROM jobs').fetchone()['n']==0
  assert conn.execute('SELECT count(*)n FROM model_lab_campaign_runs').fetchone()['n']==0
  assert conn.execute('SELECT count(*)n FROM model_lab_scientific_records').fetchone()['n']==0
  assert conn.execute('SELECT count(*)n FROM model_lab_experiments').fetchone()['n']==(1 if credits==405 else 0)
  assert conn.execute('SELECT count(*)n FROM model_lab_metric_enrollments').fetchone()['n']==(1 if credits==405 else 0)
  assert conn.execute('SELECT status FROM '+enroll.PAIRS+' WHERE id=%s',(phase['id'],)).fetchone()['status']==('queued'if credits==405 else'started')
