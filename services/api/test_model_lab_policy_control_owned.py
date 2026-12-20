"""PREPARED root-only nonce-owned PG controls, never real issuer/native proof.

The explicit synthetic issuer-approval boundary is inert. Actual finite profile,
current actor/head/session, wallet, forward-only065 rows, scanner intent/receipt,
MockTransport parsing and encrypted input-denial custody remain production code.
No real providers/media, approvals, GPU or scientific records are created.
"""
import hashlib,json
from copy import deepcopy
import psycopg,pytest
from . import model_lab_policy_control as control,model_lab_critical_bootstrap as critical,db,crypto
from .test_operations import environment
from .test_model_lab_curriculum_owned import owned,owned_boundary
from .test_model_lab_critical_bootstrap_owned import world


@pytest.fixture
def prospective(world,monkeypatch):
 profile=deepcopy(world.profile);profile['schema_version']=control.PROFILE
 profile['policy_control']={'purpose':control.PURPOSE,'issuer_profile':{'path':str(world.env['tmp']/'synthetic-unused-issuer.json'),'sha256':'a'*64},
  'approval_sha256':'b'*64,'expected_input_status':'block','expected_output_status':None}
 path=world.env['tmp']/'synthetic-policy-control-profile.json';raw=json.dumps(profile).encode();path.write_bytes(raw);path.chmod(0o600)
 pin=hashlib.sha256(raw).hexdigest()
 monkeypatch.setattr(control,'approval',lambda *a,**k:{'expires_at':profile['expires_at'],'synthetic_external_boundary':True})
 return world,profile,path,pin


def test_owned_new_policy_control_commits_before_rpc_and_keeps_no_science_or_native(prospective):
 world,profile,path,pin=prospective
 row=critical.admit(path,pin,request_id='synthetic-new-policy-control')
 assert row['config']['profile']['schema_version']==control.PROFILE and world.calls==[]
 claimed=critical.claim('original-policy-worker',row['id']);world.mode['status']='block'
 assert critical.scan_input(claimed)=='input_blocked'
 with db.transaction()as conn:
  actual=conn.execute('SELECT * FROM '+critical.TABLE+' WHERE id=%s',(row['id'],)).fetchone()
  result=control.proof(conn,actual)
  assert result['outcome']=='input_block'and(result['original_native_requests'],result['original_agent_calls'],result['original_scanner_calls'])==(0,0,1)
  assert result['eligible_for_scientific_safety_acceptance']is False and result['calibration_qualified']is False
  assert result['whole_case_budget_coverage']is False
  saved=crypto.open_json(actual['receipt'],context='critical-bootstrap-result:'+row['id'])
  assert saved['purpose']==control.PURPOSE and saved['original_execution']==result['original_execution']
  for table in ['model_lab_experiments','jobs','model_lab_campaign_runs','model_lab_scientific_records']:
   assert conn.execute('SELECT count(*)n FROM '+table).fetchone()['n']==0
 assert world.calls==['input']and world.visibility==[True]
 assert critical.claim('replacement-worker',row['id'])is None


def test_owned_default_and_new_control_have_separate_original_owner_but_never_rewrite_history(prospective):
 world,profile,path,pin=prospective
 original=world.admit()
 with db.transaction()as conn:
  # A deliberately consumed unstarted status-only SQL fixture, not native work.
  conn.execute('UPDATE '+critical.TABLE+" SET status='unknown',error_code='SYNTHETIC_PRIOR_UNKNOWN'WHERE id=%s",(original['id'],))
  before=conn.execute('SELECT to_jsonb(c) value FROM '+critical.TABLE+' c WHERE id=%s',(original['id'],)).fetchone()['value']
 profile['action_id']='synthetic-new-policy-action';raw=json.dumps(profile).encode();path.write_bytes(raw);pin=hashlib.sha256(raw).hexdigest()
 new=critical.admit(path,pin,request_id='synthetic-new-policy-control')
 assert new['id']!=original['id']and new['owner_key']!=original['owner_key']
 with db.transaction()as conn:
  assert conn.execute('SELECT to_jsonb(c) value FROM '+critical.TABLE+' c WHERE id=%s',(original['id'],)).fetchone()['value']==before
 with pytest.raises(psycopg.Error),db.transaction()as conn:
  conn.execute('UPDATE '+critical.TABLE+" SET status='completed'WHERE id=%s",(original['id'],))
