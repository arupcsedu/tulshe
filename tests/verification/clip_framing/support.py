"""Import-safe source/PG/path custody and existing generic cleanup helpers."""
from pathlib import Path
import json
import os
import re
import stat

from tests.verification.cpu_http_model.support import (
    file_hash, free_port, port_released, resolve_node, source_snapshot,
    stop, utc, write_json)

ROOT = Path(__file__).resolve().parents[3]
OWNED = ('tests/verification/clip_framing', 'apps/web/tests/clip-framing.browser.spec.ts')


def released():
    if os.environ.get('TULSHE_CLIP_FRAMING_EXECUTION_RELEASE') != '1':
        raise RuntimeError('Explicit committed clip-framing execution release required')


def sources():
    return source_snapshot(extra_paths=OWNED)


def private_file(path):
    path = Path(path)
    value = path.lstat()
    if not stat.S_ISREG(value.st_mode) or value.st_uid != os.getuid() or value.st_mode & 0o077:
        raise RuntimeError('An exact owned private regular file is required')
    return path


def folder_guard(folder):
    folder = Path(folder)
    if (not folder.is_absolute() or folder.is_symlink()
            or folder.parent != ROOT / '.data/clip-framing'
            or not re.fullmatch(r'[0-9]{8}T[0-9]{6}Z-[0-9a-f]{8}', folder.name)):
        raise RuntimeError('Unique private clip-framing folder required')
    current = folder
    while current != ROOT:
        if current.is_symlink():raise RuntimeError('Fixture paths cannot traverse symlinks')
        current = current.parent
    value = folder.stat()
    if value.st_uid != os.getuid() or value.st_mode & 0o077:
        raise RuntimeError('Fixture folder custody mismatch')
    return folder


def database_custody():
    """Validate explicit owned DSN and receipt without any app import."""
    from psycopg.conninfo import conninfo_to_dict
    base = os.environ.get('TULSHE_VERIFY_DATABASE_URL', '')
    parsed = conninfo_to_dict(base)
    if (parsed.get('host') != '127.0.0.1' or parsed.get('hostaddr') not in {None, '127.0.0.1'}
            or not parsed.get('port', '').isdigit() or not 1 <= int(parsed['port']) <= 65535
            or int(parsed['port']) in {55432, 5432} or parsed.get('dbname') != 'cpu_qa'
            or parsed.get('user') != 'cpu_qa'
            or any(parsed.get(k) for k in ['options', 'service', 'servicefile'])):
        raise RuntimeError('Only the explicit fresh owned loopback PG is permitted')
    receipt = json.loads(private_file(os.environ['TULSHE_CLIP_FRAMING_PG_RECEIPT']).read_text())
    if (receipt.get('ready') is not True or receipt.get('observed_loopback_binding_verified') is not True
            or receipt.get('main_database_touched') is not False
            or receipt.get('loopback_port') != int(parsed['port'])
            or not re.fullmatch(r'[0-9a-f]{24}', receipt.get('nonce', ''))
            or receipt.get('name') != 'tulshe-cpu-pg-' + receipt['nonce']
            or not re.fullmatch(r'[0-9a-f]{64}', receipt.get('container_id', ''))
            or not re.fullmatch(r'[0-9a-f]{64}', receipt.get('network_id', ''))
            or not re.fullmatch(r'[0-9]+', receipt.get('system_identifier', ''))
            or any(receipt.get(k) is not False for k in ['container_removed', 'volume_removed', 'network_removed'])):
        raise RuntimeError('Active PG custody receipt mismatch')
    return base, receipt


def child_guard(folder):
    """Everything below precedes imports of config/db/API/worker/model modules."""
    released()
    folder = folder_guard(folder)
    from psycopg.conninfo import conninfo_to_dict
    import psycopg
    base, receipt = database_custody()
    schema = os.environ.get('TULSHE_EDITOR_ENVELOPE_SCHEMA', '')
    if not re.fullmatch(r'qa_editor_envelope_[0-9a-f]{24}', schema):
        raise RuntimeError('Exact compatibility schema required')
    expected = {**conninfo_to_dict(base), 'options': '-csearch_path=' + schema, 'connect_timeout': '5'}
    if conninfo_to_dict(os.environ.get('DATABASE_URL', '')) != expected:
        raise RuntimeError('Child database escaped its exact owned schema')
    scratch = Path('/dev/shm') / ('qa-editor-envelope-' + schema.removeprefix('qa_editor_envelope_'))
    wanted = {'TULSHE_DATA_ROOT': str(folder / 'data'), 'TULSHE_OBJECT_ENCRYPTION': '1',
        'TULSHE_SIGNING_KEY_FILE': str(folder / 'signing.key'),
        'TULSHE_CRYPTO_KEYRING_FILE': str(folder / 'keys'),
        'TULSHE_TRAINED_REGISTRY': str(folder / 'registry'),
        'TULSHE_PRIVATE_REGISTRY_ROOT': str(folder / 'private-registry'),
        'TULSHE_LINEAGE_ROOT': str(folder / 'lineage'),
        'TULSHE_EDITOR_ENVELOPE_EXECUTION_RELEASE': '1',
        'TULSHE_PLAINTEXT_TMPDIR': str(scratch), 'TULSHE_DECODE_TMPDIR': str(scratch / 'decode'),
        'TMPDIR': str(scratch / 'tmp'), 'TULSHE_TEMPORAL_ADDRESS': '127.0.0.1:1',
        'TULSHE_DECODE_MODE': 'host', 'TULSHE_PROFILE': 'cpu-dev',
        'CUDA_VISIBLE_DEVICES': '', 'NVIDIA_VISIBLE_DEVICES': 'void'}
    if any(os.environ.get(k) != v for k, v in wanted.items()):
        raise RuntimeError('Child encryption/path/CPU boundaries changed')
    private_file(folder / 'signing.key')
    if scratch.is_symlink() or scratch.stat().st_uid != os.getuid() or scratch.stat().st_mode & 0o077:
        raise RuntimeError('Private RAM scratch required')
    for feature in ('TEXT','SGLANG_TEXT','TRAINED','IMAGE','MEDIA','MUSIC','VIDEO','EFFECTS',
                    'RESEARCH','RESEARCH_WEB','RESEARCH_MODEL','PROVIDER','PRETRAINED',
                    'PRIVATE_ADAPTER_FIXTURE','CALCULATOR','CALCULATOR_FIXTURE','FIXED_JSON_FIXTURE'):
        if os.environ.get('TULSHE_' + feature + '_ENABLED') != '0':
            raise RuntimeError('Model/provider flags must stay off')
    with psycopg.connect(base, autocommit=True) as conn:
        if conn.execute('SELECT system_identifier::text FROM pg_control_system()').fetchone()[0] != receipt['system_identifier']:
            raise RuntimeError('Live PG identity differs from owned receipt')
    return base, folder, scratch
