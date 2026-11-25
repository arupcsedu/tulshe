"""Explicitly released packet-4 coordinator; creates no database container itself."""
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
from tests.verification.editor_envelope.support import (
    DecoderCustody, MAIN, OWNED, approved_plan, disposable_dsn, file_hash,
    free_port, make_originals, port_released, released, resolve_node, sources,
    stop, utc, write_json)


def decoder_pin():
    selected = Path(os.environ['TULSHE_EDITOR_ENVELOPE_DECODE_RUNTIME_FILE'])
    if selected.is_symlink() or not selected.is_file():
        raise RuntimeError('An explicit existing regular decoder pin is required')
    value = json.loads(selected.read_text())
    expected = {'services/asset_processing/worker.py', 'infra/sandbox/Dockerfile',
                'infra/sandbox/fonts.conf'}
    if (value.get('version') != 1 or value.get('policy') != 'decode-cell-v1'
            or set(value.get('source_sha256', {})) != expected):
        raise RuntimeError('Unsupported or incomplete offline decoder pin')
    for name, digest in value['source_sha256'].items():
        if file_hash(ROOT / name) != digest:
            raise RuntimeError('Pinned decoder source changed')
    result = subprocess.run(['docker', 'image', 'inspect', value['image_id']],
                            capture_output=True, text=True, check=True, timeout=10)
    image = json.loads(result.stdout)
    if len(image) != 1 or image[0]['Id'] != value['image_id']:
        raise RuntimeError('The exact offline decoder image must already be cached')
    return selected.resolve(), value


def environment(folder, schema, ports, dsn, scratch, pin):
    from psycopg.conninfo import make_conninfo
    env = {key: value for key, value in os.environ.items()
           if key in {'PATH', 'HOME', 'USER', 'LOGNAME', 'LANG', 'LC_ALL',
                      'LD_LIBRARY_PATH', 'XDG_CACHE_HOME', 'PLAYWRIGHT_BROWSERS_PATH'}}
    env.update(DATABASE_URL=make_conninfo(dsn, options='-csearch_path=' + schema, connect_timeout=5),
        TULSHE_PROFILE='cpu-dev', TULSHE_DATA_ROOT=str(folder / 'data'),
        TULSHE_WEB_ORIGIN='http://127.0.0.1:' + str(ports['web']),
        TULSHE_SIGNING_KEY_FILE=str(folder / 'signing.key'),
        TULSHE_CRYPTO_KEYRING_FILE=str(folder / 'keys'), TULSHE_OBJECT_ENCRYPTION='1',
        TULSHE_SAFETY_MODE='development', TULSHE_STORAGE_BACKEND='local',
        TULSHE_WRITER_FENCE_REQUIRED='0', TULSHE_GPU_PROFILE='two-a100',
        CUDA_VISIBLE_DEVICES='', NVIDIA_VISIBLE_DEVICES='void',
        TULSHE_TRAINED_REGISTRY=str(folder / 'registry'),
        TULSHE_PRIVATE_REGISTRY_ROOT=str(folder / 'private-registry'),
        TULSHE_LINEAGE_ROOT=str(folder / 'lineage'),
        TULSHE_TEMPORAL_ADDRESS='127.0.0.1:1', TEMPORAL_ADDRESS='127.0.0.1:1',
        TULSHE_DECODE_MODE='host', TULSHE_DECODE_RUNTIME_FILE=str(pin),
        TULSHE_DECODE_TMPDIR=str(scratch / 'decode'), TULSHE_DECODE_CONCURRENCY='1',
        TULSHE_PLAINTEXT_TMPDIR=str(scratch), TMPDIR=str(scratch / 'tmp'),
        TULSHE_EDITOR_ENVELOPE_EXECUTION_RELEASE='1', TULSHE_EDITOR_ENVELOPE_SCHEMA=schema,
        TULSHE_EDITOR_ENVELOPE_FIXTURE=str(folder / 'fixture.json'),
        TULSHE_EDITOR_ENVELOPE_WEB='http://127.0.0.1:' + str(ports['web']),
        TULSHE_EDITOR_ENVELOPE_DOWNLOADS=str(scratch / 'downloads'),
        TULSHE_EDITOR_ENVELOPE_REPORT=str(folder / 'report.json'),
        TULSHE_EDITOR_ENVELOPE_OUTPUT=str(folder / 'test-output'),
        PYTHONPATH=str(ROOT), PYTHONDONTWRITEBYTECODE='1', PYTHONUNBUFFERED='1')
    for feature in ['TEXT', 'SGLANG_TEXT', 'TRAINED', 'IMAGE', 'MEDIA', 'MUSIC', 'VIDEO',
                    'EFFECTS', 'RESEARCH', 'RESEARCH_WEB', 'RESEARCH_MODEL', 'PROVIDER',
                    'PRETRAINED', 'PRIVATE_ADAPTER_FIXTURE', 'CALCULATOR',
                    'CALCULATOR_FIXTURE', 'FIXED_JSON_FIXTURE']:
        env['TULSHE_' + feature + '_ENABLED'] = '0'
    return env


def cleanup_decoders(folder, scratch, image):
    rows = []
    for path in [folder / 'decoder-custody.json', folder / 'media-verifier/decoder-custody.json']:
        if path.is_file():
            rows.extend(json.loads(path.read_text()))
    if len(rows) > 256 or len({row['name'] for row in rows}) != len(rows):
        raise RuntimeError('Unexpected decoder custody cardinality')
    remaining = []
    def absent(result, name):
        # Docker wording varies in capitalization. Accept only an explicit
        # exact-name absence; permission/daemon/transport errors remain failures.
        lines = [line.strip() for line in result.stderr.splitlines() if line.strip()]
        return (result.returncode != 0 and len(lines) == 1 and re.fullmatch(
            r'(?:(?:error|error response from daemon):\s*)?no such (?:object|container):\s*' + re.escape(name),
            lines[0], flags=re.IGNORECASE) is not None)
    for row in rows:
        if row['image_id'] != image:
            raise RuntimeError('Owned decoder image changed')
        result = subprocess.run(['docker', 'inspect', row['name']], capture_output=True,
                                text=True, timeout=5)
        if result.returncode:
            if not absent(result, row['name']):
                raise RuntimeError('Cannot prove exact decoder absence')
            continue
        value = json.loads(result.stdout)[0]
        owned = (value['Image'] == image and value['HostConfig']['NetworkMode'] == 'none'
                 and not value['HostConfig'].get('DeviceRequests')
                 and any(Path(mount['Source']).resolve().is_relative_to(scratch / 'decode')
                    and mount['Destination'] == '/inputs' and not mount['RW']
                    for mount in value.get('Mounts', [])))
        if not owned:
            raise RuntimeError('Refusing to remove a decoder outside exact fixture custody')
        subprocess.run(['docker', 'rm', '--force', row['name']], check=True,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10)
        check = subprocess.run(['docker', 'inspect', row['name']], capture_output=True,
                               text=True, timeout=5)
        if check.returncode == 0:
            remaining.append(row['name'])
        elif not absent(check, row['name']):
            raise RuntimeError('Cannot prove exact decoder removal')
    return {'recorded_invocations': len(rows), 'remaining_owned_decoders': remaining,
            'scope': 'Exact recorded names plus pinned image and private input mount; no prefix cleanup'}


def cleanup_concat_directories(folder):
    rows = []
    for path in [folder / 'concat-custody.json', folder / 'media-verifier/concat-custody.json']:
        if path.is_file():
            rows.extend(json.loads(path.read_text()))
    before, remaining = [], []
    for row in rows:
        path = Path(row['path'])
        if (path.parent != Path('/dev/shm') or not re.fullmatch(r'tulshe-concat-[a-zA-Z0-9_]+', path.name)
                or row['uid'] != os.getuid()):
            raise RuntimeError('Shared concat directory custody escaped its exact owner')
        if not path.exists():
            continue
        stat = path.lstat()
        if (path.is_symlink() or not path.is_dir() or stat.st_ino != row['inode']
                or stat.st_dev != row['device'] or stat.st_uid != row['uid']):
            raise RuntimeError('Refusing cleanup of a replaced concat directory')
        before.append(str(path))
        shutil.rmtree(path)
        if path.exists():
            remaining.append(str(path))
    return {'recorded_directories': len(rows), 'production_leftovers_before_harness_removal': before,
            'remaining_owned_directories': remaining,
            'scope': 'Only exact recorded TemporaryDirectory path, filesystem device/inode and owner'}


def verify_child(folder, scratch):
    released()
    from services.asset_processing.client import configuration
    from tests.verification.editor_envelope.verify import verify_outputs
    audit = folder / 'media-verifier'
    audit.mkdir(mode=0o700)
    custody = DecoderCustody(audit, scratch, configuration()['image_id'])
    custody.install()
    verify_outputs(folder, scratch, json.loads((folder / 'canonical.json').read_text()),
                   json.loads((folder / 'browser-receipt.json').read_text()))


def run(output=None):
    released()  # no ports, files, database, decoder inspection or media before this gate
    started = time.monotonic()
    plan_path, plan_hash, plan = approved_plan()
    import httpx
    import psycopg
    from psycopg import sql
    from tests.verification.account_export_envelope.support import ProcessSampler
    os.umask(0o077)
    dsn, node = disposable_dsn(), resolve_node()
    if subprocess.check_output(['git', 'diff', '--name-only', 'HEAD'], cwd=ROOT, text=True).strip():
        raise RuntimeError('Commit reviewed editor source before release')
    for name in OWNED:
        path = ROOT / name
        files = [str(child.relative_to(ROOT)) for child in path.rglob('*')
                 if child.is_file() and '__pycache__' not in child.parts] if path.is_dir() else [name]
        subprocess.run(['git', 'ls-files', '--error-unmatch', *files], cwd=ROOT,
                       check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    pin_path, pin = decoder_pin()
    deps = ROOT / 'apps/web/node_modules'
    if not deps.is_dir() or shutil.disk_usage('/dev/shm').free < 512 * 1024 ** 2:
        raise RuntimeError('Cached Node dependencies and at least 512 MiB private scratch are required')
    if shutil.disk_usage(ROOT).free < 2 * 1024 ** 3:
        raise RuntimeError('At least 2 GiB fixture disk is required')
    python = ROOT / '.venv/bin/python'
    if not python.is_file():
        python = MAIN / '.venv/bin/python'
    before = sources()
    token = secrets.token_hex(12)
    schema = 'qa_editor_envelope_' + token
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ') + '-' + token[:6]
    folder = ROOT / '.data/editor-envelope' / stamp
    folder.mkdir(mode=0o700, parents=True)
    scratch = Path('/dev/shm') / ('qa-editor-envelope-' + token)
    scratch.mkdir(mode=0o700)
    for subdir in ['downloads', 'decode', 'tmp']:
        (scratch / subdir).mkdir(mode=0o700)
    ports = {}
    for role in ['api', 'web']:
        port = free_port()
        while port in {*ports.values(), 8000, 5173, 55432, 18210}:
            port = free_port()
        ports[role] = port
    for name in ['control.key', 'signing.key']:
        (folder / name).write_text(secrets.token_urlsafe(48))
    local_pin = folder / 'decode-runtime.json'
    shutil.copyfile(pin_path, local_pin)
    shutil.copyfile(plan_path, folder / 'reviewed-plan.json')
    env = environment(folder, schema, ports, dsn, scratch, local_pin)
    (folder / 'vite.mjs').write_text(
        'import {defineConfig} from ' + json.dumps(str(deps / 'vite/dist/node/index.js')) + ';'
        'import react from ' + json.dumps(str(deps / '@vitejs/plugin-react/dist/index.js')) + ';'
        'export default defineConfig({root:' + json.dumps(str(ROOT / 'apps/web')) +
        ',plugins:[react()],server:{host:"127.0.0.1",strictPort:true,port:' + str(ports['web']) +
        ',proxy:{"/v1":' + json.dumps('http://127.0.0.1:' + str(ports['api'])) + '}}});\n')
    out = {'schema_version': '1.0.0', 'passed': False, 'started_at': utc(),
        'source_commit': subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip(),
        'plan_version': plan['version'], 'reviewed_plan_sha256': plan_hash,
        'schema': schema, 'ports': ports, 'scratch': str(scratch),
        'decoder_pin_sha256': file_hash(local_pin), 'decoder_image_id': pin['image_id'],
        'scope': 'One actual synthetic CC0 16-clip/100-caption/180s 1080p timeline, MP4 and WAV browser exports, seven public quote negatives, one observed queued cancellation. Development safety only; no complexity, concurrency or latency SLA claim.',
        'main_application_rows_modified': False,
        'database_disposal_owner': 'Calling coordinator owns dedicated PostgreSQL container, volume and network'}
    processes, handles, created = [], [], False
    sampler = ProcessSampler()
    sampler.start()
    deadline = started + 3600
    base = 'http://127.0.0.1:' + str(ports['api'])
    control = {'X-Editor-Fixture-Key': (folder / 'control.key').read_text().strip()}
    client = httpx.Client(timeout=45, trust_env=False, headers=control)
    phase = 'originals'
    def launch(role, command, cwd=ROOT):
        handle = (folder / (role + '.log')).open('w')
        handles.append(handle)
        process = subprocess.Popen(command, cwd=cwd, env=env, stdout=handle,
                                   stderr=subprocess.STDOUT, start_new_session=True)
        processes.append((role, process))
        sampler.add(role, process)
        return process
    try:
        write_json(folder / 'original-manifest.json', make_originals(scratch / 'originals'))
        phase = 'schema'
        with psycopg.connect(dsn, autocommit=True, connect_timeout=5) as conn:
            conn.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(schema)))
        created = True
        phase = 'services'
        launch('api', [str(python), str(Path(__file__).resolve()), 'api', '--folder', str(folder), '--port', str(ports['api'])])
        launch('web', [str(node), str(deps / 'vite/bin/vite.js'), '--config', str(folder / 'vite.mjs')], ROOT / 'apps/web')
        ready_until = min(deadline - 120, time.monotonic() + 90)
        for url in [base + '/healthz', env['TULSHE_WEB_ORIGIN'] + '/']:
            while True:
                if any(process.poll() is not None for _, process in processes):
                    raise RuntimeError('Owned editor service exited before readiness')
                try:
                    if client.get(url, timeout=2).status_code == 200:
                        break
                except httpx.HTTPError:
                    pass
                if time.monotonic() >= ready_until:
                    raise TimeoutError('Owned editor service readiness expired')
                time.sleep(.1)
        phase = 'browser'
        browser = launch('browser', [str(node), str(deps / '@playwright/test/cli.js'), 'test',
            '--config', str(ROOT / 'apps/web/playwright.editor-envelope.config.ts')], ROOT / 'apps/web')
        out['browser_exit_code'] = browser.wait(timeout=min(2520, deadline - time.monotonic() - 120))
        phase = 'canonical'
        response = client.get(base + '/_fixture/evidence')
        response.raise_for_status()
        canonical = response.json()
        write_json(folder / 'canonical.json', canonical)
        out['canonical'] = canonical
        report = json.loads((folder / 'report.json').read_text())
        out['browser_stats'] = {key: report['stats'][key] for key in ['expected', 'unexpected', 'skipped', 'flaky']}
        out['checks'] = json.loads((folder / 'checks.json').read_text())
        assert out['browser_exit_code'] == 0 and out['browser_stats'] == {'expected': 1, 'unexpected': 0, 'skipped': 0, 'flaky': 0}
        assert len(out['checks']) == 8
        assert len(canonical['jobs']) == 3 and len(canonical['verified_originals']) == 17
        assert canonical['settlements'] == 3 and canonical['result_events'] == 2
        for key in ['held_credits', 'inference_intents', 'runtime_purges', 'nonterminal_jobs',
                    'pending_outbox', 'unbalanced_journals', 'admin_actions']:
            assert canonical[key] == 0, key
        for key in ['worker_errors', 'unexpected_subprocesses', 'outbound_http_attempts',
                    'production_attempt_files', 'production_plaintext_files', 'decoder_staging_files',
                    'production_concat_directories']:
            assert canonical[key] == [], key
        assert canonical['torch_imported'] is False
        out['production_plaintext_empty_before_harness_cleanup'] = True
        phase = 'independent-media'
        verifier = launch('media-verifier', [str(python), str(Path(__file__).resolve()), 'verify',
            '--folder', str(folder), '--scratch', str(scratch)])
        out['media_verifier_exit_code'] = verifier.wait(timeout=min(600, deadline - time.monotonic() - 120))
        assert out['media_verifier_exit_code'] == 0
        out['independent_media'] = json.loads((folder / 'independent-media.json').read_text())
        out['passed'] = out['independent_media']['passed'] is True
    except BaseException as error:
        out.update(passed=False, failure_phase=phase, error_class=type(error).__name__)
    finally:
        # Stop exact request producers first, so a timed-out browser cannot add
        # another job while cleanup observes and cancels the existing jobs.
        for role, process in reversed(processes):
            if role in {'browser', 'media-verifier'}:
                stop(process)
        # Capture application scratch before any harness removal, even on failure.
        try:
            response = client.get(base + '/_fixture/evidence', timeout=10)
            if response.status_code == 200:
                current = response.json()
                out['canonical_before_cleanup'] = current
                # Cleanup cancellation uses the actual public endpoint, recorded
                # separately from the campaign's one deliberate queued cancel.
                login = client.post(base + '/v1/auth/dev-session', json={'user_id': 'editor_envelope_owner'})
                login.raise_for_status()
                headers = {'X-Workspace-ID': 'editor_envelope_workspace',
                           'X-CSRF-Token': login.json()['csrf_token']}
                out['failure_cleanup_cancelled_jobs'] = []
                for job in current['jobs']:
                    if job['state'] not in {'completed', 'partial', 'failed', 'cancelled'}:
                        cancelled = client.post(base + '/v1/jobs/' + job['id'] + '/cancel', headers=headers, json={})
                        cancelled.raise_for_status()
                        out['failure_cleanup_cancelled_jobs'].append(job['id'])
                stopped = client.post(base + '/_fixture/stop', json={}, timeout=50)
                stopped.raise_for_status()
                out['worker_stop'] = stopped.json()
        except Exception as error:
            out.update(passed=False, control_cleanup_error_class=type(error).__name__)
        for _, process in reversed(processes):
            stop(process)
        for handle in handles:
            handle.close()
        out['resource_metrics'] = sampler.close()
        out['descendant_cleanup'] = sampler.cleanup_owned_descendants()
        out['owned_processes_stopped'] = all(process.poll() is not None for _, process in processes) and not out['descendant_cleanup']['remaining_owned_pids']
        try:
            out['decoder_cleanup'] = cleanup_decoders(folder, scratch, pin['image_id'])
            out['owned_decoders_removed'] = not out['decoder_cleanup']['remaining_owned_decoders']
            out['concat_cleanup'] = cleanup_concat_directories(folder)
            out['owned_concat_directories_removed'] = not out['concat_cleanup']['remaining_owned_directories']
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
        out['production_attempt_files_after_stop_before_delete'] = [
            {'relative': str(path.relative_to(folder / 'data/scratch')), 'bytes': path.stat().st_size}
            for path in (folder / 'data/scratch').rglob('*') if path.is_file() and not path.is_symlink()]
        out['owned_plaintext_manifest_before_disposal'] = [
            {'relative': str(path.relative_to(scratch)), 'bytes': path.stat().st_size, 'sha256': file_hash(path)}
            for path in scratch.rglob('*') if path.is_file() and not path.is_symlink()]
        # Seal observed proof first. Harness deletion cannot hide app leftovers.
        write_json(folder / 'before-disposal.json', out)
        try:
            shutil.rmtree(scratch)
            out['plaintext_scratch_removed'] = not scratch.exists()
            if out.get('disposable_schema_removed'):
                shutil.rmtree(folder / 'data', ignore_errors=True)
                for name in ['keys', 'control.key', 'signing.key', 'fixture.json']:
                    (folder / name).unlink(missing_ok=True)
            out['fixture_objects_removed'] = not (folder / 'data').exists()
        except Exception as error:
            out.update(passed=False, plaintext_cleanup_error_class=type(error).__name__)
        out.update(source_before=before, source_after=sources(), completed_at=utc(),
                   elapsed_seconds=round(time.monotonic() - started, 6))
        out['source_unchanged'] = out['source_before'] == out['source_after']
        required = ['owned_processes_stopped', 'owned_decoders_removed', 'disposable_schema_removed',
                    'ports_released', 'plaintext_scratch_removed', 'fixture_objects_removed',
                    'source_unchanged', 'production_plaintext_empty_before_harness_cleanup',
                    'owned_concat_directories_removed']
        out['passed'] = bool(out['passed'] and all(out.get(key) is True for key in required)
            and out.get('worker_stop', {}).get('stopped') is True
            and not out['production_attempt_files_after_stop_before_delete']
            and not out.get('concat_cleanup', {}).get('production_leftovers_before_harness_removal', ['unknown'])
            and out['elapsed_seconds'] <= 3600)
        out['diagnostics'] = {str(path.relative_to(folder)): {'sha256': file_hash(path), 'bytes': path.stat().st_size}
            for path in folder.rglob('*') if path.is_file() and path.suffix in {'.json', '.log'}
            and path.name not in {'fixture.json', 'result.json'}}
        write_json(folder / 'result.json', out)
        if output:
            target = Path(output).resolve()
            if not target.is_relative_to(ROOT / '.data'):
                raise RuntimeError('Editor receipts must remain in private worktree .data')
            target.parent.mkdir(parents=True, exist_ok=True)
            write_json(target, out)
    print(json.dumps({'passed': out['passed'], 'private_logs': str(folder),
        'source_commit': out['source_commit'], 'checks': len(out.get('checks', [])),
        'failure_phase': out.get('failure_phase')}))
    if not out['passed']:
        raise SystemExit(1)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['api', 'run', 'verify'])
    parser.add_argument('--folder', type=Path)
    parser.add_argument('--scratch', type=Path)
    parser.add_argument('--port', type=int)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    if args.action == 'api':
        from tests.verification.editor_envelope.fixture import api
        api(args.folder, args.port)
    elif args.action == 'verify':
        verify_child(args.folder, args.scratch)
    else:
        run(args.output)
