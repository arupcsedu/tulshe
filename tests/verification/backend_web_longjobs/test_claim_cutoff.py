"""Admission age bounds native starts atomically, including lazy claim writes."""
from datetime import timedelta
import threading,time
import pytest
from services.api import capacity,worker
from services.api.db import now,transaction
from services.worker_control import temporal_worker as temporal

def admitted(world):return world['admit'](world['quote'](),'strict-start')

def test_past_claim_cutoff_leaves_no_attempt_or_processing_event(long_world):
    job=admitted(long_world)
    assert worker.claim(job_id=job['id'],start_before=now()-timedelta(seconds=1)) is None
    with transaction() as conn:
        row=conn.execute('SELECT state FROM jobs WHERE id=%s',(job['id'],)).fetchone();lease=conn.execute('SELECT attempts,lease_token FROM outbox WHERE job_id=%s',(job['id'],)).fetchone()
        assert row['state']=='queued' and lease=={'attempts':0,'lease_token':None}

def test_deadline_crossing_after_capacity_writes_rolls_back_entire_claim(long_world,monkeypatch):
    job=admitted(long_world)
    with transaction() as conn:
        conn.execute('DELETE FROM job_capacity WHERE job_id=%s',(job['id'],));before=conn.execute("SELECT virtual_time FROM resource_pools WHERE id='gpu-image'").fetchone()['virtual_time']
    original=capacity.claimable;touched=[]
    def delayed(*args,**kwargs):
        result=original(*args,**kwargs);touched.append(result);time.sleep(1.1);return result
    monkeypatch.setattr(capacity,'claimable',delayed)
    assert worker.claim(job_id=job['id'],start_before=now()+timedelta(seconds=1)) is None
    assert touched==[True]
    with transaction() as conn:
        assert conn.execute("SELECT virtual_time FROM resource_pools WHERE id='gpu-image'").fetchone()['virtual_time']==before
        assert conn.execute('SELECT count(*) n FROM job_capacity WHERE job_id=%s',(job['id'],)).fetchone()['n']==0
        assert conn.execute('SELECT attempts,lease_token FROM outbox WHERE job_id=%s',(job['id'],)).fetchone()=={'attempts':0,'lease_token':None}
        assert conn.execute('SELECT state FROM jobs WHERE id=%s',(job['id'],)).fetchone()['state']=='queued'

@pytest.mark.asyncio
async def test_initial_dispatch_after_admission_queue_age_never_claims_or_executes(long_world,monkeypatch):
    job=admitted(long_world);monkeypatch.setattr(worker,'execute',lambda *_:pytest.fail('Expired queue job started inference'))
    monkeypatch.setattr(temporal.activity,'heartbeat',lambda *_args:None)
    with transaction() as conn:conn.execute("UPDATE jobs SET created_at=now()-interval '3601 seconds' WHERE id=%s",(job['id'],))
    assert await temporal.execute_existing_job(job['id'],True)==temporal.QUEUE_DEADLINE_EXPIRED
    with transaction() as conn:
        assert conn.execute('SELECT state FROM jobs WHERE id=%s',(job['id'],)).fetchone()['state']=='queued'
        assert conn.execute('SELECT attempts FROM outbox WHERE job_id=%s',(job['id'],)).fetchone()['attempts']==0

@pytest.mark.parametrize('stale_lease',[False,True])
def test_initial_worker_interrupt_settles_only_current_owner(long_world,monkeypatch,stale_lease):
    job=admitted(long_world);claim=worker.claim(job_id=job['id']);assert claim['_lease_token']
    with transaction() as conn:
        conn.execute('UPDATE jobs SET cancel_requested=true WHERE id=%s',(job['id'],))
        if stale_lease:conn.execute("UPDATE outbox SET lease_token='a-newer-owner' WHERE job_id=%s",(job['id'],))
    from services.workers.media.native import conditioned_client
    monkeypatch.setattr(conditioned_client,'generate_conditioned',lambda *_a,**_k:pytest.fail('Interrupted worker started native inference'))
    worker._execute(claim,threading.Event())
    with transaction() as conn:
        row=conn.execute('SELECT state,released_credits FROM jobs WHERE id=%s',(job['id'],)).fetchone();settles=conn.execute("SELECT count(*) n FROM journals WHERE operation_id=%s",('settle:'+job['id'],)).fetchone()['n']
        assert row['state']==('processing' if stale_lease else 'cancelled')
        assert row['released_credits']==(0 if stale_lease else 20) and settles==(0 if stale_lease else 1)
