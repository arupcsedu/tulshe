"""Durable authenticated CPU parent, inherited physical4 mutex and drained child.

The existing encrypted native operation store is reused without altering its
closed profile contract. This module supplies its own lab-only admission checks.
"""
import argparse
import asyncio
import base64
from contextlib import asynccontextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import signal
import subprocess
import sys
import tempfile
import threading
import time

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from ml.native import custody
from ml.native.worker import Store as NativeStore
from ml.native.profiles import NativeError, require
from . import protocol, spec


def write(path, value):
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'wb') as stream:
        stream.write(spec.packed(value)); stream.flush(); os.fsync(stream.fileno())


def private_diagnostic_message(error):
    """Bounded operator-only detail; credentials, URLs and paths are removed."""
    if not isinstance(error,(RuntimeError,ValueError,ImportError,OSError,TypeError,AssertionError)):
        return 'Diagnostic withheld for this exception type.'
    message=' '.join(str(error)[:2048].split())
    message=re.sub(r'https?://\S+','<url>',message,flags=re.I)
    message=re.sub(r'\bBearer\s+[A-Za-z0-9._+/=-]+','Bearer <redacted>',message,flags=re.I)
    message=re.sub(r'\b(token|secret|password|api[_-]?key|authorization)\s*[:=]\s*[^\s,;]+',r'\1=<redacted>',message,flags=re.I)
    message=re.sub(r'(?<!\w)/(?:[^\s:,;()\[\]<>]+)','<path>',message)
    message=re.sub(r'\b[A-Za-z0-9_+/=-]{32,}\b','<identifier>',message)
    message=''.join(char for char in message if char.isprintable())
    return message[:512]


def gpu_configuration(environ=None):
    env = os.environ if environ is None else environ
    path = env.get('TULSHE_NATIVE_GPU_LOCK'); uuid = env.get('TULSHE_NATIVE_GPU_UUID', '')
    require(path == '/shared/gpu4.lock' and re.fullmatch(r'GPU-[a-fA-F0-9-]{36}', uuid), 'GPU_DEVICE_SCOPE')
    return {'device': 4, 'path': path, 'uuid': uuid}


def child(raw, result_path, receipt_path):
    receipt = {'scope_sha256': hashlib.sha256(raw).hexdigest(), 'state': 'failed',
               'cuda_synchronized_before_exit': False}
    try:
        body = protocol.loads(raw); require(body['executor_digest'] == spec.source_digest(), 'EXECUTOR_PINS')
        receipt['executor_digest'] = body['executor_digest']
        require(body['gpu'] == gpu_configuration(), 'GPU_DEVICE_SCOPE')
        custody.inherited_descriptor(body['gpu'], body['lock_fd'], protocol.b64(body['marker_base64'], 16384))
        policies = protocol.Policies(body['policy_root'], Path('/run/lab-public.pem').read_bytes())
        work = Path(body['work_root']); require(work.is_dir() and not work.is_symlink(), 'CHILD_SCOPE')
        def guard():
            policies.check(body['claims']); return (work/'cancel').exists()
        require(not guard(), 'CANCELLED'); custody.verify_cuda(body['gpu'])
        from .engine import run
        result = run(body['base'], work/'result', body['payload']['settings'], cancelled=guard)
        policies.check(body['claims'])
        artifacts = {}
        for item in result['artifacts']:
            path = work/'result'/item['path']
            require(path.is_file() and not path.is_symlink() and path.stat().st_nlink == 1
                    and spec.file_sha(path) == item['sha256'], 'LAB_ARTIFACT_BINDING')
            raw_artifact = path.read_bytes(); require(len(raw_artifact) <= spec.MAX_BUNDLE_BYTES, 'LAB_ARTIFACT_LIMIT')
            artifacts[item['path']] = base64.b64encode(raw_artifact).decode()
        value = {'operation': 'train_evaluate', 'result': {**result,
            'run_id': body['payload']['run_id'], 'attempt_id': body['payload']['attempt_id'],
            'runtime_image_digest': os.environ['TULSHE_NATIVE_RUNTIME_IMAGE_DIGEST'],
            'executor_digest': spec.source_digest()}, 'bundle': artifacts}
        require(len(spec.packed(value)) <= spec.MAX_BUNDLE_BYTES, 'RESULT_LIMIT')
        write(result_path, value); receipt['state'] = 'completed'
    except BaseException as error:
        receipt['state'] = 'cancelled' if isinstance(error, (InterruptedError, KeyboardInterrupt)) else 'failed'
        receipt['error_code'] = getattr(error, 'code', 'LAB_OPERATION_FAILED')
        receipt['error_class'] = type(error).__name__
        receipt['private_error_message'] = private_diagnostic_message(error)
        import traceback
        receipt['frames'] = [{'file': Path(x.filename).name, 'line': x.lineno, 'function': x.name}
                             for x in traceback.extract_tb(error.__traceback__)[-12:]]
    finally:
        try:
            torch = sys.modules.get('torch')
            if torch is not None and torch.cuda.is_initialized(): torch.cuda.synchronize()
            receipt['cuda_synchronized_before_exit'] = True
        except BaseException: receipt['error_code'] = 'GPU_SYNCHRONIZATION_FAILED'
        write(receipt_path, receipt)


class Executor:
    def __init__(self, base, runtime_digest, policies, *, scratch='/scratch', verify=True):
        require('torch' not in sys.modules, 'PARENT_TORCH_FORBIDDEN')
        require(re.fullmatch(r'sha256:[a-f0-9]{64}', runtime_digest), 'RUNTIME_PIN')
        self.gpu = gpu_configuration(); self.base = str(base); self.runtime_digest = runtime_digest
        self.executor_digest = spec.source_digest(); self.policies = policies; self.scratch = Path(scratch)
        require(self.scratch.is_dir() and not self.scratch.is_symlink(), 'SCRATCH_SCOPE')
        if verify: spec.verify_base(base)
    def health(self):
        return {**spec.profile(), 'ready': not custody.fenced(self.gpu['path']),
                'runtime_image_digest': self.runtime_digest, 'executor_digest': self.executor_digest,
                'resident_model_loads': 0, 'qualified': False}
    def run(self, body, claims, cancel):
        process = None; owner = None; receipt = {}; reaped = False; forced = False; scope = None; writer = None
        started = time.monotonic()
        with tempfile.TemporaryDirectory(prefix='ltx-lab-', dir=self.scratch) as folder:
            work = Path(folder); work.chmod(0o700); result = work/'result.json'; result_receipt = work/'receipt.json'
            def drained():
                return reaped and receipt.get('scope_sha256') == scope and receipt.get('executor_digest') == self.executor_digest and receipt.get('cuda_synchronized_before_exit') is True
            with custody.owned_lock(self.gpu['path'], drained, cancelled=cancel.is_set,
                    metadata={'profile_id': spec.PROFILE_ID, 'gpu_uuid': self.gpu['uuid']}) as (fd, marker):
                try:
                    self.policies.check(claims)
                    if cancel.is_set(): raise InterruptedError('Cancelled before native child')
                    envelope = {'payload': body['payload'], 'claims': claims, 'base': self.base,
                        'work_root': str(work), 'policy_root': str(self.policies.root), 'gpu': self.gpu,
                        'lock_fd': fd, 'marker_base64': base64.b64encode(marker).decode(),
                        'executor_digest': self.executor_digest}
                    raw = spec.packed(envelope); scope = hashlib.sha256(raw).hexdigest()
                    process = subprocess.Popen([sys.executable, '-B', '-m', 'ml.ltx_lab.worker', '--child',
                        '--result', str(result), '--receipt', str(result_receipt)], stdin=subprocess.PIPE,
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True,
                        close_fds=True, pass_fds=(fd,), env={**os.environ, 'TULSHE_NATIVE_LOCK_FD': str(fd)})
                    owner = custody.identity(process)
                    def send():
                        try: process.stdin.write(raw); process.stdin.close()
                        except (BrokenPipeError, OSError, ValueError): pass
                    writer = threading.Thread(target=send, daemon=True); writer.start(); marked = None
                    while process.poll() is None:
                        elapsed = time.monotonic() - started
                        try: self.policies.check(claims)
                        except NativeError: cancel.set()
                        if cancel.is_set() or elapsed >= spec.MAX_SECONDS-30:
                            if marked is None: (work/'cancel').touch(mode=0o600); marked = time.monotonic()
                            if time.monotonic()-marked > 3: custody.signal_owned(process, owner, signal.SIGINT)
                        if elapsed >= spec.MAX_SECONDS-5:
                            forced = True; custody.signal_owned(process, owner, signal.SIGKILL); break
                        time.sleep(.05)
                    process.wait(timeout=5); reaped = True
                finally:
                    if process is not None and process.poll() is None:
                        forced = True
                        try: custody.signal_owned(process, owner, signal.SIGKILL)
                        finally:
                            try: process.wait(timeout=5); reaped = True
                            except subprocess.TimeoutExpired: pass
                    if writer: writer.join(timeout=1)
                    if result_receipt.is_file() and not result_receipt.is_symlink():
                        receipt = protocol.loads(result_receipt.read_bytes(), 16384)
                        if receipt.get('state') == 'failed': print(json.dumps(receipt), file=sys.stderr, flush=True)
                    if process is None:
                        reaped = True; scope = 'not-started'; receipt = {'scope_sha256': scope,
                            'executor_digest': self.executor_digest, 'cuda_synchronized_before_exit': True}
                require(not forced and drained(), 'CHILD_CUDA_DRAIN_UNCONFIRMED')
                self.policies.check(claims); require(process is not None and process.returncode == 0, 'CHILD_EXIT_FAILED')
                if receipt.get('state') != 'completed':
                    error = NativeError(receipt.get('error_code', 'LAB_OPERATION_FAILED'))
                    error.native_terminal = True
                    raise error
                require(result.is_file() and not result.is_symlink(), 'CHILD_RESULT_MISSING')
                value = protocol.loads(result.read_bytes(), spec.MAX_BUNDLE_BYTES)
                require(not cancel.is_set(), 'CANCELLED')
                value['native_receipt'] = {'scope_sha256': scope, 'executor_digest': self.executor_digest,
                    'cuda_synchronized_before_exit': True, 'child_reaped': True, 'forced_termination': False}
                return value, 'completed'


class Store(NativeStore):
    def receipt(self, workspace, ident):
        """Authority-free metadata for authenticated cleanup, never plaintext results."""
        with self.lock:
            row=self._get(workspace,ident);metadata=protocol.loads(row['metadata'])
            return {'request_id':row['id'],'state':row['state'],'metadata':metadata,
                'body_hash':row['body_hash'],'purged':bool(row['purged']),
                'error_code':metadata.get('error_code','WORKER_RESTART_OR_OPERATION_FAILED')if row['state']=='failed'else None}
    def _run(self, body, claims, key, event):
        workspace = body['workspace_id']; ident = body['request_id']; cipher = None
        state = 'failed'; error_code = None; confirmed = False; dispatched = False
        try:
            with self.db() as conn: conn.execute("UPDATE attempts SET state='processing' WHERE workspace=? AND id=? AND purged=0", (workspace, ident))
            if event.is_set(): raise InterruptedError('Cancelled before dispatch')
            self.policies.check(claims)
            dispatched = True
            value, state = self.executor.run(body, claims, event)
            require(value.get('native_receipt', {}).get('cuda_synchronized_before_exit') is True, 'CHILD_CUDA_DRAIN_UNCONFIRMED')
            confirmed = True; self.policies.check(claims)
            cipher = protocol.encrypt_result(value, key, workspace, ident, spec.PROFILE_ID)
        except BaseException as error:
            state = 'cancelled' if isinstance(error, InterruptedError) else 'failed'
            candidate = getattr(error, 'code', 'LAB_OPERATION_FAILED')
            error_code = candidate if isinstance(candidate, str) and re.fullmatch(r'[A-Z][A-Z0-9_]{0,79}', candidate) else 'LAB_OPERATION_FAILED'
            confirmed = confirmed or not dispatched or getattr(error, 'native_terminal', False) is True
        finally:
            with self.lock:
                row = self._get(workspace, ident); metadata = protocol.loads(row['metadata'])
                with self.policies.locked():
                    if cipher:
                        try: self.policies.check(claims)
                        except NativeError as error: state = 'failed'; cipher = None; error_code = error.code
                    if row['purged']: state = 'purged'; cipher = None
                    elif row['cancelled']: state = 'cancelled'; cipher = None
                    if error_code: metadata['error_code'] = error_code
                    metadata['native_confirmed'] = confirmed
                    if cipher: metadata['encrypted_blob_sha256'] = hashlib.sha256(base64.b64decode(cipher)).hexdigest()
                    with self.db() as conn:
                        conn.execute('UPDATE attempts SET state=?,metadata=?,ciphertext=? WHERE workspace=? AND id=?',
                            (state, spec.packed(metadata).decode(), cipher, workspace, ident))
                self.active.pop((workspace, ident), None)
    def status(self, workspace, ident):
        with self.lock:
            row = self._get(workspace, ident); metadata = protocol.loads(row['metadata'])
            cipher = None if row['purged'] else row['ciphertext']
            if cipher:
                claims = protocol.verify(protocol.loads(self.policies.path(workspace, metadata['subject_id']).read_bytes(), 16384), self.policies.key)
                require(claims['allowed'] and claims['epoch'] == metadata['policy_epoch']
                        and claims['request_sha256'] == row['body_hash'], 'POLICY_CHANGED')
                self.policies.check(claims)
            return {'request_id': row['id'], 'state': row['state'], 'metadata': metadata,
                    'encrypted_result_base64': cipher, 'purged': bool(row['purged']),
                    'error_code': metadata.get('error_code', 'WORKER_RESTART_OR_OPERATION_FAILED') if row['state'] == 'failed' else None}
    def submit(self, body):
        info = self.executor.health()
        claims, checksum = protocol.validate_request(body, info['runtime_image_digest'], info['executor_digest'], self.policies.key)
        workspace = body['workspace_id']; ident = body['request_id']; key = protocol.b64(body['response_key'], 32)
        with self.lock:
            with self.db() as conn:
                old = conn.execute('SELECT * FROM attempts WHERE workspace=? AND id=?', (workspace, ident)).fetchone()
                if old:
                    require(not old['purged'], 'ATTEMPT_PURGED'); require(old['body_hash'] == checksum, 'IDEMPOTENCY_CONFLICT')
                    self.policies.check(claims); return self.status(workspace, ident)
                require(not self.active and info['ready'] is True, 'EXECUTOR_BUSY')
                self.policies.apply(body['authorization']); self.policies.check(claims)
                metadata = {k: body[k] for k in ['request_id', 'workspace_id', 'profile_id', 'operation', 'runtime_image_digest', 'executor_digest']}
                metadata.update(subject_id=claims['subject_id'], policy_epoch=claims['epoch'],request_sha256=checksum)
                conn.execute('INSERT INTO attempts VALUES(?,?,?,?,?,?,?,?,?,?)', (workspace, ident, spec.PROFILE_ID,
                    body['operation'], checksum, 'queued', spec.packed(metadata).decode(), None, 0, 0))
            event = threading.Event(); self.active[(workspace, ident)] = event
            threading.Thread(target=self._run, args=(body, claims, key, event), daemon=True).start()
            return self.status(workspace, ident)


def create_app(executor, root, token, policies):
    require(type(token) is str and len(token) >= 32, 'SERVICE_TOKEN')
    root = Path(root); root.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd = os.open(root/'.owner.lock', os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try: fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError: os.close(fd); raise NativeError('STORE_OWNED') from None
    try: store = Store(root, executor, policies)
    except BaseException: os.close(fd); raise
    @asynccontextmanager
    async def lifespan(app):
        try: yield
        finally:
            for event in list(store.active.values()): event.set()
            until = time.monotonic()+10
            while store.active and time.monotonic() < until: await asyncio.sleep(.02)
            if not store.active: os.close(fd)
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    @app.middleware('http')
    async def auth(request, call_next):
        if not secrets.compare_digest(request.headers.get('authorization', ''), 'Bearer '+token):
            return JSONResponse({'error': {'code': 'UNAUTHORIZED'}}, status_code=401)
        return await call_next(request)
    @app.exception_handler(NativeError)
    async def failed(request, error):
        return JSONResponse({'error': {'code': error.code}}, status_code=404 if error.code == 'NOT_FOUND' else 409)
    async def body(request, limit=16384):
        raw = bytearray()
        async for part in request.stream(): raw.extend(part); require(len(raw) <= limit, 'BODY_LIMIT')
        return protocol.loads(raw, limit)
    @app.get('/healthz')
    def health(): return executor.health()
    @app.post('/v1/policies')
    async def policy(request: Request):
        claims = policies.apply(await body(request)); return {'subject_id': claims['subject_id'], 'allowed': claims['allowed']}
    @app.post('/v1/native/operations', status_code=202)
    async def operation(request: Request):
        value = await body(request)
        require(value.get('workspace_id') == request.headers.get('x-workspace-id'), 'REQUEST_SCOPE')
        return store.submit(value)
    @app.get('/v1/native/{ident}')
    def status(ident: str, request: Request): return store.status(request.headers.get('x-workspace-id', ''), ident)
    @app.get('/v1/native/{ident}/receipt')
    def receipt(ident: str, request: Request): return store.receipt(request.headers.get('x-workspace-id',''),ident)
    @app.post('/v1/native/{ident}/cancel')
    def cancel(ident: str, request: Request): return store.cancel(request.headers.get('x-workspace-id', ''), ident)
    @app.delete('/v1/native/{ident}')
    def purge(ident: str, request: Request): return store.purge(request.headers.get('x-workspace-id', ''), ident)
    app.state.store = store
    return app


def main():
    parser = argparse.ArgumentParser(); parser.add_argument('--child', action='store_true')
    parser.add_argument('--result'); parser.add_argument('--receipt'); args = parser.parse_args()
    if args.child: child(sys.stdin.buffer.read(16385), Path(args.result), Path(args.receipt)); return
    policies = protocol.Policies('/runtime/policies', Path('/run/lab-public.pem').read_bytes())
    executor = Executor('/models', os.environ['TULSHE_NATIVE_RUNTIME_IMAGE_DIGEST'], policies)
    import uvicorn
    uvicorn.run(create_app(executor, '/runtime/attempts', Path('/run/lab.token').read_text().strip(), policies),
                host='0.0.0.0', port=spec.PORT, access_log=False, log_level='warning')


if __name__ == '__main__': main()
