"""Released 500/520-MiB account portability campaign on explicitly owned resources.

This entry point never creates PostgreSQL or selects a fallback DSN. Its caller
owns final disposal of the dedicated database container/volume/network.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from tests.verification.account_export_envelope.support import (
    MAIN, OWNED, ProcessSampler, disposable_dsn, file_hash, free_port,
    port_released, released, resolve_node, sources, stop, utc, write_json)


def decoder_pin():
    """Local source and cached-image inspection only; no pulls or rebuilds."""
    selected = Path(os.environ['TULSHE_ACCOUNT_EXPORT_DECODE_RUNTIME_FILE'])
    path = selected.resolve()
    if not path.is_file() or selected.is_symlink():
        raise RuntimeError('An explicit existing offline decoder pin is required')
    value = json.loads(path.read_text())
    if value.get('version') != 1 or value.get('policy') != 'decode-cell-v1':
        raise RuntimeError('Unsupported offline decoder pin')
    expected = {'services/asset_processing/worker.py', 'infra/sandbox/Dockerfile',
                'infra/sandbox/fonts.conf'}
    if set(value.get('source_sha256', {})) != expected:
        raise RuntimeError('The decoder source closure is incomplete')
    for name, digest in value['source_sha256'].items():
        if file_hash(ROOT / name) != digest:
            raise RuntimeError('Pinned offline decoder source changed')
    result = subprocess.run(['docker', 'image', 'inspect', value['image_id']],
                            capture_output=True, text=True, timeout=10, check=True)
    image = json.loads(result.stdout)
    if len(image) != 1 or image[0]['Id'] != value['image_id']:
        raise RuntimeError('The exact pinned decoder image is not cached')
    return path, value


def absent_owned_decoder(result, name):
    """Accept only Docker's exact absent-name diagnostic, regardless of casing.

    A daemon/permission/transport error cannot prove container absence. The
    expected random fixture name stays case-sensitive, and a second diagnostic
    line or nonempty inspect result fails closed.
    """
    if result.returncode != 1 or not re.fullmatch(r'tulshe-decode-[0-9a-f]{24}', name):
        return False
    try:
        if json.loads(result.stdout) != []:
            return False
    except (TypeError, ValueError):
        return False
    prefix = r'(?i:(?:error(?: response from daemon)?:\s*)?no such (?:object|container):\s*)'
    return re.fullmatch(prefix + re.escape(name), result.stderr.strip()) is not None


def cleanup_decoders(folder, scratch, image):
    custody = folder / 'decoder-custody.json'
    rows = json.loads(custody.read_text()) if custody.is_file() else []
    if len(rows) > 26:
        raise RuntimeError('Unexpected decoder custody cardinality')
    remaining = []
    for row in rows:
        name = row['name']
        if row['image_id'] != image:
            raise RuntimeError('Decoder custody image changed')
        result = subprocess.run(['docker', 'inspect', name], capture_output=True,
                                text=True, timeout=5)
        if result.returncode:
            # A --rm decoder normally no longer exists. Distinguish daemon
            # failure from absence without claiming cleanup from an error.
            if not absent_owned_decoder(result, name):
                raise RuntimeError('Cannot verify owned decoder absence')
            continue
        value = json.loads(result.stdout)[0]
        mounts = value.get('Mounts', [])
        owned = (value['Image'] == image
                 and value['HostConfig']['NetworkMode'] == 'none'
                 and not value['HostConfig'].get('DeviceRequests')
                 and any(Path(mount['Source']).resolve().is_relative_to(scratch / 'decode')
                         and mount['Destination'] == '/inputs' and not mount['RW'] for mount in mounts))
        if not owned:
            raise RuntimeError('Refusing to remove an unverified decoder container')
        subprocess.run(['docker', 'rm', '--force', name], check=True,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10)
        check = subprocess.run(['docker', 'inspect', name], capture_output=True, text=True, timeout=5)
        if check.returncode == 0:
            remaining.append(name)
        elif not absent_owned_decoder(check, name):
            raise RuntimeError('Cannot verify removal of the exact owned decoder')
    return {'invocations_recorded': len(rows), 'remaining_owned_decoders': remaining,
            'disposal_scope': 'Exact recorded decoder name, cached image and owned read-only input mount only'}


def environment(folder, schema, ports, dsn, scratch, pin):
    """Build an account-specific child environment; does not start anything."""
    from psycopg.conninfo import make_conninfo
    env = {key: value for key, value in os.environ.items()
           if key in {'PATH', 'HOME', 'USER', 'LOGNAME', 'LANG', 'LC_ALL',
                      'LD_LIBRARY_PATH', 'XDG_CACHE_HOME', 'PLAYWRIGHT_BROWSERS_PATH'}}
    env.update(DATABASE_URL=make_conninfo(dsn, options='-csearch_path=' + schema, connect_timeout=5),
        TULSHE_VERIFY_DATABASE_URL=dsn, TULSHE_PROFILE='cpu-dev',
        TULSHE_DATA_ROOT=str(folder / 'data'), TULSHE_WEB_ORIGIN='http://127.0.0.1:' + str(ports['web']),
        TULSHE_SIGNING_KEY_FILE=str(folder / 'signing.key'), TULSHE_CRYPTO_KEYRING_FILE=str(folder / 'keys'),
        TULSHE_OBJECT_ENCRYPTION='1', TULSHE_SAFETY_MODE='development',
        TULSHE_STORAGE_BACKEND='local', TULSHE_WRITER_FENCE_REQUIRED='0',
        TULSHE_GPU_PROFILE='two-a100', CUDA_VISIBLE_DEVICES='', NVIDIA_VISIBLE_DEVICES='void',
        TULSHE_TRAINED_REGISTRY=str(folder / 'registry'),
        TULSHE_PRIVATE_REGISTRY_ROOT=str(folder / 'private-registry'), TULSHE_LINEAGE_ROOT=str(folder / 'lineage'),
        TULSHE_TEMPORAL_ADDRESS='127.0.0.1:1', TEMPORAL_ADDRESS='127.0.0.1:1',
        TULSHE_DECODE_MODE='host', TULSHE_DECODE_RUNTIME_FILE=str(pin),
        TULSHE_DECODE_TMPDIR=str(scratch / 'decode'), TULSHE_DECODE_CONCURRENCY='1',
        TULSHE_PLAINTEXT_TMPDIR=str(scratch), TMPDIR=str(scratch / 'tmp'),
        TULSHE_ACCOUNT_EXPORT_EXECUTION_RELEASE='1', TULSHE_ACCOUNT_EXPORT_SCHEMA=schema,
        TULSHE_ACCOUNT_EXPORT_FIXTURE=str(folder / 'fixture.json'),
        TULSHE_ACCOUNT_EXPORT_WEB='http://127.0.0.1:' + str(ports['web']),
        TULSHE_ACCOUNT_EXPORT_DOWNLOADS=str(scratch / 'downloads'),
        TULSHE_ACCOUNT_EXPORT_REPORT=str(folder / 'report.json'),
        TULSHE_ACCOUNT_EXPORT_OUTPUT=str(folder / 'test-output'),
        PYTHONPATH=str(ROOT), PYTHONDONTWRITEBYTECODE='1', PYTHONUNBUFFERED='1')
    for feature in ['TEXT', 'SGLANG_TEXT', 'TRAINED', 'IMAGE', 'MEDIA', 'MUSIC', 'VIDEO',
                    'EFFECTS', 'RESEARCH', 'RESEARCH_WEB', 'RESEARCH_MODEL', 'PROVIDER',
                    'PRETRAINED', 'PRIVATE_ADAPTER_FIXTURE', 'CALCULATOR', 'CALCULATOR_FIXTURE',
                    'FIXED_JSON_FIXTURE']:
        env['TULSHE_' + feature + '_ENABLED'] = '0'
    return env


def run(output=None):
    released()
    import httpx
    import psycopg
    from psycopg import sql
    os.umask(0o077)
    dsn = disposable_dsn()
    node = resolve_node()
    if subprocess.check_output(['git', 'diff', '--name-only', 'HEAD'], cwd=ROOT, text=True).strip():
        raise RuntimeError('Commit reviewed source before releasing the account-export campaign')
    for name in OWNED:
        path = ROOT / name
        files = [str(child.relative_to(ROOT)) for child in path.rglob('*')
                 if child.is_file() and '__pycache__' not in child.parts] if path.is_dir() else [name]
        subprocess.run(['git', 'ls-files', '--error-unmatch', *files], cwd=ROOT,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
    pin_path, pin = decoder_pin()
    deps = ROOT / 'apps/web/node_modules'
    if not deps.is_dir():
        raise RuntimeError('Prepare cached worktree Node dependencies before release')
    python = ROOT / '.venv/bin/python'
    if not python.is_file():
        python = MAIN / '.venv/bin/python'
    before = sources()
    if shutil.disk_usage('/dev/shm').free < 1536 * 1024 * 1024:
        raise RuntimeError('At least 1.5 GiB free private shared memory is required')
    if shutil.disk_usage(ROOT).free < 4 * 1024 ** 3:
        raise RuntimeError('At least 4 GiB free owned fixture disk is required')
    token = secrets.token_hex(12)
    schema = 'qa_account_export_' + token
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ') + '-' + token[:6]
    folder = ROOT / '.data/account-export-envelope' / stamp
    folder.mkdir(mode=0o700, parents=True)
    scratch = Path('/dev/shm') / ('qa-account-export-' + token)
    scratch.mkdir(mode=0o700)
    for subdir in ['downloads', 'decode', 'tmp']:
        (scratch / subdir).mkdir(mode=0o700)
    ports = {}
    for role in ['api', 'web']:
        value = free_port()
        while value in {*ports.values(), 8000, 5173, 55432, 18210}:
            value = free_port()
        ports[role] = value
    (folder / 'control.key').write_text(secrets.token_urlsafe(40))
    (folder / 'signing.key').write_text(secrets.token_urlsafe(48))
    local_pin = folder / 'decode-runtime.json'
    shutil.copyfile(pin_path, local_pin)
    env = environment(folder, schema, ports, dsn, scratch, local_pin)
    (folder / 'vite.mjs').write_text(
        'import {defineConfig} from ' + json.dumps(str(deps / 'vite/dist/node/index.js')) + ';'
        'import react from ' + json.dumps(str(deps / '@vitejs/plugin-react/dist/index.js')) + ';'
        'export default defineConfig({root:' + json.dumps(str(ROOT / 'apps/web')) +
        ',plugins:[react()],server:{host:"127.0.0.1",strictPort:true,port:' + str(ports['web']) +
        ',proxy:{"/v1":' + json.dumps('http://127.0.0.1:' + str(ports['api'])) + '}}});\n')
    out = {'schema_version': '1.0.0', 'passed': False, 'started_at': utc(),
        'source_commit': subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip(),
        'scope': 'Actual original 20-MiB synthetic text, real multipart browser resume, pinned offline full decode, encrypted objects, 500-MiB account ZIP and 520-MiB rejection; PostgreSQL/API/Vite/Chromium in own custody. Development safety is unqualified. No model/GPU/provider/native/mobile/concurrent-throughput qualification.',
        'schema': schema, 'ports': ports, 'scratch': str(scratch),
        'decoder_pin_sha256': file_hash(local_pin), 'decoder_image_id': pin['image_id'],
        'main_application_rows_modified': False, 'model_starts': 0, 'gpu_calls': 0,
        'provider_calls': 0, 'disposable_schema_removed': False,
        'owned_processes_stopped': False, 'plaintext_scratch_removed': False,
        'database_disposal_owner': 'Calling coordinator owns final dedicated PostgreSQL container/volume/network disposal'}
    handles, processes = [], []
    created = False
    sampler = ProcessSampler()
    sampler.start()
    deadline = time.monotonic() + 3600
    client = httpx.Client(timeout=45, trust_env=False,
                         headers={'X-Export-Fixture-Key': (folder / 'control.key').read_text().strip()})
    phase = 'schema'
    try:
        with psycopg.connect(dsn, autocommit=True, connect_timeout=5) as conn:
            conn.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(schema)))
        created = True
        def launch(role, command, cwd=ROOT):
            handle = (folder / (role + '.log')).open('w')
            handles.append(handle)
            process = subprocess.Popen(command, cwd=cwd, env=env, stdout=handle,
                                       stderr=subprocess.STDOUT, start_new_session=True)
            processes.append((role, process))
            sampler.add(role, process)
            return process
        phase = 'services'
        launch('api', [str(python), str(Path(__file__).resolve()), 'api', '--folder', str(folder), '--port', str(ports['api'])])
        launch('web', [str(node), str(deps / 'vite/bin/vite.js'), '--config', str(folder / 'vite.mjs')], ROOT / 'apps/web')
        ready_until = min(deadline - 120, time.monotonic() + 90)
        for url in ['http://127.0.0.1:' + str(ports['api']) + '/healthz',
                    'http://127.0.0.1:' + str(ports['web']) + '/']:
            while True:
                if any(process.poll() is not None for _, process in processes):
                    raise RuntimeError('An owned account fixture exited before readiness')
                try:
                    if client.get(url, timeout=2).status_code == 200:
                        break
                except httpx.HTTPError:
                    pass
                if time.monotonic() >= ready_until:
                    raise TimeoutError('Owned account fixture readiness expired')
                time.sleep(.1)
        phase = 'browser'
        browser = launch('browser', [str(node), str(deps / '@playwright/test/cli.js'), 'test',
            '--config', str(ROOT / 'apps/web/playwright.account-export-envelope.config.ts')], ROOT / 'apps/web')
        out['browser_exit_code'] = browser.wait(timeout=min(3360, deadline - time.monotonic() - 120))
        phase = 'canonical'
        response = client.get('http://127.0.0.1:' + str(ports['api']) + '/_fixture/evidence')
        response.raise_for_status()
        out['canonical'] = response.json()
        report = json.loads((folder / 'report.json').read_text())
        out['browser_stats'] = {key: report['stats'][key] for key in ['expected', 'unexpected', 'skipped', 'flaky']}
        out['checks'] = json.loads((folder / 'checks.json').read_text())
        canonical = out['canonical']
        assert len(canonical['assets']) == 26 and canonical['original_bytes'] == 520 * 1024 * 1024
        assert all(row.get('encrypted_at_rest') and row.get('full_offline_text_decode') for row in canonical['assets'])
        assert all(value == 0 for value in canonical['counts'].values()) and canonical['held_credits'] == 0
        assert canonical['unexpected_operations'] == [] and len(canonical['decoder_calls']) == 26
        assert canonical['remaining_export_scratch'] == canonical['remaining_decrypted_artifacts'] == []
        out['production_export_plaintext_empty_before_harness_cleanup'] = True
        out['passed'] = out['browser_exit_code'] == 0 and out['browser_stats'] == {
            'expected': 1, 'unexpected': 0, 'skipped': 0, 'flaky': 0} and len(out['checks']) == 7
    except BaseException as error:
        out.update(passed=False, failure_phase=phase, error_class=type(error).__name__)
        try:
            response = client.get('http://127.0.0.1:' + str(ports['api']) + '/_fixture/evidence', timeout=10)
            if response.status_code == 200:
                out['canonical'] = response.json()
        except Exception as evidence_error:
            out['canonical_error_class'] = type(evidence_error).__name__
    finally:
        # Stop exact Popen owners before observing/removing their recorded
        # descendants or decoder cells. No process-name/systemwide cleanup.
        for _, process in reversed(processes):
            stop(process)
        for handle in handles:
            handle.close()
        out['resource_metrics'] = sampler.close()
        out['descendant_cleanup'] = sampler.cleanup_owned_descendants()
        out['owned_processes_stopped'] = (all(process.poll() is not None for _, process in processes)
            and not out['descendant_cleanup']['remaining_owned_pids'])
        try:
            out['decoder_cleanup'] = cleanup_decoders(folder, scratch, pin['image_id'])
            out['owned_decoders_removed'] = not out['decoder_cleanup']['remaining_owned_decoders']
        except Exception as error:
            out.update(passed=False, decoder_cleanup_error_class=type(error).__name__)
        if created:
            try:
                with psycopg.connect(dsn, autocommit=True, connect_timeout=5) as conn:
                    conn.execute(sql.SQL('DROP SCHEMA {} CASCADE').format(sql.Identifier(schema)))
                    remains = conn.execute('SELECT 1 FROM pg_namespace WHERE nspname=%s', (schema,)).fetchone()
                out['disposable_schema_removed'] = remains is None
            except Exception as error:
                out.update(passed=False, schema_cleanup_error_class=type(error).__name__)
        client.close()
        out['ports_released'] = all(port_released(port) for port in ports.values())
        # Retain names/sizes for failures, never leave archive/original plaintext.
        out['plaintext_residual_before_disposal'] = [
            {'relative': str(path.relative_to(scratch)), 'bytes': path.stat().st_size}
            for path in scratch.rglob('*') if path.is_file() and not path.is_symlink()]
        try:
            shutil.rmtree(scratch)
            out['plaintext_scratch_removed'] = not scratch.exists()
        except Exception as error:
            out.update(passed=False, plaintext_cleanup_error_class=type(error).__name__)
        # Ciphertexts and ephemeral keys are disposable fixtures; diagnostic
        # receipts retain their SHA/size evidence without retaining content.
        if out['disposable_schema_removed']:
            shutil.rmtree(folder / 'data', ignore_errors=True)
            for name in ['keys', 'control.key', 'signing.key']:
                (folder / name).unlink(missing_ok=True)
        out['fixture_objects_removed'] = not (folder / 'data').exists()
        out.update(source_before=before, source_after=sources(), completed_at=utc())
        out['source_unchanged'] = out['source_before'] == out['source_after']
        required = ['disposable_schema_removed', 'owned_processes_stopped', 'owned_decoders_removed',
                    'ports_released', 'plaintext_scratch_removed', 'fixture_objects_removed', 'source_unchanged',
                    'production_export_plaintext_empty_before_harness_cleanup']
        out['passed'] = bool(out['passed'] and all(out.get(key) is True for key in required))
        out['diagnostics'] = {path.name: {'sha256': file_hash(path), 'bytes': path.stat().st_size}
            for path in folder.iterdir() if path.is_file() and path.suffix in {'.json', '.log'}
            and path.name not in {'fixture.json', 'result.json'}}
        # Fixture input contains its temporary control key. Remove it after the
        # exact resource cleanup, keeping only the independent original manifest.
        (folder / 'fixture.json').unlink(missing_ok=True)
        write_json(folder / 'result.json', out)
        if output:
            target = Path(output).resolve()
            if not target.is_relative_to(ROOT / '.data'):
                raise RuntimeError('Account receipts must remain in private owned .data')
            target.parent.mkdir(parents=True, exist_ok=True)
            write_json(target, out)
    print(json.dumps({'passed': out['passed'], 'private_logs': str(folder),
        'source_commit': out['source_commit'], 'checks': len(out.get('checks', [])),
        'failure_phase': out.get('failure_phase')}))
    if not out['passed']:
        raise SystemExit(1)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['api', 'run'])
    parser.add_argument('--folder', type=Path)
    parser.add_argument('--port', type=int)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    if args.action == 'api':
        from tests.verification.account_export_envelope.fixture import api
        api(args.folder, args.port)
    else:
        run(args.output)
