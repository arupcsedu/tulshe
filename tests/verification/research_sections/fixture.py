"""Released ordinary frozen research and document export fixture, no inference."""
from __future__ import annotations

import argparse
from copy import deepcopy
import hmac
import json
import os
from pathlib import Path
import subprocess
import time

from fastapi import Request

from .fixtures import CORPUS, TITLES, VERSION
from .support import child_custody, disposable_dsn, private_file, write_json


def record(folder, kind):
    descriptor = os.open(Path(folder) / 'calls.jsonl', os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    with os.fdopen(descriptor, 'w') as stream:
        stream.write(json.dumps({'kind': kind}) + '\n')


def guard(folder):
    import httpx
    def http(*args, **kwargs):
        record(folder, 'forbidden_http')
        raise AssertionError('Frozen research and document exports cannot send outbound HTTP')
    def command(*args, **kwargs):
        record(folder, 'forbidden_command')
        raise AssertionError('Frozen research and document exports cannot execute external commands')
    def native(*args, **kwargs):
        record(folder, 'forbidden_native')
        raise AssertionError('The frozen corpus workflow has no native inference')
    httpx.Client.send = httpx.AsyncClient.send = http
    subprocess.run = subprocess.Popen = command
    from services.workers import text_client
    from services.workers.retrieval import client as retrieval
    text_client.generate_text = text_client.preflight_fixed_json = native
    retrieval.embed = retrieval.rerank = native
    from services.api import provider_bridge
    provider_bridge.run_provider = provider_bridge.run_live_provider = native


def api(folder, port):
    folder = Path(folder)
    child_custody(folder)
    from fastapi import HTTPException
    import uvicorn
    from services.api import crypto, db
    _, receipt = disposable_dsn()
    with db.transaction() as conn:
        assert conn.execute('SELECT system_identifier::text FROM pg_control_system()').fetchone()['system_identifier'] == receipt['system_identifier']
    crypto.create_keyring(folder / 'keys.json')
    from services.api.seed import seed
    seed()
    from services.api.main import app
    key = private_file(folder / 'control.key').read_text().strip()
    write_json(folder / 'fixture.json', {
        'api': f'http://127.0.0.1:{port}', 'web': os.environ['TULSHE_WEB_ORIGIN'],
        'control_key': key, 'downloads': str(folder / 'downloads'),
        'checks_file': str(folder / 'checks.json'), 'browser_receipt': str(folder / 'browser-receipt.json'),
        'layout_version': VERSION, 'titles': TITLES, 'corpus': CORPUS,
    })

    def authorized(request):
        if not hmac.compare_digest(request.headers.get('x-research-fixture-key', ''), key):
            raise HTTPException(401)

    @app.get('/_fixture/evidence')
    def evidence(request: Request):
        authorized(request)
        with db.transaction() as conn:
            rows = conn.execute('SELECT id,project_id,state,charged_credits,released_credits,result,output_text,payload FROM jobs ORDER BY created_at,id').fetchall()
            held = conn.execute('SELECT COALESCE(sum(held),0) n FROM credit_lots').fetchone()['n']
            settlements = conn.execute("SELECT count(*) n FROM journals WHERE operation_id LIKE 'settle:%'").fetchone()['n']
            model_stages = conn.execute('SELECT count(*) n FROM research_stages').fetchone()['n']
            inference = conn.execute('SELECT count(*) n FROM inference_attempts').fetchone()['n']
            events = conn.execute('SELECT type,count(*) n FROM job_events GROUP BY type').fetchall()
        for row in rows:
            payload = row.pop('payload')
            row['mode'] = payload['mode']
            row['capability_id'] = payload['capability_id']
            row['source_report_job_id'] = payload['input'].get('report_job_id')
        path = folder / 'calls.jsonl'
        calls = [json.loads(line)['kind'] for line in path.read_text().splitlines()] if path.exists() else []
        return {'jobs': rows, 'held_credits': held, 'settlements': settlements,
                'total_charge': sum(row['charged_credits'] for row in rows),
                'total_released': sum(row['released_credits'] for row in rows),
                'model_stages': model_stages, 'inference_attempts': inference,
                'events': {row['type']: row['n'] for row in events},
                'calls': {kind: calls.count(kind) for kind in sorted(set(calls))},
                'native_model_starts': 0, 'gpu_calls': 0,
                'scope': 'Actual frozen original synthetic evidence workflow and document exports; no model transport'}

    @app.post('/_fixture/control')
    async def command(request: Request):
        authorized(request)
        value = await request.json()
        if not isinstance(value, dict) or set(value) != {'release'} or type(value['release']) is not bool:
            raise HTTPException(422)
        write_json(folder / 'control.json', value)
        return {'updated': True}

    guard(folder)
    uvicorn.run(app, host='127.0.0.1', port=port, lifespan='off', access_log=False)


def worker(folder):
    folder = Path(folder)
    child_custody(folder)
    from services.research import engine
    original = engine.run_research
    def research(*args, **kwargs):
        record(folder, 'research_start')
        try:
            deadline = time.monotonic() + 30
            while not json.loads((folder / 'control.json').read_text())['release']:
                if kwargs.get('cancelled', lambda: False)():
                    break
                if time.monotonic() >= deadline:
                    raise TimeoutError('The bounded frozen-research fixture was not released')
                time.sleep(.02)
            # Actual production workflow creates and verifies the new layout.
            # This is only a frozen independently authored corpus injection.
            return original(*args, **kwargs, corpus=deepcopy(CORPUS))
        finally:
            record(folder, 'research_closed')
    engine.run_research = research
    from services.api import worker as application
    guard(folder)
    while True:
        consumed = False
        for queue in ('research', 'encoding'):
            consumed = application.run_once(queue) or consumed
        if not consumed:
            time.sleep(.1)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['api', 'worker'])
    parser.add_argument('--folder', type=Path, required=True)
    parser.add_argument('--port', type=int)
    args = parser.parse_args()
    if args.action == 'api': api(args.folder, args.port)
    else: worker(args.folder)
