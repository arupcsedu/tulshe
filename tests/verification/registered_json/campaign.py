"""Explicitly released, bounded local registered-JSON API or Chromium campaign."""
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
import xml.etree.ElementTree as ET

from .fixtures import registry_document
from .support import (ROOT, disposable_dsn, file_hash, released, run_folder,
                      source_snapshot, utc, write_json)


def run(phase):
    released()
    os.umask(0o077)
    base, pg = disposable_dsn()
    from psycopg.conninfo import make_conninfo
    import httpx
    import psycopg
    from psycopg import sql
    from tests.verification.cpu_http_model.support import free_port, port_released, resolve_node, stop
    from tests.verification.account_export_envelope.support import ProcessSampler
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ') + '-' + secrets.token_hex(4)
    folder = ROOT / '.data' / 'registered-json' / stamp
    folder.mkdir(parents=True, exist_ok=False, mode=0o700)
    run_folder(folder)
    node = resolve_node()
    # Keep the reviewed virtualenv entrypoint: resolving its Python symlink
    # would discard that environment's installed dependencies in child runs.
    python = Path(sys.executable).absolute()
    if not python.is_file():
        raise RuntimeError('The reviewed Python executable is unavailable')
    before = source_snapshot()
    result = {
        'schema_version': '1.0.0', 'passed': False, 'phase': phase, 'started_at': utc(),
        'source_commit': subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip(),
        'source_before': before, 'source_unchanged': False,
        'scope': 'Independent real scoped PostgreSQL/API/worker and synthetic private HTTP transport; Chromium only in browser phase. No native model/tokenizer/GPU qualification.',
        'native_model_starts': 0, 'gpu_calls': 0, 'provider_calls': 0,
        'main_database_touched': False, 'postgres_owned_by_coordinator': True,
        'private_folder': str(folder), 'owned_schema_removed': False,
        'owned_processes_stopped': False, 'owned_ports_released': False,
        'postgres_identity': {'container_id': pg['container_id'],
                              'system_identifier': pg['system_identifier'],
                              'loopback_port': pg['loopback_port']},
    }
    schema = 'qa_registered_json_' + secrets.token_hex(12)
    result['owned_schema'] = schema
    ports = {key: free_port() for key in ('api', 'web', 'transport')}
    if len(set(ports.values())) != 3 or set(ports.values()) & {8000, 5173, 55432}:
        raise RuntimeError('The ephemeral owned ports are not unique and isolated')
    result['ports'] = ports
    env = {key: value for key, value in os.environ.items() if key in {
        'PATH', 'HOME', 'USER', 'LOGNAME', 'LANG', 'LC_ALL', 'TZ', 'TMPDIR', 'CI',
        'PLAYWRIGHT_BROWSERS_PATH', 'TULSHE_VERIFY_DATABASE_URL',
        'TULSHE_REGISTERED_JSON_PG_RECEIPT', 'TULSHE_REGISTERED_JSON_EXECUTION_RELEASE',
    }}
    env.update({
        'DATABASE_URL': make_conninfo(base, options='-csearch_path=' + schema),
        'TULSHE_REGISTERED_JSON_SCHEMA': schema,
        'TULSHE_REGISTERED_JSON_RUN_FOLDER': str(folder),
        'TULSHE_PROFILE': 'cpu-dev', 'TULSHE_DATA_ROOT': str(folder / 'data'),
        'TULSHE_CRYPTO_KEYRING_FILE': str(folder / 'keys.json'),
        'TULSHE_SIGNING_KEY': secrets.token_hex(32),
        'TULSHE_JSON_FORMAT_REGISTRY_FILE': str(folder / 'formats.json'),
        'TULSHE_TEXT_ATTEMPT_DB': str(folder / 'attempts.sqlite'),
        'TULSHE_TRAINED_REGISTRY': str(folder / 'public-registry'),
        'TULSHE_PRIVATE_REGISTRY_ROOT': str(folder / 'private-registry'),
        'TULSHE_LINEAGE_ROOT': str(folder / 'lineage'),
        'TULSHE_WEB_ORIGIN': f"http://127.0.0.1:{ports['web']}",
        'TULSHE_REGISTERED_JSON_WEB': f"http://127.0.0.1:{ports['web']}",
        'TULSHE_REGISTERED_JSON_TRANSPORT_PORT': str(ports['transport']),
        'TULSHE_REGISTERED_JSON_FIXTURE': str(folder / 'fixture.json'),
        'TULSHE_REGISTERED_JSON_OUTPUT': str(folder / 'browser-output'),
        'TULSHE_REGISTERED_JSON_REPORT': str(folder / 'browser-report.json'),
        'TULSHE_FIXED_JSON_FIXTURE_ENABLED': '0', 'TULSHE_TEXT_ENABLED': '1',
        'TULSHE_GPU_PROFILE': 'two-a100', 'TULSHE_OBJECT_ENCRYPTION': '1',
        'TULSHE_SAFETY_MODE': 'development', 'TULSHE_WRITER_FENCE_REQUIRED': '0',
        'TULSHE_DECODE_MODE': 'disabled', 'TULSHE_TEMPORAL_ADDRESS': '127.0.0.1:1',
        'CUDA_VISIBLE_DEVICES': '', 'NVIDIA_VISIBLE_DEVICES': 'void',
        'PYTHONUNBUFFERED': '1', 'PYTHONDONTWRITEBYTECODE': '1',
        'HF_HUB_OFFLINE': '1', 'TRANSFORMERS_OFFLINE': '1',
    })
    for feature in ('SGLANG_TEXT', 'IMAGE', 'MEDIA', 'RESEARCH', 'RESEARCH_MODEL',
                    'RESEARCH_WEB', 'PROVIDER', 'PRETRAINED', 'PRIVATE_ADAPTER_FIXTURE'):
        env['TULSHE_' + feature + '_ENABLED'] = '0'
    write_json(folder / 'formats.json', registry_document())
    write_json(folder / 'control.json', {'mode': 'valid', 'release': True})
    for name in ('transport.key', 'control.key'):
        path = folder / name
        path.write_text(secrets.token_hex(32))
        path.chmod(0o600)
    processes, handles = [], []
    sampler = ProcessSampler()
    created = False
    sampler_started = False
    current_phase = 'database-identity'
    try:
        with psycopg.connect(base, autocommit=True) as conn:
            assert conn.execute('SELECT system_identifier::text FROM pg_control_system()').fetchone()[0] == pg['system_identifier']
            if phase == 'browser':
                conn.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(schema)))
                created = True
        sampler.start()
        sampler_started = True

        def launch(role, command, cwd=ROOT):
            handle = (folder / (role + '.log')).open('w')
            handles.append(handle)
            process = subprocess.Popen(command, cwd=cwd, env=env, stdout=handle,
                                       stderr=subprocess.STDOUT, start_new_session=True)
            processes.append(process)
            sampler.add(role, process)
            return process

        if phase == 'api':
            current_phase = 'protocol-and-api'
            xml = folder / 'api-pytest.xml'
            process = launch('api-pytest', [str(python), '-m', 'pytest', '-q',
                'tests/verification/registered_json/test_protocol.py',
                'tests/verification/registered_json/test_api.py',
                'tests/verification/admission_retention/test_api.py', '--junitxml=' + str(xml)])
            try:
                process.wait(timeout=600)
            except subprocess.TimeoutExpired:
                stop(process)
                raise
            result['exit_code'] = process.returncode
            if xml.exists():
                suites = ET.parse(xml).getroot().findall('testsuite')
                counts = {name: sum(int(suite.attrib.get(name, '0')) for suite in suites)
                          for name in ('tests', 'failures', 'errors', 'skipped')}
                result['counts'] = counts
                result['passed_tests'] = counts['tests'] - sum(counts[key] for key in ('failures', 'errors', 'skipped'))
                result['junit_sha256'] = file_hash(xml)
                result['admission_retention_cases'] = sum(
                    'admission_retention' in case.attrib.get('classname', '')
                    for case in ET.parse(xml).getroot().findall('.//testcase'))
            result['passed'] = (process.returncode == 0 and result.get('passed_tests') == 91
                                and result.get('admission_retention_cases') == 8
                                and result.get('counts', {}).get('skipped') == 0)
        else:
            current_phase = 'services'
            vite = ROOT / 'apps/web/node_modules/vite/dist/node/index.js'
            react = ROOT / 'apps/web/node_modules/@vitejs/plugin-react/dist/index.js'
            (folder / 'vite.mjs').write_text(
                'import {defineConfig} from ' + json.dumps(str(vite)) + ';'
                'import react from ' + json.dumps(str(react)) + ';'
                'export default defineConfig({root:' + json.dumps(str(ROOT / 'apps/web'))
                + ',plugins:[react()],server:{host:"127.0.0.1",port:' + str(ports['web'])
                + ',strictPort:true,proxy:{"/v1":"http://127.0.0.1:' + str(ports['api']) + '"}}});\n')
            module = [str(python), '-m', 'tests.verification.registered_json.fixture']
            launch('transport', module + ['transport', '--folder', str(folder), '--port', str(ports['transport'])])
            launch('api', module + ['api', '--folder', str(folder), '--port', str(ports['api'])])
            launch('web', [str(node), 'node_modules/vite/bin/vite.js', '--config', str(folder / 'vite.mjs')], ROOT / 'apps/web')
            with httpx.Client(timeout=1, trust_env=False, follow_redirects=False) as client:
                for url in (f"http://127.0.0.1:{ports['api']}/healthz", f"http://127.0.0.1:{ports['web']}/"):
                    deadline = time.monotonic() + 45
                    while True:
                        if any(process.poll() is not None for process in processes):
                            raise RuntimeError('An owned child exited before readiness')
                        try:
                            if client.get(url).status_code == 200:
                                break
                        except httpx.HTTPError:
                            pass
                        if time.monotonic() >= deadline:
                            raise TimeoutError('Owned service readiness expired')
                        time.sleep(.15)
                launch('worker', module + ['worker', '--folder', str(folder)])
                current_phase = 'chromium'
                process = launch('browser', [str(node), 'node_modules/@playwright/test/cli.js',
                    'test', '--config', 'playwright.registered-json.config.ts'], ROOT / 'apps/web')
                try:
                    process.wait(timeout=270)
                except subprocess.TimeoutExpired:
                    stop(process)
                    raise
                result['exit_code'] = process.returncode
                result['canonical'] = client.get(f"http://127.0.0.1:{ports['api']}/_fixture/evidence",
                    headers={'X-Registered-Fixture-Key': (folder / 'control.key').read_text().strip()}).json()
                if (folder / 'checks.json').exists():
                    result['checks'] = json.loads((folder / 'checks.json').read_text())
                for key, name in (('registered_json_browser', 'registered-json-browser.json'),
                                  ('batch_availability_browser', 'batch-availability-browser.json'),
                                  ('admission_retention_browser', 'admission-retention-browser.json')):
                    path = folder / name
                    if path.exists():
                        result[key] = json.loads(path.read_text())
                        result[key + '_sha256'] = file_hash(path)
                report = folder / 'browser-report.json'
                if report.exists():
                    stats = json.loads(report.read_text())['stats']
                    result['browser_stats'] = {name: stats[name] for name in ('expected', 'unexpected', 'skipped', 'flaky')}
                    result['browser_report_sha256'] = file_hash(report)
                result['passed'] = (process.returncode == 0
                    and result.get('browser_stats') == {'expected': 3, 'unexpected': 0, 'skipped': 0, 'flaky': 0}
                    and len(result.get('checks', [])) == 9
                    and result.get('registered_json_browser', {}).get('passed') is True
                    and result.get('batch_availability_browser', {}).get('passed') is True
                    and result.get('admission_retention_browser', {}).get('passed') is True)
    except BaseException as error:
        result.update(passed=False, error_class=type(error).__name__, failure_phase=current_phase)
    finally:
        for process in reversed(processes):
            stop(process)
        for handle in handles:
            handle.close()
        result['process_sample'] = sampler.close() if sampler_started else {'not_started': True}
        result['owned_descendants_cleanup'] = (sampler.cleanup_owned_descendants()
            if sampler_started else {'observed_identities': 0, 'remaining_owned_pids': []})
        result['owned_processes_stopped'] = all(process.poll() is not None for process in processes)
        if created:
            try:
                with psycopg.connect(base, autocommit=True) as conn:
                    conn.execute(sql.SQL('DROP SCHEMA {} CASCADE').format(sql.Identifier(schema)))
            except Exception as error:
                result.update(passed=False, cleanup_error_class=type(error).__name__)
        try:
            with psycopg.connect(base) as conn:
                rows = conn.execute("SELECT nspname FROM pg_namespace WHERE nspname LIKE 'qa_registered_json_%'").fetchall()
            result['owned_schema_removed'] = not rows
        except Exception as error:
            result.update(passed=False, cleanup_check_error_class=type(error).__name__)
        result['owned_ports_released'] = all(port_released(port) for port in ports.values())
        after = source_snapshot()
        result.update(source_after=after, source_unchanged=before == after, completed_at=utc())
        result['passed'] = bool(result['passed'] and result['owned_schema_removed']
            and result['owned_processes_stopped'] and result['owned_ports_released']
            and not result['owned_descendants_cleanup']['remaining_owned_pids'] and before == after)
        write_json(folder / 'result.json', result)
        print(json.dumps({'passed': result['passed'], 'result': str(folder / 'result.json'),
                          'failure_phase': result.get('failure_phase'), 'counts': result.get('counts')}))
    if not result['passed']:
        raise SystemExit(1)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('phase', choices=['api', 'browser'])
    run(parser.parse_args().phase)
