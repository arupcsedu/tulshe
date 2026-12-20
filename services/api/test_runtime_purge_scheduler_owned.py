"""Owned PostgreSQL purge claims/ACKs; only the route purger is synthetic.

No provider, model, GPU, deployment profile or private payload is accessed.
Completed jobs are explicitly database-only fixtures, not native execution
evidence. This suite must run under the nonce-owned PostgreSQL wrapper; it
does not establish a five-second or sixty-second queue-latency guarantee.
"""
from concurrent.futures import ThreadPoolExecutor
from threading import Event, Lock

import pytest

from . import db, runtime_cleanup
from .test_operations import environment
from .test_model_lab_owned import owned_boundary


@pytest.fixture
def purge_world(environment, monkeypatch):
    from services.workers.media.native import private_ltx_client
    with db.transaction() as conn:
        conn.execute("INSERT INTO projects(id,workspace_id,name)VALUES('purge-fixture','workspaceA','Synthetic purge SQL fixture')")
    calls = []
    lock = Lock()

    def acknowledged(job):
        with lock:
            calls.append(job)
        return True

    monkeypatch.setattr(private_ltx_client, 'purge_variant', acknowledged)

    def seed(ident, *, state='pending', attempts=0, age_seconds=0):
        payload = {'route': 'native-story-video', 'capability_id': 'video-ltx25',
            'internal_purpose': 'model_lab_production',
            'model_lab_production_context': {'native_attempt_id': 'synthetic-attempt-'+ident}}
        with db.transaction() as conn:
            conn.execute("INSERT INTO quotes(id,workspace_id,user_id,project_id,payload,expires_at)VALUES(%s,'workspaceA','owner','purge-fixture',%s,now()+interval '1 hour')",
                ('quote-'+ident, db.jsonb(payload)))
            conn.execute("INSERT INTO jobs(id,workspace_id,user_id,project_id,quote_id,idempotency_key,request_hash,payload,state,charge_state,max_credits)VALUES(%s,'workspaceA','owner','purge-fixture',%s,%s,%s,%s,'completed','settled',0)",
                (ident, 'quote-'+ident, ident, db.digest(payload), db.jsonb(payload)))
            conn.execute("INSERT INTO runtime_purges(job_id,workspace_id,route,state,attempts,updated_at)VALUES(%s,'workspaceA','native-story-video',%s,%s,clock_timestamp()-%s*interval '1 second')",
                (ident, state, attempts, age_seconds))
        return payload

    return {'seed': seed, 'calls': calls, 'lock': lock, 'module': private_ltx_client,
            'monkeypatch': monkeypatch}


def purge_rows():
    with db.transaction() as conn:
        return conn.execute('SELECT * FROM runtime_purges ORDER BY job_id').fetchall()


def by_id(ident):
    return next(row for row in purge_rows() if row['job_id'] == ident)


def test_limit_one_commits_only_one_original_row_and_exact_job_context(purge_world):
    world = purge_world
    payload = world['seed']('first', age_seconds=10)
    world['seed']('second', age_seconds=5)
    world['seed']('third')
    assert runtime_cleanup.cleanup(limit=1) == 1
    assert world['calls'] == [{'id': 'first', 'workspace_id': 'workspaceA', 'payload': payload}]
    rows = purge_rows()
    assert [(r['job_id'], r['state'], r['attempts']) for r in rows] == [
        ('first', 'done', 1), ('second', 'pending', 0), ('third', 'pending', 0)]
    assert by_id('first')['last_error_class'] is None


@pytest.mark.parametrize('reply', [False, None, 1, 'true', {'deleted': True}])
def test_only_exact_true_ack_commits_done_and_retry_clears_original_error(purge_world, reply):
    world = purge_world
    world['seed']('retry')
    attempts = []

    def synthetic_purger(job):
        attempts.append(job['id'])
        return reply if len(attempts) == 1 else True

    world['monkeypatch'].setattr(world['module'], 'purge_variant', synthetic_purger)
    assert runtime_cleanup.cleanup(limit=1) == 0
    failed = by_id('retry')
    assert failed['state'] == 'pending' and failed['attempts'] == 1
    assert failed['last_error_class'] == 'ValueError'
    assert runtime_cleanup.cleanup(limit=1) == 1
    done = by_id('retry')
    assert done['state'] == 'done' and done['attempts'] == 2 and done['last_error_class'] is None
    assert done['updated_at'] >= failed['updated_at']
    assert runtime_cleanup.cleanup(limit=1) == 0
    assert by_id('retry') == done and attempts == ['retry', 'retry']


def test_route_exception_retains_pending_then_retries_same_original(purge_world):
    world = purge_world
    world['seed']('error')
    calls = []

    def synthetic_purger(job):
        calls.append(job['id'])
        if len(calls) == 1:
            raise OSError('Synthetic route transport failure, not a real endpoint')
        return True

    world['monkeypatch'].setattr(world['module'], 'purge_variant', synthetic_purger)
    assert runtime_cleanup.cleanup(limit=1) == 0
    assert by_id('error')['state'] == 'pending' and by_id('error')['last_error_class'] == 'OSError'
    assert runtime_cleanup.cleanup(limit=1) == 1
    assert calls == ['error', 'error'] and by_id('error')['attempts'] == 2


def test_done_history_is_not_revisited_or_rewritten_even_when_oldest(purge_world):
    world = purge_world
    world['seed']('already-done', state='done', attempts=7, age_seconds=86400)
    old = by_id('already-done')
    world['seed']('new-pending')
    assert runtime_cleanup.cleanup(limit=1) == 1
    assert [job['id'] for job in world['calls']] == ['new-pending']
    assert runtime_cleanup.cleanup(limit=1) == 0
    assert by_id('already-done') == old
    # This is cleanup's no-rewrite behavior, not a new database immutability
    # trigger or permission to infer the outcome of an unknown deletion.


def test_failed_attempt_rotates_behind_fresh_pending_row(purge_world):
    world = purge_world
    world['seed']('older', age_seconds=100)
    world['seed']('newer')
    calls = []

    def synthetic_purger(job):
        calls.append(job['id'])
        return job['id'] != 'older'

    world['monkeypatch'].setattr(world['module'], 'purge_variant', synthetic_purger)
    assert runtime_cleanup.cleanup(limit=1) == 0
    assert runtime_cleanup.cleanup(limit=1) == 1
    assert calls == ['older', 'newer']
    assert by_id('older')['state'] == 'pending' and by_id('older')['attempts'] == 1
    assert by_id('newer')['state'] == 'done'


def test_two_real_connections_skip_locked_rows_without_duplicate_claims(purge_world):
    world = purge_world
    world['seed']('first-locked', age_seconds=10)
    world['seed']('second-free')
    first_entered = Event()
    release_first = Event()
    calls = []
    lock = Lock()

    def synthetic_purger(job):
        with lock:
            calls.append(job['id'])
        if job['id'] == 'first-locked':
            first_entered.set()
            assert release_first.wait(20), 'Owned test release did not arrive'
        return True

    world['monkeypatch'].setattr(world['module'], 'purge_variant', synthetic_purger)
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(runtime_cleanup.cleanup, limit=1)
        try:
            assert first_entered.wait(5), 'First real SQL transaction did not claim its row'
            second = pool.submit(runtime_cleanup.cleanup, limit=1)
            assert second.result(timeout=5) == 1
            assert not first.done()
            assert by_id('first-locked')['state'] == 'pending'
            assert by_id('second-free')['state'] == 'done'
            # The first row remains transaction-locked. A third poll must skip
            # it and the committed done row rather than wait or repeat either.
            empty = pool.submit(runtime_cleanup.cleanup, limit=1)
            assert empty.result(timeout=5) == 0
        finally:
            release_first.set()
        assert first.result(timeout=5) == 1
    assert calls == ['first-locked', 'second-free']
    before = purge_rows()
    assert all(row['state'] == 'done' and row['attempts'] == 1 for row in before)
    assert runtime_cleanup.cleanup(limit=1) == 0
    assert purge_rows() == before and calls == ['first-locked', 'second-free']


def test_unacknowledged_baseexception_rolls_back_claim_for_status_only_retry(purge_world):
    world = purge_world
    world['seed']('interrupted')
    before = by_id('interrupted')

    def interrupted(_job):
        raise KeyboardInterrupt('Synthetic stop before acknowledgement')

    world['monkeypatch'].setattr(world['module'], 'purge_variant', interrupted)
    with pytest.raises(KeyboardInterrupt):
        runtime_cleanup.cleanup(limit=1)
    assert by_id('interrupted') == before
    # No acknowledgement or attempt commit is fabricated on an interrupted
    # transaction. Only the existing deletion retry protocol may run later.
