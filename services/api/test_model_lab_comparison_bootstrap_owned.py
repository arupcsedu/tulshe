"""Prepared nonce-owned SQL controls; root alone runs disposable PostgreSQL.

All inputs/encryption/records are synthetic. No model/provider/media/runtime is
opened. Passing these controls does not produce scientific or native evidence.
"""
import pytest
import psycopg
from . import crypto,db,model_lab_comparison_bootstrap as boot
from .test_operations import environment
from .test_model_lab_curriculum_owned import owned,owned_boundary,create


@pytest.fixture
def collection(owned):
 env=owned;result=create(env);assert result.status_code==201,result.text
 with db.transaction()as conn:
  campaign=conn.execute('SELECT * FROM model_lab_campaigns WHERE id=%s',(result.json()['id'],)).fetchone()
  session=conn.execute("SELECT token_hash FROM sessions WHERE user_id='operator'").fetchone()['token_hash']
  cfg={'inputs':{'samples':[{'sample_id':'synthetic'}],'full_grid':False,'required_wall_seconds':60},
   'execution_expires_at':(db.now()+__import__('datetime').timedelta(hours=1)).isoformat()}
  row=conn.execute("INSERT INTO model_lab_comparison_bootstraps(id,owner_key,workspace_id,campaign_id,operator_id,owner_id,session_hash,head_epoch,request_id,profile_sha256,profile,attestation,config,config_sha256)VALUES('synthetic-comparison','synthetic-owner','workspaceA',%s,'operator','owner',%s,%s,'synthetic-request',%s,%s,%s,%s,%s)RETURNING *",
   (campaign['id'],session,campaign['head_epoch'],'a'*64,db.jsonb({'synthetic':True}),db.jsonb(crypto.seal_json({'synthetic':True},context='comparison-bootstrap:synthetic-comparison')),db.jsonb(cfg),db.digest(cfg))).fetchone()
 return env,row


def test_grant_immutable_delete_and_unclaimed_completion_are_rejected(collection):
 _,row=collection
 for sql in ["UPDATE model_lab_comparison_bootstraps SET config='{}'WHERE id=%s",
   "DELETE FROM model_lab_comparison_bootstraps WHERE id=%s",
   "UPDATE model_lab_comparison_bootstraps SET status='completed'WHERE id=%s",
   "UPDATE model_lab_comparison_bootstraps SET status='running'WHERE id=%s"]:
  with pytest.raises(psycopg.Error),db.transaction()as conn:conn.execute(sql,(row['id'],))


def test_only_one_original_claim_and_no_lease_replacement(collection,monkeypatch):
 _,row=collection
 # This test isolates SQL ownership from genuine external/native authorities.
 monkeypatch.setattr(boot,'current',lambda conn,value,**kw:value)
 first=boot.claim('synthetic-worker',row['id']);assert first['status']=='running'
 assert boot.claim('replacement-worker',row['id'])is None
 for sql in ["UPDATE model_lab_comparison_bootstraps SET worker_id='replacement'WHERE id=%s",
   "UPDATE model_lab_comparison_bootstraps SET lease_token='replacement'WHERE id=%s",
   "UPDATE model_lab_comparison_bootstraps SET status='queued'WHERE id=%s"]:
  with pytest.raises(psycopg.Error),db.transaction()as conn:conn.execute(sql,(row['id'],))


def test_original_phase_terminal_proof_and_storage_are_monotone(collection,monkeypatch):
 _,row=collection;monkeypatch.setattr(boot,'current',lambda conn,value,**kw:value)
 row=boot.claim('synthetic-worker',row['id'])
 phase=boot.start_phase(row,'synthetic-original','native',{'native_action_id':'synthetic-native'})
 with pytest.raises(psycopg.Error),db.transaction()as conn:
  conn.execute("UPDATE model_lab_comparison_bootstrap_phases SET status='completed'WHERE id=%s",(phase['id'],))
 boot.finish_phase(row,phase,{'synthetic':True,'not_native_evidence':True})
 with pytest.raises(ValueError):boot.finish_phase(row,phase,{'replacement':True})
 with pytest.raises(ValueError):boot.start_phase(row,'synthetic-original','native',{'native_action_id':'new'})
 with pytest.raises(psycopg.Error),db.transaction()as conn:
  conn.execute('DELETE FROM model_lab_comparison_bootstrap_phases WHERE id=%s',(phase['id'],))
 with db.transaction()as conn:conn.execute('UPDATE model_lab_comparison_bootstraps SET reserved_storage=1 WHERE id=%s',(row['id'],))
 with pytest.raises(psycopg.Error),db.transaction()as conn:conn.execute('UPDATE model_lab_comparison_bootstraps SET reserved_storage=0 WHERE id=%s',(row['id'],))


def test_operator_workspace_scoped_status_and_original_request_lookup(collection):
 _,row=collection
 with db.transaction()as conn:
  result=boot.status(conn,'workspaceA','operator',request_id='synthetic-request')
  assert result['id']==row['id']and result['scientific_training_admitted']is False
  assert 'attestation'not in result and 'session_hash'not in result
  with pytest.raises(ValueError):boot.status(conn,'workspaceB','operator',collection_id=row['id'])
  with pytest.raises(ValueError):boot.status(conn,'workspaceA','foreign',request_id='synthetic-request')


def test_expired_queued_original_is_terminal_without_starving_queue(collection,monkeypatch):
 _,row=collection;monkeypatch.setattr(boot,'now',lambda:db.now()+__import__('datetime').timedelta(hours=2))
 assert boot.claim('synthetic-worker',row['id'])is None
 with db.transaction()as conn:
  stored=conn.execute('SELECT * FROM model_lab_comparison_bootstraps WHERE id=%s',(row['id'],)).fetchone()
  assert stored['status']=='incomplete'and stored['worker_id']is None
  receipt=crypto.open_json(stored['receipt'],context='comparison-bootstrap-result:'+row['id'])
  assert receipt['native_started']is False and 'INSUFFICIENT_REMAINING_GRANT'in receipt['reason_code']
 assert boot.claim('replacement-worker',row['id'])is None


def test_revoked_queued_original_commits_negative_status(collection,monkeypatch):
 _,row=collection
 with db.transaction()as conn:
  campaign=conn.execute('SELECT * FROM model_lab_campaigns WHERE id=%s',(row['campaign_id'],)).fetchone()
  conn.execute('UPDATE sessions SET revoked_at=clock_timestamp()WHERE token_hash=%s',(row['session_hash'],))
 scope={k:row[k]for k in ['workspace_id','campaign_id','operator_id','head_epoch']}|{'campaign_config_sha256':campaign['config_sha256']}
 monkeypatch.setattr(boot,'_load',lambda value:({'scope':scope},{}))
 assert boot.claim('synthetic-worker',row['id'])is None
 with db.transaction()as conn:
  stored=conn.execute('SELECT * FROM model_lab_comparison_bootstraps WHERE id=%s',(row['id'],)).fetchone()
  assert stored['status']=='incomplete'
  assert crypto.open_json(stored['receipt'],context='comparison-bootstrap-result:'+row['id'])['native_started']is False


def test_finite_service_identity_allows_natural_ttl_but_never_revocation(collection):
 _,row=collection
 with db.transaction()as conn:
  campaign=conn.execute('SELECT * FROM model_lab_campaigns WHERE id=%s',(row['campaign_id'],)).fetchone()
  scope={k:row[k]for k in ['workspace_id','campaign_id','operator_id','head_epoch']}|{'campaign_config_sha256':campaign['config_sha256']}
  conn.execute("UPDATE sessions SET expires_at=clock_timestamp()-interval '1 second'WHERE token_hash=%s",(row['session_hash'],))
  with pytest.raises(ValueError):boot.shared.current_operator(conn,scope,session_hash=row['session_hash'])
  _,original=boot.shared.current_operator(conn,scope,session_hash=row['session_hash'],allow_expired_session=True)
  assert original['expires_at']<db.now()
  conn.execute('UPDATE sessions SET revoked_at=clock_timestamp()WHERE token_hash=%s',(row['session_hash'],))
  with pytest.raises(ValueError):boot.shared.current_operator(conn,scope,session_hash=row['session_hash'],allow_expired_session=True)
