"""Released actual encrypted upload API; no substituted model or research output."""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import argparse
from pathlib import Path
import subprocess
import time

from fastapi import Request

from .decoder import install_observer
from .fixtures import manifest
from .support import child_custody, disposable_dsn, private_file, write_json


def record(folder, kind):
    descriptor = os.open(Path(folder) / 'calls.jsonl', os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    with os.fdopen(descriptor, 'w') as stream:
        stream.write(json.dumps({'kind': kind}) + '\n')


def api(folder, port):
    folder = Path(folder)
    child_custody(folder)
    scratch = Path(os.environ['TULSHE_PLAINTEXT_TMPDIR'])
    from services.api import assets, crypto, db
    _, pg = disposable_dsn()
    with db.transaction() as conn:
        assert conn.execute('SELECT system_identifier::text FROM pg_control_system()').fetchone()['system_identifier'] == pg['system_identifier']
    from services.asset_processing.client import configuration
    decoder = configuration()
    crypto.create_keyring(folder / 'keys.json')
    from services.api.seed import seed
    seed()
    from services.api.main import app
    from fastapi import HTTPException
    key = private_file(folder / 'control.key').read_text().strip()
    originals = manifest()
    write_json(folder / 'fixture.json', {
        'api': f'http://127.0.0.1:{port}', 'web': os.environ['TULSHE_WEB_ORIGIN'],
        'control_key': key, 'originals': originals,
        'originals_folder': str(scratch / 'originals'),
        'downloads': str(scratch / 'downloads'), 'scratch': str(scratch),
        'checks_file': str(folder / 'checks.json'),
        'browser_receipt': str(folder / 'browser-receipt.json'),
        'upload_retention_receipt': str(folder / 'upload-retention-browser.json'),
    })
    decoders, denied = install_observer(folder, scratch, decoder['image_id'], maximum=16)
    unexpected_http = []
    import httpx
    def forbidden_http(*args, **kwargs):
        unexpected_http.append('outbound_http')
        raise AssertionError('Workspace text never leaves the owned local application')
    httpx.Client.send = httpx.AsyncClient.send = forbidden_http

    def authorized(request):
        if not hmac.compare_digest(request.headers.get('x-workspace-documents-key', ''), key):
            raise HTTPException(401)

    def financial_digest(conn):
        rows = {}
        for table in ('journals', 'postings', 'credit_lots'):
            rows[table] = conn.execute('SELECT * FROM ' + table + ' ORDER BY id').fetchall()
        encoded = json.dumps(rows, sort_keys=True, separators=(',', ':'), default=str).encode()
        return hashlib.sha256(encoded).hexdigest()

    @app.get('/_fixture/evidence')
    def evidence(request: Request):
        authorized(request)
        with db.transaction() as conn:
            jobs = conn.execute('SELECT id,project_id,state,charged_credits,released_credits,result,output_text,payload FROM jobs ORDER BY created_at,id').fetchall()
            stored = conn.execute('SELECT * FROM assets ORDER BY id').fetchall()
            held = conn.execute('SELECT COALESCE(sum(held),0) n FROM credit_lots').fetchone()['n']
            settlements = conn.execute("SELECT count(*) n FROM journals WHERE operation_id LIKE 'settle:%'").fetchone()['n']
            model_stages = conn.execute('SELECT count(*) n FROM research_stages').fetchone()['n']
            attempts = conn.execute('SELECT count(*) n FROM inference_attempts').fetchone()['n']
            quote_count = conn.execute('SELECT count(*) n FROM quotes').fetchone()['n']
            export_quotes = conn.execute("SELECT id,payload->>'capability_id' capability_id,payload->>'export_source_expires_at' export_source_expires_at FROM quotes WHERE payload->>'route'='editor-export' ORDER BY created_at,id").fetchall()
            workspace_retention_days = conn.execute("SELECT retention_days FROM workspaces WHERE id='workspace_alpha'").fetchone()['retention_days']
            ledger = financial_digest(conn)
            audit_rows = conn.execute('SELECT * FROM audit ORDER BY id').fetchall()
            audit_hashes = {row['id']: hashlib.sha256(json.dumps(row, sort_keys=True,
                separators=(',', ':'), default=str).encode()).hexdigest() for row in audit_rows}
        for row in jobs:
            payload = row.pop('payload')
            row.update(mode=payload['mode'], capability_id=payload['capability_id'],
                       document_sources=payload.get('document_sources'),
                       document_source_expires_at=payload.get('document_source_expires_at'))
        checked = []
        expected = {row['filename']: row for row in originals.values()}
        for row in stored:
            item = {name: row[name] for name in ('id', 'project_id', 'workspace_id', 'filename', 'size_bytes')}
            item.update(state=row['status'], sha256=row['checksum'], expires_at=row['expires_at'])
            if row['status'] == 'ready':
                if row['filename'] in expected:
                    wanted = expected[row['filename']]
                    assert row['checksum'] == wanted['sha256'] and row['size_bytes'] == wanted['size_bytes']
                encryption = row['metadata']['encryption']
                path = assets.path_for(row)
                with path.open('rb') as stream:
                    assert stream.read(len(crypto.MAGIC)) == crypto.MAGIC
                cipher = hashlib.sha256(path.read_bytes()).hexdigest()
                assert cipher == encryption['ciphertext_sha256'] != row['checksum']
                assert encryption['plaintext_sha256'] == row['checksum']
                assert encryption['plaintext_size'] == row['size_bytes']
                quarantine = row['metadata'].get('quarantine_key')
                if quarantine and quarantine != row['object_key']:
                    assert not assets.path_for({**row, 'object_key': quarantine}).exists()
                item.update(encrypted_at_rest=True, ciphertext_sha256=cipher,
                            ciphertext_size=path.stat().st_size,
                            original_plaintext_object_removed=True)
            checked.append(item)
        call_path = folder / 'calls.jsonl'
        calls = [json.loads(line)['kind'] for line in call_path.read_text().splitlines()] if call_path.exists() else []
        return {'jobs': jobs, 'assets': checked, 'held_credits': held,
                'settlements': settlements, 'financial_digest': ledger,
                'audit_hashes': audit_hashes,
                'total_charge': sum(row['charged_credits'] for row in jobs),
                'total_released': sum(row['released_credits'] for row in jobs),
                'model_stages': model_stages, 'inference_attempts': attempts,
                'workspace_retention_days': workspace_retention_days,
                'quote_count': quote_count,
                'export_quotes': export_quotes,
                'calls': {kind: calls.count(kind) for kind in sorted(set(calls))},
                'decoder_calls': list(decoders), 'unexpected_commands': list(denied),
                'unexpected_http': list(unexpected_http),
                'plaintext_transients': sorted(path.name for pattern in (
                    'artifact-*', 'workspace-document-*', 'account-export-*', 'project-copy-*')
                    for path in scratch.glob(pattern)),
                'decoder_staging': sorted(path.name for path in (scratch / 'decode').glob('cell-*')),
                'native_model_starts': 0, 'gpu_calls': 0,
                'safety_qualified': False, 'scope': 'Original test-authored encrypted TXT uploads; real offline decoder and local evidence pipeline only'}

    @app.post('/_fixture/control')
    async def command(request: Request):
        authorized(request)
        body = await request.json()
        if not isinstance(body, dict) or set(body) != {'release'} or type(body['release']) is not bool:
            raise HTTPException(422)
        write_json(folder / 'control.json', body)
        return {'updated': True}

    @app.post('/_fixture/workspace-retention')
    async def workspace_retention(request: Request):
        authorized(request)
        body = await request.json()
        if (not isinstance(body, dict) or set(body) != {'retention_days'}
                or body['retention_days'] is not None and type(body['retention_days']) is not int
                or body['retention_days'] not in (None, 1)):
            raise HTTPException(422)
        with db.transaction() as conn:
            row = conn.execute("UPDATE workspaces SET retention_days=%s WHERE id='workspace_alpha' RETURNING id", (body['retention_days'],)).fetchone()
            if not row:
                raise HTTPException(404)
        return {'updated_exact_owned_workspace': True, 'retention_days': body['retention_days']}

    @app.post('/_fixture/expire-source')
    async def expire(request: Request):
        authorized(request)
        body = await request.json()
        if not isinstance(body, dict) or set(body) != {'asset_id'} or not isinstance(body['asset_id'], str):
            raise HTTPException(422)
        with db.transaction() as conn:
            row = conn.execute("SELECT id FROM assets WHERE id=%s AND workspace_id='workspace_alpha' AND mime_type='text/plain' FOR UPDATE", (body['asset_id'],)).fetchone()
            if not row:
                raise HTTPException(404)
            conn.execute("UPDATE assets SET expires_at=clock_timestamp()-interval '1 second' WHERE id=%s", (body['asset_id'],))
        return {'expired_exact_owned_source': True}

    import uvicorn
    uvicorn.run(app, host='127.0.0.1', port=port, lifespan='off', access_log=False)


def worker(folder):
    folder = Path(folder)
    child_custody(folder)
    from services.research import documents
    original = documents.run_document_research
    def observed(*args, **kwargs):
        record(folder, 'document_start')
        try:
            report = original(*args, **kwargs)
            record(folder, 'document_captured')
            deadline = time.monotonic() + 30
            while not json.loads((folder / 'control.json').read_text())['release']:
                if kwargs.get('cancelled', lambda: False)():
                    break
                if time.monotonic() >= deadline:
                    raise TimeoutError('The bounded captured-document fixture was not released')
                time.sleep(.02)
            # The exact real report is returned unchanged; timing alone is
            # controlled to exercise cancellation and source withdrawal.
            return report
        finally:
            record(folder, 'document_closed')
    documents.run_document_research = observed
    import httpx
    def forbidden(*args, **kwargs):
        record(folder, 'forbidden_operation')
        raise AssertionError('Local document research and export cannot invoke HTTP, commands or models')
    httpx.Client.send = httpx.AsyncClient.send = forbidden
    subprocess.Popen = subprocess.run = forbidden
    from services.workers import text_client
    from services.workers.retrieval import client as retrieval
    text_client.generate_text = text_client.preflight_fixed_json = forbidden
    retrieval.embed = retrieval.rerank = forbidden
    from services.api import provider_bridge, worker as application
    provider_bridge.run_provider = provider_bridge.run_live_provider = forbidden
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
