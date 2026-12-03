"""Native failure diagnostics survive purge without retaining prompt/error text."""
from .worker import failure_details
from services.workers.media.native.validation import MediaError
from datetime import datetime,timedelta,timezone
import threading
import pytest
from . import jobs,safety,worker
from .db import transaction,now
from .test_publication_safety import actor
from .test_capacity import account,admit

@pytest.fixture
def worker_world(actor,monkeypatch):
    monkeypatch.setenv('TULSHE_SAFETY_POLICY_VERSION','synthetic-worker-v1')
    monkeypatch.setenv('TULSHE_SAFETY_SCANNER_RELEASE','synthetic-scanner-v1')
    monkeypatch.setattr(safety,'scan',lambda *a,**k:safety.Decision('allow','allowed','synthetic-worker-v1','synthetic-scanner-v1',True))
    return actor

def test_only_bounded_typed_native_codes_are_retained():
    assert failure_details(MediaError('IMAGE_DECODE','private source text'))=={'class':'MediaError','reason_code':'IMAGE_DECODE'}
    assert failure_details(MediaError('private source text','sensitive prompt'))=={'class':'MediaError'}
    assert failure_details(ValueError('sensitive prompt'))=={'class':'ValueError'}

def test_cancellation_before_thread_entry_releases_once_without_dispatch(worker_world):
    owner=account();admitted=admit(owner);claimed=worker.claim(job_id=admitted['id'])
    with transaction() as conn:conn.execute('UPDATE jobs SET cancel_requested=true WHERE id=%s',(claimed['id'],))
    worker._execute(claimed,threading.Event());worker._execute(claimed,threading.Event())
    with transaction() as conn:
        job=conn.execute('SELECT * FROM jobs WHERE id=%s',(claimed['id'],)).fetchone()
        outbox=conn.execute('SELECT * FROM outbox WHERE job_id=%s',(claimed['id'],)).fetchone()
        assert job['state']=='cancelled' and job['charged_credits']==0 and job['released_credits']==20
        assert outbox['done'] and outbox['lease_token'] is None and outbox['lease_until'] is None
        assert conn.execute('SELECT sum(held) n FROM credit_lots WHERE workspace_id=%s',(owner['workspace_id'],)).fetchone()['n']==0
        assert conn.execute('SELECT count(*) n FROM journals WHERE operation_id=%s',('settle:'+claimed['id'],)).fetchone()['n']==1
        assert conn.execute('SELECT count(*) n FROM inference_attempts WHERE job_id=%s',(claimed['id'],)).fetchone()['n']==0

def test_expired_claim_cutoff_preserves_queue_attempts_and_fair_clock(worker_world):
    admitted=admit(account())
    with transaction() as conn:before=conn.execute("SELECT virtual_time FROM resource_pools WHERE id='cpu-interactive'").fetchone()['virtual_time']
    assert worker.claim(job_id=admitted['id'],start_before=now()-timedelta(seconds=1)) is None
    with transaction() as conn:
        job=conn.execute('SELECT state FROM jobs WHERE id=%s',(admitted['id'],)).fetchone()
        outbox=conn.execute('SELECT attempts,lease_token,lease_until FROM outbox WHERE job_id=%s',(admitted['id'],)).fetchone()
        assert job['state']=='queued' and outbox=={'attempts':0,'lease_token':None,'lease_until':None}
        assert conn.execute("SELECT virtual_time FROM resource_pools WHERE id='cpu-interactive'").fetchone()['virtual_time']==before
    # An aware offset denotes the same absolute instant and is normalizedUTC.
    assert worker.claim(job_id=admitted['id'],start_before=(now()+timedelta(minutes=1)).astimezone(timezone(timedelta(hours=5))))['_lease_token']

@pytest.mark.parametrize('cutoff',[datetime(2026,1,1),'2026-01-01T00:00:00Z',True])
def test_invalid_claim_cutoff_refuses_before_database_access(monkeypatch,cutoff):
    def forbidden():raise AssertionError('Invalid cutoff reached database access')
    monkeypatch.setattr(worker,'transaction',forbidden)
    with pytest.raises(ValueError):worker.claim(start_before=cutoff)
