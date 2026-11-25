"""Explicitly released real CPU candidate + PostgreSQL + Chromium campaign.

This script never starts PostgreSQL or selects the main DSN. A caller supplies a
separately owned database, then owns its final container/volume/network disposal.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import time
import traceback

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from tests.verification.cpu_http_model.support import (
    MAIN, BASE, disposable_dsn, file_hash, free_port, port_released,
    released, resolve_node, source_snapshot, stop, utc, write_json)


def cleanup_cells(folder, images_before):
    """Operate only on the new registry after its worker process has stopped."""
    path = folder / 'private'
    if not (path / '.signing-key.pem').is_file():
        return {'owned_private_cells_removed': True, 'owned_private_networks_removed': True,
                'owned_private_images_removed': True,
                'release_count': 0}
    os.environ.update(TULSHE_PRIVATE_ADAPTER_FIXTURE_ENABLED='1',
                      TULSHE_PRIVATE_REGISTRY_ROOT=str(path),
                      TULSHE_TRAINED_REGISTRY=str(folder / 'public'),
                      TULSHE_LINEAGE_ROOT=str(folder / 'lineage'),
                      TULSHE_TRAINING_BASE_PATH=str(BASE))
    from ml.private_registry import configured
    from ml.launch_private import inspect, inspect_network, network_name
    registry = configured()
    entries = registry.snapshot()['releases']
    intents = folder / 'image-intents.json'
    images = {row['image_id']: row['code_digest'] for row in
              (json.loads(intents.read_text()) if intents.is_file() else [])}
    for item in entries:
        value = registry.read(item['release_id'], item['workspace_namespace'], allow_retired=True)
        images[value['runtime_image_digest']] = value['private_runtime_code_digest']
        deps = registry.lineage.dependencies(item['release_id'])
        for source in deps.get('source_ids', []):
            registry.lineage.withdraw_source(source_id=source,
                event_id='cpu-http-browser-final:' + item['release_id'] + ':' + source)
    registry.reconcile(active_release_ids=frozenset(), approved_release_ids=frozenset())
    present = []
    for item in entries:
        cell = inspect('tulshe-' + item['release_id'])
        network = inspect_network(network_name(item['release_id']))
        if cell or network:
            present.append(item['release_id'])
    if present:
        raise RuntimeError('A new owned private cell/network survived controller cleanup')
    removed_images, retained_images = [], []
    for image, code_digest in images.items():
        if image in images_before:
            retained_images.append(image)
            continue
        raw = subprocess.run(['docker', 'image', 'inspect', image], capture_output=True, text=True, timeout=10)
        if raw.returncode:
            raise RuntimeError('New source-image custody could not be verified')
        row = json.loads(raw.stdout)[0]
        if row['Id'] != image or row['Config'].get('Labels', {}).get('com.tulshe.private-code') != code_digest:
            raise RuntimeError('New source-image identity changed')
        consumers = subprocess.run(['docker', 'ps', '-a', '--filter', 'ancestor=' + image, '--format', '{{.ID}}'],
                                   capture_output=True, text=True, check=True, timeout=10)
        if consumers.stdout.strip():
            raise RuntimeError('A source image still has consumers; refusing removal')
        subprocess.run(['docker', 'image', 'rm', image], capture_output=True, text=True, check=True, timeout=15)
        absent = subprocess.run(['docker', 'image', 'inspect', image], capture_output=True, text=True, timeout=10)
        if absent.returncode == 0 or 'no such' not in absent.stderr.lower():
            raise RuntimeError('Source-image removal was not confirmed')
        removed_images.append(image)
    return {'owned_private_cells_removed': True, 'owned_private_networks_removed': True,
            'owned_private_images_removed': True, 'removed_private_images': removed_images,
            'preexisting_private_images_retained': retained_images, 'release_count': len(entries)}


def cleanup_evaluators(folder):
    """Only exact recorded offline evaluation identities, never a name prefix."""
    from tests.verification.cpu_http_model.support import IMAGE, EXPERIMENT
    path = folder / 'container-intents.json'
    records = json.loads(path.read_text()) if path.is_file() else []
    observed = []
    for item in records:
        if item['kind'] != 'evaluation':
            continue
        response = subprocess.run(['docker', 'inspect', '--type', 'container', item['name']],
                                  capture_output=True, text=True, timeout=10)
        if response.returncode:
            if 'no such' not in response.stderr.lower():
                raise RuntimeError('Evaluation container absence was not confirmed')
            observed.append({'name': item['name'], 'absent': True})
            continue
        row = json.loads(response.stdout)[0]
        mounts = {entry['Destination']: entry for entry in row['Mounts']}
        expected = {'/model': BASE, '/candidate': EXPERIMENT, '/workspace/ml': ROOT / 'ml'}
        host = row['HostConfig']
        if (row['Name'] != '/' + item['name'] or row['Config']['Image'] != IMAGE
                or host['NetworkMode'] != 'none' or host.get('DeviceRequests') or host.get('PortBindings')
                or host['ReadonlyRootfs'] is not True or host['NanoCpus'] != 4_000_000_000
                or host['Memory'] != 8 * 1024 ** 3 or set(mounts) != set(expected)
                or any(mounts[target]['RW'] or Path(mounts[target]['Source']).resolve() != source.resolve()
                       for target, source in expected.items())):
            raise RuntimeError('Recorded evaluation container custody changed')
        subprocess.run(['docker', 'rm', '-f', row['Id']], capture_output=True, text=True, check=True, timeout=15)
        observed.append({'name': item['name'], 'container_id': row['Id'], 'removed_owned': True})
    return {'owned_evaluation_containers_removed': True, 'evaluation_container_cleanup': observed}


def run(output=None):
    released()
    import httpx
    import psycopg
    from psycopg import sql
    from psycopg.conninfo import make_conninfo
    from tests.verification.cpu_http_model.compatibility import (
        legacy_reads, live_legacy_policy_snapshot, protected_legacy_snapshot)

    os.umask(0o077)
    dsn = disposable_dsn()
    node = resolve_node()
    # Runtime proof is committed-source proof. No bypass for an authoring tree.
    if subprocess.check_output(['git', 'diff', '--name-only', 'HEAD'], cwd=ROOT, text=True).strip():
        raise RuntimeError('Commit the reviewed source before releasing the CPU model campaign')
    owned_paths = [str(path.relative_to(ROOT)) for path in
                   (ROOT / 'tests/verification/cpu_http_model').glob('*.py')]
    owned_paths += ['apps/web/playwright.cpu-http-model.config.ts',
                    'apps/web/tests/browser/backend-cpu-http-model.spec.ts']
    subprocess.run(['git', 'ls-files', '--error-unmatch', '--', *owned_paths],
                   cwd=ROOT, check=True, capture_output=True, text=True, timeout=5)
    before = source_snapshot()
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ') + '-' + secrets.token_hex(3)
    folder = ROOT / '.data/cpu-http-model' / stamp
    folder.mkdir(mode=0o700, parents=True)
    legacy = legacy_reads(folder)
    from tests.verification.cpu_http_model.support import IMAGE
    subprocess.run(['docker', 'image', 'inspect', IMAGE], check=True, capture_output=True, text=True, timeout=10)
    images_before = set(subprocess.check_output(
        ['docker', 'image', 'ls', '--no-trunc', '--format', '{{.ID}}'], text=True, timeout=10).splitlines())
    schema = 'qa_cpu_http_browser_' + secrets.token_hex(12)
    api_port, web_port = free_port(), free_port()
    while api_port == web_port:
        web_port = free_port()
    control = secrets.token_urlsafe(40)
    (folder / 'control.key').write_text(control)
    (folder / 'signing.key').write_text(secrets.token_urlsafe(48))
    python = ROOT / '.venv/bin/python'
    if not python.is_file():
        python = MAIN / '.venv/bin/python'
    deps = ROOT / 'apps/web/node_modules'
    if not deps.is_dir():
        raise RuntimeError('Prepare the existing cached worktree Node dependencies before release')
    env = {key: value for key, value in os.environ.items()
           if key in {'PATH', 'HOME', 'USER', 'LOGNAME', 'LANG', 'LC_ALL',
                      'LD_LIBRARY_PATH', 'XDG_CACHE_HOME', 'PLAYWRIGHT_BROWSERS_PATH'}}
    env.update(DATABASE_URL=make_conninfo(dsn, options='-csearch_path=' + schema, connect_timeout=5),
               TULSHE_VERIFY_DATABASE_URL=dsn,
               TULSHE_PROFILE='cpu-dev', TULSHE_DATA_ROOT=str(folder),
               TULSHE_WEB_ORIGIN='http://127.0.0.1:' + str(web_port),
               TULSHE_SIGNING_KEY_FILE=str(folder / 'signing.key'),
               TULSHE_CRYPTO_KEYRING_FILE=str(folder / 'keys'),
               TULSHE_OBJECT_ENCRYPTION='1', TULSHE_SAFETY_MODE='development',
               TULSHE_WRITER_FENCE_REQUIRED='0', TULSHE_DECODE_MODE='disabled',
               TULSHE_GPU_PROFILE='two-a100', NVIDIA_VISIBLE_DEVICES='void',
               TULSHE_TRAINED_REGISTRY=str(folder / 'public'),
               TULSHE_PRIVATE_REGISTRY_ROOT=str(folder / 'private'),
               TULSHE_LINEAGE_ROOT=str(folder / 'lineage'),
               TULSHE_TRAINING_BASE_PATH=str(BASE),
               TULSHE_PRIVATE_ADAPTER_FIXTURE_ENABLED='1',
               TULSHE_CPU_HTTP_MODEL_EXECUTION_RELEASE='1',
               TULSHE_CPU_HTTP_MODEL_SCHEMA=schema,
               TULSHE_CPU_HTTP_MODEL_FIXTURE=str(folder / 'fixture.json'),
               TULSHE_CPU_HTTP_MODEL_API='http://127.0.0.1:' + str(api_port),
               TULSHE_CPU_HTTP_MODEL_WEB='http://127.0.0.1:' + str(web_port),
               TULSHE_CPU_HTTP_MODEL_REPORT=str(folder / 'report.json'),
               TULSHE_CPU_HTTP_MODEL_OUTPUT=str(folder / 'test-output'),
               TULSHE_TEMPORAL_ADDRESS='127.0.0.1:1', TEMPORAL_ADDRESS='127.0.0.1:1',
               PYTHONPATH=str(ROOT), PYTHONDONTWRITEBYTECODE='1', PYTHONUNBUFFERED='1')
    for feature in ['TEXT', 'SGLANG_TEXT', 'TRAINED', 'IMAGE', 'MEDIA', 'MUSIC', 'VIDEO',
                    'EFFECTS', 'RESEARCH', 'RESEARCH_WEB', 'RESEARCH_MODEL', 'PROVIDER',
                    'PRETRAINED', 'CALCULATOR', 'CALCULATOR_FIXTURE', 'FIXED_JSON_FIXTURE']:
        env['TULSHE_' + feature + '_ENABLED'] = '0'
    vite = deps / 'vite/dist/node/index.js'
    react = deps / '@vitejs/plugin-react/dist/index.js'
    (folder / 'vite.mjs').write_text(
        'import {defineConfig} from ' + json.dumps(str(vite)) + ';'
        'import react from ' + json.dumps(str(react)) + ';'
        'export default defineConfig({root:' + json.dumps(str(ROOT / 'apps/web')) +
        ',plugins:[react()],server:{host:"127.0.0.1",strictPort:true,port:' + str(web_port) +
        ',proxy:{"/v1":' + json.dumps('http://127.0.0.1:' + str(api_port)) + '}}});\n')
    out = {'schema_version': '1.0.0', 'passed': False, 'started_at': utc(),
           'source_commit': subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip(),
           'scope': 'Actual original CC0 SmolLM CPU evaluation, new signed5/7 source bundles, real private CPU model, disposable PostgreSQL/API and one Chromium Staff/user journey. No GPU/vendor/private-corpus training/response-quality/production qualification.',
           'disposable_schema': schema, 'ports': {'api': api_port, 'web': web_port},
           'main_application_rows_modified': False, 'legacy': legacy,
           'disposable_schema_removed': False, 'owned_processes_stopped': False,
           'owned_private_cells_removed': False, 'owned_private_networks_removed': False,
           'owned_private_images_removed': False, 'owned_evaluation_containers_removed': False,
           'ports_released': False, 'legacy_unchanged': False, 'source_unchanged': False}
    processes, logs = [], []
    client = httpx.Client(timeout=5, trust_env=False, headers={'X-CPU-Fixture-Key': control})
    created = False
    phase = 'schema-admission'
    deadline = time.monotonic() + 900
    try:
        with psycopg.connect(dsn, autocommit=True, connect_timeout=5) as conn:
            conn.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(schema)))
        created = True
        phase = 'fixture-startup'
        for role, command, cwd in [
            ('api', [str(python), str(Path(__file__).resolve()), 'api', '--folder', str(folder), '--port', str(api_port)], ROOT),
            ('web', [str(node), str(deps / 'vite/bin/vite.js'), '--config', str(folder / 'vite.mjs')], ROOT / 'apps/web'),
        ]:
            log = (folder / (role + '.log')).open('w')
            logs.append(log)
            processes.append((role, subprocess.Popen(command, cwd=cwd, env=env, stdout=log, stderr=subprocess.STDOUT)))
        ready_deadline = min(deadline - 120, time.monotonic() + 180)
        for url in ['http://127.0.0.1:' + str(api_port) + '/healthz', 'http://127.0.0.1:' + str(web_port) + '/']:
            while True:
                if any(process.poll() is not None for _, process in processes):
                    raise RuntimeError('An owned CPU fixture exited before readiness')
                try:
                    if client.get(url).status_code == 200:
                        break
                except httpx.HTTPError:
                    pass
                if time.monotonic() >= ready_deadline:
                    raise TimeoutError('CPU model fixture readiness deadline elapsed')
                time.sleep(.15)
        command = [str(node), str(deps / '@playwright/test/cli.js'), 'test',
                   '--config', str(ROOT / 'apps/web/playwright.cpu-http-model.config.ts')]
        phase = 'actual-chromium-journey'
        result = subprocess.run(command, cwd=ROOT / 'apps/web', env=env,
                                capture_output=True, text=True, timeout=min(360, deadline - time.monotonic() - 120))
        (folder / 'browser.log').write_text(result.stdout + result.stderr)
        out['browser_exit_code'] = result.returncode
        if (folder / 'report.json').is_file():
            report = json.loads((folder / 'report.json').read_text())
            out['browser_stats'] = {key: report['stats'][key] for key in ['expected', 'unexpected', 'skipped', 'flaky']}
        else:
            out['browser_stats'] = None
        if (folder / 'checks.json').is_file():
            out['checks'] = json.loads((folder / 'checks.json').read_text())
        response = client.get('http://127.0.0.1:' + str(api_port) + '/_fixture/evidence')
        phase = 'canonical-acceptance'
        response.raise_for_status()
        out['canonical'] = response.json()
        canonical = out['canonical']
        assert len(canonical['jobs']) == 1 and canonical['jobs'][0]['state'] == 'completed'
        assert canonical['jobs'][0]['charged_credits'] == 20 and canonical['held_credits'] == 0
        assert canonical['inference_intents'] == canonical['settlements'] == 1
        assert canonical['result_events'] == 1 and canonical['journals_unbalanced'] == 0
        assert canonical['real_generations_proven_by_receipts'] == 2
        assert 0 < canonical['actual_output_tokens'] <= 18
        assert canonical['unexpected_http_attempts'] == 0 and canonical['worker_errors'] == []
        out['passed'] = (result.returncode == 0 and out['browser_stats'] ==
                         {'expected': 1, 'unexpected': 0, 'skipped': 0, 'flaky': 0})
    except BaseException as error:
        out['error_class'] = type(error).__name__
        write_json(folder / 'diagnostics.json', {'phase': phase, 'error_class': type(error).__name__,
                   'traceback': traceback.format_exc()[-24000:]})
        if isinstance(error, subprocess.TimeoutExpired):
            def decoded(value):
                return value.decode('utf-8', errors='replace') if isinstance(value, bytes) else value or ''
            (folder / 'browser.log').write_text(decoded(error.stdout) + decoded(error.stderr))
        try:
            response = client.get('http://127.0.0.1:' + str(api_port) + '/_fixture/evidence')
            if response.status_code == 200:
                out['canonical'] = response.json()
        except Exception as evidence_error:
            out['canonical_error_class'] = type(evidence_error).__name__
        out['passed'] = False
    finally:
        try:
            if processes and processes[0][1].poll() is None:
                response = client.post('http://127.0.0.1:' + str(api_port) + '/_fixture/stop', timeout=50)
                response.raise_for_status()
                out['worker_stop'] = response.json()
        except Exception as error:
            out['worker_stop_error_class'] = type(error).__name__
        for _, process in reversed(processes):
            stop(process)
        for log in logs:
            log.close()
        out['owned_processes_stopped'] = all(process.poll() is not None for _, process in processes)
        out['owned_processes_stopped'] = bool(out['owned_processes_stopped'] and
            (not out.get('worker_stop') or out['worker_stop'].get('stopped') is True))
        try:
            out.update(cleanup_cells(folder, images_before))
        except Exception as error:
            out['cell_cleanup_error_class'] = type(error).__name__
            out['passed'] = False
        try:
            out.update(cleanup_evaluators(folder))
        except Exception as error:
            out['evaluation_cleanup_error_class'] = type(error).__name__
            out['passed'] = False
        if created:
            try:
                with psycopg.connect(dsn, autocommit=True, connect_timeout=5) as conn:
                    conn.execute(sql.SQL('DROP SCHEMA {} CASCADE').format(sql.Identifier(schema)))
                    remains = conn.execute('SELECT 1 FROM pg_namespace WHERE nspname=%s', (schema,)).fetchone()
                out['disposable_schema_removed'] = remains is None
            except Exception as error:
                out['schema_cleanup_error_class'] = type(error).__name__
                out['passed'] = False
        client.close()
        out['ports_released'] = all(port_released(port) for port in [api_port, web_port])
        out['legacy_after'] = protected_legacy_snapshot()
        out['legacy_unchanged'] = out['legacy_after'] == legacy['before']
        out['live_legacy_policy_after'] = live_legacy_policy_snapshot()
        out.update(source_before=before, source_after=source_snapshot(), completed_at=utc())
        out['source_unchanged'] = out['source_before'] == out['source_after']
        required = ['disposable_schema_removed', 'owned_processes_stopped', 'owned_private_cells_removed',
                    'owned_private_networks_removed', 'owned_private_images_removed',
                    'owned_evaluation_containers_removed', 'ports_released', 'legacy_unchanged', 'source_unchanged']
        out['passed'] = bool(out['passed'] and all(out.get(key) is True for key in required))
        out['diagnostics'] = {name: {'sha256': file_hash(folder / name), 'bytes': (folder / name).stat().st_size}
                              for name in ['report.json', 'checks.json', 'api.log', 'web.log', 'browser.log',
                                           'worker-stop.json', 'source-candidate.json', 'diagnostics.json',
                                           'container-intents.json', 'image-intents.json'] if (folder / name).is_file()}
        write_json(folder / 'result.json', out)
        if output:
            target = Path(output).resolve()
            if not target.is_relative_to(ROOT / '.data'):
                raise RuntimeError('The campaign receipt must remain in private owned .data')
            target.parent.mkdir(parents=True, exist_ok=True)
            write_json(target, out)
    print(json.dumps({'passed': out['passed'], 'private_logs': str(folder),
                      'source_commit': out['source_commit'], 'checks': len(out.get('checks', []))}))
    if not out['passed']:
        raise SystemExit(1)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['api', 'run'])
    parser.add_argument('--folder', type=Path)
    parser.add_argument('--port', type=int)
    parser.add_argument('--output', type=Path)
    arguments = parser.parse_args()
    if arguments.action == 'api':
        from tests.verification.cpu_http_model.fixture import api
        api(arguments.folder, arguments.port)
    else:
        run(arguments.output)
