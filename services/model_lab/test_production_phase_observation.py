"""Controlled CPU interleavings; synthetic cleanup never qualifies real media.

The actual coordinator, persisted admission gate and finish_media loop run here.
Only canonical storage/receipt authentication and cleanup completion are explicit
in-memory doubles. No clock is reconstructed and no external service is called.
"""
from contextlib import contextmanager
from copy import deepcopy
from types import SimpleNamespace

import pytest

from services.api import model_lab as lab, model_lab_phase_timing as timing
from services.api.db import digest
from . import production_orchestrator as flow
from .test_production_orchestrator import row


class Result:
    def __init__(self, rows): self.rows = rows
    def fetchone(self): return self.rows[0] if self.rows else None


class World:
    def __init__(self, monkeypatch, *, pending_reads=2):
        self.row = row()
        self.row.update(operator_id='synthetic-operator')
        self.row['config']['production']['pair_digest'] = 'a'*64
        self.row['config_sha256'] = digest(self.row['config'])
        self.jobs = {}; self.phases = {}; self.events = []; self.reads = {}
        self.pending_reads = pending_reads
        self.collection = True; self.cleanup = True; self.terminal = None
        self.cancelled = []; self.pauses = 0; self.guard_calls = 0

        @contextmanager
        def transaction(): yield self
        monkeypatch.setattr(flow, 'transaction', transaction)
        monkeypatch.setattr(timing, 'transaction', transaction)
        monkeypatch.setattr(lab, 'authority', lambda conn, item, **kwargs: item)
        monkeypatch.setattr(lab, 'event', lambda *args, **kwargs: None)
        from services.api import model_lab_production_jobs as media
        monkeypatch.setattr(media, '_children', lambda conn, item: list(self.jobs.values()))
        # Labelled boundary doubles: gate ordering/status/source checks stay real.
        monkeypatch.setattr(timing, '_job_context', lambda conn, job: self.phases.get(job['id']))
        monkeypatch.setattr(timing, '_open', lambda phase, *args: phase['receipt'])
        monkeypatch.setattr(timing, '_completed_unit', lambda conn, phase, job: self.evidence(job))
        monkeypatch.setattr(timing, 'begin_media', self.begin)
        monkeypatch.setattr(timing, 'finish', self.finish)
        monkeypatch.setattr(timing, 'incomplete', self.incomplete)

    def execute(self, sql, args=()):
        if 'FROM model_lab_phase_collections' in sql:
            return Result([{'synthetic': True}] if self.collection else [])
        if sql.startswith('SELECT id FROM workspaces'):
            return Result([{'id': self.row['workspace_id']}])
        pytest.fail('Unexpected synthetic query: '+sql)

    def evidence(self, job):
        return {'synthetic_original_cleanup': job['id']}

    def begin(self, item):
        if not self.collection or any(j['state'] != 'completed' for j in self.jobs.values()): return None
        variant = next((v for v in ('baseline', 'candidate') if v not in self.jobs), None)
        if variant is None: return None
        ident = 'synthetic-'+variant
        assert ident not in self.phases, 'A phase cannot be re-created'
        intent = {'expected': {'variant': variant}, 'source_sha256': timing.source_digest()}
        phase = {'id': 'phase-'+variant, 'status': 'started', 'intent': intent, 'intent_sha256': digest(intent)}
        self.phases[ident] = phase
        self.events.append(('begin', variant))
        return SimpleNamespace(id=phase['id'], intent=intent)

    def finish(self, ticket, job_id, guard):
        guard()
        self.events.append(('finish', job_id))
        if not self.cleanup:
            self.phases[job_id]['status'] = 'incomplete'
            return None
        phase = self.phases[job_id]
        assert phase['status'] == 'started' and self.jobs[ticket.intent['expected']['variant']]['state'] == 'completed'
        receipt = {'status': 'completed', 'intent_sha256': phase['intent_sha256'],
                   'source_sha256': timing.source_digest(), 'evidence': self.evidence(self.jobs[ticket.intent['expected']['variant']])}
        phase.update(status='completed', receipt=receipt)
        return receipt

    def incomplete(self, ticket, *args):
        for phase in self.phases.values():
            if phase['id'] == ticket.id and phase['status'] == 'started': phase['status'] = 'incomplete'

    def create_children(self, conn, item):
        # Same persistent gate and connection used by the actual admission code.
        timing.before_media_admission(item, conn=conn)
        self.events.append(('admission_check', tuple((v, j['state']) for v, j in self.jobs.items())))
        if any(j['state'] != 'completed' for j in self.jobs.values()): return
        variant = next((v for v in ('baseline', 'candidate') if v not in self.jobs), None)
        if variant is None: return
        assert self.phases['synthetic-'+variant]['status'] == 'started'
        self.jobs[variant] = {'id': 'synthetic-'+variant, 'state': 'processing'}
        self.events.append(('admit', variant))

    def observe(self, conn, item):
        snapshot = deepcopy(self.jobs)
        states = [job['state'] for job in snapshot.values()]
        state = ('completed' if len(snapshot) == 2 and all(j['state'] == 'completed' for j in snapshot.values())
                 else 'failed' if 'failed' in states
                 else 'cancelled' if states and all(s == 'cancelled' for s in states) else 'pending')
        self.events.append(('observe', tuple((v, j['state']) for v, j in snapshot.items())))
        # Commit completion after taking the processing snapshot. The next
        # admission-gate read sees completion, while finish_media sees processing.
        for variant, job in self.jobs.items():
            if job['state'] == 'processing':
                self.reads[variant] = self.reads.get(variant, 0)+1
                if self.reads[variant] >= self.pending_reads:
                    job['state'] = self.terminal or 'completed'
                    self.events.append(('commit_after_snapshot', variant))
        return {'state': state, 'jobs': snapshot, 'evidence': {'synthetic': True}}

    def cancel_for_experiment(self, conn, ident): self.cancelled.append(ident)

    def guard(self):
        self.guard_calls += 1
        assert self.guard_calls <= 30, 'A failed or lost original must not spin'

    def pause(self, seconds):
        assert seconds == .5
        self.pauses += 1

    def coordinator(self):
        return flow.ProductionOrchestrator(self.row, self.guard, children=self, pause=self.pause)


@pytest.mark.parametrize('pending_reads', [2, 4])
def test_original_completion_between_observation_and_admission_is_deferred(monkeypatch, pending_reads):
    world = World(monkeypatch, pending_reads=pending_reads)
    result = world.coordinator().observe()
    assert result['state'] == 'completed'
    assert [e for e in world.events if e[0] == 'admit'] == [('admit', 'baseline'), ('admit', 'candidate')]
    for variant in ('baseline', 'candidate'):
        committed = world.events.index(('commit_after_snapshot', variant))
        finished = world.events.index(('finish', 'synthetic-'+variant))
        assert not any(e[0] in {'admit', 'admission_check', 'begin'} for e in world.events[committed+1:finished])
    assert world.events.index(('finish', 'synthetic-baseline')) < world.events.index(('begin', 'candidate'))
    assert all(p['status'] == 'completed' for p in world.phases.values())
    assert world.cancelled == [] and world.pauses >= 2


@pytest.mark.parametrize('terminal', ['failed', 'cancelled'])
def test_pending_original_ticket_propagates_failed_or_cancelled_child(monkeypatch, terminal):
    world = World(monkeypatch); world.terminal = terminal
    with pytest.raises(flow.AgentFailure, match='MODEL_LAB_PRODUCTION_CHILD_FAILED'):
        world.coordinator().observe()
    assert [e for e in world.events if e[0] == 'admit'] == [('admit', 'baseline')]
    assert world.cancelled == [world.row['id']]
    assert world.phases['synthetic-baseline']['status'] == 'incomplete'
    assert ('commit_after_snapshot', 'baseline') in world.events
    assert sum(e[0] == 'admission_check' for e in world.events) == 1
    assert world.guard_calls < 10


def test_real_cleanup_failure_still_blocks_candidate_and_retains_incomplete(monkeypatch):
    world = World(monkeypatch); world.cleanup = False
    with pytest.raises(ValueError, match='PHASE_MEDIA_CLEANUP_NOT_ACKNOWLEDGED'):
        world.coordinator().observe()
    assert [e for e in world.events if e[0] == 'admit'] == [('admit', 'baseline')]
    assert world.cancelled == [world.row['id']]
    assert world.phases['synthetic-baseline']['status'] == 'incomplete'


@pytest.mark.parametrize('profile_unset', [False, True])
def test_lost_local_ticket_cannot_resume_or_bypass_persisted_fence(monkeypatch, profile_unset):
    world = World(monkeypatch)
    world.begin(world.row)
    world.jobs['baseline'] = {'id': 'synthetic-baseline', 'state': 'completed'}
    if profile_unset:
        monkeypatch.delenv('TULSHE_MODEL_LAB_PHASE_PROFILE', raising=False)
        monkeypatch.setattr(timing, 'begin_media', lambda _: None)
    with pytest.raises(ValueError, match='PHASE_PRIOR_VARIANT_STATUS_ONLY'):
        world.coordinator().observe()
    assert not any(e[0] == 'admit' for e in world.events)
    assert world.phases['synthetic-baseline']['status'] == 'started'


def test_pending_original_still_checks_parent_guard(monkeypatch):
    world = World(monkeypatch, pending_reads=20)
    def revoked():
        world.guard_calls += 1
        if world.guard_calls == 3: raise PermissionError('original authority revoked')
    world.guard = revoked
    with pytest.raises(PermissionError, match='authority revoked'):
        world.coordinator().observe()
    assert [e for e in world.events if e[0] == 'admit'] == [('admit', 'baseline')]
    assert world.phases['synthetic-baseline']['status'] == 'incomplete'
    assert world.cancelled == [world.row['id']]
