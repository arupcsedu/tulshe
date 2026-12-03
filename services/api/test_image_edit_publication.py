"""Owned-PG edit publication races using fixture PNGs and a synthetic scanner.

These tests exercise real admission, storage, safety recovery and billing. The
model boundary is replaced explicitly: none of these results qualifies native
image editing, model quality or moderation. No default/main database is allowed.
"""
import os
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import datetime, timedelta
from pathlib import Path
from threading import Event
from types import SimpleNamespace
import time

import pytest
from fastapi import HTTPException
from psycopg.conninfo import conninfo_to_dict

_candidate_dsn = os.getenv('TULSHE_VERIFY_DATABASE_URL') or os.getenv('DATABASE_URL')
if not _candidate_dsn:
    pytest.skip('Explicit disposable PostgreSQL required', allow_module_level=True)
if any(os.getenv(key) for key in ('PGHOSTADDR', 'PGOPTIONS', 'PGSERVICE', 'PGSERVICEFILE')):
    raise RuntimeError('Alternate libpq routing is forbidden in owned edit tests')
_allowed_keys = {'host', 'port', 'dbname', 'user', 'password', 'connect_timeout', 'application_name', 'sslmode'}
_info = conninfo_to_dict(_candidate_dsn)
if (set(_info) - _allowed_keys or _info.get('host') not in {'127.0.0.1', 'localhost'}
        or _info.get('port') in {None, '55432'} or _info.get('dbname') != 'cpu_qa' or _info.get('user') != 'cpu_qa'):
    raise RuntimeError('Owned edit tests must not connect to the main/default database')

from . import config
_actual = conninfo_to_dict(config.DATABASE_URL)
if set(_actual) - _allowed_keys or any(_actual.get(key) != _info.get(key) for key in ('host', 'port', 'dbname', 'user')):
    raise RuntimeError('Imported application DSN must match the explicit owned database')

from . import assets, billing, db, image_edit, jobs, safety, worker
from .test_operations import environment
from .test_image_edit import edit_world, native_manifest
from services.workers.image import client as image_client
from services.workers.image.validation import synthetic_png


@pytest.fixture
def edit_studio(edit_world, monkeypatch):
    """Keep the source/storage real while replacing only native inference/scan."""
    monkeypatch.setenv('TULSHE_STORAGE_BACKEND', 'local')
    state = SimpleNamespace(world=edit_world, job=None, quote=None, generations=0,
                            output_status='allow', scans=[], after_native=None,
                            after_scan=None, persisted=[])
    source = config.DATA_ROOT / 'objects/workspaceA/referenceA'
    source_info = synthetic_png(source)
    state.original_source = source.read_bytes()
    state.source_path = source
    with db.transaction() as conn:
        conn.execute("UPDATE assets SET checksum=%s,size_bytes=%s WHERE id='referenceA'",
                     (source_info['sha256'], source_info['size_bytes']))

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
        reference = kwargs['reference']
        assert kwargs['conditioning_refs'] == q['conditioning_refs']
        assert kwargs['conditioning_adapter_digest'] == q['conditioning_adapter_digest']
        assert reference.asset_id == q['conditioning_refs']['reference']['asset_id']
        assert reference.sha256 == q['conditioning_refs']['reference']['sha256']
        assert Path(reference.path).is_file()
        metadata = {**native_manifest(q), **synthetic_png(output, parameters['width'], parameters['height'])}
        if state.after_native:
            state.after_native()
        return metadata
    monkeypatch.setattr(image_client, 'generate_image', generate)
    original_persist = assets.persist_validated
    def persisted(row, path):
        stored = original_persist(row, path)
        state.persisted.append(stored[0])
        return stored
    monkeypatch.setattr(assets, 'persist_validated', persisted)
    safety.set_resolution_handler(worker.resolve_quarantined)

    def prepare(body=None):
        state.quote = edit_world['quote'](body)
        admitted = edit_world['admit'](state.quote)
        state.job = worker.claim(job_id=admitted['id'])
        assert state.job is not None
        return state.job
    state.prepare = prepare
    return state


def snapshot(studio):
    with db.transaction() as conn:
        return jobs.public_job(jobs.internal_job(conn, 'workspaceA', studio.job['id']), conn=conn)


def output_rows(studio):
    with db.transaction() as conn:
        return conn.execute("SELECT * FROM assets WHERE metadata->'manifest'->>'job_id'=%s",
                            (studio.job['id'],)).fetchall()


def assert_refunded(studio):
    value = snapshot(studio)
    assert value['state'] == 'failed' and value['charged_credits'] == 0 and value['released_credits'] == 20
    assert value['result'] is None and value['output_text'] == ''
    with db.transaction() as conn:
        assert conn.execute('SELECT count(*) n FROM journals WHERE operation_id=%s',
                            ('settle:' + studio.job['id'],)).fetchone()['n'] == 1
        assert conn.execute('SELECT coalesce(sum(held),0) n FROM credit_lots WHERE workspace_id=%s',
                            ('workspaceA',)).fetchone()['n'] == 0
        assert not conn.execute("SELECT 1 FROM job_events WHERE job_id=%s AND type IN ('token','result')",
                                (studio.job['id'],)).fetchone()
        assert not conn.execute('SELECT 1 FROM quarantined_results WHERE job_id=%s', (studio.job['id'],)).fetchone()
        assert not conn.execute('SELECT 1 FROM execution_leases WHERE job_id=%s AND closed_at IS NULL',
                                (studio.job['id'],)).fetchone()
        assert not conn.execute('SELECT 1 FROM job_capacity WHERE job_id=%s AND released_at IS NULL',
                                (studio.job['id'],)).fetchone()


def held(studio):
    studio.output_status = 'review'
    studio.prepare()
    worker.execute(studio.job)
    value = snapshot(studio)
    assert value['state'] == 'validating' and value['charge_state'] == 'reserved' and value['result'] is None
    rows = output_rows(studio)
    assert len(rows) == 1 and rows[0]['status'] == 'scanning'
    with assets.plaintext(rows[0]) as path:
        content = path.read_bytes()
    with db.transaction() as conn:
        assert conn.execute('SELECT closed_at FROM execution_leases WHERE job_id=%s',
                            (studio.job['id'],)).fetchone()['closed_at'] is not None
        assert conn.execute('SELECT done FROM outbox WHERE job_id=%s', (studio.job['id'],)).fetchone()['done'] is True
    return value['error']['details']['case_id'], rows[0], content


def approve(studio, case_id):
    env = studio.world['environment']
    return env['client'].post('/internal/operations/safety/' + case_id + '/resolve',
        headers=env['headers']('operator', private=True),
        json={'decision': 'allow', 'reason': 'Independent synthetic review of the original retained fixture PNG.',
              'evidence_id': 'synthetic-edit-publication-review'})


@pytest.mark.parametrize('mutation', [
    "UPDATE assets SET checksum=repeat('b',64) WHERE id='referenceA'",
    "UPDATE assets SET size_bytes=size_bytes+1 WHERE id='referenceA'",
    "UPDATE assets SET mime_type='image/jpeg' WHERE id='referenceA'",
    "UPDATE assets SET metadata=jsonb_build_object('width',768,'height',512) WHERE id='referenceA'",
    "UPDATE assets SET expires_at=expires_at-interval '1 hour' WHERE id='referenceA'",
])
def test_quote_binding_rejects_changed_source_before_any_admission_hold(edit_studio, mutation):
    studio = edit_studio
    q = studio.world['quote']()
    assert set(q['conditioning_refs']['reference']) == image_edit.REF_FIELDS
    with db.transaction() as conn:
        conn.execute(mutation)
    with pytest.raises(HTTPException) as caught:
        studio.world['admit'](q)
    assert caught.value.detail['code'] == 'image_reference_changed'
    with db.transaction() as conn:
        assert conn.execute('SELECT count(*) n FROM jobs').fetchone()['n'] == 0
        assert conn.execute('SELECT count(*) n FROM reservations').fetchone()['n'] == 0
    assert studio.generations == 0


def test_first_publish_guard_refuses_source_removed_after_native_return(edit_studio):
    studio = edit_studio
    studio.prepare()
    def remove():
        with db.transaction() as conn:
            assets.tombstone(conn, 'workspaceA', 'referenceA')
    studio.after_native = remove
    worker.execute(studio.job)
    assert_refunded(studio)
    assert studio.generations == 1 and 'output' not in studio.scans
    assert not studio.persisted and not output_rows(studio)


@pytest.mark.parametrize('status', ['allow', 'review'])
def test_second_publish_guard_catches_source_withdrawal_during_scan_and_cleans_bytes(edit_studio, status):
    studio = edit_studio
    studio.prepare()
    studio.output_status = status
    studio.after_scan = lambda conn: assets.tombstone(conn, 'workspaceA', 'referenceA')
    worker.execute(studio.job)
    assert_refunded(studio)
    assert studio.generations == 1 and studio.scans.count('output') == 1
    assert len(studio.persisted) == 1 and not studio.persisted[0].exists()
    assert not output_rows(studio)


def test_required_safety_release_publishes_original_png_once_without_regeneration(edit_studio):
    studio = edit_studio
    case, original, content = held(studio)
    response = approve(studio, case)
    assert response.status_code == 200, response.text
    assert approve(studio, case).status_code == 200
    value = snapshot(studio)
    assert value['state'] == 'completed' and value['charged_credits'] == 20
    rows = output_rows(studio)
    assert len(rows) == 1 and rows[0]['id'] == original['id'] and rows[0]['status'] == 'ready'
    assert value['result']['assets'][0]['sha256'] == original['checksum']
    with assets.plaintext(rows[0]) as path:
        assert path.read_bytes() == content
    assert studio.source_path.read_bytes() == studio.original_source
    assert studio.generations == 1 and studio.scans == ['input', 'input', 'output']
    with db.transaction() as conn:
        assert conn.execute('SELECT count(*) n FROM journals WHERE operation_id=%s',
                            ('settle:' + studio.job['id'],)).fetchone()['n'] == 1
        assert not conn.execute('SELECT 1 FROM quarantined_results WHERE job_id=%s', (studio.job['id'],)).fetchone()


@pytest.mark.parametrize('withdrawal', ['deleted', 'expired', 'metadata_changed'])
def test_required_safety_source_withdrawal_refunds_and_never_releases_held_asset(edit_studio, withdrawal):
    studio = edit_studio
    case, original, _content = held(studio)
    with db.transaction() as conn:
        if withdrawal == 'deleted':
            assets.tombstone(conn, 'workspaceA', 'referenceA')
        elif withdrawal == 'expired':
            conn.execute("UPDATE assets SET expires_at=now()-interval '1 second' WHERE id='referenceA'")
        else:
            conn.execute("UPDATE assets SET checksum=repeat('b',64) WHERE id='referenceA'")
    response = approve(studio, case)
    assert response.status_code == 200, response.text
    assert_refunded(studio)
    assert studio.generations == 1
    rows = output_rows(studio)
    assert len(rows) == 1 and rows[0]['id'] == original['id'] and rows[0]['status'] == 'deleted'


def test_required_safety_edit_adapter_withdrawal_refunds_original_hold_without_regeneration(edit_studio, monkeypatch):
    from services.workers.image import reference as image_reference
    studio = edit_studio
    case, original, _content = held(studio)
    accepted = studio.quote['conditioning_adapter_digest']
    changed = ('a' if accepted[0] != 'a' else 'b') * 64
    monkeypatch.setattr(image_reference, 'source_digest', lambda: changed)
    response = approve(studio, case)
    assert response.status_code == 200, response.text
    assert_refunded(studio)
    rows = output_rows(studio)
    assert len(rows) == 1 and rows[0]['id'] == original['id'] and rows[0]['status'] == 'deleted'
    assert studio.generations == 1 and studio.source_path.read_bytes() == studio.original_source


def test_source_change_during_real_credit_lot_wait_rolls_back_result_and_positive_charge(edit_studio, monkeypatch):
    studio = edit_studio
    studio.prepare()
    original_settle = billing.settle
    entered = Event()
    pids, charges = [], []
    def waiting(conn, current, charged):
        charges.append(charged)
        if charged:
            pids.append(conn.info.backend_pid)
            entered.set()
        return original_settle(conn, current, charged)
    monkeypatch.setattr(billing, 'settle', waiting)
    with ThreadPoolExecutor(max_workers=1) as pool:
        with db.transaction() as blocker:
            blocker.execute('SELECT l.id FROM credit_lots l JOIN reservations r ON r.lot_id=l.id '
                            'WHERE r.job_id=%s FOR UPDATE OF l', (studio.job['id'],)).fetchall()
            future = pool.submit(worker.execute, studio.job)
            assert entered.wait(5), 'Worker did not reach positive settlement'
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                blocked = blocker.execute('SELECT %s=ANY(pg_blocking_pids(%s)) blocked',
                                          (blocker.info.backend_pid, pids[0])).fetchone()['blocked']
                if blocked:
                    break
                time.sleep(.01)
            else:
                raise AssertionError('Worker did not wait on the actual owned reservation lot')
            # An independent source-authority update commits before billing resumes.
            blocker.execute("UPDATE assets SET checksum=repeat('b',64) WHERE id='referenceA'")
        future.result(timeout=10)
    assert charges == [20, 0]
    assert_refunded(studio)
    rows = output_rows(studio)
    assert len(rows) == 1 and rows[0]['status'] == 'deleted'
    assert studio.generations == 1
    with db.transaction() as conn:
        assert conn.execute("SELECT checksum FROM assets WHERE id='referenceA'").fetchone()['checksum'] == 'b' * 64


@pytest.mark.parametrize(('hours', 'retention_days'), [(1, 30), (48, 1)])
def test_persisted_output_and_public_manifest_obey_shorter_source_or_model_retention(edit_studio, hours, retention_days):
    studio = edit_studio
    studio.world['cap']['retention_days'] = retention_days
    with db.transaction() as conn:
        conn.execute("UPDATE assets SET expires_at=now()+(%s*interval '1 hour') WHERE id='referenceA'", (hours,))
    studio.prepare()
    before = db.now()
    worker.execute(studio.job)
    value = snapshot(studio)
    assert value['state'] == 'completed'
    row = output_rows(studio)[0]
    manifest_expiry = datetime.fromisoformat(value['result']['assets'][0]['expires_at'])
    assert row['expires_at'] == manifest_expiry == datetime.fromisoformat(row['metadata']['manifest']['expires_at'])
    assert manifest_expiry <= image_edit.source_expiry(studio.quote)
    assert manifest_expiry <= db.now() + timedelta(days=retention_days)
    if hours == 1:
        assert manifest_expiry == image_edit.source_expiry(studio.quote)
    else:
        assert before + timedelta(days=retention_days) <= manifest_expiry < image_edit.source_expiry(studio.quote)


def test_deleting_original_revokes_two_completed_reference_edit_generations(edit_studio):
    studio = edit_studio
    studio.prepare()
    worker.execute(studio.job)
    first = snapshot(studio)['result']['assets'][0]['asset_id']
    body = deepcopy(studio.world['body'])
    body['input']['reference_asset_id'] = first
    studio.prepare(body)
    worker.execute(studio.job)
    second = snapshot(studio)['result']['assets'][0]['asset_id']
    with db.transaction() as conn:
        victims = assets.tombstone(conn, 'workspaceA', 'referenceA')
        assert {row['id'] for row in victims} == {'referenceA', first, second}
        for ident in (first, second):
            with pytest.raises(HTTPException) as caught:
                assets.get_asset(conn, 'workspaceA', ident)
            assert caught.value.status_code == 404
    assert studio.generations == 2 and studio.source_path.read_bytes() == studio.original_source
