"""Import-safe custody gates; no app/model imports, connections or processes."""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess

ROOT = Path(__file__).resolve().parents[3]
SCHEMA_PATTERN = r'qa_workspace_documents_[0-9a-f]{24,32}'
RELEASE = 'TULSHE_WORKSPACE_DOCUMENTS_EXECUTION_RELEASE'


def utc():
    return datetime.now(timezone.utc).isoformat()


def file_hash(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def write_json(path, value):
    path = Path(path)
    temporary = path.with_name(path.name + '.new')
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(descriptor, 'w') as stream:
            stream.write(json.dumps(value, indent=2, ensure_ascii=False) + '\n')
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def released():
    if os.environ.get(RELEASE) != '1':
        raise RuntimeError('Workspace-documents execution requires explicit coordinator release')


def private_file(path, *, maximum=1024 * 1024):
    path = Path(path)
    info = path.lstat()
    if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
            or info.st_mode & 0o077 or info.st_size > maximum):
        raise RuntimeError('An owned private bounded regular file is required')
    return path


def disposable_dsn():
    """Validate the explicit base DSN without making a database connection."""
    from psycopg.conninfo import conninfo_to_dict
    value = os.environ.get('TULSHE_VERIFY_DATABASE_URL')
    if not value:
        raise RuntimeError('An explicit owned PostgreSQL DSN is required')
    parsed = conninfo_to_dict(value)
    if (parsed.get('host') not in {'127.0.0.1', 'localhost'}
            or parsed.get('hostaddr') not in {None, '127.0.0.1'}
            or not parsed.get('port', '').isdigit()
            or not 1 <= int(parsed['port']) <= 65535
            or int(parsed['port']) == 55432
            or any(parsed.get(key) for key in ('options', 'service', 'servicefile'))
            or parsed.get('dbname') != 'cpu_qa' or parsed.get('user') != 'cpu_qa'):
        raise RuntimeError('Only the explicit fresh owned loopback PostgreSQL is allowed')
    receipt_path = os.environ.get('TULSHE_WORKSPACE_DOCUMENTS_PG_RECEIPT')
    if not receipt_path:
        raise RuntimeError('The coordinator-owned PostgreSQL custody receipt is required')
    receipt = json.loads(private_file(receipt_path, maximum=65536).read_text())
    if (receipt.get('ready') is not True
            or receipt.get('observed_loopback_binding_verified') is not True
            or receipt.get('main_database_touched') is not False
            or receipt.get('loopback_port') != int(parsed['port'])
            or not re.fullmatch(r'[0-9a-f]{24}', receipt.get('nonce', ''))
            or receipt.get('name') != 'tulshe-cpu-pg-' + receipt['nonce']
            or not re.fullmatch(r'[0-9a-f]{64}', receipt.get('container_id', ''))
            or not re.fullmatch(r'[0-9a-f]{64}', receipt.get('network_id', ''))
            or not re.fullmatch(r'[0-9]+', receipt.get('system_identifier', ''))
            or any(receipt.get(key) is not False for key in
                   ('container_removed', 'volume_removed', 'network_removed'))):
        raise RuntimeError('The PostgreSQL custody receipt does not bind the active owned instance')
    return value, receipt


def run_folder(path):
    """Reject source, main data and symlink custody before child app import."""
    path = Path(path)
    expected = ROOT / '.data' / 'workspace-documents'
    if (not path.is_absolute() or path.is_symlink()
            or path.resolve().parent != expected.resolve()
            or not re.fullmatch(r'[0-9]{8}T[0-9]{6}Z-[0-9a-f]{8}', path.name)):
        raise RuntimeError('A unique run-local workspace-documents folder is required')
    current = path
    while current != ROOT:
        if current.is_symlink():
            raise RuntimeError('Run custody cannot traverse symlinks')
        current = current.parent
    if path.exists():
        info = path.stat()
        if info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise RuntimeError('The owned run folder must be private')
    return path


def child_custody(folder):
    """Run before imports that could initialize application database state."""
    released()
    folder = run_folder(folder)
    from psycopg.conninfo import conninfo_to_dict
    schema = os.environ.get('TULSHE_WORKSPACE_DOCUMENTS_SCHEMA', '')
    if not re.fullmatch(SCHEMA_PATTERN, schema):
        raise RuntimeError('The child needs its exact disposable schema')
    parsed = conninfo_to_dict(os.environ.get('DATABASE_URL', ''))
    base, _ = disposable_dsn()
    expected = conninfo_to_dict(base)
    if parsed != {**expected, 'options': '-csearch_path=' + schema}:
        raise RuntimeError('The child database escaped explicit disposable custody')
    required = {
        'TULSHE_PROFILE': 'cpu-dev', 'TULSHE_OBJECT_ENCRYPTION': '1',
        'TULSHE_TEMPORAL_ADDRESS': '127.0.0.1:1',
        'NVIDIA_VISIBLE_DEVICES': 'void', 'CUDA_VISIBLE_DEVICES': '',
        'TULSHE_DECODE_MODE': 'host', 'TULSHE_SAFETY_MODE': 'development',
    }
    if any(os.environ.get(key) != value for key, value in required.items()):
        raise RuntimeError('The child environment does not preserve required isolation flags')
    if not re.fullmatch(r'[0-9a-f]{64}', os.environ.get('TULSHE_SIGNING_KEY', '')):
        raise RuntimeError('The child requires its fresh private signing credential')
    owned_paths = {
        'TULSHE_DATA_ROOT': folder / 'data',
        'TULSHE_CRYPTO_KEYRING_FILE': folder / 'keys.json',
        'TULSHE_TEXT_ATTEMPT_DB': folder / 'attempts.sqlite',
        'TULSHE_TRAINED_REGISTRY': folder / 'public-registry',
        'TULSHE_PRIVATE_REGISTRY_ROOT': folder / 'private-registry',
        'TULSHE_LINEAGE_ROOT': folder / 'lineage',
        'TULSHE_DECODE_RUNTIME_FILE': folder / 'decode-runtime.json',
    }
    for key, path in owned_paths.items():
        raw = Path(os.environ.get(key, '/missing'))
        if raw.is_symlink() or raw.resolve() != path.resolve():
            raise RuntimeError('An application path escaped the private run folder: ' + key)
    scratch = Path('/dev/shm') / ('qa-workspace-documents-' + schema.removeprefix('qa_workspace_documents_'))
    if scratch.is_symlink() or not scratch.is_dir() or scratch.stat().st_uid != os.getuid() or scratch.stat().st_mode & 0o077:
        raise RuntimeError('The exact owned private memory-backed scratch is required')
    for name, expected in {'TULSHE_PLAINTEXT_TMPDIR': scratch,
                           'TULSHE_DECODE_TMPDIR': scratch / 'decode',
                           'TMPDIR': scratch / 'tmp'}.items():
        if Path(os.environ.get(name, '/missing')).resolve() != expected.resolve():
            raise RuntimeError('A plaintext staging path escaped owned memory custody')
    if os.environ.get('TULSHE_DECODE_CONCURRENCY') != '1':
        raise RuntimeError('Only one bounded owned decoder may run at a time')
    return schema


def source_snapshot():
    """Tracked source plus explicit QA files; no ignored keys or runtime data."""
    raw = subprocess.check_output(['git', 'ls-files', '-z', '--cached', '--others',
                                   '--exclude-standard'], cwd=ROOT)
    paths = {name.decode() for name in raw.split(b'\0') if name}
    paths.update(str(path.relative_to(ROOT)) for path in Path(__file__).parent.rglob('*')
                 if path.is_file() and '__pycache__' not in path.parts)
    paths.update(['apps/web/playwright.workspace-documents.config.ts',
                  'apps/web/tests/browser/backend-workspace-documents.spec.ts'])
    return {name: file_hash(ROOT / name) for name in sorted(paths)
            if (ROOT / name).is_file()}
