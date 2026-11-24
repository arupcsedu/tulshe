"""Real PG/API/worker/SDK reconnects retain original supplier and wallet truth."""
from pathlib import Path
from types import SimpleNamespace
import json
import os
import uuid

import psycopg
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo
import pytest

from .api_fixtures import (
    ROOT, PRICE, FixtureRuntime, SDKServer, build_video, fund_paid,
    read_calls, write_control, write_profile,
)


@pytest.fixture
def provider_studio(tmp_path, monkeypatch):
    base = os.getenv('TULSHE_VERIFY_DATABASE_URL')
    if not base:
        pytest.skip('Explicit disposable local PG verification DSN required')
    parsed = conninfo_to_dict(base)
    assert parsed.get('host') in {'127.0.0.1', 'localhost'}
    assert int(parsed.get('port', 5432)) not in {55432, 7233}
    from services.api import config, db, crypto, safety, provider_runtime
    assert config.ROOT == ROOT and config.DATABASE_URL == base
    schema = 'qa_mcp_sessions_api_' + uuid.uuid4().hex
    folder = tmp_path / 'provider'
    folder.mkdir()
    raw, profile_file, token_file = write_profile(folder)
    build_video(folder)
    control = folder / 'control.json'
    write_control(control)
    monkeypatch.setattr(config, 'DATABASE_URL', make_conninfo(base, options='-csearch_path=' + schema))
    monkeypatch.setattr(config, 'DATA_ROOT', tmp_path / 'data')
    monkeypatch.setattr(config, 'PROFILE', 'cpu-dev')
    flags = {
        'TULSHE_PROVIDER_ENABLED': '1', 'TULSHE_PROVIDER_PROFILES_FILE': str(profile_file),
        'TULSHE_CRYPTO_KEYRING_FILE': str(tmp_path / 'keys.json'), 'TULSHE_OBJECT_ENCRYPTION': '1',
        'TULSHE_WRITER_FENCE_REQUIRED': '0', 'TULSHE_SAFETY_MODE': 'development',
        'TULSHE_DECODE_MODE': 'host', 'TULSHE_DECODE_RUNTIME_FILE': os.getenv('TULSHE_DECODE_RUNTIME_FILE', str(ROOT / '.data/decode-runtime.json')),
        'TULSHE_DECODE_TMPDIR': str(tmp_path / 'decode'), 'TULSHE_PLAINTEXT_TMPDIR': str(tmp_path / 'plain'),
        'TULSHE_GPU_PROFILE': 'two-a100', 'CUDA_VISIBLE_DEVICES': '', 'NVIDIA_VISIBLE_DEVICES': 'void',
        'TEMPORAL_ADDRESS': '127.0.0.1:1', 'TULSHE_TEMPORAL_ADDRESS': '127.0.0.1:1',
        'PATH': str(ROOT / '.tools/ffmpeg-7.0.2-amd64-static') + os.pathsep + os.environ.get('PATH', ''),
    }
    for feature in ['TEXT', 'SGLANG_TEXT', 'IMAGE', 'MEDIA', 'RESEARCH', 'RESEARCH_MODEL',
                    'RESEARCH_WEB', 'PRETRAINED', 'PRIVATE_ADAPTER_FIXTURE', 'CALCULATOR', 'CALCULATOR_FIXTURE', 'FIXED_JSON_FIXTURE']:
        flags['TULSHE_' + feature + '_ENABLED'] = '0'
    for key, value in flags.items():
        monkeypatch.setenv(key, value)
    monkeypatch.delenv('TULSHE_VERIFY_TEMPORAL_ADDRESS', raising=False)
    monkeypatch.setattr(safety, 'scan', lambda *_a, **_k: safety.Decision(
        'allow', 'synthetic-fixture', 'mcp-qa-policy-v1', 'mcp-qa-scanner-v1', True))
    with psycopg.connect(base, autocommit=True) as conn:
        conn.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(schema)))
    crypto.create_keyring(tmp_path / 'keys.json')
    try:
        db.migrate()
        with db.transaction() as conn:
            for user, workspace in [('mcp_owner', 'mcp_alpha'), ('mcp_other', 'mcp_beta')]:
                conn.execute("INSERT INTO users(id,email,name,allowance_issued) VALUES(%s,%s,'Independent MCP fixture',true)", (user, user + '@example.test'))
                conn.execute("INSERT INTO workspaces(id,name,plan) VALUES(%s,'Independent MCP fixture','creator')", (workspace,))
                conn.execute("INSERT INTO memberships(workspace_id,user_id,role) VALUES(%s,%s,'owner')", (workspace, user))
                fund_paid(conn, workspace)
        from fastapi.testclient import TestClient
        from services.api.main import app
        with SDKServer(folder, raw) as server, TestClient(app) as client:
            monkeypatch.setattr(provider_runtime, 'runtime_for', lambda quote: FixtureRuntime(quote, folder, server.url))
            login = client.post('/v1/auth/dev-session', json={'user_id': 'mcp_owner'})
            assert login.status_code == 200, login.text
            client.headers.update({'Authorization': 'Bearer ' + login.json()['token'], 'X-Workspace-ID': 'mcp_alpha'})
            project = client.post('/v1/projects', json={'name': 'Independent actual SDK recovery'})
            assert project.status_code == 201, project.text
            h = SimpleNamespace(client=client, server=server, folder=folder, control=control,
                calls_file=folder / 'calls.jsonl', db=db, schema=schema, workspace='mcp_alpha', raw=raw)

            def submit():
                capabilities = client.get('/v1/capabilities').json()['capabilities']
                capability = next(value for value in capabilities if value.get('provider') == 'runway')
                details = capability['provider_details']
                quoted = client.post('/v1/quotes', json={
                    'project_id': project.json()['id'], 'capability_id': capability['id'],
                    'input': {'prompt': 'A public synthetic blue scene for session recovery.', 'asset_ids': []},
                    'parameters': {'duration_seconds': 2, 'aspect_ratio': '16:9', 'seed': 42},
                    'consent': {'accepted': True, 'provider': 'runway', 'region': details['region'],
                        'policy_version': details['policy_version'], 'retention_policy': details['retention']},
                })
                assert quoted.status_code == 201, quoted.text
                quote = quoted.json()
                assert quote['funding_source'] == 'paid' and quote['max_credits'] == PRICE
                admitted = client.post('/v1/jobs', json={'quote_id': quote['id']}, headers={'Idempotency-Key': uuid.uuid4().hex})
                assert admitted.status_code == 202, admitted.text
                return admitted.json(), quote

            h.submit = submit
            yield h
    finally:
        # Unknown acceptance deliberately retains its hold until this explicitly
        # authorized synthetic schema disposal. Never invent a supplier refund.
        with psycopg.connect(base, autocommit=True) as conn:
            conn.execute(sql.SQL('DROP SCHEMA {} CASCADE').format(sql.Identifier(schema)))
            assert conn.execute('SELECT to_regnamespace(%s)', (schema,)).fetchone()[0] is None


def execute(h, job):
    from services.api import worker
    with h.db.transaction() as conn:
        conn.execute('UPDATE outbox SET lease_until=NULL WHERE job_id=%s', (job['id'],))
    claim = worker.claim(job_id=job['id'])
    assert claim is not None
    worker.execute(claim)
    response = h.client.get('/v1/jobs/' + job['id'])
    assert response.status_code == 200
    return response.json()


def financial(h, job):
    with h.db.transaction() as conn:
        return {
            'held': conn.execute('SELECT COALESCE(sum(held),0) n FROM credit_lots WHERE workspace_id=%s', (h.workspace,)).fetchone()['n'],
            'intents': conn.execute('SELECT count(*) n FROM inference_attempts WHERE job_id=%s', (job['id'],)).fetchone()['n'],
            'settlements': conn.execute('SELECT count(*) n FROM journals WHERE operation_id=%s', ('settle:' + job['id'],)).fetchone()['n'],
            'assets': conn.execute('SELECT count(*) n FROM assets WHERE workspace_id=%s', (h.workspace,)).fetchone()['n'],
        }


@pytest.mark.parametrize('cancel', [False, True])
def test_actual_sdk_orphan_expiry_reconnect_keeps_known_supplier_and_one_wallet_outcome(provider_studio, cancel):
    h = provider_studio
    write_control(h.control, drop_submit_reply=True)
    job, quote = h.submit()
    current = execute(h, job)
    assert current['state'] == 'processing' and current['reconciling'] and current['charged_credits'] == 0
    assert financial(h, job) == {'held': PRICE, 'intents': 1, 'settlements': 0, 'assets': 0}
    original = h.server.gateway.status(job['id'] + '_provider', h.workspace)
    assert original['state'] == 'processing' and original['remote_id']
    post = [value for value in read_calls(h.calls_file) if value['kind'] == 'mock_vendor' and value['method'] == 'POST']
    assert len(post) == 1 and post[0]['remote_id'] == original['remote_id']
    snapshot = h.server.wait_expired()
    assert snapshot['slots'] == 0 and snapshot['logical_active'] == 0
    assert h.server.gateway.status(job['id'] + '_provider', h.workspace)['remote_id'] == original['remote_id']
    if cancel:
        response = h.client.post('/v1/jobs/' + job['id'] + '/cancel')
        assert response.status_code == 200, response.text
    write_control(h.control, drop_submit_reply=False, complete=not cancel)
    current = execute(h, job)
    assert current['state'] == ('cancelled' if cancel else 'completed'), current.get('error')
    assert current['charged_credits'] == (0 if cancel else PRICE)
    assert current['released_credits'] == (PRICE if cancel else 0)
    assert financial(h, job) == {'held': 0, 'intents': 1, 'settlements': 1, 'assets': 0 if cancel else 1}
    final = h.server.gateway.status(job['id'] + '_provider', h.workspace)
    assert final['remote_id'] == original['remote_id']
    calls = read_calls(h.calls_file)
    vendor = [value for value in calls if value['kind'] == 'mock_vendor']
    assert len([value for value in vendor if value['method'] == 'POST']) == 1
    assert all(value['remote_id'] == original['remote_id'] for value in vendor)
    assert any(value['method'] == ('DELETE' if cancel else 'GET') for value in vendor)
    if not cancel:
        manifest = current['result']['assets'][0]
        assert manifest['synthetic'] is True and manifest['remote_id'] == original['remote_id']
        assert manifest['provider_profile_digest'] == quote['provider_profile_digest']
        with h.db.transaction() as conn:
            asset = conn.execute('SELECT * FROM assets WHERE id=%s', (manifest['asset_id'],)).fetchone()
            assert asset['metadata']['encryption'] and asset['metadata']['manifest']['decode_sandbox']['full_decode']
    before = financial(h, job)
    from services.api import worker
    assert worker.claim(job_id=job['id']) is None
    assert financial(h, job) == before


@pytest.mark.parametrize('cancel', [False, True])
def test_actual_sdk_unknown_acceptance_survives_reconnect_without_submit_refund_or_public_output(provider_studio, cancel):
    h = provider_studio
    write_control(h.control, mode='unknown', drop_submit_reply=True)
    job, _ = h.submit()
    for attempt in range(3):
        if cancel and attempt == 1:
            assert h.client.post('/v1/jobs/' + job['id'] + '/cancel').status_code == 200
        current = execute(h, job)
        assert current['state'] == 'processing' and current['reconciling']
        assert current['charged_credits'] == current['released_credits'] == 0
        assert current['result'] is None and not current.get('output_text')
        assert financial(h, job) == {'held': PRICE, 'intents': 1, 'settlements': 0, 'assets': 0}
        if attempt == 0:
            assert h.server.wait_expired()['slots'] == 0
            write_control(h.control, drop_submit_reply=False)
    operation = h.server.gateway.status(job['id'] + '_provider', h.workspace)
    assert operation['state'] == 'external_unknown' and operation['remote_id'] is None
    calls = [value for value in read_calls(h.calls_file) if value['kind'] == 'mock_vendor']
    assert len(calls) == 1 and calls[0]['method'] == 'POST'
