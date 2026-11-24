"""Independent pins and custody helpers; importing this module starts nothing."""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess

ROOT = Path(__file__).resolve().parents[3]
MAIN = Path('/raid/arup/tulshe')
BASE = Path('/raid/arup/.cache/tulshe-models/SmolLM2-135M')
EXPERIMENT = MAIN / '.data/pretrained-smoke/final-source/full'
MODEL = 'HuggingFaceTB/SmolLM2-135M'
REVISION = '93efa2f097d58c2a74874c7e644dbc9b0cee75a2'
BASE_DIGEST = '41ba402c79f59abd6ae1b20f376fdc654bb6974d4eee3f435e83990aef258f81'
ADAPTER = '4695f5b9e9db7da5d3bb4ef47bb36708603b3163b3dba49ab8fa6340426470bb'
DATASET = 'dd97d45f4024b1fe49fe932342ce3f3ed0a4fded4b748c7b98eb1db828e58584'
IMAGE = 'vllm/vllm-openai@sha256:0d152595cd940ea1e0890fa190a37b7a86e3f7f0f5048ac3e2e4c14529fea833'
PUBLIC_OLD = ('serve_pretrained.py', 'pretrained.py', 'pipeline.py')
PUBLIC_NEW = PUBLIC_OLD + ('__init__.py', 'serving_http.py')
PRIVATE_OLD = ('serve_private.py', 'serve_pretrained.py', 'pretrained.py',
               'pipeline.py', 'lineage.py', '__init__.py')
PRIVATE_NEW = PRIVATE_OLD + ('serving_http.py',)


def utc():
    return datetime.now(timezone.utc).isoformat()


def packed(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode()


def digest(value):
    return hashlib.sha256(packed(value)).hexdigest()


def file_hash(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def write_json(path, value):
    path = Path(path)
    temporary = path.with_name(path.name + '.tmp')
    temporary.write_text(json.dumps(value, indent=2, default=str) + '\n')
    temporary.chmod(0o600)
    temporary.replace(path)


def source_snapshot(extra_paths=()):
    """Only repository source, never ignored weights, keys or runtime content."""
    raw = subprocess.check_output(['git', 'ls-files', '-z'], cwd=ROOT)
    paths = {name.decode() for name in raw.split(b'\0') if name}
    for parent in [ROOT / 'tests/verification/cpu_http_model']:
        paths.update(str(p.relative_to(ROOT)) for p in parent.rglob('*')
                     if p.is_file() and '__pycache__' not in p.parts)
    paths.update(['apps/web/playwright.cpu-http-model.config.ts',
                  'apps/web/tests/browser/backend-cpu-http-model.spec.ts'])
    for relative in extra_paths:
        candidate = ROOT / relative
        if candidate.is_dir():
            paths.update(str(p.relative_to(ROOT)) for p in candidate.rglob('*')
                         if p.is_file() and '__pycache__' not in p.parts)
        else:
            paths.add(str(candidate.relative_to(ROOT)))
    return {name: file_hash(ROOT / name) for name in sorted(paths)
            if (ROOT / name).is_file()}


def free_port():
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        return sock.getsockname()[1]


def port_released(port):
    with socket.socket() as sock:
        return sock.connect_ex(('127.0.0.1', port)) != 0


def stop(process):
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=15)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)
    return process.poll() is not None


def resolve_node():
    selected = shutil.which('node')
    node = Path(selected) if selected else MAIN / '.tools/node-v22.23.5-linux-x64/bin/node'
    node = node.resolve()
    if not node.is_file() or not os.access(node, os.X_OK):
        raise RuntimeError('The existing executable Node v22.23.5 is required')
    result = subprocess.run([str(node), '--version'], capture_output=True, text=True,
                            check=True, timeout=5)
    if result.stdout.strip() != 'v22.23.5':
        raise RuntimeError('The selected Node must be exactly v22.23.5')
    return node


def disposable_dsn():
    from psycopg.conninfo import conninfo_to_dict
    value = os.environ.get('TULSHE_VERIFY_DATABASE_URL')
    if not value:
        raise RuntimeError('An explicit owned TULSHE_VERIFY_DATABASE_URL is required')
    parsed = conninfo_to_dict(value)
    if (parsed.get('host') not in {'127.0.0.1', 'localhost'}
            or not parsed.get('port', '').isdigit()
            or not 1 <= int(parsed['port']) <= 65535
            or int(parsed['port']) == 55432
            or parsed.get('options')):
        raise RuntimeError('Only an explicit disposable loopback database is allowed')
    return value


def released():
    if os.environ.get('TULSHE_CPU_HTTP_MODEL_EXECUTION_RELEASE') != '1':
        raise RuntimeError('The real CPU model campaign has not been explicitly released')


def child_custody(folder):
    from psycopg.conninfo import conninfo_to_dict
    from services.api import config
    schema = os.environ['TULSHE_CPU_HTTP_MODEL_SCHEMA']
    if not re.fullmatch(r'qa_cpu_http_browser_[0-9a-f]{24}', schema):
        raise RuntimeError('Invalid disposable CPU-model schema')
    if (conninfo_to_dict(config.DATABASE_URL).get('options') != '-csearch_path=' + schema
            or config.ROOT != ROOT or config.DATA_ROOT != Path(folder).resolve()):
        raise RuntimeError('The child API does not own its source/data/schema')
    for key, value in {'TULSHE_TRAINED_REGISTRY': 'public',
                       'TULSHE_PRIVATE_REGISTRY_ROOT': 'private',
                       'TULSHE_LINEAGE_ROOT': 'lineage'}.items():
        if Path(os.environ[key]).resolve() != (Path(folder) / value).resolve():
            raise RuntimeError('A registry escaped disposable custody')
    if os.environ.get('TULSHE_TEMPORAL_ADDRESS') != '127.0.0.1:1':
        raise RuntimeError('Temporal must be disabled for this ordinary CPU worker')
