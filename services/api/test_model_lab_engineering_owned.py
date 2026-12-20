"""Explicit synthetic receipt projection in an owned disposable SQL database."""
from copy import deepcopy
import hashlib,json
import pytest
from fastapi import HTTPException
from . import db,model_lab_curriculum as core,model_lab_engineering as engineering
from .test_operations import environment
from .test_model_lab_curriculum_owned import owned,owned_boundary,create,imported_fixture,import_request,profile_fixture,register_profile

@pytest.fixture
def campaign(owned):
 imported_fixture(owned);ident=create(owned).json()['id'];assert import_request(owned,ident).status_code==200
 return owned,ident

def zero_profile(env):
 intent,path,proof=profile_fixture(env);value=json.loads(intent.read_text());value['device']=0
 value['gpu_uuid']='GPU-1de0ed93-2068-9ecc-ab8f-a040f14e6a9f'
 raw=json.dumps(value,sort_keys=True,separators=(',',':')).encode();intent.write_bytes(raw)
 proof.update(device=0,gpu_uuid=value['gpu_uuid'],intent_sha256=hashlib.sha256(raw).hexdigest())
 return intent,path,proof

def test_gpu0_projection_retains_distinct_actions_same_config_without_qualifying_science(campaign):
 env,ident=campaign;intent,path,proof=zero_profile(env)
 first=register_profile(env,ident,intent,path,proof);assert first['resource_profiles'][0]['physical_device']==0
 value=json.loads(intent.read_text());value['native_action_id']='synthetic-resumed-original'
 raw=json.dumps(value,sort_keys=True,separators=(',',':')).encode();intent.write_bytes(raw)
 proof.update(native_action_id=value['native_action_id'],intent_sha256=hashlib.sha256(raw).hexdigest())
 proof['qualification']['new_updates']=1
 second=register_profile(env,ident,intent,path,proof)
 assert len(second['resource_profiles'])==2 and len({row['native_action_id']for row in second['resource_profiles']})==2
 response=env['client'].get('/v1/model-lab/curriculum/campaigns/'+ident+'/engineering',headers=env['headers']('operator'))
 assert response.status_code==200,response.text
 result=response.json();assert result['per_device']==[{'physical_device':0,'native_operations':2,'new_optimizer_updates':3,'completed_resource_actions':2,'expected_failed_interruptions':0}]
 assert result['scientific_training_admitted']is False and result['quality_qualified']is False
 assert '/private/'not in response.text and 'receipt_path'not in response.text


def test_expected_failed_interruption_and_resume_remain_separate_from_completed_resource(campaign):
 env,ident=campaign;intent,path,proof=zero_profile(env);register_profile(env,ident,intent,path,proof)
 with db.transaction()as conn:
  row=core._find(conn,ident,'workspaceA')
  engineering._record(conn,row,'engineering_interruption','synthetic-stop',{'status':'verified','native_action_id':'synthetic-stop',
   'physical_device':0,'config_digest':'c'*64,'recipe_digest':'d'*64,'committed_updates':2},'operator','e'*64,'f'*64)
  result=engineering.summary(conn,row)
 assert result['per_device'][0]['native_operations']==2 and result['per_device'][0]['expected_failed_interruptions']==1
 assert result['per_device'][0]['new_optimizer_updates']==4
 assert result['actions'][-1]['state']=='expected_failed_interruption'


def test_queue_index_does_not_accept_forged_pass_flags_or_public_files(campaign):
 env,ident=campaign;path=env['tmp']/'bad-index.json';path.write_text(json.dumps({'passed':True}));path.chmod(0o600)
 with pytest.raises(ValueError),db.transaction()as conn:
  engineering.register_queue_from_file(conn,ident,path,workspace_id='workspaceA',operator_id='operator',expected_sha256=hashlib.sha256(path.read_bytes()).hexdigest())
 path.chmod(0o644)
 with pytest.raises(ValueError),db.transaction()as conn:
  engineering.register_queue_from_file(conn,ident,path,workspace_id='workspaceA',operator_id='operator',expected_sha256=hashlib.sha256(path.read_bytes()).hexdigest())


def test_track_diagnostic_is_visible_idempotent_and_cannot_advance_science(campaign):
 from .test_model_lab_camera_diagnostics import report as diagnostic_fixture
 env,ident=campaign;report=diagnostic_fixture.__wrapped__()
 report['dataset_manifest_digest']='b'*64;report['input_scope']['dataset_manifest_digest']='b'*64
 path=env['tmp']/'track-diagnostic.json';raw=json.dumps(report,sort_keys=True,separators=(',',':')).encode()
 path.write_bytes(raw);path.chmod(0o600);checksum=hashlib.sha256(raw).hexdigest()
 def register(conn):
  return engineering.register_camera_diagnostic_from_file(conn,ident,path,workspace_id='workspaceA',
   operator_id='operator',expected_sha256=checksum)
 with db.transaction()as conn:
  first=register(conn);second=register(conn)
  assert first==second and first['qualified']is False and first['primary_admission_granted']is False
 response=env['client'].get('/v1/model-lab/curriculum/campaigns/'+ident+'/engineering',headers=env['headers']('operator'))
 assert response.status_code==200,response.text
 result=response.json();assert len(result['metric_diagnostics'])==1
 value=result['metric_diagnostics'][0]
 assert value['method_id']==report['method_id']and value['qualified']is False
 assert 'world_orbit_subject_anchor_support'in value['blockers']
 assert str(path)not in response.text and 'source_sha256'not in response.text
 with db.transaction()as conn:
  assert conn.execute("SELECT count(*)n FROM model_lab_scientific_records WHERE campaign_id=%s AND kind='metric_qualification'",(ident,)).fetchone()['n']==0
  assert conn.execute('SELECT count(*)n FROM model_lab_campaign_runs WHERE campaign_id=%s',(ident,)).fetchone()['n']==0
  assert conn.execute('SELECT count(*)n FROM model_lab_experiments').fetchone()['n']==0
