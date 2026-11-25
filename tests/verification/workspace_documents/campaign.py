"""Explicitly released, bounded local workspace-documents API or Chromium campaign."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import sys
import time
import xml.etree.ElementTree as ET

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
    folder = ROOT / '.data' / 'workspace-documents' / stamp
    folder.mkdir(parents=True, exist_ok=False, mode=0o700)
    run_folder(folder)
    node = resolve_node()
    # Keep the reviewed virtualenv entrypoint: resolving its Python symlink
    # would discard that environment's installed dependencies in child runs.
    python = Path(sys.executable).absolute()
    if not python.is_file():
        raise RuntimeError('The reviewed Python executable is unavailable')
    pdf_reader = shutil.which('pdftotext') if phase == 'browser' else None
    if phase == 'browser' and not pdf_reader:
        raise RuntimeError('The existing reviewed pdftotext reader is required before export jobs')
    before = source_snapshot()
    result = {
        'schema_version': '1.0.0', 'passed': False, 'phase': phase, 'started_at': utc(),
        'source_commit': subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip(),
        'source_before': before, 'source_unchanged': False,
        'scope': 'Original encrypted workspace TXT inputs and actual local evidence workflow; API malformed-ready fixtures are separately labeled, browser uses real upload/decoder. No model or GPU qualification.',
        'native_model_starts': 0, 'gpu_calls': 0, 'provider_calls': 0,
        'main_database_touched': False, 'postgres_owned_by_coordinator': True,
        'private_folder': str(folder), 'owned_schema_removed': False,
        'owned_processes_stopped': False, 'owned_ports_released': False,
        'postgres_identity': {'container_id': pg['container_id'],
                              'system_identifier': pg['system_identifier'],
                              'loopback_port': pg['loopback_port']},
    }
    if pdf_reader:
        result['pdf_reader'] = {'path': str(Path(pdf_reader).resolve()),
                                'sha256': file_hash(pdf_reader)}
    schema = 'qa_workspace_documents_' + secrets.token_hex(12)
    result['owned_schema'] = schema
    ports = {key: free_port() for key in ('api', 'web')}
    if len(set(ports.values())) != 2 or set(ports.values()) & {8000, 5173, 55432}:
        raise RuntimeError('The ephemeral owned ports are not unique and isolated')
    result['ports'] = ports
    from .environment import child_environment
    from .decoder import reviewed_pin
    from .fixtures import manifest, original
    _, decoder = reviewed_pin()
    scratch = Path('/dev/shm') / ('qa-workspace-documents-' + schema.removeprefix('qa_workspace_documents_'))
    scratch.mkdir(mode=0o700, exist_ok=False)
    try:
        for name in ('decode', 'tmp', 'originals', 'downloads'):
            (scratch / name).mkdir(mode=0o700)
        for key, row in manifest().items():
            target = scratch / 'originals' / row['filename']
            target.write_bytes(original(key)['bytes'])
            target.chmod(0o400)
        write_json(folder / 'decode-runtime.json', decoder)
        write_json(folder / 'original-manifest.json', manifest())
        env = child_environment(folder, schema, ports, base, scratch)
        result.update(decoder_pin_sha256=file_hash(folder / 'decode-runtime.json'),
                      decoder_image_id=decoder['image_id'])
        write_json(folder / 'control.json', {'release': True})
        for name in ('control.key',):
            path = folder / name
            path.write_text(secrets.token_hex(32))
            path.chmod(0o600)
    except BaseException:
        shutil.rmtree(scratch)
        raise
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
            current_phase = 'independent-core-and-encrypted-input-api'
            xml = folder / 'api-pytest.xml'
            process = launch('api-pytest', [str(python), '-m', 'pytest', '-q',
                'tests/verification/workspace_documents/test_engine.py',
                'tests/verification/workspace_documents/test_api.py',
                'tests/verification/retention_terms/test_api.py',
                'tests/verification/upload_retention/test_api.py',
                'tests/verification/export_availability/test_api.py', '--junitxml=' + str(xml)])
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
                result['export_availability_cases'] = sum(
                    'export_availability' in case.attrib.get('classname', '')
                    for case in ET.parse(xml).getroot().findall('.//testcase'))
            result['passed'] = (process.returncode == 0 and result.get('passed_tests') == 83
                                and result.get('export_availability_cases') == 22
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
            module = [str(python), '-m', 'tests.verification.workspace_documents.fixture']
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
                    'test', '--config', 'playwright.workspace-documents.config.ts'], ROOT / 'apps/web')
                try:
                    process.wait(timeout=330)
                except subprocess.TimeoutExpired:
                    stop(process)
                    raise
                result['exit_code'] = process.returncode
                result['canonical'] = client.get(f"http://127.0.0.1:{ports['api']}/_fixture/evidence",
                    headers={'X-Workspace-Documents-Key': (folder / 'control.key').read_text().strip()}).json()
                if (folder / 'checks.json').exists():
                    result['checks'] = json.loads((folder / 'checks.json').read_text())
                report = folder / 'browser-report.json'
                if report.exists():
                    stats = json.loads(report.read_text())['stats']
                    result['browser_stats'] = {name: stats[name] for name in ('expected', 'unexpected', 'skipped', 'flaky')}
                    result['browser_report_sha256'] = file_hash(report)
                result['passed'] = process.returncode == 0
                if result['passed']:
                    current_phase = 'independent-downloaded-document-inspection'
                    from .documents import inspect_downloads
                    result['document_inspection'] = inspect_downloads(folder)
                    browser_receipt = json.loads((folder / 'browser-receipt.json').read_text())
                    result['export_availability'] = browser_receipt['export_availability']
                    assert result['export_availability']['passed'] is True
                    upload_retention = json.loads((folder / 'upload-retention-browser.json').read_text())
                    assert upload_retention['passed'] is True
                    downloaded_original = scratch / 'downloads' / 'upload-retention-original.txt'
                    assert downloaded_original.read_bytes() == original('b')['bytes']
                    result['upload_retention'] = upload_retention
                    result['upload_retention_original_download_sha256'] = file_hash(downloaded_original)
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
                rows = conn.execute("SELECT nspname FROM pg_namespace WHERE nspname LIKE 'qa_workspace_documents_%'").fetchall()
            result['owned_schema_removed'] = not rows
        except Exception as error:
            result.update(passed=False, cleanup_check_error_class=type(error).__name__)
        from tests.verification.account_export_envelope.browser import cleanup_decoders
        try:
            result['decoder_cleanup'] = cleanup_decoders(folder, scratch, decoder['image_id'])
            result['owned_decoders_removed'] = not result['decoder_cleanup']['remaining_owned_decoders']
        except Exception as error:
            result.update(passed=False, owned_decoders_removed=False, decoder_cleanup_error_class=type(error).__name__)
        result['production_plaintext_before_fixture_disposal'] = {
            'remaining_transients': sorted(str(path.relative_to(scratch)) for path in scratch.rglob('*')
                if path.is_file() and path.parts[len(scratch.parts)] not in {'originals', 'downloads'}),
            'decoder_cells': sorted(path.name for path in (scratch / 'decode').glob('cell-*')),
        }
        if result['production_plaintext_before_fixture_disposal']['remaining_transients'] or result['production_plaintext_before_fixture_disposal']['decoder_cells']:
            result['passed'] = False
        write_json(folder / 'inspection-before-disposal.json', {
            'candidate_commit': result['source_commit'],
            'document_inspection': result.get('document_inspection'),
            'production_plaintext': result['production_plaintext_before_fixture_disposal'],
            'decoder_cleanup': result.get('decoder_cleanup'),
            'fixture_originals_and_downloads_still_present': True,
            'captured_at': utc(),
        })
        result['inspection_before_disposal_sha256'] = file_hash(folder / 'inspection-before-disposal.json')
        result['scratch_disposal'] = {'exact_path': str(scratch), 'started_after_production_plaintext_capture': True}
        shutil.rmtree(scratch)
        result['scratch_disposal']['removed'] = not scratch.exists()
        result['owned_ports_released'] = all(port_released(port) for port in ports.values())
        after = source_snapshot()
        result.update(source_after=after, source_unchanged=before == after, completed_at=utc())
        result['passed'] = bool(result['passed'] and result['owned_schema_removed']
            and result['owned_processes_stopped'] and result['owned_ports_released']
            and not result['owned_descendants_cleanup']['remaining_owned_pids']
            and result['owned_decoders_removed'] and result['scratch_disposal']['removed'] and before == after)
        write_json(folder / 'result.json', result)
        print(json.dumps({'passed': result['passed'], 'result': str(folder / 'result.json'),
                          'failure_phase': result.get('failure_phase'), 'counts': result.get('counts')}))
    if not result['passed']:
        raise SystemExit(1)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('phase', choices=['api', 'browser'])
    run(parser.parse_args().phase)
