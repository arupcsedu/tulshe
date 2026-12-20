"""Reference revocation retains real canonical custody; CPU fixture only."""
import threading
import pytest
from . import assets,db,jobs,model_lab_production_jobs as bridge,worker
from .test_operations import environment
from .test_model_lab_owned import owned_boundary
from .test_model_lab_production_jobs_owned import world,children,claim_base


def intent(job):
 with db.transaction()as conn:
  conn.execute('INSERT INTO inference_attempts(job_id,workspace_id,route,request_hash,lease_token)VALUES(%s,%s,%s,%s,%s)',
   (job['id'],job['workspace_id'],job['payload']['route'],'a'*64,job['_lease_token']))


@pytest.mark.parametrize('world',[{'reference':True},{'reference':True,'physical_device':0}],indirect=True)
@pytest.mark.parametrize('state',['planned','preparing','running','uncertain','restoring'])
def test_active_or_durable_intent_reference_withdrawal_keeps_original_lease_hold(world,state):
 job=claim_base(world);intent(job)
 if state!='planned':bridge.native_state(job,'preparing')
 if state in {'running','uncertain','restoring'}:bridge.native_state(job,'running')
 if state in {'uncertain','restoring'}:bridge.native_state(job,state)
 with db.transaction()as conn:
  before=conn.execute('SELECT lease_token,lease_until,done FROM outbox WHERE job_id=%s',(job['id'],)).fetchone()
  assets.tombstone(conn,'workspaceA','original-reference')
  current=jobs.internal_job(conn,'workspaceA',job['id'])
  after=conn.execute('SELECT lease_token,lease_until,done FROM outbox WHERE job_id=%s',(job['id'],)).fetchone()
  assert current['state']=='processing'and current['cancel_requested']and current['charge_state']=='reserved'
  assert current['charged_credits']==current['released_credits']==0 and after==before and after['done']is False
  assert conn.execute('SELECT 1 FROM job_capacity WHERE job_id=%s',(job['id'],)).fetchone()
  assert bridge.native_unresolved(conn,current)
  assert bridge.validate_cleanup_scope(conn,job['id'],job['payload']['model_lab_production_context']['native_action_id'])


@pytest.mark.parametrize('world',[{'reference':True},{'reference':True,'physical_device':0}],indirect=True)
def test_queued_never_dispatched_reference_withdrawal_refunds_normally(world):
 admitted=children(world);ident=admitted['jobs']['baseline']['id']
 with db.transaction()as conn:
  assets.tombstone(conn,'workspaceA','original-reference')
  current=jobs.internal_job(conn,'workspaceA',ident)
  assert current['state']=='cancelled'and current['released_credits']==225 and current['charged_credits']==0
  assert conn.execute('SELECT count(*)n FROM inference_attempts WHERE job_id=%s',(ident,)).fetchone()['n']==0
  assert conn.execute('SELECT released_at FROM job_capacity WHERE job_id=%s',(ident,)).fetchone()['released_at']is not None
  assert conn.execute('SELECT done FROM outbox WHERE job_id=%s',(ident,)).fetchone()['done']is True


@pytest.mark.parametrize('world',[{'reference':True},{'reference':True,'physical_device':0}],indirect=True)
def test_planned_intent_without_private_journal_stays_status_only_and_fenced(world,monkeypatch):
 from services.workers.media.native import private_ltx_client
 job=claim_base(world);intent(job)
 with db.transaction()as conn:
  assets.tombstone(conn,'workspaceA','original-reference')
  conn.execute("UPDATE outbox SET lease_until=now()-interval '1 second'WHERE job_id=%s",(job['id'],))
 recovered=worker.claim(job_id=job['id']);assert recovered and recovered['_lease_token']!=job['_lease_token']
 calls=[]
 monkeypatch.setattr(private_ltx_client,'execute_variant',lambda *_a,**_k:pytest.fail('A withdrawn durable intent attempted new native generation'))
 def missing_journal(current,cancelled):
  calls.append(current['id']);assert cancelled()
  raise private_ltx_client.NativeUncertain('Original private intent is not observed; do not regenerate.')
 monkeypatch.setattr(private_ltx_client,'recover_variant',missing_journal)
 worker._execute(recovered,threading.Event())
 assert calls==[job['id']]
 with db.transaction()as conn:
  current=jobs.internal_job(conn,'workspaceA',job['id'])
  assert current['state']not in {'completed','failed','cancelled','partial'}and current['charge_state']=='reserved'
  assert bridge.native_unresolved(conn,current)
  assert conn.execute('SELECT execution_state FROM model_lab_native_actions WHERE action_id=%s',(job['payload']['model_lab_production_context']['native_action_id'],)).fetchone()['execution_state']=='planned'
  assert conn.execute('SELECT count(*)n FROM inference_attempts WHERE job_id=%s',(job['id'],)).fetchone()['n']==1


@pytest.mark.parametrize('world',[{'reference':True},{'reference':True,'physical_device':0}],indirect=True)
def test_reference_withdrawal_refunds_only_after_original_worker_drain_and_restore(world,monkeypatch):
 from services.workers.media.native import private_ltx_client
 job=claim_base(world);intent(job);bridge.native_state(job,'preparing');bridge.native_state(job,'running');bridge.native_state(job,'uncertain')
 with db.transaction()as conn:
  assets.tombstone(conn,'workspaceA','original-reference')
  assert jobs.internal_job(conn,'workspaceA',job['id'])['charge_state']=='reserved'
  conn.execute("UPDATE outbox SET lease_until=now()-interval '1 second'WHERE job_id=%s",(job['id'],))
 recovered=worker.claim(job_id=job['id']);assert recovered
 monkeypatch.setattr(private_ltx_client,'execute_variant',lambda *_a,**_k:pytest.fail('Recovery attempted new generation'))
 def confirmed_cleanup(current,cancelled):
  assert cancelled();bridge.native_state(current,'restoring')
  bridge.native_state(current,'done',{'native_process_drained':True,'prior_profile_restored':True,'failed':True})
  raise InterruptedError('Explicit CPU fixture confirmed original drain and restoration.')
 monkeypatch.setattr(private_ltx_client,'recover_variant',confirmed_cleanup)
 worker._execute(recovered,threading.Event())
 with db.transaction()as conn:
  current=jobs.internal_job(conn,'workspaceA',job['id'])
  assert current['state']=='cancelled'and current['charged_credits']==0 and current['released_credits']==225
  assert not bridge.native_unresolved(conn,current)
  assert conn.execute('SELECT count(*)n FROM jobs').fetchone()['n']==1


@pytest.mark.parametrize('world',[{'reference':True},{'reference':True,'physical_device':0}],indirect=True)
def test_completed_original_drain_allows_reference_withdrawal_on_canonical_device(world):
 job=claim_base(world);intent(job)
 bridge.native_state(job,'preparing');bridge.native_state(job,'running');bridge.native_state(job,'restoring')
 bridge.native_state(job,'done',{'native_process_drained':True,'prior_profile_restored':True})
 with db.transaction()as conn:
  assert assets._production_requires_drain(conn,job)is False
  assets.tombstone(conn,'workspaceA','original-reference')
  current=jobs.internal_job(conn,'workspaceA',job['id'])
  assert current['state']=='cancelled'and current['released_credits']==225 and current['charged_credits']==0


@pytest.mark.parametrize('world',[{'reference':True,'physical_device':0}],indirect=True)
@pytest.mark.parametrize('damage',['action_device','context_device','missing_context_device'])
def test_mismatched_device_never_releases_a_withdrawn_private_reference(world,damage):
 from copy import deepcopy
 job=claim_base(world);intent(job)
 bridge.native_state(job,'preparing');bridge.native_state(job,'running');bridge.native_state(job,'restoring')
 bridge.native_state(job,'done',{'native_process_drained':True,'prior_profile_restored':True})
 supplied=deepcopy(job)
 with db.transaction()as conn:
  if damage=='action_device':
   conn.execute('UPDATE model_lab_native_actions SET device=4 WHERE action_id=%s',(job['payload']['model_lab_production_context']['native_action_id'],))
  elif damage=='context_device':supplied['payload']['model_lab_production_context']['physical_device']=4
  else:supplied['payload']['model_lab_production_context'].pop('physical_device')
  assert assets._production_requires_drain(conn,supplied)is True
