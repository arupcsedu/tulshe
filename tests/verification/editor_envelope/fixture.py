"""Real API plus one owned encoding worker; fixture controls never forge outputs."""
from __future__ import annotations

from contextlib import asynccontextmanager
import hmac
import json
import os
from pathlib import Path
import re
import sys
import threading

# Global import is required for FastAPI's deferred nested-route annotations.
from fastapi import HTTPException, Request

from .support import DecoderCustody, ROOT, file_hash, released, write_json


def api(folder, port):
    released()
    folder = Path(folder).resolve()
    from psycopg.conninfo import conninfo_to_dict
    from services.api import billing, config, crypto, db, worker
    schema = os.environ['TULSHE_EDITOR_ENVELOPE_SCHEMA']
    scratch = Path(os.environ['TULSHE_PLAINTEXT_TMPDIR']).resolve()
    if (not re.fullmatch(r'qa_editor_envelope_[0-9a-f]{24}', schema)
            or conninfo_to_dict(config.DATABASE_URL).get('options') != '-csearch_path=' + schema
            or config.ROOT != ROOT or config.DATA_ROOT != folder / 'data'
            or scratch != Path('/dev/shm') / ('qa-editor-envelope-' + schema.removeprefix('qa_editor_envelope_'))
            or scratch.stat().st_mode & 0o077
            or os.environ.get('TULSHE_TEMPORAL_ADDRESS') != '127.0.0.1:1'
            or os.environ.get('TULSHE_OBJECT_ENCRYPTION') != '1'
            or os.environ.get('TULSHE_DECODE_MODE') != 'host'):
        raise RuntimeError('Editor fixture source/data/schema/decoder custody mismatch')
    from services.asset_processing.client import configuration
    decoder = configuration()
    custody = DecoderCustody(folder, scratch, decoder['image_id'])
    custody.install()
    crypto.create_keyring(folder / 'keys')
    db.migrate()
    actor = {'user': 'editor_envelope_owner', 'workspace': 'editor_envelope_workspace'}
    with db.transaction() as conn:
        conn.execute('INSERT INTO users(id,email,name,allowance_issued) VALUES(%s,%s,%s,true)',
                     (actor['user'], 'editor-envelope@example.test', 'Editor envelope owner'))
        conn.execute("INSERT INTO workspaces(id,name,plan) VALUES(%s,%s,'creator')",
                     (actor['workspace'], 'Editor envelope'))
        conn.execute("INSERT INTO memberships(workspace_id,user_id,role) VALUES(%s,%s,'owner')",
                     (actor['workspace'], actor['user']))
        billing.grant(conn, actor['workspace'], 'allowance', 1000, 'editor-envelope-fixture')
    originals = json.loads((folder / 'original-manifest.json').read_text())
    expected = {row['filename']: row for row in [*originals['stills'], originals['master']]}
    control_key = (folder / 'control.key').read_text().strip()
    fixture = {'api': 'http://127.0.0.1:' + str(port), 'web': os.environ['TULSHE_WEB_ORIGIN'],
        'actor': actor, 'originals': originals, 'control_key': control_key,
        'downloads': str(scratch / 'downloads'), 'checks_file': str(folder / 'checks.json'),
        'browser_receipt': str(folder / 'browser-receipt.json')}
    write_json(folder / 'fixture.json', fixture)
    stopped, paused = threading.Event(), threading.Event()
    lock = threading.Lock()
    errors, threads, outbound = [], [], []
    active = False

    import httpx
    def forbidden_http(*args, **kwargs):
        outbound.append('outbound_http')
        raise AssertionError('Editor must not call a model/provider/Temporal HTTP service')
    httpx.Client.send = forbidden_http
    httpx.AsyncClient.send = forbidden_http

    def work():
        nonlocal active
        while not stopped.is_set():
            with lock:
                if paused.is_set():
                    working = False
                else:
                    active = True
                    working = True
            if not working:
                stopped.wait(.05)
                continue
            try:
                busy = worker.run_once('encoding')
            except BaseException as error:
                errors.append(type(error).__name__)
                stopped.set()
                busy = False
            finally:
                with lock:
                    active = False
            if not busy:
                stopped.wait(.05)

    from services.api.main import app
    @asynccontextmanager
    async def lifespan(_app):
        thread = threading.Thread(target=work, name='owned-editor-encoding-worker', daemon=False)
        threads.append(thread)
        thread.start()
        try:
            yield
        finally:
            stopped.set()
            thread.join(timeout=45)
            write_json(folder / 'worker-stop.json', {'stopped': not thread.is_alive(), 'errors': errors})
    app.router.lifespan_context = lifespan

    def control(request):
        if not hmac.compare_digest(request.headers.get('X-Editor-Fixture-Key', ''), control_key):
            raise HTTPException(status_code=403, detail='Owned editor fixture control required')

    @app.post('/_fixture/pause')
    def pause(request: Request):
        control(request)
        with lock:
            if active:
                raise HTTPException(status_code=409, detail='Worker is still executing actual work')
            paused.set()
        return {'paused': True, 'active_operation': False}

    @app.post('/_fixture/resume')
    def resume(request: Request):
        control(request)
        paused.clear()
        return {'paused': False}

    @app.get('/_fixture/evidence')
    def evidence(request: Request):
        control(request)
        from services.api import assets
        with db.transaction() as conn:
            jobs = conn.execute('SELECT id,state,charged_credits,released_credits,max_credits,payload,result,error,cancel_requested FROM jobs ORDER BY created_at,id').fetchall()
            rows = conn.execute('SELECT * FROM assets ORDER BY created_at,id').fetchall()
            counts = {key: conn.execute(query).fetchone()['n'] for key, query in {
                'held_credits': 'SELECT coalesce(sum(held),0) n FROM credit_lots',
                'inference_intents': 'SELECT count(*) n FROM inference_attempts',
                'runtime_purges': 'SELECT count(*) n FROM runtime_purges',
                'settlements': "SELECT count(*) n FROM journals WHERE operation_id LIKE 'settle:%'",
                'result_events': "SELECT count(*) n FROM job_events WHERE type='result'",
                'nonterminal_jobs': "SELECT count(*) n FROM jobs WHERE state NOT IN ('completed','partial','failed','cancelled')",
                'pending_outbox': 'SELECT count(*) n FROM outbox WHERE done=false',
                'unbalanced_journals': 'SELECT count(*) n FROM (SELECT journal_id FROM postings GROUP BY journal_id HAVING sum(credits)<>0) q',
                'admin_actions': 'SELECT count(*) n FROM admin_actions',
            }.items()}
            reservations = conn.execute('SELECT * FROM reservations ORDER BY job_id,lot_id').fetchall()
            outbox = conn.execute('SELECT job_id,done,attempts,task_queue,lease_token FROM outbox ORDER BY job_id').fetchall()
            settlements = conn.execute("SELECT id,job_id,operation_id,kind FROM journals WHERE operation_id LIKE 'settle:%' ORDER BY job_id").fetchall()
        verified = []
        for row in rows:
            wanted = expected.get(row['filename'])
            if wanted and row['status'] == 'ready':
                assert row['checksum'] == wanted['sha256'] and row['size_bytes'] == wanted['size_bytes']
                assert file_hash(wanted['path']) == wanted['sha256']
                with assets.plaintext(row) as path:
                    assert file_hash(path) == wanted['sha256']
                ciphertext = assets.path_for(row)
                with ciphertext.open('rb') as stream:
                    assert stream.read(len(crypto.MAGIC)) == crypto.MAGIC
                assert row['metadata']['_sandbox']['image_id'] == decoder['image_id']
                assert row['metadata']['full_decode'] is True
                verified.append({'asset_id': row['id'], 'filename': row['filename'],
                    'sha256': row['checksum'], 'bytes': row['size_bytes'],
                    'ciphertext_sha256': file_hash(ciphertext), 'encrypted_at_rest': True,
                    'decrypted_original_sha256_exact': True})
        safe_assets = [{'id': row['id'], 'filename': row['filename'], 'status': row['status'],
            'sha256': row['checksum'], 'size_bytes': row['size_bytes'], 'metadata': row['metadata']} for row in rows]
        # Report real production leftovers BEFORE any harness deletion.
        residual = lambda base: [{'relative': str(p.relative_to(base)), 'bytes': p.stat().st_size}
            for p in base.rglob('*') if p.is_file() and not p.is_symlink()] if base.exists() else []
        return {'jobs': [{**row, 'route': row['payload']['route']} for row in jobs],
            'assets': safe_assets, 'verified_originals': verified, **counts,
            'reservations': reservations, 'outbox': outbox, 'settlement_rows': settlements,
            'worker_errors': list(errors),
            'worker_active': active, 'worker_paused': paused.is_set(),
            'decoder_calls': list(custody.calls), 'unexpected_subprocesses': list(custody.denied),
            'outbound_http_attempts': list(outbound),
            'torch_imported': 'torch' in sys.modules,
            'production_attempt_files': residual(config.DATA_ROOT / 'scratch'),
            'production_plaintext_files': [p.name for pattern in ['artifact-*', 'account-export-*']
                                           for p in scratch.glob(pattern)],
            'production_concat_directories': [row['path'] for row in custody.concat_directories
                                              if Path(row['path']).exists()],
            'decoder_staging_files': residual(scratch / 'decode'),
            'safety_qualified': False, 'production_qualified': False}

    @app.post('/_fixture/stop')
    def stop_dispatch(request: Request):
        control(request)
        stopped.set()
        for thread in threads:
            thread.join(timeout=45)
        value = {'stopped': all(not thread.is_alive() for thread in threads), 'errors': errors}
        write_json(folder / 'worker-stop.json', value)
        return value

    import uvicorn
    uvicorn.run(app, host='127.0.0.1', port=port, access_log=False, timeout_graceful_shutdown=45)
