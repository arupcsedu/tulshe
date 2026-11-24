"""Actual API/worker fixture. Only an explicit released child invokes this file."""
from __future__ import annotations

import hashlib
import hmac
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import threading
import time
from fastapi import Request

from .support import (ADAPTER, BASE, BASE_DIGEST, DATASET, EXPERIMENT, ROOT,
                      PRIVATE_NEW, child_custody, digest, file_hash, released, utc, write_json)
from .compatibility import new_bundle, negative_reads


def api(folder, port):
    released()
    folder = Path(folder).resolve()
    child_custody(folder)
    from fastapi import HTTPException
    from contextlib import asynccontextmanager
    from services.api import admin, billing, crypto, db, private_adapter, rights, runtime_cleanup, worker
    from ml.pretrained_registry import Registry
    from ml.private_registry import configured as private_registry
    from ml.launch_private import attest_owned, inspect, inspect_network, network_name

    # Preserve exact launch intents before blocking Docker calls so an aborted
    # fixture can identify an evaluation container without global cleanup.
    command_run = subprocess.run
    container_intents = []
    image_intents = []
    def observed_run(command, *args, **kwargs):
        parts = list(command) if isinstance(command, (list, tuple)) else []
        intent = None
        image_code = None
        if len(parts) > 1 and parts[:2] == ['docker', 'build']:
            if '--pull=false' not in parts or '--network' not in parts or parts[parts.index('--network') + 1] != 'none':
                raise AssertionError('The CPU source build must remain offline')
            code = Path(parts[-1]) / 'ml'
            if {item.name for item in code.iterdir()} != set(PRIVATE_NEW):
                raise AssertionError('The source build context escaped its seven-file closure')
            image_code = digest({name: file_hash(code / name) for name in PRIVATE_NEW})
        if len(parts) > 1 and parts[:2] == ['docker', 'run']:
            # Keep the pinned source's invocation while forbidding Docker's
            # implicit pull when an expected local image disappears.
            if not any(part.startswith('--pull') for part in parts):
                parts.insert(2, '--pull=never')
                command = parts
            if '--name' not in parts or '--gpus' in parts or '--device' in parts:
                raise AssertionError('Only named CPU containers are allowed')
            name = parts[parts.index('--name') + 1]
            if not (name.startswith('tulshe-adapter-evaluation-') or name.startswith('tulshe-private-release-')):
                raise AssertionError('Unexpected CPU model container')
            intent = {'name': name, 'kind': 'evaluation' if name.startswith('tulshe-adapter-evaluation-') else 'private',
                      'recorded_at': utc(), 'command_sha256': hashlib.sha256(json.dumps(parts).encode()).hexdigest(),
                      'returned': False}
            container_intents.append(intent)
            write_json(folder / 'container-intents.json', container_intents)
        result = command_run(command, *args, **kwargs)
        if image_code and result.returncode == 0:
            image = Path(parts[parts.index('--iidfile') + 1]).read_text().strip()
            image_intents.append({'image_id': image, 'code_digest': image_code, 'completed_at': utc()})
            write_json(folder / 'image-intents.json', image_intents)
        if intent:
            intent.update(returned=True, returncode=result.returncode)
            if intent['kind'] == 'private' and result.returncode == 0:
                intent['container_id'] = result.stdout.strip()
            write_json(folder / 'container-intents.json', container_intents)
        return result
    subprocess.run = observed_run

    # This is a real independent offline evaluation, not a signed fixture result.
    # Registry.register runs the exact existing CPU evaluator before signing.
    public = Registry(folder / 'public')
    evaluation_started = time.monotonic()
    manifest = public.register(EXPERIMENT)
    evaluation_seconds = time.monotonic() - evaluation_started
    assert manifest['adapter_sha256'] == ADAPTER
    assert manifest['base_checkpoint_digest'] == BASE_DIGEST
    assert manifest['dataset_digest'] == DATASET
    assert manifest['evaluation']['independently_recomputed'] is True
    public_bundle = new_bundle(public, manifest)
    public_negatives = negative_reads(public, manifest, folder / 'negative-copies')
    write_json(folder / 'source-candidate.json', {
        'manifest': manifest, 'bundle': public_bundle, 'negative_reads': public_negatives,
        'evaluation_seconds': evaluation_seconds,
        'evaluation_forward_counts': {
            'baseline': manifest['evaluation']['before']['sequences'],
            'adapter': manifest['evaluation']['after']['sequences'],
            'provenance': 'Exact executed measure loop: one forward per held-out sequence, before and after adapter load; not a runtime-hook counter.'}})

    crypto.create_keyring(folder / 'keys')
    db.migrate()
    actors = {
        'staff': {'user': 'cpu_model_staff', 'workspace': 'cpu_model_staff_workspace'},
        'owner': {'user': 'cpu_model_owner', 'workspace': 'cpu_model_owner_workspace'},
        'foreign': {'user': 'cpu_model_foreign', 'workspace': 'cpu_model_foreign_workspace'},
    }
    with db.transaction() as conn:
        for kind, actor in actors.items():
            conn.execute('INSERT INTO users(id,email,name,is_staff,allowance_issued) VALUES(%s,%s,%s,%s,true)',
                         (actor['user'], actor['user'] + '@example.test', 'CPU HTTP ' + kind, kind == 'staff'))
            conn.execute("INSERT INTO workspaces(id,name,plan) VALUES(%s,%s,'creator')",
                         (actor['workspace'], 'CPU HTTP ' + kind))
            conn.execute("INSERT INTO memberships(workspace_id,user_id,role) VALUES(%s,%s,'owner')",
                         (actor['workspace'], actor['user']))
            billing.grant(conn, actor['workspace'], 'allowance', 1000, 'cpu-http-model:' + kind)
    fixture = {'api': 'http://127.0.0.1:' + str(port), 'web': os.environ['TULSHE_WEB_ORIGIN'],
               'actors': actors, 'source_release_id': manifest['release_id'],
               'control_key': (folder / 'control.key').read_text().strip(),
               'checks_file': str(folder / 'checks.json')}
    write_json(folder / 'fixture.json', fixture)
    stop = threading.Event()
    errors = []
    threads = []
    live_isolation = {}
    private_negatives = {}
    private_bundles = {}
    error_lock = threading.Lock()
    from services.api.main import app

    # Observe actual HTTP, allowing only the exact newly attested private cell.
    # There is no synthetic response, remote transport or blanket RFC1918 allow.
    import httpx
    calls = []
    original_transport = httpx.HTTPTransport.handle_request
    def owned_http(transport, request):
        registry = private_registry()
        approved = False
        for entry in registry.snapshot()['releases']:
            value = registry.read(entry['release_id'], entry['workspace_namespace'], allow_retired=True)
            row = inspect('tulshe-' + entry['release_id'])
            if row and attest_owned(registry, value, row):
                addresses = row['NetworkSettings']['Networks']
                approved = any(request.url.host == network['IPAddress'] for network in addresses.values())
                if approved:
                    approved = request.url.scheme == 'http' and request.url.port == 18210
                    break
        if not approved:
            with error_lock:
                calls.append({'method': request.method, 'path': request.url.path, 'allowed': False})
            raise AssertionError('HTTP escaped the exact owned CPU cell')
        response = original_transport(transport, request)
        with error_lock:
            if len(calls) >= 4096:
                raise AssertionError('The finite CPU fixture exceeded its HTTP observation bound')
            calls.append({'method': request.method, 'path': request.url.path,
                          'status': response.status_code, 'allowed': True})
        return response
    httpx.HTTPTransport.handle_request = owned_http

    def control(request):
        if not hmac.compare_digest(request.headers.get('X-CPU-Fixture-Key', ''), fixture['control_key']):
            raise HTTPException(status_code=403, detail='Owned CPU fixture control required')

    def work():
        while not stop.is_set():
            try:
                active = admin.run_once()
                active = worker.run_once('interactive') or active
                if not active:
                    stop.wait(.05)
            except BaseException as error:
                with error_lock:
                    errors.append(type(error).__name__)
                # Preserve first failure and stop dispatching additional work.
                stop.set()

    @asynccontextmanager
    async def lifespan(_app):
        thread = threading.Thread(target=work, name='owned-cpu-model-worker', daemon=False)
        threads.append(thread)
        thread.start()
        try:
            yield
        finally:
            stop.set()
            thread.join(timeout=45)
            write_json(folder / 'worker-stop.json', {'stopped': not thread.is_alive(), 'errors': errors})

    app.router.lifespan_context = lifespan

    def isolation(registry, private_manifest):
        release = private_manifest['release_id']
        state = registry.state()
        cell = state.get('warm', {}).get(release)
        row = inspect(cell['container_id']) if cell else None
        if row:
            network = inspect_network(network_name(release))
            assert attest_owned(registry, private_manifest, row, network=network)
            host = row['HostConfig']
            captured = {
                'release_id': release, 'container_id': row['Id'], 'network_id': network['Id'],
                'observed_at': utc(), 'image_id': row['Image'],
                'checks': {
                    'exact_owned_identity': True, 'no_gpu': not host.get('DeviceRequests'),
                    'gpu_environment_void': 'NVIDIA_VISIBLE_DEVICES=void' in row['Config']['Env'],
                    'cpu_two': host['NanoCpus'] == 2_000_000_000,
                    'memory_3g': host['Memory'] == 3 * 1024 ** 3,
                    'pids128': host['PidsLimit'] == 128,
                    'read_only_root': host['ReadonlyRootfs'],
                    'no_published_ports': not host.get('PortBindings'),
                    'internal_owned_network': network['Internal'] is True,
                    'no_registry_signer_mounted': all(
                        not Path(m['Source']).name.startswith('.signing-key') for m in row['Mounts'])}}
            assert all(captured['checks'].values())
            live_isolation[release] = captured
            return {**captured, 'capture_kind': 'live', 'container_present': True, 'network_present': True}
        record = state.get('orphaned_cells', {}).get(release)
        prior = live_isolation.get(release)
        if record and prior:
            assert record['container_id'] == prior['container_id'] and record['network_id'] == prior['network_id']
            return {**prior, 'capture_kind': 'retained_live_observation',
                    'cleanup': {k: record.get(k) for k in ['fenced', 'removed', 'payloads_purged', 'network_removed']},
                    'container_present': inspect(prior['container_id']) is not None,
                    'network_present': inspect_network(prior['network_id']) is not None}
        return None

    @app.get('/_fixture/evidence')
    def evidence(request: Request):
        control(request)
        registry = private_registry()
        isolation_rows = []
        for entry in registry.snapshot()['releases']:
            value = registry.read(entry['release_id'], entry['workspace_namespace'], allow_retired=True)
            if value['release_id'] not in private_bundles:
                private_bundles[value['release_id']] = new_bundle(registry, value, private=True)
                private_negatives[value['release_id']] = negative_reads(
                    registry, value, folder / 'negative-copies', private=True)
            observed = isolation(registry, value)
            if observed:
                isolation_rows.append(observed)
        with db.transaction() as conn:
            jobs = conn.execute('SELECT id,workspace_id,state,charged_credits,released_credits,payload,result,output_text FROM jobs ORDER BY created_at,id').fetchall()
            counts = {key: conn.execute(query).fetchone()['n'] for key, query in {
                'held_credits': 'SELECT coalesce(sum(held),0) n FROM credit_lots',
                'inference_intents': 'SELECT count(*) n FROM inference_attempts',
                'settlements': "SELECT count(*) n FROM journals WHERE operation_id LIKE 'settle:%'",
                'result_events': "SELECT count(*) n FROM job_events WHERE type='result'",
                'journals_unbalanced': 'SELECT count(*) n FROM (SELECT journal_id FROM postings GROUP BY journal_id HAVING sum(credits)<>0) q',
            }.items()}
            actions = conn.execute("SELECT id,kind,state,result,error_code FROM admin_actions ORDER BY created_at,id").fetchall()
            purges = conn.execute('SELECT job_id,state,attempts FROM runtime_purges ORDER BY job_id').fetchall()
        safe_jobs = []
        for job in jobs:
            payload = job.pop('payload')
            release = payload.get('release_id')
            path = folder / 'private/cells' / str(release) / 'attempts.sqlite'
            receipt = None
            if path.is_file():
                with sqlite3.connect('file:' + str(path) + '?mode=ro', uri=True) as conn:
                    receipt = conn.execute('SELECT state,response FROM attempts WHERE request_id=?', (job['id'],)).fetchone()
            safe_jobs.append({**job, 'release_id': release,
                              'checkpoint_digest': payload.get('checkpoint_digest'),
                              'workspace_namespace': payload.get('workspace_namespace'),
                              'receipt_state': receipt[0] if receipt else None,
                              'encrypted_receipt_payload_present': bool(receipt and receipt[1])})
        verified = list(registry.state().get('verified', {}).values())
        generation_tokens = sum(row.get('usage', {}).get('output_tokens', 0) for row in verified)
        generation_tokens += sum((row.get('result') or {}).get('usage', {}).get('output_tokens', 0) for row in safe_jobs)
        return {'jobs': safe_jobs, 'actions': actions, **counts, 'purges': purges,
                'source_candidate': json.loads((folder / 'source-candidate.json').read_text()),
                'private_bundles': private_bundles, 'private_negative_reads': private_negatives,
                'private_registry': registry.snapshot(), 'isolation': isolation_rows,
                'qualified': False, 'production_eligible': False, 'private_training_performed': False,
                'real_generations_proven_by_receipts': len(verified) + len([row for row in safe_jobs if row['state'] == 'completed']),
                'actual_output_tokens': generation_tokens,
                'warm_forward_counts': {'cell_count': len(isolation_rows), 'per_cell': 1,
                                        'provenance': 'One actual cell initialization; exact Cell constructor performs one warm forward. No independent runtime counter installed.'},
                'gpu_model_starts': 0, 'vendor_calls': 0, 'worker_errors': list(errors),
                'cell_http_calls': list(calls),
                'unexpected_http_attempts': sum(not item['allowed'] for item in calls)}

    @app.post('/_fixture/purge')
    def purge(request: Request):
        control(request)
        return {'acknowledged': runtime_cleanup.cleanup()}

    @app.post('/_fixture/withdraw')
    def withdraw(request: Request):
        control(request)
        with db.transaction() as conn:
            rights.enqueue_account(conn, actors['owner']['user'])
        return {'pending': True}

    @app.post('/_fixture/cleanup')
    def cleanup(request: Request):
        control(request)
        rights.cleanup()
        result = private_adapter.reconcile()
        return {'controller': result, 'purges': runtime_cleanup.cleanup()}

    @app.post('/_fixture/stop')
    def stop_dispatch(request: Request):
        control(request)
        stop.set()
        for thread in threads:
            thread.join(timeout=45)
        return {'stopped': all(not thread.is_alive() for thread in threads), 'errors': list(errors)}

    import uvicorn
    uvicorn.run(app, host='127.0.0.1', port=port, access_log=False, timeout_graceful_shutdown=45)
