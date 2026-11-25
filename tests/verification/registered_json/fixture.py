"""Released real loopback API/worker/HTTP fixture; no native model exists here."""
from __future__ import annotations

import argparse
import asyncio
from copy import deepcopy
import hmac
import json
import os
from pathlib import Path
import subprocess
import time

from fastapi import Request

from .fixtures import (configuration, digest, frames, identities, messages,
                       native_profile, packed, preset_for, registry_document,
                       response_format, token_ids)
from .support import child_custody, private_file, released, run_folder, write_json


def record(folder, kind, **values):
    path = Path(folder) / 'calls.jsonl'
    descriptor = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
    with os.fdopen(descriptor, 'w') as stream:
        stream.write(json.dumps({'kind': kind, **values}, ensure_ascii=False) + '\n')


def control(folder):
    return json.loads((Path(folder) / 'control.json').read_text())


def install_runtime(folder):
    """Inject private transport authority in this disposable child only."""
    from services.workers import text_registry
    folder = Path(folder)
    port = int(os.environ['TULSHE_REGISTERED_JSON_TRANSPORT_PORT'])
    secret = private_file(folder / 'transport.key').read_text().strip()
    cfg = configuration(port=port)
    text_registry.configuration = lambda profile='interactive': deepcopy(cfg) if profile == 'interactive' else {}
    text_registry.token = lambda profile='interactive': secret if profile == 'interactive' else ''
    return port


def guards(folder, port):
    import httpx
    allowed = {'/health', '/v1/models', '/tokenize/fixed-json', '/v1/chat/completions'}
    original_sync, original_async = httpx.Client.send, httpx.AsyncClient.send

    def checked(request):
        if (request.url.scheme != 'http' or request.url.host != '127.0.0.1'
                or request.url.port != port or request.url.path not in allowed):
            record(folder, 'forbidden_http')
            raise AssertionError('Only the owned private synthetic transport may receive app HTTP')

    def sync(self, request, *args, **kwargs):
        checked(request)
        return original_sync(self, request, *args, **kwargs)

    async def asynchronous(self, request, *args, **kwargs):
        checked(request)
        return await original_async(self, request, *args, **kwargs)

    def forbidden(*args, **kwargs):
        record(folder, 'forbidden_command')
        raise AssertionError('This registered JSON fixture cannot execute commands or models')

    httpx.Client.send, httpx.AsyncClient.send = sync, asynchronous
    subprocess.run = subprocess.Popen = forbidden


def transport(folder, port):
    released()
    folder = run_folder(folder)
    from fastapi import FastAPI, HTTPException
    from fastapi.responses import StreamingResponse
    import uvicorn
    app = FastAPI()
    secret = private_file(folder / 'transport.key').read_text().strip()
    cfg = configuration(port=port)

    def authorized(request):
        if not hmac.compare_digest(request.headers.get('authorization', ''), 'Bearer ' + secret):
            raise HTTPException(401)

    @app.get('/health')
    @app.get('/v1/models')
    def health(request: Request):
        authorized(request)
        return {'data': [{'id': cfg['model_id']}]}

    @app.post('/tokenize/fixed-json')
    async def tokenize(request: Request):
        authorized(request)
        raw = await request.body()
        if len(raw) > 131072:
            raise HTTPException(413)
        value = json.loads(raw)
        body = value['request']
        ident = preset_for(body)
        assert value['output_profile'] == native_profile(cfg, ident)
        assert body['response_format'] == response_format(ident)
        assert body['messages'] == messages(ident, body['messages'][1]['content'])
        assert body['chat_template_kwargs'] == {'enable_thinking': False}
        ids = token_ids(body)
        record(folder, 'tokenize', preset_id=ident, request_sha256=digest(body), units=len(ids))
        return {'tokens': ids, 'count': len(ids), 'max_model_len': cfg['context_window'],
                'request_sha256': digest(body), 'output_profile': value['output_profile']}

    @app.post('/v1/chat/completions')
    async def complete(request: Request):
        authorized(request)
        raw = await request.body()
        if len(raw) > 131072:
            raise HTTPException(413)
        body = json.loads(raw)
        ident = preset_for(body)
        assert body['model'] == cfg['model_id']
        assert body['messages'] == messages(ident, body['messages'][1]['content'])
        assert body['response_format'] == response_format(ident)
        state = control(folder)
        record(folder, 'engine', preset_id=ident, request_sha256=digest(body))

        async def output():
            try:
                parts = frames(body, mode=state['mode'])
                yield parts[0]
                deadline = time.monotonic() + 45
                while not control(folder)['release']:
                    if await request.is_disconnected():
                        return
                    if time.monotonic() >= deadline:
                        raise TimeoutError('The bounded synthetic stream was not released')
                    await asyncio.sleep(.02)
                for part in parts[1:]:
                    yield part
            finally:
                record(folder, 'closed', preset_id=ident)

        return StreamingResponse(output(), media_type='text/event-stream')

    uvicorn.run(app, host='127.0.0.1', port=port, lifespan='off', access_log=False)


def api(folder, port):
    folder = Path(folder)
    child_custody(folder)
    from fastapi import HTTPException
    import uvicorn
    from services.api import crypto, db
    from services.api.seed import seed
    from .support import disposable_dsn
    _, receipt = disposable_dsn()
    with db.transaction() as conn:
        assert conn.execute('SELECT system_identifier::text FROM pg_control_system()').fetchone()['system_identifier'] == receipt['system_identifier']
    crypto.create_keyring(folder / 'keys.json')
    seed()
    from services.api.main import app
    private_port = install_runtime(folder)
    fixture = {'api': f'http://127.0.0.1:{port}', 'web': os.environ['TULSHE_WEB_ORIGIN'],
               'definitions': identities(), 'control_key': private_file(folder / 'control.key').read_text().strip(),
               'checks_file': str(folder / 'checks.json'),
               'browser_receipt': str(folder / 'registered-json-browser.json'),
               'batch_availability_receipt': str(folder / 'batch-availability-browser.json'),
               'admission_retention_receipt': str(folder / 'admission-retention-browser.json')}
    write_json(folder / 'fixture.json', fixture)

    def authorized(request):
        if not hmac.compare_digest(request.headers.get('x-registered-fixture-key', ''), fixture['control_key']):
            raise HTTPException(401)

    @app.get('/_fixture/evidence')
    def evidence(request: Request):
        authorized(request)
        with db.transaction() as conn:
            jobs = conn.execute('SELECT id,project_id,state,charged_credits,released_credits,result,output_text,payload FROM jobs ORDER BY created_at,id').fetchall()
            held = conn.execute('SELECT COALESCE(sum(held),0) n FROM credit_lots').fetchone()['n']
            counters = conn.execute("SELECT e.type,count(*) n FROM job_events e JOIN jobs j ON j.id=e.job_id WHERE j.payload->'parameters' ? 'output_preset' GROUP BY e.type").fetchall()
            settlements = conn.execute("SELECT count(*) n FROM journals WHERE operation_id LIKE 'settle:%'").fetchone()['n']
            attempts = conn.execute('SELECT count(*) n FROM inference_attempts').fetchone()['n']
            quotes = conn.execute('SELECT count(*) n FROM quotes').fetchone()['n']
            retention = conn.execute("SELECT retention_days FROM workspaces WHERE id='workspace_alpha'").fetchone()['retention_days']
            effects = {table: conn.execute('SELECT count(*) n FROM ' + table).fetchone()['n']
                       for table in ('outbox', 'job_capacity', 'reservations', 'journals', 'postings')}
        for job in jobs:
            payload = job.pop('payload')
            job['preset_id'] = payload['parameters'].get('output_preset', 'plain')
            for key in ('capability_id', 'model_id', 'route', 'environment_profile', 'retention_days'):
                job[key] = payload[key]
        path = folder / 'calls.jsonl'
        calls = [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []
        return {'jobs': jobs, 'held_credits': held, 'attempts': attempts, 'settlements': settlements,
                'quote_count': quotes, 'workspace_retention_days': retention,
                'admission_effects': effects,
                'total_charge': sum(row['charged_credits'] for row in jobs),
                'total_released': sum(row['released_credits'] for row in jobs),
                'events': {row['type']: row['n'] for row in counters},
                'calls': calls, 'native_model_starts': 0, 'gpu_calls': 0,
                'scope': 'Real HTTP fixture completions and synthetic tokenizer units; no model inference'}

    @app.post('/_fixture/control')
    async def command(request: Request):
        authorized(request)
        value = await request.json()
        if (not isinstance(value, dict) or set(value) != {'mode', 'release', 'withdraw'}
                or value['mode'] not in {'valid', 'invalid', 'truncated'}
                or type(value['release']) is not bool or not isinstance(value['withdraw'], list)
                or any(ident not in identities() for ident in value['withdraw'])):
            raise HTTPException(422)
        kept = [entry for entry, ident in zip(registry_document()['formats'], identities())
                if ident not in value['withdraw']]
        write_json(folder / 'formats.json', {'version': 1, 'formats': kept})
        write_json(folder / 'control.json', {'mode': value['mode'], 'release': value['release']})
        return {'updated': True}

    guards(folder, private_port)
    uvicorn.run(app, host='127.0.0.1', port=port, lifespan='off', access_log=False)


def worker(folder):
    folder = Path(folder)
    child_custody(folder)
    from services.api import worker as application
    port = install_runtime(folder)
    guards(folder, port)
    while True:
        if not application.run_once('interactive'):
            time.sleep(.1)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['api', 'worker', 'transport'])
    parser.add_argument('--folder', type=Path, required=True)
    parser.add_argument('--port', type=int)
    args = parser.parse_args()
    if args.action == 'api': api(args.folder, args.port)
    elif args.action == 'transport': transport(args.folder, args.port)
    else: worker(args.folder)
