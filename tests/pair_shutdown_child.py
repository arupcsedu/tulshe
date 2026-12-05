"""Private CPU-only Store/lifespan child. No Torch, model, listener or GPU.

Only protocol decoding/model invocation is substituted explicitly. The actual
Store submit/thread/lifespan/owner code and pair DeviceCustody run on a newly
created private CPU mutex. Its sync callback is synthetic CPU evidence only.
"""
import argparse
import asyncio
import hashlib
import json
import os
import sys
from pathlib import Path
import threading
import time
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services.workers.image import pair_server as server
from services.workers.image.pair_custody import DeviceCustody


def write(path, value):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'w') as output:
        json.dump(value, output, sort_keys=True); output.flush(); os.fsync(output.fileno())


def child(root, mode):
    device = root / 'device'; device.mkdir(mode=0o700)
    class FailedShutdownFence(DeviceCustody):
        def _persist(self, directory, pin, phase, attempt):
            if phase == 'shutdown':
                raise PermissionError('Explicit private CPU-only persistence fault')
            return super()._persist(directory, pin, phase, attempt)
    custody = (FailedShutdownFence if mode == 'failed-persistence' else DeviceCustody)(device / 'gpu0.lock')
    refs = ({'asset_id': 'cpu-source-A', 'mime_type': 'image/png', 'sha256': 'a' * 64},
            {'asset_id': 'cpu-source-B', 'mime_type': 'image/png', 'sha256': 'b' * 64})
    server.Store.validate = lambda _self, body, _workspace: hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()
    server.pair.decode_payload = lambda *_: (b'CPU fixture A, not an image', b'CPU fixture B, not an image')
    server.pair.validate_refs = lambda *_: refs
    def sync():
        write(root / 'synthetic-cpu-sync.json', {'cpu_only': True, 'cuda_synchronization_claim': False})
    def wait(*_args, cancelled, **_kwargs):
        if mode == 'failed-persistence':
            write(root / 'entered.json', {'cpu_only': True, 'cuda_started': False, 'daemon': threading.current_thread().daemon})
            while not (root / 'release').exists(): time.sleep(.01)
            raise InterruptedError('Private pre-CUDA CPU wait cancelled')
        with custody.serial(cancelled=cancelled, synchronize=sync, phase='inference', attempt_id='cpu-original'):
            write(root / 'entered.json', {'cpu_only': True, 'cuda_started': False, 'daemon': threading.current_thread().daemon,
                                         'owner_process': custody.process})
            while not (root / 'release').exists():
                if mode == 'cooperative' and cancelled():
                    raise InterruptedError('Private cooperative CPU cancellation')
                time.sleep(.01)
            raise InterruptedError('Private blocked CPU fixture released')
    server.pair.generate_pair = wait
    app = server.create_app(SimpleNamespace(pair_custody=custody), root / 'store', 'cpu-private-service-token-' + 'x' * 40)
    body = {'request_id': 'cpu-original', 'job_id': 'cpu-original-job', 'workspace_id': 'cpu-workspace',
            'prompt': 'CPU orchestration fixture only', 'parameters': {},
            'conditioning_refs': {'references': refs}, 'references_base64': ['inert', 'inert']}
    async def exercise():
        async with app.router.lifespan_context(app):
            app.state.store.submit(body, body['workspace_id'])
            until = time.monotonic() + 8
            while not (root / 'entered.json').exists():
                assert time.monotonic() < until; await asyncio.sleep(.01)
            cancellation = app.state.store.active[body['request_id']]
            while not (root / 'begin-shutdown').exists(): await asyncio.sleep(.01)
            write(root / 'shutdown-started.json', {'cpu_only': True, 'monotonic': time.monotonic()})
        report = {'cpu_only': True, 'cuda_synchronization_claim': False, 'lifespan_returned': True,
                  'owner_closed': app.state.owner.closed, 'active': len(app.state.store.active),
                  'tracked_threads': len(app.state.store.workers), 'cancel_delivered': cancellation.is_set(),
                  'shutdown_fenced': app.state.store.shutdown_fenced,
                  'synthetic_cpu_sync': (root / 'synthetic-cpu-sync.json').exists()}
        write(root / 'finished.json', report)
    asyncio.run(exercise())


if __name__ == '__main__':
    parser = argparse.ArgumentParser(); parser.add_argument('--root', type=Path, required=True)
    parser.add_argument('--mode', choices=['cooperative', 'blocked', 'failed-persistence', 'killed'], required=True)
    options = parser.parse_args()
    assert options.root.resolve() == options.root and options.root.is_dir() and options.root.stat().st_uid == os.getuid()
    assert '/.data/two-a100/' not in str(options.root) and not str(options.root).startswith('/shared')
    child(options.root, options.mode)
