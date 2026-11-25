"""Independent scoped API/TextClient tests; private HTTP is a synthetic transport."""
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4
import asyncio
import json
import os
import threading

import pytest

from .fixtures import (configuration, digest, frames, identities, messages,
                       native_profile, packed, preset_for, registry_document,
                       response_format, token_ids)
from .support import child_custody, disposable_dsn, released, run_folder, write_json


@pytest.fixture(params=['vllm', 'sglang'])
def studio(request, monkeypatch):
    """No fixture runs unless the coordinator explicitly releases owned PG."""
    if os.environ.get('TULSHE_REGISTERED_JSON_EXECUTION_RELEASE') != '1':
        pytest.skip('Explicit owned registered-JSON PostgreSQL campaign release required')
    released()
    base, custody = disposable_dsn()
    folder = run_folder(os.environ['TULSHE_REGISTERED_JSON_RUN_FOLDER'])
    child_custody(folder)
    case = folder / ('api-' + uuid4().hex)
    case.mkdir(mode=0o700)
    registry = case / 'formats.json'
    write_json(registry, registry_document())
    monkeypatch.setenv('TULSHE_JSON_FORMAT_REGISTRY_FILE', str(registry))
    monkeypatch.setenv('TULSHE_OBJECT_ENCRYPTION', '1')
    monkeypatch.setenv('TULSHE_CRYPTO_KEYRING_FILE', str(case / 'keys.json'))

    import httpx
    import psycopg
    from psycopg import sql
    from psycopg.conninfo import make_conninfo
    from fastapi.testclient import TestClient
    from services.api import billing, config, crypto, db
    assert config.ROOT == Path(__file__).resolve().parents[3]
    schema = 'qa_registered_json_' + uuid4().hex
    with psycopg.connect(base, autocommit=True) as conn:
        assert conn.execute('SELECT system_identifier::text FROM pg_control_system()').fetchone()[0] == custody['system_identifier']
        conn.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(schema)))
    monkeypatch.setattr(config, 'DATABASE_URL', make_conninfo(base, options='-csearch_path=' + schema))
    monkeypatch.setattr(config, 'DATA_ROOT', case / 'data')
    monkeypatch.setattr(config, 'PROFILE', 'cpu-dev')
    engine = request.param
    sg = engine == 'sglang'
    h = SimpleNamespace(
        engine=engine, cfg=configuration(engine), mode='valid', output=None,
        override=None, before_tokenize=None, transform=None,
        started=threading.Event(), release=threading.Event(), threads=[],
        calls={key: [] for key in ('configuration', 'credentials', 'health',
                                   'tokenizer', 'engine', 'closed', 'forbidden')},
        runtime_profile='research' if sg else 'interactive',
        capability='text-qwen38-27b' if sg else 'text-qwen35-9b',
        queue='research' if sg else 'interactive', db=db, config=config,
        schema=schema, folder=case, registry=registry, definitions=identities(),
    )
    h.release.set()
    secret = 'independent-registered-private-transport-' + uuid4().hex
    flags = {
        'TULSHE_TEXT_ENABLED': '0' if sg else '1',
        'TULSHE_SGLANG_TEXT_ENABLED': '1' if sg else '0',
        'TULSHE_FIXED_JSON_FIXTURE_ENABLED': '0',
        'TULSHE_GPU_PROFILE': 'two-a100', 'TULSHE_SAFETY_MODE': 'development',
        'TULSHE_WRITER_FENCE_REQUIRED': '0', 'TULSHE_DECODE_MODE': 'disabled',
        'TULSHE_TEXT_ATTEMPT_DB': str(case / 'attempts.sqlite'),
        'CUDA_VISIBLE_DEVICES': '', 'NVIDIA_VISIBLE_DEVICES': 'void',
        'TULSHE_TEMPORAL_ADDRESS': '127.0.0.1:1',
    }
    for feature in ('IMAGE', 'MEDIA', 'RESEARCH', 'RESEARCH_MODEL', 'RESEARCH_WEB',
                    'PROVIDER', 'PRETRAINED', 'PRIVATE_ADAPTER_FIXTURE'):
        flags['TULSHE_' + feature + '_ENABLED'] = '0'
    for key, value in flags.items():
        monkeypatch.setenv(key, value)
    clients = []
    try:
        crypto.create_keyring(case / 'keys.json')
        db.migrate()
        with db.transaction() as conn:
            for user, workspace in (('registered_owner', 'registered_alpha'),
                                    ('registered_foreign', 'registered_beta')):
                conn.execute("INSERT INTO users(id,email,name,allowance_issued) VALUES(%s,%s,'Independent registered JSON fixture',true)", (user, user + '@example.test'))
                conn.execute("INSERT INTO workspaces(id,name,plan) VALUES(%s,'Independent registered JSON fixture','creator')", (workspace,))
                conn.execute("INSERT INTO memberships(workspace_id,user_id,role) VALUES(%s,%s,'owner')", (workspace, user))
                billing.grant(conn, workspace, 'allowance', 2000, 'registered-independent-' + workspace)
        from services.api.main import app
        h.client = TestClient(app)
        clients.append(h.client)
        login = h.client.post('/v1/auth/dev-session', json={'user_id': 'registered_owner'})
        assert login.status_code == 200
        h.client.headers.update({'Authorization': 'Bearer ' + login.json()['token'],
                                 'X-Workspace-ID': 'registered_alpha'})
        h.project = h.client.post('/v1/projects', json={'name': 'Independent registered JSON'}).json()['id']
        from services.workers import text_registry
        with text_registry._LOCK:
            text_registry._CACHE.update(at=0.0, value={}, stamp=None)

        def configured(profile='interactive'):
            h.calls['configuration'].append(profile)
            assert profile == h.runtime_profile
            return deepcopy(h.cfg)

        def credential(profile='interactive'):
            h.calls['credentials'].append(profile)
            assert profile == h.runtime_profile
            return secret

        monkeypatch.setattr(text_registry, 'configuration', configured)
        monkeypatch.setattr(text_registry, 'token', credential)
        original_client, original_async = httpx.Client, httpx.AsyncClient

        def allowed(req):
            if req.url.host != '127.0.0.1' or req.url.port != 18461:
                h.calls['forbidden'].append(str(req.url))
                raise AssertionError('Unexpected engine, retrieval, provider or network call')
            assert req.headers.get('authorization') == 'Bearer ' + secret

        def sync(req):
            allowed(req)
            if req.url.path in {'/health', '/v1/models'}:
                h.calls['health'].append(req.url.path)
                return httpx.Response(200, json={'data': [{'id': h.cfg['model_id']}]})
            assert req.url.path == '/tokenize/fixed-json'
            value = json.loads(req.content)
            h.calls['tokenizer'].append(value)
            body = value['request']
            ident = preset_for(body)
            assert value['output_profile'] == native_profile(h.cfg, ident)
            assert body['response_format'] == response_format(ident)
            assert body['messages'] == messages(ident, body['messages'][1]['content'])
            assert body['chat_template_kwargs'] == {'enable_thinking': False}
            ids = token_ids(body, h.override)
            result = {'tokens': ids, 'count': len(ids),
                      'max_model_len': h.cfg['context_window'],
                      'request_sha256': digest(body),
                      'output_profile': deepcopy(value['output_profile'])}
            if h.before_tokenize:
                h.before_tokenize()
            if h.transform:
                h.transform(result)
            return httpx.Response(200, json=result)

        class Stream(httpx.AsyncByteStream):
            def __init__(self, body):
                self.body, self.mode, self.text, self.override = body, h.mode, h.output, h.override

            async def __aiter__(self):
                try:
                    parts = frames(self.body, mode=self.mode, text=self.text, override=self.override)
                    yield parts[0]
                    h.started.set()
                    while not h.release.is_set():
                        await asyncio.sleep(.01)
                    for part in parts[1:]:
                        yield part
                finally:
                    h.calls['closed'].append(True)

        def async_handler(req):
            allowed(req)
            assert req.url.path == '/v1/chat/completions'
            body = json.loads(req.content)
            assert body['model'] == h.cfg['model_id']
            h.calls['engine'].append(body)
            return httpx.Response(200, stream=Stream(body),
                                  headers={'content-type': 'text/event-stream'})

        def client(*args, **kwargs):
            assert kwargs.pop('transport', None) is None
            return original_client(*args, **kwargs, transport=httpx.MockTransport(sync))

        monkeypatch.setattr(httpx, 'Client', client)
        monkeypatch.setattr(httpx, 'AsyncClient', lambda *args, **kwargs: original_async(*args, **kwargs, transport=httpx.MockTransport(async_handler)))
        yield h
    finally:
        h.release.set()
        for thread in h.threads:
            thread.join(timeout=12)
            assert not thread.is_alive()
        for client in clients:
            client.close()
        with psycopg.connect(base, autocommit=True) as conn:
            conn.execute(sql.SQL('DROP SCHEMA {} CASCADE').format(sql.Identifier(schema)))
