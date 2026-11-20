"""Actual PostgreSQL staff authorization; model bridge is explicitly synthetic."""
from unittest.mock import Mock
import pytest
from .test_admin import browser
from .test_operations import environment
from . import admin,db

@pytest.fixture
def private(browser,monkeypatch):
 monkeypatch.setenv('TULSHE_PRIVATE_ADAPTER_FIXTURE_ENABLED','1')
 registry=Mock();registry.create_fixture.return_value={'release_id':'private-release-'+'c'*24,'workspace_namespace':'workspaceA','checkpoint_digest':'d'*64}
 registry.read.return_value=registry.create_fixture.return_value
 registry.lineage.dependencies.return_value={'workspace_namespace':'workspaceA','source_ids':['private-source-one']}
 registry.qualify_fixture.return_value={'release_id':'private-release-'+'c'*24,'workspace_namespace':'workspaceA','actual_cpu_output':True,'private_training_performed':False,'quality_qualified':False,'production_eligible':False}
 monkeypatch.setattr('ml.private_registry.configured',lambda:registry)
 return browser,registry

def enqueue(world,**changes):
 env,_=world;params={'workspace_id':'workspaceA','source_release_id':'pretrained-release-'+'a'*16};params.update(changes)
 return env['client'].post('/v1/admin/actions',json={'kind':'private.verify_fixture','parameters':params},headers={**env['headers']('operator'),'Idempotency-Key':'private-action'})

def test_private_action_rejects_caller_account_namespace_abuse_and_disabled_fixture(private,monkeypatch):
 assert enqueue(private,account_id='other').status_code==422
 assert enqueue(private,workspace_id='../outside').status_code==422
 assert enqueue(private,workspace_id='missing_workspace').status_code==422
 monkeypatch.setenv('TULSHE_PRIVATE_ADAPTER_FIXTURE_ENABLED','0')
 assert enqueue(private).status_code==503
 assert private[1].create_fixture.call_count==0

def test_private_action_derives_current_owner_at_execution_and_preserves_actor(private):
 env,registry=private;response=enqueue(private);assert response.status_code==202,response.text;ident=response.json()['id']
 with db.transaction() as conn:
  conn.execute("UPDATE memberships SET role='editor' WHERE workspace_id='workspaceA' AND user_id='owner'")
  conn.execute("INSERT INTO memberships(workspace_id,user_id,role) VALUES('workspaceA','other','owner')")
 assert admin.run_once() is True
 registry.create_fixture.assert_called_once_with('workspaceA','pretrained-release-'+'a'*16,actor_id='operator',account_id='other',event_id=ident)
 registry.qualify_fixture.assert_called_once_with('private-release-'+'c'*24,'workspaceA',event_id=ident)
 action=env['client'].get('/v1/admin/actions/'+ident,headers=env['headers']('operator')).json()
 assert action['state']=='completed' and action['result']['private_training_performed'] is False
 assert enqueue(private).json()['id']==ident and admin.run_once() is False
 assert registry.qualify_fixture.call_count==1

@pytest.mark.parametrize('mutation',["INSERT INTO memberships(workspace_id,user_id,role) VALUES('workspaceA','other','owner')","UPDATE users SET deleted_at=now() WHERE id='owner'","INSERT INTO rights_withdrawals(id,event_key,kind,subject_id) VALUES('private_withdraw','private_owner_deleted','account','owner')"])
def test_private_action_rechecks_ambiguous_deleted_or_withdrawn_owner_before_model_work(private,mutation):
 env,registry=private;response=enqueue(private);assert response.status_code==202,response.text;ident=response.json()['id']
 with db.transaction() as conn:conn.execute(mutation)
 assert admin.run_once() is True
 registry.create_fixture.assert_not_called();registry.qualify_fixture.assert_not_called()
 with db.transaction() as conn:row=conn.execute('SELECT state,error_code FROM admin_actions WHERE id=%s',(ident,)).fetchone()
 assert row['state']=='failed' and row['error_code'] in {'private_workspace_owner_ambiguous','private_owner_withdrawn'}

def test_private_action_queue_rejects_ambiguous_owner_before_creating_action(private):
 with db.transaction() as conn:conn.execute("INSERT INTO memberships(workspace_id,user_id,role) VALUES('workspaceA','other','owner')")
 assert enqueue(private).status_code==409
 with db.transaction() as conn:assert conn.execute('SELECT count(*) n FROM admin_actions').fetchone()['n']==0

def test_private_staff_action_is_not_automatically_retried_after_unknown_outcome(private):
 env,registry=private;registry.qualify_fixture.side_effect=TimeoutError('Synthetic lost local acknowledgement')
 action=enqueue(private).json();assert admin.run_once() is True
 assert enqueue(private).json()['id']==action['id'] and admin.run_once() is False
 assert registry.qualify_fixture.call_count==1
 with db.transaction() as conn:assert conn.execute('SELECT state FROM admin_actions WHERE id=%s',(action['id'],)).fetchone()['state']=='failed'

@pytest.mark.parametrize('mutation',["UPDATE users SET is_staff=false WHERE id='operator'","UPDATE sessions SET revoked_at=now() WHERE user_id='operator'","UPDATE session_stepups SET expires_at=now()"])
def test_authority_lost_during_qualification_retires_only_this_deployment(private,mutation):
 env,registry=private;action=enqueue(private).json();receipt=registry.qualify_fixture.return_value
 def revoke(*args,**kwargs):
  with db.transaction() as conn:conn.execute(mutation)
  return receipt
 registry.qualify_fixture.side_effect=revoke
 assert admin.run_once() is True
 registry.lineage.withdraw_source.assert_called_once_with(source_id='private-source-one',event_id='failed-staff-fixture:'+action['id']+':private-source-one')
 registry.lineage.withdraw_account.assert_not_called();registry.reconcile.assert_called_once()
 with db.transaction() as conn:row=conn.execute('SELECT state,error_code FROM admin_actions WHERE id=%s',(action['id'],)).fetchone()
 assert row=={'state':'failed','error_code':'private_action_authorization_changed'}

def test_authority_is_rechecked_at_final_action_publication(private,monkeypatch):
 env,registry=private;action=enqueue(private).json();original=admin.private_action_authority;calls=[]
 def authority(conn,row,lost,*,hold=False):
  calls.append(hold)
  if hold:conn.execute("UPDATE users SET is_staff=false WHERE id='operator'")
  return original(conn,row,lost,hold=hold)
 monkeypatch.setattr(admin,'private_action_authority',authority)
 assert admin.run_once() is True and calls==[False,False,True]
 registry.lineage.withdraw_source.assert_called_once();registry.reconcile.assert_called_once()
 with db.transaction() as conn:row=conn.execute('SELECT state,error_code FROM admin_actions WHERE id=%s',(action['id'],)).fetchone()
 assert row=={'state':'failed','error_code':'private_action_authorization_changed'}
