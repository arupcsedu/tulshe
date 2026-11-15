"""Actual PostgreSQL leases with controlled workers; active daemons are isolated."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import threading
import time
from uuid import uuid4
import psycopg
from psycopg.rows import dict_row
import pytest
from q0.test_ledger_integration import reconcile


@pytest.fixture
def controlled(wallet_factory,verification_dsn,monkeypatch,tmp_path):
    from services.api import config,jobs
    monkeypatch.setattr(config,'DATABASE_URL',verification_dsn)
    monkeypatch.setattr(config,'DATA_ROOT',tmp_path)
    monkeypatch.setenv('TULSHE_STORAGE_BACKEND','local')
    created=[]
    def create(mode='text',queue=None,capability_id=None):
        owner=wallet_factory(allowance=1000);project=owner.create_project()
        cap=next(c for c in owner.capabilities() if c['available'] and (c['id']==capability_id if capability_id else c['id']=='text-standard' if mode=='text' else c['mode']==mode))
        quote=owner.quote(project,cap)
        queue=queue or 'qa-fencing-'+uuid4().hex
        # Admission and queue isolation commit together. This invokes the same
        # transaction core; public admission is independently covered in Q0/Q10.
        with psycopg.connect(verification_dsn,row_factory=dict_row) as conn:
            workspace=conn.execute('SELECT * FROM workspaces WHERE id=%s',(owner.workspace_id,)).fetchone()
            job=jobs.admit(conn,workspace,{'user_id':owner.user_id},quote['id'],'q14-'+uuid4().hex)
            conn.execute('UPDATE outbox SET task_queue=%s,workflow_id=%s,dispatched_at=now() WHERE job_id=%s',(queue,'qa-controlled-'+job['id'],job['id']))
        created.append((owner,job))
        return owner,job,queue
    yield create
    for owner,job in created:
        owner.request('POST',f"/v1/jobs/{job['id']}/cancel")


def reclaim(worker,dsn,ident,queue):
    first=worker.claim(queue,ident);assert first and first['id']==ident
    assert first['_lease_token']
    with psycopg.connect(dsn) as conn:conn.execute("UPDATE outbox SET lease_until=now()-interval '1 second' WHERE job_id=%s",(ident,))
    second=worker.claim(queue,ident)
    assert second and second['_lease_token']!=first['_lease_token']
    return first,second


def test_expired_worker_cannot_emit_finish_or_settle_after_new_claim(controlled,verification_dsn):
    from services.api import worker
    from services.api.db import transaction
    owner,job,queue=controlled();old,new=reclaim(worker,verification_dsn,job['id'],queue)
    cursor=owner.request('GET',f"/v1/jobs/{job['id']}").json()['event_cursor']
    with pytest.raises(worker.LeaseLost):worker._token(job['id'],'stale bytes',old)
    with pytest.raises(worker.LeaseLost):
        with transaction() as conn:worker._finish(conn,old,{'text':'stale result'})
    unchanged=owner.request('GET',f"/v1/jobs/{job['id']}").json()
    assert unchanged['state']=='processing' and unchanged['output_text']=='' and unchanged['event_cursor']==cursor
    assert owner.request('GET','/v1/billing/credits').json()['held_credits']==20
    assert worker._token(job['id'],'current bytes',new) is True
    with transaction() as conn:worker._finish(conn,new,{'text':'current bytes'})
    terminal=owner.request('GET',f"/v1/jobs/{job['id']}").json()
    assert terminal['state']=='completed' and terminal['charged_credits']==20
    with psycopg.connect(verification_dsn) as conn:assert conn.execute('SELECT count(*) FROM journals WHERE operation_id=%s',('settle:'+job['id'],)).fetchone()[0]==1
    reconcile(verification_dsn,owner.workspace_id)


def test_stale_publication_rejects_asset_and_preserves_new_attempt_files(controlled,verification_dsn):
    from services.api import worker
    owner,job,queue=controlled();old,new=reclaim(worker,verification_dsn,job['id'],queue)
    old_dir,new_dir=worker.attempt_folder(old),worker.attempt_folder(new)
    assert old_dir!=new_dir and old_dir.name==old['_lease_token'] and new_dir.name==new['_lease_token']
    old_dir.mkdir(parents=True);new_dir.mkdir(parents=True)
    old_path=old_dir/'old.png';old_path.write_bytes(b'Independent stale output fixture')
    current=new_dir/'still-writing.png';current.write_bytes(b'New attempt owns these staging bytes')
    payload=old_path.read_bytes()
    metadata={'mime_type':'image/png','size_bytes':len(payload),'sha256':hashlib.sha256(payload).hexdigest()}
    with pytest.raises(worker.LeaseLost):worker._publish(old,{'provenance':{'synthetic':True}},old_path,'image/png',metadata)
    assert current.read_bytes()==b'New attempt owns these staging bytes'
    assert not old_dir.exists()
    assert owner.request('GET',f"/v1/jobs/{job['id']}").json()['state']=='processing'
    with psycopg.connect(verification_dsn) as conn:
        assert conn.execute('SELECT count(*) FROM assets WHERE workspace_id=%s',(owner.workspace_id,)).fetchone()[0]==0
        assert conn.execute("SELECT count(*) FROM journals WHERE workspace_id=%s AND kind='settle'",(owner.workspace_id,)).fetchone()[0]==0


def test_stale_interrupted_worker_cannot_cancel_new_attempt(controlled,verification_dsn,monkeypatch):
    from services.api import worker
    from services.workers.media import codec
    owner,job,queue=controlled('speech');old,new=reclaim(worker,verification_dsn,job['id'],queue)
    def interrupt(*args,**kwargs):raise InterruptedError('Independent old-upstream cancellation fixture')
    monkeypatch.setattr(codec,'generate',interrupt)
    worker.execute(old)
    current=owner.request('GET',f"/v1/jobs/{job['id']}").json()
    assert current['state']=='processing' and current['charge_state']=='reserved'
    with psycopg.connect(verification_dsn) as conn:
        assert conn.execute('SELECT lease_token FROM outbox WHERE job_id=%s',(job['id'],)).fetchone()[0]==new['_lease_token']
    reconcile(verification_dsn,owner.workspace_id)


def test_claimed_queue_does_not_consume_another_lane(controlled):
    from services.api import worker
    _,job_a,lane_a=controlled();_,job_b,lane_b=controlled()
    assert worker.claim(lane_b,job_a['id']) is None
    assert worker.claim(lane_a,job_b['id']) is None
    assert worker.claim(lane_a,job_a['id'])['id']==job_a['id']
    assert worker.claim(lane_a,job_b['id']) is None
    assert worker.claim(lane_b,job_b['id'])['id']==job_b['id']


def test_real_heartbeat_renews_lease_during_a_controlled_slow_upstream(controlled,verification_dsn,monkeypatch):
    from services.api import worker
    _,job,queue=controlled();claimed=worker.claim(queue,job['id'])
    with psycopg.connect(verification_dsn) as conn:initial=conn.execute('SELECT lease_until FROM outbox WHERE job_id=%s',(job['id'],)).fetchone()[0]
    release=threading.Event();entered=threading.Event();lost_state=[]
    def slow_upstream(_job,lost):
        entered.set();release.wait(14);lost_state.append(lost.is_set())
    monkeypatch.setattr(worker,'_execute',slow_upstream)
    with ThreadPoolExecutor(max_workers=1) as pool:
        running=pool.submit(worker.execute,claimed)
        try:
            assert entered.wait(2)
            deadline=time.monotonic()+12;renewed=initial
            while time.monotonic()<deadline:
                with psycopg.connect(verification_dsn) as conn:renewed=conn.execute('SELECT lease_until FROM outbox WHERE job_id=%s',(job['id'],)).fetchone()[0]
                if (renewed-initial).total_seconds()>5:break
                time.sleep(.05)
            assert (renewed-initial).total_seconds()>5,'A slow engine call lost the durable lease instead of renewing it'
        finally:release.set()
        running.result(timeout=3)
    assert lost_state==[False]
