"""CPU scheduler controls. Fake row locks are not PostgreSQL qualification."""
from contextlib import contextmanager
from copy import deepcopy
import pytest

from . import runtime_cleanup, runtime_cleanup_worker as worker
from services.workers.media.native import private_ltx_client


class Stop:
    def __init__(self, ticks=1, *, stopped=False):
        self.ticks = ticks; self.stopped = stopped; self.waits = []
    def is_set(self): return self.stopped
    def set(self): self.stopped = True
    def wait(self, seconds):
        self.waits.append(seconds)
        if len(self.waits) >= self.ticks: self.set()
        return self.stopped


def test_one_original_pending_claim_per_tick_no_backfill(monkeypatch):
    calls = []; stopping = Stop(3); output = []
    monkeypatch.setattr(runtime_cleanup, 'cleanup', lambda **kwargs: calls.append(kwargs) or 1)
    monkeypatch.setattr(runtime_cleanup, 'backfill', lambda: pytest.fail('Scheduler cannot create/backfill intents'))
    worker.watch(stopping, output.append)
    assert calls == [{'limit': 1}]*3
    assert stopping.waits == [5]*3
    assert output == [{'runtime_purges_completed': 1}]*3


def test_stopped_scheduler_has_no_effect(monkeypatch):
    monkeypatch.setattr(runtime_cleanup, 'cleanup', lambda **kwargs: pytest.fail('Stopped consumer did work'))
    output = []; stopping = Stop(stopped=True)
    worker.watch(stopping, output.append)
    assert output == [] and stopping.waits == []


def test_error_waits_without_payload_logging_or_busy_retry(monkeypatch):
    calls = []; output = []; stopping = Stop(2)
    def cleanup(**kwargs):
        calls.append(kwargs)
        if len(calls) == 1: raise OSError('Bearer secret; private-payload-file')
        return 0
    monkeypatch.setattr(runtime_cleanup, 'cleanup', cleanup)
    worker.watch(stopping, output.append)
    assert calls == [{'limit': 1}]*2 and stopping.waits == [5, 5]
    assert output == [{'runtime_purge_error': 'OSError'}, {'runtime_purges_completed': 0}]


def test_stop_during_original_purge_ack_does_not_issue_second_operation(monkeypatch):
    stopping = Stop(5); calls = []
    def cleanup(**kwargs):
        calls.append(('original-start', kwargs)); stopping.set()
        calls.append(('original-acknowledged', kwargs)); return 1
    monkeypatch.setattr(runtime_cleanup, 'cleanup', cleanup)
    output = []; worker.watch(stopping, output.append)
    assert calls == [('original-start', {'limit': 1}), ('original-acknowledged', {'limit': 1})]
    assert output == [{'runtime_purges_completed': 1}]


def test_cli_signal_requests_cooperative_stop_only(monkeypatch, capsys):
    stopping = Stop(3); handlers = {}; calls = []
    monkeypatch.setattr(worker.threading, 'Event', lambda: stopping)
    monkeypatch.setattr(worker.signal, 'signal', lambda signum, handler: handlers.update({signum: handler}))
    def cleanup(**kwargs):
        calls.append(kwargs); handlers[worker.signal.SIGTERM](None, None)
        return 1
    monkeypatch.setattr(runtime_cleanup, 'cleanup', cleanup)
    worker.main(['--watch'])
    assert set(handlers) == {worker.signal.SIGTERM, worker.signal.SIGINT}
    assert calls == [{'limit': 1}] and 'runtime_purges_completed' in capsys.readouterr().out


def test_cli_once_has_one_bounded_operation(monkeypatch, capsys):
    calls = []
    monkeypatch.setattr(runtime_cleanup, 'cleanup', lambda **kwargs: calls.append(kwargs) or 0)
    worker.main([])
    assert calls == [{'limit': 1}] and 'runtime_purges_completed' in capsys.readouterr().out


@pytest.mark.parametrize('arguments', [['--job-id', 'arbitrary'], ['--limit', '20'], ['--interval', '0'], ['--backfill']])
def test_cli_accepts_no_caller_selected_job_rate_or_backfill(arguments, monkeypatch):
    monkeypatch.setattr(runtime_cleanup, 'cleanup', lambda **kwargs: pytest.fail('Invalid CLI admitted work'))
    with pytest.raises(SystemExit): worker.main(arguments)


class Rows:
    def __init__(self, rows): self.rows = rows
    def fetchall(self): return self.rows


class Queue:
    """In-memory SQL/lock protocol double, exercising actual cleanup dispatch.

    True SKIP LOCKED and transaction visibility need the separately owned PG
    controls; these tests prove which query the scheduler actually invokes.
    """
    def __init__(self, rows):
        self.rows = {r['job_id']: r for r in rows}; self.locks = {}; self.serial = 0
        self.selected = []; self.updates = []; self.fail_sql = False
    @contextmanager
    def transaction(self):
        self.serial += 1; owner = self.serial; queue = self
        class Conn:
            def execute(self, sql, args):
                if sql.startswith('SELECT'):
                    assert "WHERE p.state='pending'" in sql
                    assert 'ORDER BY p.attempts,p.updated_at LIMIT %s FOR UPDATE OF p SKIP LOCKED' in sql
                    assert args == (1,)
                    available = sorted((r for key, r in queue.rows.items() if r['state'] == 'pending' and key not in queue.locks),
                                       key=lambda r: (r['attempts'], r['updated_at']))[:1]
                    for row in available:
                        queue.locks[row['job_id']] = owner
                        queue.selected.append((owner, row['job_id']))
                    return Rows(deepcopy(available))
                if queue.fail_sql: raise RuntimeError('Synthetic SQL commit/update unavailable')
                ident = args[-1]; assert queue.locks[ident] == owner
                row = queue.rows[ident]; queue.updates.append((ident, sql, args))
                row['attempts'] += 1; row['updated_at'] += 100
                if "state='done'" in sql:
                    assert 'updated_at=clock_timestamp()' in sql
                    row.update(state='done', last_error_class=None)
                else:
                    assert row['state'] == 'pending'
                    row['last_error_class'] = args[0]
                return Rows([])
        try: yield Conn()
        finally:
            for ident in [key for key, value in self.locks.items() if value == owner]: del self.locks[ident]


def queued(ident, *, state='pending', attempts=0, age=0):
    return {'job_id': ident, 'workspace_id': 'synthetic-workspace', 'route': 'native-story-video',
            'state': state, 'attempts': attempts, 'updated_at': age, 'last_error_class': None,
            'payload': {'internal_purpose': 'model_lab_production', 'route': 'native-story-video',
                        'model_lab_production_context': {'native_attempt_id': 'original-'+ident}}}


@pytest.mark.parametrize('ack', [False, None, 'true', 1])
def test_non_boolean_ack_keeps_exact_original_pending_and_increments_attempt(monkeypatch, ack):
    queue = Queue([queued('original')]); calls = []
    monkeypatch.setattr(runtime_cleanup, 'transaction', queue.transaction)
    monkeypatch.setattr(private_ltx_client, 'purge_variant', lambda job: calls.append(job) or ack)
    assert worker.run_once() == 0
    assert queue.rows['original']['state'] == 'pending' and queue.rows['original']['attempts'] == 1
    assert queue.rows['original']['last_error_class'] == 'ValueError'
    assert [job['id'] for job in calls] == ['original'] and queue.locks == {}


def test_stale_done_rows_and_failed_backlog_do_not_become_success(monkeypatch):
    queue = Queue([queued('done', state='done', age=-10), queued('slow', age=0), queued('fresh', age=1)])
    calls = []
    def purge(job):
        calls.append(job['id']); return job['id'] == 'fresh'
    monkeypatch.setattr(runtime_cleanup, 'transaction', queue.transaction)
    monkeypatch.setattr(private_ltx_client, 'purge_variant', purge)
    assert worker.run_once() == 0
    assert worker.run_once() == 1
    assert calls == ['slow', 'fresh']
    assert queue.rows['slow']['state'] == 'pending' and queue.rows['slow']['attempts'] == 1
    assert queue.rows['done']['attempts'] == 0 and queue.rows['fresh']['state'] == 'done'


def test_concurrent_consumers_skip_claimed_original_without_double_purge(monkeypatch):
    queue = Queue([queued('original', age=0), queued('other', age=1)]); calls = []
    def purge(job):
        calls.append(job['id'])
        if job['id'] == 'original':
            # Deterministic nested consumer while first transaction owns p lock.
            assert worker.run_once() == 1
        return True
    monkeypatch.setattr(runtime_cleanup, 'transaction', queue.transaction)
    monkeypatch.setattr(private_ltx_client, 'purge_variant', purge)
    assert worker.run_once() == 1
    assert calls == ['original', 'other'] and queue.locks == {}
    assert all(row['state'] == 'done' and row['attempts'] == 1 for row in queue.rows.values())
    assert worker.run_once() == 0 and calls == ['original', 'other']


def test_existing_locked_row_is_skipped_not_replayed(monkeypatch):
    queue = Queue([queued('owned-elsewhere', age=0), queued('available', age=1)])
    queue.locks['owned-elsewhere'] = 'other-live-consumer'; calls = []
    monkeypatch.setattr(runtime_cleanup, 'transaction', queue.transaction)
    monkeypatch.setattr(private_ltx_client, 'purge_variant', lambda job: calls.append(job['id']) or True)
    assert worker.run_once() == 1
    assert calls == ['available'] and queue.rows['owned-elsewhere']['attempts'] == 0
    assert queue.locks == {'owned-elsewhere': 'other-live-consumer'}


def test_sql_uncertainty_has_no_ack_and_releases_only_local_claim(monkeypatch):
    queue = Queue([queued('original')]); queue.fail_sql = True
    monkeypatch.setattr(runtime_cleanup, 'transaction', queue.transaction)
    monkeypatch.setattr(private_ltx_client, 'purge_variant', lambda job: True)
    with pytest.raises(RuntimeError, match='SQL'): worker.run_once()
    assert queue.rows['original']['state'] == 'pending' and queue.locks == {}


def test_queue_depth_does_not_claim_bounded_end_to_end_ack(monkeypatch):
    queue = Queue([queued('older-'+str(i), age=i) for i in range(13)]+[queued('current', age=99)])
    calls = []; stopping = Stop(12)
    monkeypatch.setattr(runtime_cleanup, 'transaction', queue.transaction)
    monkeypatch.setattr(private_ltx_client, 'purge_variant', lambda job: calls.append(job['id']) or True)
    worker.watch(stopping, lambda _: None)
    assert len(calls) == 12 and sum(stopping.waits) == 60
    assert queue.rows['current']['state'] == 'pending'
