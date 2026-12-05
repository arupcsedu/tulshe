"""Pair-only private image protocol; one durable original native invocation."""
from __future__ import annotations

import argparse
import asyncio
import base64
from contextlib import asynccontextmanager
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import stat
import tempfile
import threading
import time

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from . import pair_reference as pair
from . import reference as single
from .pair_custody import DeviceCustody
from .pair_loader import load_pair_generator
from .validation import ImageError, settings, validate_png
from services.workers.media.native.video720_server import owner_lock

MAX_BODY = pair.MAX_TOTAL_REFERENCE_BYTES * 4 // 3 + 32768
FIELDS = {'schema_version', 'request_id', 'job_id', 'workspace_id', 'capability_id', 'model_id', 'release_id',
          'checkpoint_digest', 'runtime_image_digest', 'conditioning_adapter_digest', 'prompt', 'parameters',
          'conditioning_refs', 'references_base64'}
PINS = ('model_id', 'release_id', 'checkpoint_digest', 'runtime_image_digest', 'conditioning_adapter_digest')


def strict_json(raw):
    return pair.strict_json(raw)


def identifier(value):
    pair.require(type(value) is str and value not in {'.', '..'} and re.fullmatch(r'[A-Za-z0-9_:.-]{1,128}', value),
                 'INVALID_INPUT', 'A bounded trusted attempt/workspace identity is required.')
    return value


def private_directory(path):
    path = Path(path)
    pair.require(path.is_absolute() and not path.is_symlink() and path.resolve() == path,
                 'STORE_SCOPE', 'A canonical private attempt directory is required.')
    path.mkdir(parents=True, mode=0o700, exist_ok=True)
    info = path.stat()
    pair.require(info.st_uid == os.getuid() and not stat.S_IMODE(info.st_mode) & 0o077,
                 'STORE_SCOPE', 'The attempt directory must be owner-private.')
    return path


class Store:
    def __init__(self, root, generator):
        self.root, self.generator = private_directory(root), generator
        self.lock, self.active = threading.RLock(), {}
        self.workers, self.closing = {}, False
        self.shutdown_fenced = False
        self.custody = getattr(generator, 'pair_custody', None)
        pair.require(self.custody is None or self.custody.ready(), 'GPU_DEVICE_FENCED',
                     'An orphan or foreign physical fence must be reconciled before restart bookkeeping.')
        for folder in self.root.iterdir():
            if folder.name == '.owner.lock':
                continue
            pair.require(re.fullmatch('[a-f0-9]{64}', folder.name) and folder.is_dir() and not folder.is_symlink(),
                         'STORE_SCOPE', 'Unknown entries must not be adopted as native attempts.')
            value = self.read(folder)
            self.clean_inputs(folder)
            if value['state'] == 'processing':
                value.update(state='failed', error={'code': 'WORKER_RESTARTED',
                             'message': 'The original attempt was interrupted and will not be repeated.'})
                (folder / 'image.png').unlink(missing_ok=True)
                self.save(folder, value)

    def folder(self, ident):
        return self.root / hashlib.sha256(identifier(ident).encode()).hexdigest()

    def read(self, folder):
        # Reads must not manufacture unknown attempt directories/tombstones.
        folder = Path(folder)
        pair.require(folder.parent == self.root and folder.is_dir() and not folder.is_symlink()
                     and folder.resolve() == folder and folder.stat().st_uid == os.getuid()
                     and not stat.S_IMODE(folder.stat().st_mode) & 0o077,
                     'NOT_FOUND', 'The original attempt is unavailable.')
        path = folder / 'state.json'
        pair.require(path.is_file() and not path.is_symlink() and path.stat().st_uid == os.getuid()
                     and not stat.S_IMODE(path.stat().st_mode) & 0o077 and path.stat().st_size <= 2 * 1024**2,
                     'NOT_FOUND', 'The original attempt is unavailable.')
        return strict_json(path.read_bytes())

    def save(self, folder, value):
        pair.require(Path(folder).parent == self.root, 'STORE_SCOPE', 'Unknown storage scope must not be used.')
        private_directory(folder)
        temporary = folder / ('.state-' + secrets.token_hex(12))
        raw = json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()
        fd = os.open(temporary, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, 'wb') as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, folder / 'state.json')
        fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
        fd = os.open(self.root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)

    def clean_inputs(self, folder):
        for source in folder.glob('pair-reference-*'):
            pair.require(source.is_dir() and not source.is_symlink(), 'STORE_SCOPE', 'Unknown transient input object requires review.')
            shutil.rmtree(source)

    def scoped(self, ident, workspace):
        value = self.read(self.folder(ident))
        pair.require(value.get('workspace_id') == identifier(workspace) and value.get('request_id') == ident,
                     'NOT_FOUND', 'The original attempt is unavailable.')
        return value

    def health(self):
        with self.lock:
            pair.require(not self.closing, 'PAIR_WORKER_CLOSING', 'The native pair worker is closing admission.')
        if self.custody is None:
            return self._health()
        with self.custody.operational_status() as operation:
            return self._health(operation)

    def _health(self, operation=None):
        base = self.generator.health()
        if operation is not None and operation['busy']:
            # The unchanged legacy adapter treats any .poison as an unready
            # device. Only an exact own-active proof may normalize that one
            # condition for queued API availability; it grants no CUDA entry.
            pair.require(base.get('ready') is False and base.get('device_fenced') is True,
                         'GPU_DEVICE_FENCED', 'The legacy readiness differs from the exact owned-active state.')
            base = {**base, 'ready': True}
        pair.verify_pipeline(self.generator.pipeline)
        return {**pair.profile(base), 'upstream_pipeline_sha256': pair.PIPELINE_SHA256,
                'max_execution_seconds': pair.EXECUTION_SECONDS, 'resource_pool_id': 'gpu-image',
                'environment_profile': 'gpu-staging', 'runtime_versions': base.get('runtime_versions', {}),
                'supports_masks': False, 'input_training_included': False, **(operation or {})}

    def validate(self, body, workspace):
        with self.lock:
            pair.require(not self.closing, 'PAIR_WORKER_CLOSING', 'The native pair worker is closing admission.')
        pair.require(type(body) is dict and set(body) == FIELDS and body.get('schema_version') == '1.0.0'
                     and body.get('capability_id') == pair.CAPABILITY,
                     'INVALID_INPUT', 'The exact two-reference protocol fields are required.')
        for field in ('request_id', 'job_id', 'workspace_id'):
            identifier(body[field])
        pair.require(body['workspace_id'] == identifier(workspace), 'NOT_FOUND', 'The original attempt is unavailable.')
        current = self.health()
        pair.require(all(body.get(key) == current[key] for key in PINS),
                     'RELEASE_MISMATCH', 'The accepted pair-reference runtime changed.')
        pair.require(type(body['prompt']) is str and body['prompt'].strip() and len(body['prompt'].encode()) <= 8000,
                     'INVALID_INPUT', 'A bounded image edit instruction is required.')
        settings(body['parameters'], pair.MODELS[pair.BASE_CAPABILITY])
        pair.decode_payload(body['references_base64'], body['conditioning_refs'], workspace)
        return hashlib.sha256(json.dumps(body, sort_keys=True, separators=(',', ':')).encode()).hexdigest()

    def submit(self, body, workspace):
        digest = self.validate(body, workspace)
        body = deepcopy(body)
        ident, folder = body['request_id'], self.folder(body['request_id'])
        with self.lock:
            if folder.exists():
                previous = self.scoped(ident, workspace)
                pair.require(previous.get('body_hash') == digest, 'IDEMPOTENCY_CONFLICT', 'Original immutable input cannot change.')
                return self.status(ident, workspace)
            pair.require(not self.closing, 'PAIR_WORKER_CLOSING', 'The native pair worker is closing admission.')
            self._reap_workers_locked()
            pair.require(not self.active, 'IMAGE_WORKER_BUSY', 'A native image attempt is already active.')
            pair.require(self.custody is None or self.custody.ready(), 'GPU_DEVICE_FENCED',
                         'The accepted physical pair custody changed before native admission.')
            self.save(folder, {'request_id': ident, 'job_id': body['job_id'], 'workspace_id': workspace,
                              'state': 'processing', 'body_hash': digest, 'created_at': time.time()})
            cancel = threading.Event()
            self.active[ident] = cancel
            try:
                thread = threading.Thread(target=self.run, args=(body, cancel), daemon=False, name='pair-native-' + ident)
                self.workers[ident] = thread
                thread.start()
            except BaseException:
                self.active.pop(ident, None)
                self.workers.pop(ident, None)
                value = self.scoped(ident, workspace)
                value.update(state='failed', error={'code': 'WORKER_START_FAILED', 'message': 'The original native attempt did not start.'})
                self.save(folder, value)
                raise
            return {'request_id': ident, 'workspace_id': workspace, 'job_id': body['job_id'], 'state': 'processing'}

    def run(self, body, cancel):
        ident, workspace = body['request_id'], body['workspace_id']
        folder, output = self.folder(ident), self.folder(ident) / 'image.png'
        try:
            originals = pair.decode_payload(body['references_base64'], body['conditioning_refs'], workspace)
            refs = pair.validate_refs(body['conditioning_refs'], workspace)
            with tempfile.TemporaryDirectory(prefix='pair-reference-', dir=folder) as temporary:
                local = []
                for index, (raw, ref) in enumerate(zip(originals, refs)):
                    path = Path(temporary) / ('source-' + str(index) + ('.png' if ref['mime_type'] == 'image/png' else '.jpg'))
                    descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
                    with os.fdopen(descriptor, 'wb') as stream:
                        stream.write(raw)
                    local.append(single.TransportReference(ref['asset_id'], workspace, path, ref['mime_type'], ref['sha256']))
                del originals
                metadata = pair.generate_pair(self.generator, body['prompt'], body['parameters'], output,
                                               references=tuple(local), conditioning_refs=body['conditioning_refs'],
                                               workspace_id=workspace, cancelled=cancel.is_set, attempt_id=ident)
                expected = pair.manifest(body['conditioning_refs'], workspace)
                pair.require(all(type(metadata.get(k)) is type(v) and metadata[k] == v for k, v in expected.items()),
                             'IMAGE_REFERENCE_MANIFEST', 'Native output changed the accepted source binding.')
            with self.lock:
                value = self.scoped(ident, workspace)
                if cancel.is_set() or value.get('purge_requested'):
                    value.update(state='cancelled')
                    output.unlink(missing_ok=True)
                else:
                    value.update(state='completed', manifest=metadata)
                self.save(folder, value)
        except BaseException as error:
            output.unlink(missing_ok=True)
            with self.lock:
                value = self.scoped(ident, workspace)
                value.update(state='cancelled' if cancel.is_set() or isinstance(error, InterruptedError) else 'failed',
                             error={'code': error.code if isinstance(error, ImageError) else 'IMAGE_RUNTIME_FAILED',
                                    'message': 'The original native pair attempt did not produce a validated artifact.'})
                self.save(folder, value)
        finally:
            with self.lock:
                try:
                    self.clean_inputs(folder)
                finally:
                    self.active.pop(ident, None)

    def _reap_workers_locked(self):
        for ident, thread in list(self.workers.items()):
            if not thread.is_alive():
                thread.join(timeout=0)
                self.workers.pop(ident, None)

    def close_admission(self):
        with self.lock:
            self.closing = True
            if self.custody is not None:
                self.custody.begin_closing()
            for event in self.active.values():
                event.set()

    def shutdown(self, *, grace_seconds=3):
        # There is deliberately no bounded normal return while a thread remains
        # active. An external forced exit is protected by pre-CUDA custody.
        self.close_admission()
        deadline = time.monotonic() + grace_seconds
        while True:
            with self.lock:
                threads = list(self.workers.values())
            for thread in threads:
                pair.require(thread is not threading.current_thread(), 'PAIR_SHUTDOWN_CONTEXT',
                             'The native worker cannot release its own Store owner.')
                thread.join(timeout=.02)
            with self.lock:
                self._reap_workers_locked()
                joined = not self.workers
            safe = self.custody is None or self.custody.safe_to_exit()
            if joined and safe:
                return
            if time.monotonic() >= deadline and self.custody is not None:
                self.shutdown_fenced = self.custody.persist_unknown()
            time.sleep(.02)

    def status(self, ident, workspace):
        with self.lock:
            value = self.scoped(ident, workspace)
            result = {k: v for k, v in value.items() if k != 'body_hash'}
            if value['state'] == 'completed' and not value.get('artifact_purged'):
                try:
                    pair.live_manifest(value['manifest'])
                except ImageError:
                    value.update(state='failed', artifact_purged=True,
                                 error={'code': 'REFERENCE_EXPIRED', 'message': 'An accepted reference expired before transfer.'})
                    (self.folder(ident) / 'image.png').unlink(missing_ok=True)
                    self.save(self.folder(ident), value)
                    return {k: v for k, v in value.items() if k != 'body_hash'}
                checked = validate_png(self.folder(ident) / 'image.png',
                                       expected_width=value['manifest']['width'], expected_height=value['manifest']['height'])
                pair.require(all(checked[k] == value['manifest'][k] for k in ('sha256', 'size_bytes', 'width', 'height')),
                             'IMAGE_MANIFEST_MISMATCH', 'The retained artifact differs from its original manifest.')
                result['image_base64'] = base64.b64encode((self.folder(ident) / 'image.png').read_bytes()).decode()
            return result

    def cancel(self, ident, workspace):
        with self.lock:
            value = self.scoped(ident, workspace)
            event = self.active.get(ident)
            if event:
                event.set()
            return {'request_id': ident, 'state': value['state'], 'cancel_requested': event is not None}

    def purge(self, ident, workspace):
        identifier(ident)
        identifier(workspace)
        with self.lock:
            folder = self.folder(ident)
            if not folder.exists():
                self.save(folder, {'request_id': ident, 'workspace_id': workspace, 'state': 'cancelled',
                                   'body_hash': None, 'created_at': time.time()})
            value = self.scoped(ident, workspace)
            value.update(purge_requested=True, artifact_purged=True)
            event = self.active.get(ident)
            if event:
                event.set()
            (folder / 'image.png').unlink(missing_ok=True)
            self.save(folder, value)
            if not event:
                self.clean_inputs(folder)
            return {'deleted': True, 'pending': event is not None, 'request_id': ident}


def close_owned(owner, *, store=None, custody=None):
    if store is not None:
        store.shutdown()
    while custody is not None and not custody.safe_to_exit():
        custody.begin_closing()
        custody.persist_unknown()
        time.sleep(.05)
    owner.close()


def create_app(generator, root, token, *, owner=None):
    pair.require(type(token) is str and 32 <= len(token) <= 4096 and all(33 <= ord(c) <= 126 for c in token),
                 'SERVICE_IDENTITY', 'A distinct private service credential is required.')
    root = private_directory(root)
    owned = owner or owner_lock(root)
    try:
        store = Store(root, generator)
    except BaseException:
        close_owned(owned, custody=getattr(generator, 'pair_custody', None))
        raise
    @asynccontextmanager
    async def lifespan(_app):
        try:
            yield
        finally:
            # Cancellation of the ASGI shutdown task cannot release the owner;
            # main's finally independently calls the same synchronous join path.
            await asyncio.shield(asyncio.to_thread(store.shutdown))
            close_owned(owned, store=store, custody=store.custody)
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    @app.middleware('http')
    async def authenticate(request, next_handler):
        if not secrets.compare_digest(request.headers.get('authorization', ''), 'Bearer ' + token):
            return JSONResponse({'error': {'code': 'UNAUTHORIZED'}}, status_code=401)
        return await next_handler(request)
    @app.exception_handler(ImageError)
    async def image_error(_request, error):
        status = 503 if error.code in {'PAIR_WORKER_CLOSING', 'GPU_DEVICE_FENCED'} else 404 if error.code == 'NOT_FOUND' else 409 if error.code in {'IDEMPOTENCY_CONFLICT', 'RELEASE_MISMATCH'} else 429 if error.code == 'IMAGE_WORKER_BUSY' else 422
        return JSONResponse({'error': {'code': error.code, 'message': str(error)}}, status_code=status)
    @app.get('/healthz')
    def health():
        return store.health()
    @app.post('/v1/images/generate', status_code=202)
    async def generate(request: Request):
        async def collect():
            value = bytearray()
            async for chunk in request.stream():
                value.extend(chunk)
                pair.require(len(value) <= MAX_BODY, 'REQUEST_LIMIT', 'The private image pair transfer exceeds its bound.')
            return value
        try:
            raw = await asyncio.wait_for(collect(), timeout=15)
            body = strict_json(raw)
        except (ValueError, UnicodeError, asyncio.TimeoutError):
            raise ImageError('INVALID_INPUT', 'A bounded timely JSON object is required.') from None
        return store.submit(body, request.headers.get('x-workspace-id', ''))
    @app.get('/v1/images/{ident}')
    def status(ident: str, request: Request):
        return store.status(ident, request.headers.get('x-workspace-id', ''))
    @app.post('/v1/images/{ident}/cancel')
    def cancel(ident: str, request: Request):
        return store.cancel(ident, request.headers.get('x-workspace-id', ''))
    @app.delete('/v1/images/{ident}')
    def purge(ident: str, request: Request):
        return store.purge(ident, request.headers.get('x-workspace-id', ''))
    app.state.store, app.state.owner = store, owned
    return app


def main():
    import uvicorn
    from services.workers.gpu_device import fenced
    from services.workers.isolated_entrypoint import private_token
    pair.require(os.getenv('TULSHE_IMAGE_GPU_LOCK') == '/shared/gpu0.lock' and not fenced('/shared/gpu0.lock'),
                 'GPU_DEVICE_FENCED', 'The exact physical-0 image fence is required.')
    parser = argparse.ArgumentParser()
    parser.add_argument('--model-path', required=True)
    parser.add_argument('--root', default='/runtime/requests')
    parser.add_argument('--port', type=int, default=pair.PORT)
    args = parser.parse_args()
    pair.require(args.root == '/runtime/requests' and args.port == pair.PORT,
                 'STORE_SCOPE', 'Use the exact isolated pair runtime scope.')
    root = private_directory(args.root)
    owner = owner_lock(root)
    custody, app = DeviceCustody('/shared/gpu0.lock'), None
    try:
        generator = load_pair_generator(args.model_path, runtime_image_digest=os.environ['TULSHE_IMAGE_RUNTIME_DIGEST'],
                                        custody=custody)
        app = create_app(generator, root, private_token(os.environ['TULSHE_IMAGE_TOKEN_FILE']), owner=owner)
        uvicorn.run(app,
                    host='0.0.0.0', port=args.port, access_log=False, log_level='warning')
    finally:
        close_owned(owner, store=app.state.store if app is not None else None, custody=custody)


if __name__ == '__main__':
    main()
