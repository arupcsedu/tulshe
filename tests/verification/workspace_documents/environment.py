"""Construct private child environment only; no directories or processes created."""
from pathlib import Path
import os
import secrets


def child_environment(folder, schema, ports, dsn, scratch):
    from psycopg.conninfo import make_conninfo
    folder, scratch = Path(folder), Path(scratch)
    value = {key: part for key, part in os.environ.items() if key in {
        'PATH', 'HOME', 'USER', 'LOGNAME', 'LANG', 'LC_ALL', 'TZ', 'CI',
        'PLAYWRIGHT_BROWSERS_PATH', 'TULSHE_VERIFY_DATABASE_URL',
        'TULSHE_WORKSPACE_DOCUMENTS_PG_RECEIPT', 'TULSHE_WORKSPACE_DOCUMENTS_EXECUTION_RELEASE',
    }}
    value.update({
        'DATABASE_URL': make_conninfo(dsn, options='-csearch_path=' + schema),
        'TULSHE_WORKSPACE_DOCUMENTS_SCHEMA': schema,
        'TULSHE_WORKSPACE_DOCUMENTS_RUN_FOLDER': str(folder),
        'TULSHE_WORKSPACE_DOCUMENTS_SCRATCH': str(scratch),
        'TULSHE_WORKSPACE_DOCUMENTS_FIXTURE': str(folder / 'fixture.json'),
        'TULSHE_WORKSPACE_DOCUMENTS_WEB': 'http://127.0.0.1:' + str(ports['web']),
        'TULSHE_WORKSPACE_DOCUMENTS_OUTPUT': str(folder / 'browser-output'),
        'TULSHE_WORKSPACE_DOCUMENTS_REPORT': str(folder / 'browser-report.json'),
        'NODE_DISABLE_COMPILE_CACHE': '1',
        'PWTEST_CACHE_DIR': str(folder / 'playwright-transform-cache'),
        'TULSHE_PROFILE': 'cpu-dev', 'TULSHE_DATA_ROOT': str(folder / 'data'),
        'TULSHE_SIGNING_KEY': secrets.token_hex(32),
        'TULSHE_OBJECT_ENCRYPTION': '1', 'TULSHE_CRYPTO_KEYRING_FILE': str(folder / 'keys.json'),
        'TULSHE_STORAGE_BACKEND': 'local', 'TULSHE_WRITER_FENCE_REQUIRED': '0',
        'TULSHE_TRAINED_REGISTRY': str(folder / 'public-registry'),
        'TULSHE_PRIVATE_REGISTRY_ROOT': str(folder / 'private-registry'),
        'TULSHE_LINEAGE_ROOT': str(folder / 'lineage'),
        'TULSHE_WEB_ORIGIN': 'http://127.0.0.1:' + str(ports['web']),
        'TULSHE_TEXT_ATTEMPT_DB': str(folder / 'attempts.sqlite'),
        'TULSHE_TEXT_RUNTIME_FILE': str(folder / 'disabled-text-runtime.json'),
        'TULSHE_TEXT_TOKEN_FILE': str(folder / 'disabled-text-token'),
        'TULSHE_RESEARCH_RUNTIME_FILE': str(folder / 'disabled-research-runtime.json'),
        'TULSHE_RESEARCH_TOKEN_FILE': str(folder / 'disabled-research-token'),
        'TULSHE_TEMPORAL_ADDRESS': '127.0.0.1:1', 'TEMPORAL_ADDRESS': '127.0.0.1:1',
        'TULSHE_DECODE_MODE': 'host', 'TULSHE_DECODE_RUNTIME_FILE': str(folder / 'decode-runtime.json'),
        'TULSHE_DECODE_TMPDIR': str(scratch / 'decode'), 'TULSHE_DECODE_CONCURRENCY': '1',
        'TULSHE_PLAINTEXT_TMPDIR': str(scratch), 'TMPDIR': str(scratch / 'tmp'),
        'TULSHE_SAFETY_MODE': 'development', 'CUDA_VISIBLE_DEVICES': '', 'NVIDIA_VISIBLE_DEVICES': 'void',
        'HF_HUB_OFFLINE': '1', 'TRANSFORMERS_OFFLINE': '1',
        'PYTHONUNBUFFERED': '1', 'PYTHONDONTWRITEBYTECODE': '1',
    })
    for feature in ('TEXT', 'SGLANG_TEXT', 'TRAINED', 'IMAGE', 'MEDIA', 'MUSIC', 'VIDEO',
                    'EFFECTS', 'RESEARCH', 'RESEARCH_WEB', 'RESEARCH_MODEL', 'PROVIDER',
                    'PRETRAINED', 'PRIVATE_ADAPTER_FIXTURE', 'CALCULATOR',
                    'CALCULATOR_FIXTURE', 'FIXED_JSON_FIXTURE'):
        value['TULSHE_' + feature + '_ENABLED'] = '0'
    return value
