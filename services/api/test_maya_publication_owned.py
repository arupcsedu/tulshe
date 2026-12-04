"""Owned-PG Maya publication mechanics with explicit injected CPU boundaries.

No model, CUDA, vendor, authentic scanner, broker-isolation or Bengali/human
quality qualification is supplied. Health and native metadata are CPU fixtures
of the accepted protocol, including its required hardware-shaped fields. Only
the native client and scanner are replaced; admission, immutable dispatch intent,
WAV byte checks, encrypted object custody, SQL leases and settlement remain real.
The guarded environment creates a disposable schema and its own temporary keys.
"""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import hashlib
import io
import json
import os
from threading import Event
import time
from types import SimpleNamespace
import wave

import httpx
import pytest
from fastapi import HTTPException
from psycopg.conninfo import conninfo_to_dict

_dsn = os.getenv('TULSHE_VERIFY_DATABASE_URL') or os.getenv('DATABASE_URL')
if not _dsn:
    pytest.skip('Explicit disposable PostgreSQL required', allow_module_level=True)
if any(os.getenv(key) for key in ('PGHOSTADDR', 'PGOPTIONS', 'PGSERVICE', 'PGSERVICEFILE')):
    raise RuntimeError('Alternate libpq routing is forbidden in owned Maya tests')
_keys = {'host', 'port', 'dbname', 'user', 'password', 'connect_timeout', 'application_name', 'sslmode'}
_info = conninfo_to_dict(_dsn)
if (set(_info) - _keys or _info.get('host') not in {'127.0.0.1', 'localhost'}
        or _info.get('port') in {None, '55432'}
        or _info.get('dbname') != 'cpu_qa' or _info.get('user') != 'cpu_qa'):
    raise RuntimeError('Owned Maya tests must not connect to the main/default database')

from . import config
_actual = conninfo_to_dict(config.DATABASE_URL)
if set(_actual) - _keys or any(_actual.get(key) != _info.get(key) for key in ('host', 'port', 'dbname', 'user')):
    raise RuntimeError('Imported application DSN must match the explicit owned database')

from . import assets, billing, crypto, db, jobs, maya, safety, worker
from .test_operations import environment
from infra.gpu import maya as installer
from services.workers.media.native import maya as native, maya_client


def _private(path, value):
    path.write_bytes(value if isinstance(value, bytes) else native.packed(value))
    path.chmod(0o600)
    return path


def _wave():
    output = io.BytesIO()
    with wave.open(output, 'wb') as stream:
        stream.setnchannels(1)
        stream.setsampwidth(2)
        stream.setframerate(24000)
        stream.writeframes((b'\x20\x03' * 40 + b'\xe0\xfc' * 40) * 300)
    return output.getvalue()


@pytest.fixture
def maya_studio(environment, monkeypatch, tmp_path):
    monkeypatch.setattr(config, 'PROFILE', 'cpu-dev')
    monkeypatch.setenv('TULSHE_STORAGE_BACKEND', 'local')
    monkeypatch.setenv('TULSHE_OBJECT_ENCRYPTION', '1')
    monkeypatch.setenv('TULSHE_CRYPTO_BACKEND', 'local')
    monkeypatch.setenv('TULSHE_GPU_PROFILE', 'two-a100')
    monkeypatch.setenv(native.ENV + '_ENABLED', '1')
    monkeypatch.setenv(native.ENV + '_ENGINEERING_CANARY', '1')
    approved = json.loads((native.ROOT / 'services/workers/media/native/maya_assets.json').read_text())
    approval = _private(tmp_path / 'maya-assets.json', approved)
    token = _private(tmp_path / 'maya.token', b'owned-maya-fixture-service-token-1234567890')
    cfg = installer.configuration('sha256:' + 'a' * 64, token, approval, native.WHEEL_SHA256)
    cfg['enabled'] = True
    runtime = _private(tmp_path / 'maya-runtime.json', cfg)
    monkeypatch.setenv(native.ENV + '_RUNTIME_FILE', str(runtime))
    state = SimpleNamespace(environment=environment, cfg=cfg, runtime=runtime,
                            generations=0, forbid_generate=False, scans=[], output_status='allow',
                            health_calls=0, quote=None, job=None, original=_wave())

    health = {**{key: cfg[key] for key in (*maya.PIN_KEYS, 'asset_approval_digest', 'wheel_manifest_sha256')},
              'capability_id': native.CAPABILITY, 'ready': True, 'models_loaded': False,
              'qualified': False, 'resource_pool_id': 'gpu-media',
              'max_execution_seconds': native.EXECUTION_SECONDS, 'resident_model_loads': 0,
              'languages': ['bn'], 'voices': list(native.VOICES),
              'engineering_only': True, 'human_reviewed': False}

    def health_request(request):
        assert request.method == 'GET' and request.url.path == '/healthz'
        assert str(request.url) == cfg['base_url'] + '/healthz'
        assert request.headers['authorization'] == 'Bearer ' + token.read_text()
        state.health_calls += 1
        return httpx.Response(200, json=deepcopy(health))

    real_client = httpx.Client
    def health_client(**kwargs):
        return real_client(transport=httpx.MockTransport(health_request), **kwargs)
    # Replace only the API health module reference; TestClient/global httpx stay
    # intact. Any unexpected native/network route fails the transport assertion.
    monkeypatch.setattr(maya, 'httpx', SimpleNamespace(Client=health_client, HTTPError=httpx.HTTPError))
    monkeypatch.setattr(jobs, 'capabilities', lambda plan, workspace_id=None, **_kwargs:
                        {'capabilities': maya.capabilities(plan, 30)})

    def scan(_digest, *, workspace_id, phase, **_kwargs):
        assert workspace_id == 'workspaceA'
        state.scans.append(phase)
        status = 'allow' if phase == 'input' else state.output_status
        return safety.Decision(status, 'allowed' if status == 'allow' else 'manual_review',
                               'policy-v1', 'scanner-v1', True)
    monkeypatch.setattr(safety, 'scan', scan)

    def generate(prompt, parameters, path, *, job_id, workspace_id, accepted, cancelled):
        assert not state.forbid_generate, 'Recovery must never generate another speech result'
        assert job_id == state.job['id'] and workspace_id == 'workspaceA'
        assert accepted == state.job['payload'] and prompt == state.body['input']['prompt']
        assert not cancelled()
        state.generations += 1
        params = native.settings(prompt, parameters)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(state.original)
        audio = native.validate_wav(state.original, duration_seconds=params['duration_seconds'])
        metadata = {**{key: cfg[key] for key in (*maya.PIN_KEYS, 'asset_approval_digest')}, **audio,
                    'upstream_revision': native.REVISION, 'capability_id': native.CAPABILITY,
                    'stock_named_voice': True, 'speaker_embedding_used': False,
                    'reference_audio_used': False, 'input_training_included': False,
                    'synthetic': False, 'qualified': False, 'engineering_only': True,
                    'human_reviewed': False, 'quality_qualified': False,
                    'wheel_manifest_sha256': native.WHEEL_SHA256, 'generation_chains': 1,
                    'physical_device': 4, 'logical_cuda_device': 0,
                    'physical_gpu_uuid': 'GPU-12345678-1234-1234-1234-123456789abc',
                    'language': params['language'], 'voice': params['voice'], 'seed': params['seed'],
                    'duration_limit_seconds': params['duration_seconds'],
                    'cuda_synchronized_before_release': True,
                    'child_execution': {'reaped': True, 'forced': False,
                                        'cuda_synchronized_before_exit': True,
                                        'pid': 12345, 'start_ticks': '123456'},
                    'torch_peak_allocated_bytes': 1024, 'torch_peak_reserved_bytes': 2048,
                    'test_evidence_only': 'injected-cpu-publication-fixture'}
        # Keep the actual production metadata contract in this CPU fixture.
        maya_client.checked_metadata(metadata, {key: cfg[key] for key in (*maya.PIN_KEYS, 'asset_approval_digest')}, params)
        return metadata
    monkeypatch.setattr(maya_client, 'generate', generate)
    safety.set_resolution_handler(worker.resolve_quarantined)
    with db.transaction() as conn:
        conn.execute("INSERT INTO projects(id,workspace_id,name) VALUES('maya-project','workspaceA','Owned Maya publication fixture')")
        billing.grant(conn, 'workspaceA', 'allowance', 1000, 'owned-maya-synthetic-funding')
    state.body = {'project_id': 'maya-project', 'capability_id': native.CAPABILITY,
                  'mode_group': 'music', 'task_type': 'speech', 'selection': 'explicit',
                  'input': {'prompt': 'আজ আকাশ পরিষ্কার।', 'asset_ids': []},
                  'parameters': {'voice': 'Ahana', 'language': 'bn', 'duration_seconds': 15, 'seed': 42}}

    def quote():
        with db.transaction() as conn:
            workspace = conn.execute("SELECT * FROM workspaces WHERE id='workspaceA'").fetchone()
            return jobs.quote(conn, workspace, {'user_id': 'owner'}, deepcopy(state.body))
    def admit(quoted):
        with db.transaction() as conn:
            workspace = conn.execute("SELECT * FROM workspaces WHERE id='workspaceA'").fetchone()
            return jobs.admit(conn, workspace, {'user_id': 'owner'}, quoted['id'], 'owned-maya-' + quoted['id'])
    def prepare():
        state.quote = quote()
        state.job = worker.claim(job_id=admit(state.quote)['id'])
        assert state.job is not None and state.job['_lease_token']
        return state.job
    state.make_quote, state.admit, state.prepare = quote, admit, prepare
    return state


def snapshot(state):
    with db.transaction() as conn:
        return jobs.public_job(jobs.internal_job(conn, 'workspaceA', state.job['id']), conn=conn)


def output_rows(state):
    with db.transaction() as conn:
        return conn.execute("SELECT * FROM assets WHERE metadata->'manifest'->>'job_id'=%s", (state.job['id'],)).fetchall()


def approve(state, case):
    return state.environment['client'].post('/internal/operations/safety/' + case + '/resolve',
        headers=state.environment['headers']('operator', private=True),
        json={'decision': 'allow', 'reason': 'Injected CPU fixture approval of the original retained WAV only.',
              'evidence_id': 'owned-maya-synthetic-review'})


def held(state):
    state.output_status = 'review'
    state.prepare()
    worker.execute(state.job)
    value = snapshot(state)
    assert value['state'] == 'validating' and value['charge_state'] == 'reserved'
    assert value['result'] is None and value['charged_credits'] == value['released_credits'] == 0
    rows = output_rows(state)
    assert len(rows) == 1 and rows[0]['status'] == 'scanning' and rows[0]['metadata']['encryption']
    ciphertext = assets.path_for(rows[0]).read_bytes()
    assert ciphertext != state.original and ciphertext.startswith(crypto.MAGIC)
    with assets.plaintext(rows[0]) as path:
        assert path.read_bytes() == state.original
    with db.transaction() as conn:
        result = conn.execute('SELECT result_ciphertext FROM quarantined_results WHERE job_id=%s', (state.job['id'],)).fetchone()
        assert result and 'assets' not in result['result_ciphertext']
        assert not conn.execute("SELECT 1 FROM job_events WHERE job_id=%s AND type IN ('token','result')", (state.job['id'],)).fetchone()
        assert conn.execute('SELECT closed_at FROM execution_leases WHERE job_id=%s', (state.job['id'],)).fetchone()['closed_at'] is not None
        assert conn.execute('SELECT done FROM outbox WHERE job_id=%s', (state.job['id'],)).fetchone()['done'] is True
    state.forbid_generate = True
    return value['error']['details']['case_id'], rows[0], ciphertext


def assert_refunded(state):
    value = snapshot(state)
    assert value['state'] == 'failed' and value['charged_credits'] == 0 and value['released_credits'] == 60
    assert value['error']['code'] == 'maya_profile_unavailable' and value['result'] is None and value['output_text'] == ''
    rows = output_rows(state)
    assert len(rows) == 1 and rows[0]['status'] == 'deleted'
    with db.transaction() as conn:
        assert conn.execute('SELECT kind FROM journals WHERE operation_id=%s', ('settle:' + state.job['id'],)).fetchall() == [{'kind': 'release'}]
        assert conn.execute("SELECT coalesce(sum(held),0) n FROM credit_lots WHERE workspace_id='workspaceA'").fetchone()['n'] == 0
        assert not conn.execute("SELECT 1 FROM job_events WHERE job_id=%s AND type IN ('token','result')", (state.job['id'],)).fetchone()
        assert not conn.execute('SELECT 1 FROM quarantined_results WHERE job_id=%s', (state.job['id'],)).fetchone()
        assert not conn.execute('SELECT 1 FROM execution_leases WHERE job_id=%s AND closed_at IS NULL', (state.job['id'],)).fetchone()
        assert not conn.execute('SELECT 1 FROM job_capacity WHERE job_id=%s AND released_at IS NULL', (state.job['id'],)).fetchone()
        with pytest.raises(HTTPException) as caught:
            assets.get_asset(conn, 'workspaceA', rows[0]['id'])
        assert caught.value.status_code == 404
    assert state.generations == 1


def test_maya_default_gate_denies_old_quote_before_dispatch_and_any_credit_hold(maya_studio, monkeypatch):
    state = maya_studio
    quoted = state.make_quote()
    monkeypatch.delenv(native.ENV + '_ENGINEERING_CANARY')
    health_calls = state.health_calls
    with pytest.raises(HTTPException):
        state.admit(quoted)
    with pytest.raises(HTTPException):
        state.make_quote()
    assert state.health_calls == health_calls and state.generations == 0
    with db.transaction() as conn:
        for table in ('jobs', 'reservations', 'inference_attempts', 'execution_leases'):
            assert conn.execute('SELECT count(*) n FROM ' + table).fetchone()['n'] == 0
        assert conn.execute("SELECT coalesce(sum(held),0) n FROM credit_lots WHERE workspace_id='workspaceA'").fetchone()['n'] == 0


def test_maya_required_safety_recovery_reuses_original_encrypted_wav_and_settles_once(maya_studio):
    state = maya_studio
    case, original, ciphertext = held(state)
    response = approve(state, case)
    assert response.status_code == 200, response.text
    assert approve(state, case).status_code == 200
    value = snapshot(state)
    assert value['state'] == 'completed' and value['charged_credits'] == 60 and value['released_credits'] == 0
    rows = output_rows(state)
    assert len(rows) == 1 and rows[0]['id'] == original['id'] and rows[0]['status'] == 'ready'
    assert assets.path_for(rows[0]).read_bytes() == ciphertext
    with assets.plaintext(rows[0]) as path:
        assert path.read_bytes() == state.original
    assert value['result']['assets'][0]['sha256'] == hashlib.sha256(state.original).hexdigest()
    assert value['result']['assets'][0]['test_evidence_only'] == 'injected-cpu-publication-fixture'
    assert value['result']['assets'][0]['human_reviewed'] is False
    assert value['result']['assets'][0]['quality_qualified'] is False
    assert state.generations == 1 and state.scans == ['input', 'input', 'output']
    with db.transaction() as conn:
        assert conn.execute('SELECT count(*) n FROM journals WHERE operation_id=%s', ('settle:' + state.job['id'],)).fetchone()['n'] == 1
        assert conn.execute('SELECT count(*) n FROM inference_attempts WHERE job_id=%s', (state.job['id'],)).fetchone()['n'] == 1
        assert conn.execute('SELECT count(*) n FROM execution_leases WHERE job_id=%s', (state.job['id'],)).fetchone()['n'] == 1
        assert not conn.execute('SELECT 1 FROM quarantined_results WHERE job_id=%s', (state.job['id'],)).fetchone()


@pytest.mark.parametrize('withdrawal', ['feature_flag', 'runtime_profile'])
def test_maya_held_profile_withdrawal_tombstones_and_refunds_once_without_regeneration(maya_studio, monkeypatch, withdrawal):
    state = maya_studio
    case, _original, _ciphertext = held(state)
    if withdrawal == 'feature_flag':
        monkeypatch.setenv(native.ENV + '_ENABLED', '0')
    else:
        _private(state.runtime, {**state.cfg, 'enabled': False})
    response = approve(state, case)
    assert response.status_code == 200, response.text
    assert approve(state, case).status_code == 200
    assert_refunded(state)


def test_maya_withdrawal_during_real_reserved_lot_wait_rolls_back_publication_and_charge(maya_studio, monkeypatch):
    state = maya_studio
    state.prepare()
    original_settle = billing.settle
    entered = Event()
    pids, charges = [], []
    def settling(conn, current, charged):
        charges.append(charged)
        if charged:
            pids.append(conn.info.backend_pid)
            entered.set()
        return original_settle(conn, current, charged)
    monkeypatch.setattr(billing, 'settle', settling)
    with ThreadPoolExecutor(max_workers=1) as pool:
        with db.transaction() as blocker:
            blocker.execute('SELECT l.id FROM credit_lots l JOIN reservations r ON r.lot_id=l.id '
                            'WHERE r.job_id=%s FOR UPDATE OF l', (state.job['id'],)).fetchall()
            future = pool.submit(worker.execute, state.job)
            assert entered.wait(5), 'Worker did not reach positive settlement'
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                if blocker.execute('SELECT %s=ANY(pg_blocking_pids(%s)) blocked',
                                   (blocker.info.backend_pid, pids[0])).fetchone()['blocked']:
                    break
                time.sleep(.01)
            else:
                raise AssertionError('Maya publication did not wait on the owned reservation lot')
            _private(state.runtime, {**state.cfg, 'enabled': False})
        future.result(timeout=10)
    assert charges == [60, 0]
    assert_refunded(state)


def test_maya_stale_lease_cannot_refund_or_supersede_the_current_publication(maya_studio):
    state = maya_studio
    stale = deepcopy(state.prepare())
    with db.transaction() as conn:
        conn.execute("UPDATE outbox SET lease_until=clock_timestamp()-interval '1 second' WHERE job_id=%s", (stale['id'],))
    winner = worker.claim(job_id=stale['id'])
    assert winner and winner['_lease_token'] != stale['_lease_token']
    state.job = winner
    with db.transaction() as conn, pytest.raises(worker.LeaseLost):
        worker._invalid_maya(conn, stale, {'assets': []})
    with db.transaction() as conn, pytest.raises(worker.LeaseLost):
        jobs.terminal(conn, stale['workspace_id'], stale['id'], 'failed',
                      expected_worker_lease=stale['_lease_token'])
    before = snapshot(state)
    assert before['state'] == 'processing' and before['charge_state'] == 'reserved'
    assert before['charged_credits'] == before['released_credits'] == 0
    with db.transaction() as conn:
        assert not conn.execute('SELECT 1 FROM journals WHERE operation_id=%s', ('settle:' + stale['id'],)).fetchone()
    worker.execute(winner)
    completed = snapshot(state)
    assert completed['state'] == 'completed' and completed['charged_credits'] == 60
    with db.transaction() as conn:
        replay = jobs.terminal(conn, stale['workspace_id'], stale['id'], 'failed',
                               expected_worker_lease=stale['_lease_token'])
        assert replay == jobs.public_job(jobs.internal_job(conn, stale['workspace_id'], stale['id']), conn=conn)
        assert replay['state'] == 'completed' and replay['charged_credits'] == 60
        assert replay['result'] == completed['result'] and replay['event_cursor'] == completed['event_cursor']
        assert conn.execute('SELECT count(*) n FROM journals WHERE operation_id=%s', ('settle:' + stale['id'],)).fetchone()['n'] == 1
        assert conn.execute('SELECT attempts,done FROM outbox WHERE job_id=%s', (stale['id'],)).fetchone() == {'attempts': 2, 'done': True}
        assert conn.execute('SELECT count(*) n FROM inference_attempts WHERE job_id=%s', (stale['id'],)).fetchone()['n'] == 1
        receipts = conn.execute('SELECT close_reason,closed_at,physical_device,placement_status FROM execution_leases '
                                'WHERE job_id=%s ORDER BY claim_ordinal', (stale['id'],)).fetchall()
        assert [row['close_reason'] for row in receipts] == ['expired', 'completed']
        assert all(row['closed_at'] is not None and row['physical_device'] == 4 and row['placement_status'] == 'known'
                   for row in receipts)  # Logical placement receipts, never measured CUDA execution.
    assert state.generations == 1 and len(output_rows(state)) == 1
