"""Bounded anonymous CPU-only staging of one pinned public SR checkpoint.

Default prints the plan. --run admits at most one 20-minute/18GiB download;
failed partials are retained and never automatically retried or resumed.
"""
from __future__ import annotations
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import signal
import sys
import time

import httpx

ROOT = Path(__file__).resolve().parents[4]
MODEL = 'kandinskylab/Kandinsky-6.0-VSR-distilled2steps-5s-Diffusers'
REVISION = '3d6672923a4dfcd387961864654e123dd53b8ee4'
PARENT = Path('/raid/arup/.cache/tulshe-models/Kandinsky-6.0-VSR-distilled2steps-5s-Diffusers')
TARGET = PARENT / REVISION
STAGING = PARENT / '.staging-20261120-sr'
STATE = ROOT / '.data/video-sr-staging'
OUT = ROOT / 'artifacts/verification/video-sr/staging'
LIMIT_BYTES = 18 * 1024 ** 3
LIMIT_SECONDS = 1200


def packed(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':')).encode()


def atomic(path, value):
    temporary = path.with_name(path.name + '.tmp')
    temporary.write_text(json.dumps(value, indent=2) + '\n')
    temporary.chmod(0o600)
    os.replace(temporary, path)


def plan():
    meta_path = ROOT / 'artifacts/verification/video-preset-feasibility/sr-public-metadata.json'
    config_path = ROOT / 'artifacts/verification/video-preset-feasibility/sr-pinned-configs.json'
    meta = json.loads(meta_path.read_text())[0]
    config = json.loads(config_path.read_text())
    if meta['model_id'] != MODEL or config['model_id'] != MODEL or meta['revision'] != REVISION or config['revision'] != REVISION or meta['private'] is not False or meta['gated'] is not False or meta['license'] != 'mit':
        raise ValueError('Exact public MIT ungated snapshot metadata required')
    tensors = [{'path': row['path'], 'size_bytes': row['lfs']['size'], 'sha256': row['lfs']['sha256']} for row in meta['files'] if row['path'].endswith('.safetensors')]
    small = []
    for row in config['files']:
        data = row['text'].encode('utf8')
        if hashlib.sha256(data).hexdigest() != row['sha256'] or row['anonymous_http_status'] != 200:
            raise ValueError('Recorded UTF8 source body hash differs')
        small.append({'path': row['file'], 'size_bytes': len(data), 'sha256': row['sha256']})
    files = sorted(tensors + small, key=lambda item: item['path'])
    if len(tensors) != 3 or len(small) != 6 or sum(row['size_bytes'] for row in tensors) != 17451303820 or sum(row['size_bytes'] for row in files) != 17451315913 or sum(row['size_bytes'] for row in tensors) > LIMIT_BYTES:
        raise ValueError('Exact three-tensor/nine-file budget required')
    for row in files:
        if not row['path'] or Path(row['path']).is_absolute() or '..' in Path(row['path']).parts:
            raise ValueError('Unsafe pinned checkpoint path')
    return {'schema_version': '1.0.0', 'model_id': MODEL, 'upstream_revision': REVISION,
            'checkpoint_digest': hashlib.sha256(packed(files)).hexdigest(),
            'license': 'mit', 'gated': False, 'private': False,
            'license_notice': 'The pinned upstream model card declares license: mit; its exact README.md UTF8 body is retained in this snapshot.',
            'files': files}, config, tensors


def run():
    manifest, config, tensors = plan()
    OUT.mkdir(parents=True, exist_ok=True)
    STATE.mkdir(parents=True, exist_ok=True, mode=0o700)
    STATE.chmod(0o700)
    if TARGET.exists() or STAGING.exists():
        raise ValueError('Target or retained partial already exists; no automatic replacement/resume')
    PARENT.mkdir(parents=True, exist_ok=True)
    if shutil.disk_usage(PARENT).free < 20 * 1024 ** 3:
        raise ValueError('At least20GiB free staging storage required')
    marker = STATE / 'started.json'
    descriptor = os.open(marker, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, 'w') as stream:
        json.dump({'started_at': datetime.now(timezone.utc).isoformat(), 'checkpoint_digest': manifest['checkpoint_digest'], 'hard_max_seconds': LIMIT_SECONDS, 'hard_max_tensor_bytes': LIMIT_BYTES}, stream)
    STAGING.mkdir(mode=0o700)
    started = time.monotonic()
    receipt = {'schema_version': '1.0.0', 'started_at': datetime.now(timezone.utc).isoformat(),
               'scope': 'Anonymous public CPU-only checkpoint download/hash staging; no GPU/model import, inference, external paid call or credentials.',
               'model_id': MODEL, 'upstream_revision': REVISION,
               'checkpoint_digest': manifest['checkpoint_digest'], 'target': str(TARGET),
               'tensor_budget_bytes': LIMIT_BYTES, 'wall_budget_seconds': LIMIT_SECONDS,
               'tensor_bytes_received': 0, 'retries': 0, 'files': [], 'passed': False}
    def deadline(_signum, _frame):
        raise TimeoutError('Global20minute SR staging deadline')
    old = signal.signal(signal.SIGALRM, deadline)
    signal.alarm(LIMIT_SECONDS)
    try:
        for row in config['files']:
            target = STAGING / row['file']; target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(row['text'].encode('utf8'))
        with httpx.Client(timeout=httpx.Timeout(30, connect=15), trust_env=False, follow_redirects=True,
                          headers={'Accept-Encoding': 'identity', 'User-Agent': 'Tulshe-bounded-public-snapshot-staging/1.0'}) as client:
            for row in tensors:
                url = f'https://huggingface.co/{MODEL}/resolve/{REVISION}/{row["path"]}'
                target = STAGING / row['path']; target.parent.mkdir(parents=True, exist_ok=True)
                partial = target.with_name(target.name + '.partial')
                sha = hashlib.sha256(); count = 0; item_started = time.monotonic()
                with client.stream('GET', url) as response:
                    if response.status_code != 200 or response.url.scheme != 'https' or response.request.headers.get('authorization'):
                        raise ValueError('Anonymous HTTPS tensor download unavailable')
                    with partial.open('xb') as stream:
                        for chunk in response.iter_bytes(chunk_size=4 * 1024 ** 2):
                            if time.monotonic() - started >= LIMIT_SECONDS:
                                raise TimeoutError('Global20minute SR staging deadline')
                            count += len(chunk); receipt['tensor_bytes_received'] += len(chunk)
                            if count > row['size_bytes'] or receipt['tensor_bytes_received'] > LIMIT_BYTES:
                                raise ValueError('Declared tensor/global byte ceiling exceeded')
                            stream.write(chunk); sha.update(chunk)
                            atomic(STATE / 'progress.json', {**receipt, 'active_path': row['path'], 'active_file_bytes': count, 'elapsed_seconds': time.monotonic() - started})
                if count != row['size_bytes'] or sha.hexdigest() != row['sha256']:
                    raise ValueError('Pinned tensor SHA256 or size failed')
                partial.rename(target)
                receipt['files'].append({**row, 'anonymous_https': True, 'verified': True, 'wall_seconds': time.monotonic() - item_started})
                atomic(STATE / 'progress.json', receipt)
                print(json.dumps({'verified': row['path'], 'size_bytes': count, 'elapsed_seconds': time.monotonic() - started}), flush=True)
        (STAGING / 'snapshot-manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')
        for row in manifest['files']:
            (STAGING / row['path']).chmod(0o444)
        (STAGING / 'snapshot-manifest.json').chmod(0o444)
        STAGING.rename(TARGET)
        receipt.update(passed=True, manifest=manifest, total_checkpoint_bytes=sum(row['size_bytes'] for row in manifest['files']), gpu_calls=0, model_imports=0)
    except BaseException as exc:
        receipt['error_class'] = type(exc).__name__
        raise
    finally:
        signal.alarm(0); signal.signal(signal.SIGALRM, old)
        receipt['completed_at'] = datetime.now(timezone.utc).isoformat()
        receipt['wall_seconds'] = time.monotonic() - started
        receipt['download_controller_sha256'] = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
        atomic(OUT / 'receipt.json', receipt)
        atomic(STATE / 'progress.json', receipt)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run', action='store_true')
    args = parser.parse_args()
    if args.run:
        run()
    else:
        manifest, _config, tensors = plan()
        print(json.dumps({'checkpoint_digest': manifest['checkpoint_digest'], 'tensor_files': len(tensors), 'files': len(manifest['files']), 'tensor_bytes': sum(row['size_bytes'] for row in tensors), 'target': str(TARGET), 'downloads': 0}, indent=2))
