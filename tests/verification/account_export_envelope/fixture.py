"""Actual account/upload/export API with observations, never replacement results."""
from __future__ import annotations

import hmac
import json
import os
from pathlib import Path
import re
import subprocess
import threading
import time

from fastapi import HTTPException, Request

from .support import (ROOT, SIZE, file_hash, inspect_archive, original, released,
                      utc, write_json)


def api(folder, port):
    released()
    folder = Path(folder).resolve()
    from psycopg.conninfo import conninfo_to_dict
    from services.api import config, crypto, db
    schema = os.environ['TULSHE_ACCOUNT_EXPORT_SCHEMA']
    if (not re.fullmatch(r'qa_account_export_[0-9a-f]{24}', schema)
            or conninfo_to_dict(config.DATABASE_URL).get('options') != '-csearch_path=' + schema
            or config.ROOT != ROOT or config.DATA_ROOT != folder / 'data'):
        raise RuntimeError('The account fixture does not own its source/data/schema')
    scratch = Path(os.environ['TULSHE_PLAINTEXT_TMPDIR']).resolve()
    if (scratch != Path('/dev/shm') / ('qa-account-export-' + schema.removeprefix('qa_account_export_'))
            or scratch.stat().st_mode & 0o077):
        raise RuntimeError('The account fixture requires its exact private scratch directory')
    if (os.environ.get('TULSHE_DECODE_MODE') != 'host'
            or os.environ.get('TULSHE_OBJECT_ENCRYPTION') != '1'
            or os.environ.get('TULSHE_SAFETY_MODE') != 'development'):
        raise RuntimeError('Real pinned text validation/encryption and labeled development safety are required')
    from services.asset_processing.client import configuration
    decoder = configuration()
    crypto.create_keyring(folder / 'keys')
    db.migrate()
    actors = {kind: {'user': 'export_' + kind, 'workspace': 'export_' + kind + '_workspace'}
              for kind in ['owner', 'foreign']}
    with db.transaction() as conn:
        for kind, actor in actors.items():
            conn.execute('INSERT INTO users(id,email,name,allowance_issued) VALUES(%s,%s,%s,true)',
                         (actor['user'], actor['user'] + '@example.test', 'Account export ' + kind))
            conn.execute("INSERT INTO workspaces(id,name,plan) VALUES(%s,%s,'team')",
                         (actor['workspace'], 'Account export ' + kind))
            conn.execute("INSERT INTO memberships(workspace_id,user_id,role) VALUES(%s,%s,'owner')",
                         (actor['workspace'], actor['user']))
    originals = [original(index) for index in range(26)]
    assert len({row['sha256'] for row in originals}) == 26
    expected = {row['filename']: row for row in originals}
    control_key = (folder / 'control.key').read_text().strip()
    fixture = {'api': 'http://127.0.0.1:' + str(port), 'web': os.environ['TULSHE_WEB_ORIGIN'],
               'actors': actors, 'originals': originals, 'scratch': str(scratch),
               'downloads': str(scratch / 'downloads'), 'control_key': control_key,
               'checks_file': str(folder / 'checks.json'),
               'browser_receipt': str(folder / 'browser-receipt.json')}
    write_json(folder / 'fixture.json', fixture)
    write_json(folder / 'original-manifest.json', {'created_before_upload': True, 'originals': originals})
    calls, decoder_calls, rejected = [], [], []
    lock = threading.Lock()

    # Observe the actual decoder Popen. Only its exact pinned no-network command
    # and cleanup of names observed here may cross this subprocess boundary.
    real_popen = subprocess.Popen
    real_run = subprocess.run
    def reject_command(reason):
        with lock:
            rejected.append(reason)
        raise AssertionError('Subprocess escaped exact owned offline decoder custody')
    def observed_popen(command, *args, **kwargs):
        values = list(command) if isinstance(command, (list, tuple)) else []
        if values[:2] == ['docker', 'run']:
            name = values[values.index('--name') + 1] if '--name' in values else ''
            mount = values[values.index('--mount') + 1] if '--mount' in values else ''
            if not all(flag in values for flag in ['--network', '--pull', '--name', '--mount']):
                reject_command('invalid_decoder_command')
            if (not re.fullmatch(r'tulshe-decode-[0-9a-f]{24}', name)
                    or values[-1] != decoder['image_id'] or '--gpus' in values
                    or values[values.index('--network') + 1] != 'none'
                    or values[values.index('--pull') + 1] != 'never'
                    or not mount.startswith('type=bind,src=' + str(scratch / 'decode') + '/cell-')):
                reject_command('invalid_decoder_custody')
            with lock:
                if len(decoder_calls) >= 26:
                    rejected.append('decoder_invocation_overflow')
                    raise AssertionError('The finite account campaign exceeded 26 decoder invocations')
                row = {'name': name, 'image_id': decoder['image_id'], 'network': 'none',
                       'gpu': False, 'mount': mount, 'started_at': utc()}
                decoder_calls.append(row)
                write_json(folder / 'decoder-custody.json', decoder_calls)
            process = real_popen(command, *args, **kwargs)
            row['host_pid'] = process.pid
            write_json(folder / 'decoder-custody.json', decoder_calls)
            return process
        if values[:2] in [['docker', 'kill'], ['docker', 'rm']]:
            with lock:
                known = {row['name'] for row in decoder_calls}
            if values[-1] in known:
                return real_popen(command, *args, **kwargs)
        reject_command('unrelated_subprocess')

    subprocess.Popen = observed_popen
    # subprocess.run delegates to the observed Popen; no subprocess API bypass.
    subprocess.run = real_run
    import httpx
    def forbidden_http(*args, **kwargs):
        with lock:
            rejected.append('outbound_http')
        raise AssertionError('The no-worker account API must not call a model/provider/service')
    httpx.Client.send = forbidden_http
    httpx.AsyncClient.send = forbidden_http

    from services.api.main import app

    def control(request):
        if not hmac.compare_digest(request.headers.get('X-Export-Fixture-Key', ''), control_key):
            raise HTTPException(status_code=403, detail='Owned export fixture control required')

    def rows():
        with db.transaction() as conn:
            return conn.execute('SELECT * FROM assets ORDER BY id').fetchall()

    def verified_rows(*, require_ready=False):
        result = []
        from services.api.assets import path_for
        for row in rows():
            wanted = expected[row['filename']]
            if row['status'] != 'ready' and not require_ready:
                result.append({'id': row['id'], 'project_id': row['project_id'],
                               'filename': row['filename'], 'state': row['status'],
                               'size_bytes': row['size_bytes'], 'sha256': row['checksum'],
                               'rejection_reason': row['metadata'].get('rejection_reason')})
                continue
            assert row['status'] == 'ready' and row['size_bytes'] == SIZE
            assert row['checksum'] == wanted['sha256']
            metadata = row['metadata']
            assert metadata['full_decode'] is True
            assert metadata['_sandbox']['image_id'] == decoder['image_id']
            assert metadata['_sandbox']['network'] == 'none'
            assert metadata['safety']['policy_version'] == 'development-bypass-v1'
            assert metadata['safety']['qualified'] is False
            encrypted = metadata['encryption']
            path = path_for(row)
            with path.open('rb') as stream:
                assert stream.read(len(crypto.MAGIC)) == crypto.MAGIC
            assert encrypted['plaintext_sha256'] == wanted['sha256']
            assert encrypted['plaintext_size'] == SIZE
            assert path.stat().st_size == encrypted['ciphertext_size'] > SIZE
            cipher_hash = file_hash(path)
            assert cipher_hash == encrypted['ciphertext_sha256'] != wanted['sha256']
            result.append({'id': row['id'], 'project_id': row['project_id'],
                           'state': row['status'],
                           'workspace_id': row['workspace_id'], 'filename': row['filename'],
                           'size_bytes': SIZE, 'sha256': wanted['sha256'],
                           'ciphertext_size': path.stat().st_size, 'ciphertext_sha256': cipher_hash,
                           'encrypted_at_rest': True, 'full_offline_text_decode': True,
                           'safety_mode': 'development-bypass-v1', 'safety_qualified': False})
        return result

    @app.get('/_fixture/evidence')
    def evidence(request: Request):
        control(request)
        verified = verified_rows()
        with db.transaction() as conn:
            counts = {table: conn.execute('SELECT count(*) n FROM ' + table).fetchone()['n']
                      for table in ['jobs', 'quotes', 'reservations', 'journals', 'postings',
                                    'inference_attempts', 'admin_actions', 'purchases']}
            held = conn.execute('SELECT coalesce(sum(held),0) n FROM credit_lots').fetchone()['n']
            parts = conn.execute('SELECT asset_id,part_number,size_bytes,sha256 FROM upload_parts ORDER BY asset_id,part_number').fetchall()
        with lock:
            observed = list(calls)
            decoders = list(decoder_calls)
            denied = list(rejected)
        return {'assets': verified, 'original_bytes': len(verified) * SIZE,
                'counts': counts, 'held_credits': held, 'parts': parts, 'calls': observed,
                'decoder_calls': decoders, 'unexpected_operations': denied,
                'remaining_export_scratch': [p.name for p in scratch.glob('account-export-*')],
                'remaining_decrypted_artifacts': [p.name for p in scratch.glob('artifact-*')],
                'model_starts': 0, 'gpu_calls': 0, 'provider_calls': 0,
                'safety_qualified': False, 'production_qualified': False}

    @app.post('/_fixture/inspect-archive')
    async def inspect(request: Request):
        control(request)
        value = await request.json()
        raw_path = Path(value['path'])
        path = raw_path.resolve()
        downloads = scratch / 'downloads'
        if not path.is_relative_to(downloads) or raw_path.is_symlink() or not path.is_file():
            raise HTTPException(status_code=400, detail='Only owned actual download files are inspectable')
        verified = verified_rows(require_ready=True)
        project = value.get('project_id')
        if project is not None and not any(row['project_id'] == project for row in verified):
            raise HTTPException(status_code=400, detail='Unknown fixture project scope')
        result = inspect_archive(path, expected=verified, project_id=project, user_id=actors['owner']['user'])
        write_json(folder / ('archive-' + (project or 'account') + '.json'), result)
        return result

    class Observed:
        """Observe actual ASGI statuses/bytes/deadlines, including streamed bodies."""
        def __init__(self, wrapped):
            self.wrapped = wrapped

        async def __call__(self, scope, receive, send):
            if scope['type'] != 'http':
                return await self.wrapped(scope, receive, send)
            started = time.monotonic()
            row = {'method': scope['method'], 'path': scope['path'],
                   'received_bytes': 0, 'response_bytes': 0}
            async def read():
                message = await receive()
                if message['type'] == 'http.request':
                    row['received_bytes'] += len(message.get('body', b''))
                return message
            async def write(message):
                if message['type'] == 'http.response.start':
                    row['status'] = message['status']
                    row['header_seconds'] = round(time.monotonic() - started, 6)
                    headers = dict(message.get('headers', []))
                    row['content_type'] = headers.get(b'content-type', b'').decode()
                    row['cache_control'] = headers.get(b'cache-control', b'').decode()
                elif message['type'] == 'http.response.body':
                    row['response_bytes'] += len(message.get('body', b''))
                await send(message)
            try:
                await self.wrapped(scope, read, write)
            finally:
                row['whole_seconds'] = round(time.monotonic() - started, 6)
                with lock:
                    if len(calls) >= 2048:
                        raise AssertionError('The finite export fixture exceeded its HTTP observation bound')
                    calls.append(row)

    import uvicorn
    # Migrations/minimal actors were created above; ordinary app endpoints remain
    # unchanged, while unrelated seed/worker/model startup is absent.
    uvicorn.run(Observed(app), host='127.0.0.1', port=port, lifespan='off', access_log=False)
