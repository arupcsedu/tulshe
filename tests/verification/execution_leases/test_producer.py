"""Independent real-DB fencing and accounting checks, using actual worker paths."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import timedelta
import hashlib
import json
import threading
import time

import psycopg
import pytest


def claim(studio,job):
    from services.api import worker
    result=worker.claim('interactive',job['id'])
    assert result and result['id']==job['id']
    return result


def test_real_cpu_worker_records_one_closed_lease_without_gpu_or_rate_claims(studio):
    job=studio.create();claimed=studio.run_job(job);rows=studio.rows(job['id'])
    assert len(rows)==1
    row=rows[0]
    assert row['claim_ordinal']==1
    assert row['lease_token_sha256']==hashlib.sha256(claimed['_lease_token'].encode()).hexdigest()
    assert row['job_id']==job['id'] and row['workspace_id']=='workspace_alpha'
    assert row['route']=='fixture-vllm' and row['task_queue']=='interactive'
    assert row['physical_device'] is None and row['placement_status']=='cpu'
    assert row['rate_status']=='not_applicable' and row['hourly_usd'] is None
    assert row['close_reason']=='completed'
    assert row['claimed_at']<=row['last_confirmed_at']<=row['closed_at']
    assert row['claimed_at']<row['last_expires_at']
    assert row['effective_end_at']<=row['closed_at'] and row['effective_end_at']<=row['last_expires_at']
    assert row['clock_anomaly'] is False
    private_prompt='An independent CPU lease verification prompt.'
    assert private_prompt not in json.dumps(row,default=str)
    assert claimed['_lease_token'] not in json.dumps(row,default=str)
    result=studio.client.get('/v1/jobs/'+job['id'],headers=studio.headers()).json()
    assert result['state']=='completed' and result['charged_credits']==20


def test_queued_cancel_never_fabricates_a_lease(studio):
    job=studio.create()
    response=studio.client.post('/v1/jobs/'+job['id']+'/cancel',headers=studio.headers())
    assert response.status_code==200,response.text
    assert response.json()['state']=='cancelled'
    assert studio.rows(job['id'])==[]
    from services.api import worker
    assert worker.claim('interactive',job['id']) is None


@pytest.mark.parametrize('state',['failed','cancelled','partial'])
def test_terminal_lifecycle_closes_current_lease_once_with_explicit_reason(studio,state):
    from services.api import jobs,execution_accounting
    job=studio.create();claimed=claim(studio,job)
    with studio.db.transaction() as conn:
        jobs.terminal(conn,'workspace_alpha',job['id'],state,result={'text':'Eligible fixture prefix'} if state=='partial' else None)
    first=studio.rows(job['id'])[0]
    assert first['close_reason']==state and first['closed_at'] is not None
    with studio.db.transaction() as conn:
        assert not execution_accounting.close(conn,job['id'],state,expected_token=claimed['_lease_token'])
        jobs.terminal(conn,'workspace_alpha',job['id'],'completed',charged=20,result={'text':'Must not replace terminal'})
    assert studio.rows(job['id'])[0]==first
    with studio.db.transaction() as conn:
        out=conn.execute('SELECT lease_token,lease_until,done FROM outbox WHERE job_id=%s',(job['id'],)).fetchone()
        assert out=={'lease_token':None,'lease_until':None,'done':True}
        assert conn.execute('SELECT charged_credits FROM jobs WHERE id=%s',(job['id'],)).fetchone()['charged_credits']==0


def test_provider_backoff_closes_execution_before_wait_and_preserves_reservation(studio):
    from services.api import provider_bridge
    job=studio.create();claimed=claim(studio,job)
    before=studio.client.get('/v1/billing/credits',headers=studio.headers()).json()
    provider_bridge.defer(claimed)
    row=studio.rows(job['id'])[0]
    assert row['close_reason']=='provider_deferred'
    with studio.db.transaction() as conn:
        out=conn.execute('SELECT lease_token,lease_until,done FROM outbox WHERE job_id=%s',(job['id'],)).fetchone()
    assert out['lease_token'] is None and out['lease_until']>row['effective_end_at'] and out['done'] is False
    after=studio.client.get('/v1/billing/credits',headers=studio.headers()).json()
    assert before['available_credits']==after['available_credits'] and before['held_credits']==after['held_credits']==20


def test_safety_hold_closes_control_plane_allocation_before_human_wait(studio):
    from services.api import worker
    from services.api.safety import Decision
    job=studio.create();claimed=claim(studio,job)
    with studio.db.transaction() as conn:
        conn.execute('SELECT id FROM workspaces WHERE id=%s FOR UPDATE',('workspace_alpha',))
        conn.execute('SELECT id FROM jobs WHERE id=%s FOR UPDATE',(job['id'],))
        worker._hold_result(conn,claimed,{'text':'Quarantined fixture result'},Decision('review','manual_review','fixture-policy','fixture-scanner',True))
    row=studio.rows(job['id'])[0]
    assert row['close_reason']=='safety_hold'
    with studio.db.transaction() as conn:
        assert conn.execute('SELECT state FROM jobs WHERE id=%s',(job['id'],)).fetchone()['state']=='validating'
        assert conn.execute('SELECT lease_token FROM outbox WHERE job_id=%s',(job['id'],)).fetchone()['lease_token'] is None


def test_renewal_is_monotonic_and_stale_tokens_cannot_change_current_row(studio):
    from services.api import execution_accounting
    job=studio.create();claimed=claim(studio,job);before=studio.rows(job['id'])[0]
    with studio.db.transaction() as conn:
        assert not execution_accounting.renew(conn,job['id'],'not-the-current-lease')
        assert not execution_accounting.close(conn,job['id'],'failed',expected_token='not-the-current-lease')
    assert studio.rows(job['id'])[0]==before
    with studio.db.transaction() as conn:
        assert execution_accounting.renew(conn,job['id'],claimed['_lease_token'])
    after=studio.rows(job['id'])[0]
    assert after['id']==before['id'] and after['claimed_at']==before['claimed_at']
    assert after['last_confirmed_at']>before['last_confirmed_at']
    assert after['last_expires_at']>before['last_expires_at']


def test_immutable_claim_identity_and_closed_record_are_enforced_by_database(studio):
    from services.api import jobs
    job=studio.create();claim(studio,job);before=studio.rows(job['id'])[0]
    mutations=["route='forged-route'","job_id='forged-job'","workspace_id='workspace_beta'",
        "claim_ordinal=2","lease_token_sha256='"+'b'*64+"'","pins_sha256='"+'b'*64+"'",
        "claimed_at=claimed_at-interval '1 second'","physical_device=0","hourly_usd='99.00'",
        "last_confirmed_at=last_confirmed_at-interval '1 second'","last_expires_at=last_expires_at-interval '1 second'"]
    for mutation in mutations:
        with pytest.raises(psycopg.Error),studio.db.transaction() as conn:
            conn.execute('UPDATE execution_leases SET '+mutation+' WHERE id=%s',(before['id'],))
        assert studio.rows(job['id'])[0]==before
    with studio.db.transaction() as conn:jobs.terminal(conn,'workspace_alpha',job['id'],'failed')
    closed=studio.rows(job['id'])[0]
    for mutation in ["closed_at=NULL","close_reason='completed'","last_expires_at=last_expires_at+interval '1 second'","effective_end_at=claimed_at"]:
        with pytest.raises(psycopg.Error),studio.db.transaction() as conn:
            conn.execute('UPDATE execution_leases SET '+mutation+' WHERE id=%s',(closed['id'],))
        assert studio.rows(job['id'])[0]==closed


def test_claim_clock_is_observed_after_real_outbox_lock_wait(studio,monkeypatch):
    from services.api import worker
    job=studio.create();entered=threading.Event();pid={};original=worker.transaction
    @contextmanager
    def observed_transaction():
        with original() as conn:
            pid['value']=conn.info.backend_pid;entered.set();yield conn
    monkeypatch.setattr(worker,'transaction',observed_transaction)
    with ThreadPoolExecutor(max_workers=1) as pool:
        with studio.db.transaction() as blocker:
            blocker.execute('SELECT job_id FROM outbox WHERE job_id=%s FOR UPDATE',(job['id'],))
            future=pool.submit(worker.claim,'interactive',job['id'])
            assert entered.wait(3)
            deadline=time.monotonic()+5
            while True:
                blocked=blocker.execute('SELECT cardinality(pg_blocking_pids(%s)) n',(pid['value'],)).fetchone()['n']
                if blocked:break
                assert time.monotonic()<deadline,'Worker never reached the owned outbox lock'
                time.sleep(.01)
            released_at=blocker.execute('SELECT clock_timestamp() t').fetchone()['t']
        claimed=future.result(timeout=5)
    assert claimed
    row=studio.rows(job['id'])[0]
    assert row['claimed_at']>=released_at
    assert row['last_confirmed_at']==row['claimed_at']
    assert row['last_expires_at']-row['claimed_at']==timedelta(seconds=120)


def test_expired_claim_cutoff_rolls_back_accounting_and_attempt_counter(studio):
    from services.api import worker
    job=studio.create()
    with studio.db.transaction() as conn:cutoff=conn.execute("SELECT clock_timestamp()-interval '1 millisecond' t").fetchone()['t']
    assert worker.claim('interactive',job['id'],start_before=cutoff) is None
    assert studio.rows(job['id'])==[]
    with studio.db.transaction() as conn:
        out=conn.execute('SELECT attempts,lease_token FROM outbox WHERE job_id=%s',(job['id'],)).fetchone()
        assert out=={'attempts':0,'lease_token':None}
        assert conn.execute('SELECT state FROM jobs WHERE id=%s',(job['id'],)).fetchone()['state']=='queued'


def test_expired_renewal_and_reclaim_preserve_distinct_attempts_and_fence_old_token(studio):
    from services.api import worker,execution_accounting,jobs
    job=studio.create();old=claim(studio,job)
    with studio.db.transaction() as conn:
        expiry=conn.execute("UPDATE outbox SET lease_until=clock_timestamp()-interval '1 millisecond' WHERE job_id=%s RETURNING lease_until",(job['id'],)).fetchone()['lease_until']
    original=studio.rows(job['id'])[0]
    with studio.db.transaction() as conn:
        assert not execution_accounting.renew(conn,job['id'],old['_lease_token'])
    assert studio.rows(job['id'])[0]==original
    new=claim(studio,job);rows=studio.rows(job['id'])
    assert len(rows)==2 and [row['claim_ordinal'] for row in rows]==[1,2]
    assert rows[0]['close_reason']=='expired' and rows[0]['effective_end_at']<=expiry
    assert rows[0]['effective_end_at']<=rows[1]['claimed_at']
    assert rows[1]['closed_at'] is None
    before=rows
    with studio.db.transaction() as conn:
        assert not execution_accounting.renew(conn,job['id'],old['_lease_token'])
        assert not execution_accounting.close(conn,job['id'],'failed',expected_token=old['_lease_token'])
    with pytest.raises(worker.LeaseLost):worker._token(job['id'],'Stale private bytes',old)
    with pytest.raises(worker.LeaseLost),studio.db.transaction() as conn:worker._finish(conn,old,{'text':'Stale result'})
    assert studio.rows(job['id'])==before
    assert worker._token(job['id'],'Current prefix',new)
    with studio.db.transaction() as conn:jobs.terminal(conn,'workspace_alpha',job['id'],'failed')
    final=studio.rows(job['id'])
    assert final[0]==before[0] and final[1]['close_reason']=='failed'


def test_real_worker_heartbeat_updates_the_same_durable_interval(studio,monkeypatch):
    from services.api import worker
    job=studio.create();claimed=claim(studio,job);before=studio.rows(job['id'])[0]
    entered=threading.Event();release=threading.Event()
    def slow_execute(_job,lost):
        entered.set()
        assert release.wait(18),'Independent heartbeat fixture timed out'
        assert not lost.is_set()
    monkeypatch.setattr(worker,'_execute',slow_execute)
    with ThreadPoolExecutor(max_workers=1) as pool:
        future=pool.submit(worker.execute,claimed)
        try:
            assert entered.wait(3)
            deadline=time.monotonic()+14
            while True:
                after=studio.rows(job['id'])[0]
                if after['last_confirmed_at']>before['last_confirmed_at']+timedelta(seconds=5):break
                assert time.monotonic()<deadline,'Real heartbeat did not persist a renewal'
                time.sleep(.05)
            assert after['id']==before['id'] and after['claimed_at']==before['claimed_at']
            assert after['last_expires_at']>before['last_expires_at']+timedelta(seconds=5)
            assert len(studio.rows(job['id']))==1
        finally:release.set()
        future.result(timeout=5)


def test_declared_rate_snapshot_is_exact_and_server_owned(studio,monkeypatch):
    from services.api import execution_accounting
    path=studio.tmp/'allocation-rates.json'
    profile={'version':1,'profile_id':'independent-synthetic-rate','profile_version':'fixture-1',
        'currency':'USD','hourly_usd_by_device':{'0':'2.12500001','4':'0.00'}}
    path.write_text(json.dumps(profile));path.chmod(0o600)
    monkeypatch.setenv('TULSHE_ALLOCATION_RATES_FILE',str(path))
    expected=hashlib.sha256(json.dumps(profile,sort_keys=True,separators=(',',':'),ensure_ascii=False).encode()).hexdigest()
    rate=execution_accounting.allocation_rate(0,'known')
    assert rate['rate_status']=='configured' and rate['hourly_usd']=='2.12500001'
    assert rate['rate_profile_sha256']==expected and rate['rate_currency']=='USD'
    assert execution_accounting.allocation_rate(4,'known')['hourly_usd']=='0.00'
    assert execution_accounting.allocation_rate(None,'cpu')['rate_status']=='not_applicable'
    assert execution_accounting.allocation_rate(None,'unknown')['rate_status']=='unknown_placement'
    job=studio.create();studio.run_job(job)
    assert studio.rows(job['id'])[0]['hourly_usd'] is None


@pytest.mark.parametrize('mutation',[
    {'version':True},{'currency':'EUR'},{'profile_version':3},{'profile_id':'private/path'},
    {'hourly_usd_by_device':{}},{'hourly_usd_by_device':{'1':'2.0'}},
    {'hourly_usd_by_device':{'0':2.0}},{'hourly_usd_by_device':{'0':'NaN'}},
    {'hourly_usd_by_device':{'0':'-1'}},{'hourly_usd_by_device':{'0':'100001'}},
    {'hourly_usd_by_device':{'0':'0.000000001'}},{'extra':'private-value'}])
def test_invalid_server_rates_stay_unknown_and_never_become_zero(studio,monkeypatch,mutation):
    from services.api import execution_accounting
    path=studio.tmp/'invalid-rate.json'
    profile={'version':1,'profile_id':'fixture-rate','profile_version':'fixture-1',
        'currency':'USD','hourly_usd_by_device':{'0':'2.00'},**mutation}
    path.write_text(json.dumps(profile));path.chmod(0o600)
    monkeypatch.setenv('TULSHE_ALLOCATION_RATES_FILE',str(path))
    rate=execution_accounting.allocation_rate(0,'known')
    assert rate['rate_status']=='invalid'
    assert rate['hourly_usd'] is None and rate['rate_profile_sha256'] is None


def test_untrusted_rate_path_and_missing_device_are_fail_closed(studio,monkeypatch):
    from services.api import execution_accounting
    path=studio.tmp/'rate.json'
    value={'version':1,'profile_id':'fixture','profile_version':'v1','currency':'USD','hourly_usd_by_device':{'4':'1'}}
    path.write_text(json.dumps(value));path.chmod(0o600)
    monkeypatch.setenv('TULSHE_ALLOCATION_RATES_FILE',str(path))
    assert execution_accounting.allocation_rate(0,'known')['rate_status']=='missing'
    path.write_text('{"version":1,"version":1}')
    assert execution_accounting.allocation_rate(0,'known')['rate_status']=='invalid'
    path.chmod(0o666)
    assert execution_accounting.allocation_rate(0,'known')['rate_status']=='invalid'
    link=studio.tmp/'rate-link.json';link.symlink_to(path)
    monkeypatch.setenv('TULSHE_ALLOCATION_RATES_FILE',str(link))
    assert execution_accounting.allocation_rate(0,'known')['rate_status']=='invalid'


def test_live_and_closed_receipts_cannot_be_deleted_to_hide_history(studio):
    from services.api import jobs
    job=studio.create();claim(studio,job);before=studio.rows(job['id'])[0]
    for state in ['live','closed']:
        if state=='closed':
            with studio.db.transaction() as conn:jobs.terminal(conn,'workspace_alpha',job['id'],'failed')
            before=studio.rows(job['id'])[0]
        with pytest.raises(psycopg.Error),studio.db.transaction() as conn:
            conn.execute('DELETE FROM execution_leases WHERE id=%s',(before['id'],))
        assert studio.rows(job['id'])[0]==before


def test_renewing_a_pre_migration_lease_never_invents_missing_history(studio):
    from services.api import execution_accounting
    job=studio.create()
    with studio.db.transaction() as conn:
        conn.execute("UPDATE outbox SET attempts=2,lease_token='synthetic-legacy-token',lease_until=clock_timestamp()+interval '120 seconds' WHERE job_id=%s",(job['id'],))
        conn.execute("UPDATE jobs SET state='processing' WHERE id=%s",(job['id'],))
        assert execution_accounting.renew(conn,job['id'],'synthetic-legacy-token')
    assert studio.rows(job['id'])==[]
