"""Guarded owned-PG pair mechanics; author-only until root executes this file.

Native generation and moderation are explicit CPU fixtures. These tests do not
qualify CUDA, reference fidelity, real moderation, provider access or production
operations. The imported guard rejects a main/default DSN before collection.
Only root may supply/run the disposable database; no SQL was run by the author.
"""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import datetime, timedelta
import hashlib
from pathlib import Path
from threading import Event
import time
from types import SimpleNamespace
from urllib.parse import urlsplit

import pytest
from fastapi import HTTPException
from PIL import Image

# This module performs the strict localhost, non-main-port, cpu_qa owner/database
# and exact configured-DSN checks before exposing its disposable-schema fixture.
from .test_image_edit_publication import environment
from . import assets, billing, config, db, identity, image_pair, jobs, runtime_cleanup, safety, worker
from .test_image_pair_contract import health as fixture_health
from services.workers.image import pair_catalog, pair_client, pair_reference as pair
from services.workers.image.validation import synthetic_png, validate_png


@pytest.fixture
def pair_studio(environment, monkeypatch):
    monkeypatch.setattr(config, 'PROFILE', 'cpu-dev')
    monkeypatch.setenv('TULSHE_GPU_PROFILE', 'two-a100')
    monkeypatch.setenv('TULSHE_STORAGE_BACKEND', 'local')
    monkeypatch.setenv('TULSHE_OBJECT_ENCRYPTION', '1')
    monkeypatch.setenv('TULSHE_CRYPTO_BACKEND', 'local')
    state = SimpleNamespace(environment=environment, job=None, quote=None, generations=0,
                            output_status='allow', scans=[], after_native=None, after_scan=None,
                            after_persist=None, persisted=[])
    state.cap = pair_catalog.capability(30, health=fixture_health())
    monkeypatch.setattr(jobs, 'capabilities', lambda _plan, workspace_id=None, **_kwargs:
                        {'capabilities': [deepcopy(state.cap)]})
    state.paths, state.originals = {}, {}
    with db.transaction() as conn:
        conn.execute("INSERT INTO projects(id,workspace_id,name) VALUES "
                     "('pairA','workspaceA','Owned pair fixture'),('pairOther','workspaceA','Other project'),"
                     "('pairB','workspaceB','Foreign project')")
        billing.grant(conn, 'workspaceA', 'allowance', 1000, 'owned-pair-synthetic-funding')
        for index, (ident, workspace, project) in enumerate([
            ('pair0', 'workspaceA', 'pairA'), ('pair1', 'workspaceA', 'pairA'),
            ('pairOtherSource', 'workspaceA', 'pairOther'), ('pairForeign', 'workspaceB', 'pairB')]):
            path = config.DATA_ROOT / 'objects' / workspace / ident
            path.parent.mkdir(parents=True, exist_ok=True)
            with Image.new('RGB', (64, 64), ((20 + 50 * index) % 256, 70, 140)) as image:
                image.save(path, format='PNG')
            path.chmod(0o600)
            metadata = validate_png(path)
            conn.execute("INSERT INTO assets(id,workspace_id,project_id,status,filename,mime_type,size_bytes,checksum,object_key,metadata,expires_at) "
                         "VALUES(%s,%s,%s,'ready',%s,'image/png',%s,%s,%s,%s,%s)",
                         (ident, workspace, project, ident + '.png', metadata['size_bytes'], metadata['sha256'],
                          workspace + '/' + ident, db.jsonb({'width': 64, 'height': 64}),
                          db.now() + timedelta(hours=1 + index)))
            state.paths[ident], state.originals[ident] = path, path.read_bytes()
    state.body = {'project_id': 'pairA', 'capability_id': pair.CAPABILITY, 'mode_group': 'image', 'selection': 'explicit',
                  'input': {'prompt': 'Use the first shape and second color.', 'asset_ids': ['pair0', 'pair1']},
                  'parameters': {'width': 256, 'height': 256, 'num_inference_steps': 4, 'seed': 42}}
    def scan(*_args, phase, **_kwargs):
        state.scans.append(phase)
        status = 'allow' if phase == 'input' else state.output_status
        return safety.Decision(status, 'allowed' if status == 'allow' else 'manual_review',
                               'policy-v1', 'scanner-v1', True)
    monkeypatch.setattr(safety, 'scan', scan)
    original_scan = safety.check_output
    def checked(conn, job, **kwargs):
        decision = original_scan(conn, job, **kwargs)
        if state.after_scan:
            state.after_scan(conn)
        return decision
    monkeypatch.setattr(safety, 'check_output', checked)
    def generate(_prompt, parameters, output, **kwargs):
        state.generations += 1
        q = state.job['payload']
        assert kwargs['request_id'] == kwargs['job_id'] == state.job['id']
        assert kwargs['conditioning_refs'] == q['conditioning_refs']
        refs = q['conditioning_refs']['references']
        assert [local.asset_id for local in kwargs['references']] == [ref['asset_id'] for ref in refs]
        for local, ref in zip(kwargs['references'], refs):
            assert local.sha256 == ref['sha256'] and hashlib.sha256(Path(local.path).read_bytes()).hexdigest() == ref['sha256']
        metadata = native_metadata(q, output, parameters)
        if state.after_native:
            state.after_native()
        return metadata
    monkeypatch.setattr(pair_client, 'generate_pair_image', generate)
    original_persist = assets.persist_validated
    def persist(row, path):
        stored = original_persist(row, path)
        state.persisted.append(stored[0])
        if state.after_persist:
            state.after_persist()
        return stored
    monkeypatch.setattr(assets, 'persist_validated', persist)
    safety.set_resolution_handler(worker.resolve_quarantined)
    def quote(body=None):
        with db.transaction() as conn:
            workspace = conn.execute("SELECT * FROM workspaces WHERE id='workspaceA'").fetchone()
            return jobs.quote(conn, workspace, {'user_id': 'owner'}, deepcopy(body or state.body))
    def admit(value):
        with db.transaction() as conn:
            workspace = conn.execute("SELECT * FROM workspaces WHERE id='workspaceA'").fetchone()
            return jobs.admit(conn, workspace, {'user_id': 'owner'}, value['id'], 'owned-pair-' + value['id'])
    def prepare(body=None):
        state.quote = quote(body)
        admitted = admit(state.quote)
        state.job = worker.claim(job_id=admitted['id'])
        assert state.job and state.job['_lease_token']
        return state.job
    state.make_quote, state.admit, state.prepare = quote, admit, prepare
    return state


def native_metadata(q, output, parameters):
    return {**pair.manifest(q['conditioning_refs'], q['workspace_id']),
            **synthetic_png(output, parameters['width'], parameters['height']),
            **{key: q[key] for key in ('model_id', 'release_id', 'checkpoint_digest', 'runtime_image_digest')},
            'upstream_revision': q['checkpoint_revision'], 'upstream_pipeline_sha256': pair.PIPELINE_SHA256,
            'num_inference_steps': parameters['num_inference_steps'], 'seed': parameters['seed'],
            'synthetic': False, 'qualified': False, 'human_reviewed': False, 'quality_qualified': False,
            'generation_chains': 1, 'environment_profile': 'gpu-staging', 'input_training_included': False}


def snapshot(state):
    with db.transaction() as conn:
        return jobs.public_job(jobs.internal_job(conn, 'workspaceA', state.job['id']), conn=conn)


def outputs(state):
    with db.transaction() as conn:
        return conn.execute("SELECT * FROM assets WHERE metadata->'manifest'->>'job_id'=%s ORDER BY id",
                            (state.job['id'],)).fetchall()


def zero_charge(state, states=('failed', 'cancelled')):
    value = snapshot(state)
    assert value['state'] in states and value['charged_credits'] == 0 and value['released_credits'] == 20
    assert value['result'] is None and value['output_text'] == ''
    with db.transaction() as conn:
        assert conn.execute('SELECT count(*) n FROM journals WHERE operation_id=%s',
                            ('settle:' + state.job['id'],)).fetchone()['n'] == 1
        assert conn.execute("SELECT coalesce(sum(held),0) n FROM credit_lots WHERE workspace_id='workspaceA'").fetchone()['n'] == 0
        assert not conn.execute('SELECT 1 FROM quarantined_results WHERE job_id=%s', (state.job['id'],)).fetchone()
        assert not conn.execute("SELECT 1 FROM job_events WHERE job_id=%s AND type IN ('token','result')", (state.job['id'],)).fetchone()
        assert not conn.execute('SELECT 1 FROM execution_leases WHERE job_id=%s AND closed_at IS NULL', (state.job['id'],)).fetchone()


def held(state):
    state.output_status = 'review'
    state.prepare()
    worker.execute(state.job)
    value = snapshot(state)
    assert value['state'] == 'validating' and value['charge_state'] == 'reserved'
    row = outputs(state)[0]
    assert row['status'] == 'scanning'
    with assets.plaintext(row) as path:
        raw = path.read_bytes()
    return value['error']['details']['case_id'], row, raw


def approve(state, case):
    env = state.environment
    return env['client'].post('/internal/operations/safety/' + case + '/resolve',
        headers=env['headers']('operator', private=True),
        json={'decision': 'allow', 'reason': 'Independent synthetic review of original retained pair-fixture bytes.',
              'evidence_id': 'owned-pair-fixture-review'})


def test_pair_quote_admission_freezes_two_sources_and_only_gpu_zero_budget(pair_studio):
    state = pair_studio; state.prepare()
    q = state.quote
    assert [ref['asset_id'] for ref in q['conditioning_refs']['references']] == ['pair0', 'pair1']
    assert 'conditioning' not in q and q['input']['asset_ids'] == ['pair0', 'pair1']
    with db.transaction() as conn:
        row = conn.execute('SELECT * FROM job_capacity WHERE job_id=%s', (state.job['id'],)).fetchone()
        assert row['pool_id'] == 'gpu-image' and row['estimated_gpu_millis'] == 180000
        placement = conn.execute('SELECT physical_device,placement_status FROM execution_leases WHERE job_id=%s',
                                 (state.job['id'],)).fetchone()
        assert placement == {'physical_device': 0, 'placement_status': 'known'}  # Logical receipt, no CUDA measurement.
        assert conn.execute('SELECT workflow_id FROM outbox WHERE job_id=%s', (state.job['id'],)).fetchone()['workflow_id'] is None
    assert state.generations == 0


@pytest.mark.parametrize('ids', [[], ['pair0'], ['pair0', 'pair0'], ['pair0', 'pair1', 'pairOtherSource'],
                               ['pair0', 'pairOtherSource'], ['pair0', 'pairForeign']])
def test_pair_wrong_count_duplicate_or_foreign_scope_never_holds(pair_studio, ids):
    state = pair_studio; body = deepcopy(state.body); body['input']['asset_ids'] = ids
    with pytest.raises(HTTPException): state.make_quote(body)
    with db.transaction() as conn:
        assert conn.execute('SELECT count(*) n FROM quotes').fetchone()['n'] == 0
        assert conn.execute('SELECT count(*) n FROM reservations').fetchone()['n'] == 0
    assert state.generations == 0


@pytest.mark.parametrize('mutation', [
    "UPDATE assets SET checksum=repeat('e',64) WHERE id='pair1'",
    "UPDATE assets SET size_bytes=size_bytes+1 WHERE id='pair1'",
    "UPDATE assets SET metadata=jsonb_build_object('width',96,'height',64) WHERE id='pair1'",
    "UPDATE assets SET expires_at=expires_at-interval '5 minutes' WHERE id='pair1'",
])
def test_pair_source_change_after_quote_fails_before_admission_hold(pair_studio, mutation):
    state = pair_studio; q = state.make_quote()
    with db.transaction() as conn: conn.execute(mutation)
    with pytest.raises(HTTPException) as error: state.admit(q)
    assert error.value.detail['code'] == 'image_pair_source_changed'
    with db.transaction() as conn:
        assert conn.execute('SELECT count(*) n FROM jobs').fetchone()['n'] == 0
        assert conn.execute('SELECT count(*) n FROM reservations').fetchone()['n'] == 0


def test_pair_admission_rechecks_after_credit_reservation_and_rolls_back_all_writes(pair_studio, monkeypatch):
    state = pair_studio; q = state.make_quote(); original = billing.reserve
    def reserve(conn, *args, **kwargs):
        result = original(conn, *args, **kwargs)
        conn.execute("UPDATE assets SET checksum=repeat('e',64) WHERE id='pair1'")
        return result
    monkeypatch.setattr(billing, 'reserve', reserve)
    with pytest.raises(HTTPException): state.admit(q)
    with db.transaction() as conn:
        assert conn.execute('SELECT count(*) n FROM jobs').fetchone()['n'] == 0
        assert conn.execute('SELECT count(*) n FROM reservations').fetchone()['n'] == 0
        assert conn.execute('SELECT count(*) n FROM outbox').fetchone()['n'] == 0


def test_pair_completed_output_preserves_both_originals_and_earliest_retention(pair_studio):
    state = pair_studio; state.prepare(); worker.execute(state.job)
    value = snapshot(state); row = outputs(state)[0]
    assert value['state'] == 'completed' and value['charged_credits'] == 20
    manifest = value['result']['assets'][0]
    assert [ref['asset_id'] for ref in manifest['source_assets']] == ['pair0', 'pair1']
    assert [ref['position'] for ref in manifest['source_assets']] == [1, 2]
    assert row['expires_at'] == datetime.fromisoformat(manifest['expires_at']) == image_pair.source_expiry(state.quote)
    assert all(state.paths[ident].read_bytes() == state.originals[ident] for ident in ('pair0', 'pair1'))
    assert state.generations == 1 and len(value['result']['assets']) == 1
    with db.transaction() as conn:
        assert conn.execute('SELECT count(*) n FROM inference_attempts WHERE job_id=%s', (state.job['id'],)).fetchone()['n'] == 1
        assert conn.execute('SELECT state FROM runtime_purges WHERE job_id=%s', (state.job['id'],)).fetchone()['state'] == 'pending'


def test_pair_pre_dispatch_source_deletion_cancels_and_never_calls_model(pair_studio):
    state = pair_studio; state.prepare()
    with db.transaction() as conn: assets.tombstone(conn, 'workspaceA', 'pair1')
    worker.execute(state.job)
    zero_charge(state, ('cancelled',))
    assert state.generations == 0 and outputs(state) == []


def test_pair_source_deletion_after_native_return_never_publishes(pair_studio):
    state = pair_studio; state.prepare()
    def remove():
        with db.transaction() as conn: assets.tombstone(conn, 'workspaceA', 'pair1')
    state.after_native = remove
    worker.execute(state.job)
    zero_charge(state, ('cancelled',))
    assert state.generations == 1 and not state.persisted and outputs(state) == []


@pytest.mark.parametrize('status', ['allow', 'review'])
def test_pair_scan_wait_source_change_refuses_publication_and_removes_unpublished_bytes(pair_studio, status):
    state = pair_studio; state.prepare(); state.output_status = status
    state.after_scan = lambda conn: conn.execute("UPDATE assets SET checksum=repeat('e',64) WHERE id='pair1'")
    worker.execute(state.job)
    zero_charge(state)
    assert state.generations == 1 and len(state.persisted) == 1 and not state.persisted[0].exists()
    assert outputs(state) == []


def test_pair_required_safety_release_uses_same_png_and_no_second_generation(pair_studio):
    state = pair_studio; case, original, raw = held(state)
    assert approve(state, case).status_code == 200
    assert approve(state, case).status_code == 200
    value = snapshot(state); rows = outputs(state)
    assert value['state'] == 'completed' and value['charged_credits'] == 20
    assert len(rows) == 1 and rows[0]['id'] == original['id'] and rows[0]['status'] == 'ready'
    with assets.plaintext(rows[0]) as path: assert path.read_bytes() == raw
    assert state.generations == 1 and state.scans == ['input', 'input', 'output']


@pytest.mark.parametrize('withdrawal', ['deleted', 'expired', 'hash', 'rights'])
def test_pair_held_release_refuses_either_source_withdrawal_without_regeneration(pair_studio, withdrawal):
    state = pair_studio; case, _row, _raw = held(state)
    with db.transaction() as conn:
        if withdrawal == 'deleted': assets.tombstone(conn, 'workspaceA', 'pair1')
        elif withdrawal == 'expired': conn.execute("UPDATE assets SET expires_at=clock_timestamp()-interval '1 second' WHERE id='pair1'")
        elif withdrawal == 'hash': conn.execute("UPDATE assets SET checksum=repeat('e',64) WHERE id='pair1'")
        else:
            from .rights import enqueue_asset
            enqueue_asset(conn, 'workspaceA', ['pair1'])
    assert approve(state, case).status_code == 200
    zero_charge(state)
    assert state.generations == 1 and outputs(state)[0]['status'] == 'deleted'


def test_pair_source_change_during_real_credit_lot_wait_rolls_back_positive_charge(pair_studio, monkeypatch):
    state = pair_studio; state.prepare(); original = billing.settle; entered = Event(); pids, charges = [], []
    def settle(conn, current, charged):
        charges.append(charged)
        if charged: pids.append(conn.info.backend_pid); entered.set()
        return original(conn, current, charged)
    monkeypatch.setattr(billing, 'settle', settle)
    with ThreadPoolExecutor(max_workers=1) as pool:
        with db.transaction() as blocker:
            blocker.execute('SELECT l.id FROM credit_lots l JOIN reservations r ON r.lot_id=l.id WHERE r.job_id=%s FOR UPDATE OF l', (state.job['id'],)).fetchall()
            future = pool.submit(worker.execute, state.job)
            assert entered.wait(5)
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                if blocker.execute('SELECT %s=ANY(pg_blocking_pids(%s)) blocked', (blocker.info.backend_pid, pids[0])).fetchone()['blocked']: break
                time.sleep(.01)
            else: raise AssertionError('No actual owned credit-lot wait observed')
            blocker.execute("UPDATE assets SET checksum=repeat('e',64) WHERE id='pair1'")
        future.result(timeout=10)
    assert charges == [20, 0]
    zero_charge(state)
    assert state.generations == 1 and outputs(state)[0]['status'] == 'deleted'


def test_pair_stale_worker_cannot_refund_or_supersede_current_owner(pair_studio):
    state = pair_studio; stale = deepcopy(state.prepare())
    with db.transaction() as conn:
        conn.execute("UPDATE outbox SET lease_until=clock_timestamp()-interval '1 second' WHERE job_id=%s", (stale['id'],))
    winner = worker.claim(job_id=stale['id']); assert winner and winner['_lease_token'] != stale['_lease_token']
    state.job = winner
    with db.transaction() as conn, pytest.raises(worker.LeaseLost): worker._invalid_image_edit(conn, stale, {'assets': []})
    with db.transaction() as conn, pytest.raises(worker.LeaseLost):
        jobs.terminal(conn, 'workspaceA', stale['id'], 'failed', expected_worker_lease=stale['_lease_token'])
    assert snapshot(state)['charge_state'] == 'reserved'
    worker.execute(winner)
    completed = snapshot(state)
    assert completed['state'] == 'completed' and completed['charged_credits'] == 20 and state.generations == 1
    with db.transaction() as conn:
        replay = jobs.terminal(conn, 'workspaceA', stale['id'], 'failed', expected_worker_lease=stale['_lease_token'])
        assert replay['state'] == 'completed' and replay['charged_credits'] == 20
        records = conn.execute('SELECT close_reason,physical_device FROM execution_leases WHERE job_id=%s ORDER BY claim_ordinal', (stale['id'],)).fetchall()
        assert records == [{'close_reason': 'expired', 'physical_device': 0}, {'close_reason': 'completed', 'physical_device': 0}]


def test_pair_cancel_after_storage_loses_refund_authority_during_real_credit_lot_wait(pair_studio, monkeypatch):
    state = pair_studio; stale = deepcopy(state.prepare())
    def cancel_after_storage():
        with db.transaction() as conn:
            conn.execute('UPDATE jobs SET cancel_requested=true WHERE id=%s', (stale['id'],))
    state.after_persist = cancel_after_storage
    original = billing.settle; entered = Event(); pids, charges = [], []
    def settle(conn, current, charged):
        charges.append(charged)
        if not entered.is_set():
            assert charged == 0
            pids.append(conn.info.backend_pid); entered.set()
        return original(conn, current, charged)
    monkeypatch.setattr(billing, 'settle', settle)
    with ThreadPoolExecutor(max_workers=1) as pool:
        with db.transaction() as blocker:
            blocker.execute('SELECT l.id FROM credit_lots l JOIN reservations r ON r.lot_id=l.id '
                            'WHERE r.job_id=%s FOR UPDATE OF l', (stale['id'],)).fetchall()
            future = pool.submit(worker.execute, stale)
            assert entered.wait(5), 'Worker did not reach the zero-credit cancellation settlement'
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                if blocker.execute('SELECT %s=ANY(pg_blocking_pids(%s)) blocked',
                                   (blocker.info.backend_pid, pids[0])).fetchone()['blocked']:
                    break
                time.sleep(.01)
            else: raise AssertionError('No actual owned zero-credit refund lock wait observed')
            blocker.execute("UPDATE outbox SET lease_until=clock_timestamp()-interval '1 second' WHERE job_id=%s", (stale['id'],))
        future.result(timeout=10)
    before = snapshot(state)
    assert before['state'] == 'processing' and before['charge_state'] == 'reserved'
    assert before['charged_credits'] == before['released_credits'] == 0
    with db.transaction() as conn:
        assert not conn.execute('SELECT 1 FROM journals WHERE operation_id=%s', ('settle:' + stale['id'],)).fetchone()
        assert conn.execute('SELECT sum(credits) n FROM reservations WHERE job_id=%s', (stale['id'],)).fetchone()['n'] == 20
    assert state.generations == 1 and outputs(state) == []
    assert all(not path.exists() for path in state.persisted)
    winner = worker.claim(job_id=stale['id'])
    assert winner and winner['_lease_token'] != stale['_lease_token']
    state.job = winner
    worker.execute(winner)
    zero_charge(state, ('cancelled',))
    assert state.generations == 1 and charges == [0, 0]


def test_pair_existing_uncertain_inference_intent_never_redispatches(pair_studio):
    state = pair_studio; state.prepare()
    with db.transaction() as conn:
        conn.execute('INSERT INTO inference_attempts(job_id,workspace_id,route,request_hash,lease_token) VALUES(%s,%s,%s,%s,%s)',
                     (state.job['id'], 'workspaceA', pair_catalog.ROUTE, 'e' * 64, state.job['_lease_token']))
    worker.execute(state.job)
    zero_charge(state)
    assert state.generations == 0 and outputs(state) == []


@pytest.mark.parametrize('withdrawal', ['hash', 'expiry', 'rights', 'deleted'])
def test_pair_previously_issued_download_link_rechecks_original_source_authority(pair_studio, withdrawal):
    state = pair_studio; state.prepare(); worker.execute(state.job)
    row = outputs(state)[0]
    from .main import app as main_app
    route = next(route for route in main_app.routes if getattr(route, 'path', '') == '/v1/assets/{ident}/download-content')
    state.environment['client'].app.router.routes.append(route)
    with db.transaction() as conn:
        link = assets.download(conn, 'workspaceA', row['id'], 'http://testserver',
                               user={'token_hash': identity.token_hash(state.environment['sessions']['owner']['token'])})
    url = urlsplit(link['url']); address = url.path + '?' + url.query
    response = state.environment['client'].get(address)
    assert response.status_code == 200 and hashlib.sha256(response.content).hexdigest() == row['checksum']
    with db.transaction() as conn:
        if withdrawal == 'hash': conn.execute("UPDATE assets SET checksum=repeat('e',64) WHERE id='pair1'")
        elif withdrawal == 'expiry': conn.execute("UPDATE assets SET expires_at=clock_timestamp()-interval '1 second' WHERE id='pair1'")
        elif withdrawal == 'deleted': assets.tombstone(conn, 'workspaceA', 'pair1')
        else:
            from .rights import enqueue_asset
            enqueue_asset(conn, 'workspaceA', ['pair1'])
    assert state.environment['client'].get(address).status_code in {404, 410}
    assert state.generations == 1


def test_pair_project_copy_keeps_original_source_authority_and_cascading_revocation(pair_studio):
    state = pair_studio; state.prepare(); worker.execute(state.job); original = outputs(state)[0]
    from .branching import router
    state.environment['client'].app.include_router(router)
    timeline = {'clips': [], 'captions': [], 'master_asset_id': None, 'master_offset_ms': 0, 'width': 1280, 'height': 720}
    with db.transaction() as conn:
        conn.execute('INSERT INTO project_history(project_id,revision,snapshot) VALUES(%s,1,%s)',
                     ('pairA', db.jsonb({'name': 'Owned pair branch fixture', 'timeline': timeline})))
    response = state.environment['client'].post('/v1/projects/pairA/branches', headers=state.environment['headers'](),
                                                 json={'name': 'Owned immutable pair copy'})
    assert response.status_code == 201, response.text
    copied = response.json()['asset_mapping'][original['id']]
    with db.transaction() as conn:
        assert assets.get_asset(conn, 'workspaceA', copied)['checksum'] == original['checksum']
        victims = assets.tombstone(conn, 'workspaceA', 'pair1')
        assert {original['id'], copied} <= {row['id'] for row in victims}
        with pytest.raises(HTTPException): assets.get_asset(conn, 'workspaceA', copied)
    assert state.generations == 1


def test_pair_durable_payload_cleanup_survives_generation_withdrawal(pair_studio, monkeypatch):
    state = pair_studio; state.prepare(); worker.execute(state.job); calls = []
    monkeypatch.setenv('TULSHE_IMAGE_PAIR_ENABLED', '0')
    monkeypatch.setattr(pair_client, 'purge_pair_image', lambda ident, workspace: calls.append((ident, workspace)) or True)
    assert runtime_cleanup.cleanup() == 1
    assert calls == [(state.job['id'], 'workspaceA')]
    with db.transaction() as conn:
        assert conn.execute('SELECT state FROM runtime_purges WHERE job_id=%s', (state.job['id'],)).fetchone()['state'] == 'done'
    assert state.generations == 1
