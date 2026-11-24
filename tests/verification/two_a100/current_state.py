"""Observe the two-A100 deployment without starting containers or submitting work.

Only the development session POST writes application state. Credentials and full
Docker/runtime-environment inspections remain private and are never serialized.
"""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
from zoneinfo import ZoneInfo

import httpx

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
CLIENT_TIMEZONE = 'America/New_York'
TARGET = ROOT / 'artifacts/verification/two-a100' / datetime.now(ZoneInfo(CLIENT_TIMEZONE)).strftime('%Y%m%d') / 'current-state.json'


def stamp():
    return datetime.now(timezone.utc).isoformat()


def main():
    started = stamp()
    runtime = json.loads((ROOT / '.data/runtime-env.json').read_text())
    if not isinstance(runtime, dict) or any(not isinstance(k, str) or not isinstance(v, str) for k, v in runtime.items()):
        raise RuntimeError('Runtime settings must contain strings.')
    os.environ.update(runtime)

    from infra.gpu import two_a100 as controller
    from services.api import capacity
    from services.api.db import transaction
    from services.api.operations import database_metrics
    from services.workers.gpu_policy import GPUProfileError, physical_device

    class ReadOnlyDocker(controller.Docker):
        def call(self, method, path, **kwargs):
            if method != 'GET':
                raise RuntimeError('This observer permits only Docker GET operations.')
            return super().call(method, path, **kwargs)

    errors = []
    docker = ReadOnlyDocker()
    try:
        current = controller.status(docker)
        layout = controller.layout()
        owned = {row['container_id'] for row in current['cells'].values()}
        for key, cell in current['cells'].items():
            inspected = docker.inspect(cell['container_id'])
            cell.update(state=inspected['State']['Status'],
                        started_at=inspected['State']['StartedAt'],
                        gpu_device_ids=controller.device_ids(inspected),
                        restart_policy=inspected['HostConfig']['RestartPolicy']['Name'])
            if cell['gpu_device_ids'] != [cell['device']] or cell['restart_policy'] != 'no':
                errors.append('configured_gpu_or_restart_policy:' + key)
        foreign_by_device = {str(device): controller.foreign_allocations(docker, device, owned)
                             for device in current['allowed_devices']}
        foreign = {}
        for name in sorted({name for names in foreign_by_device.values() for name in names}):
            row = docker.inspect(name)
            requests = row['HostConfig'].get('DeviceRequests') or []
            foreign[name] = {'running': row['State']['Running'], 'started_at': row['State']['StartedAt'],
                             'gpu_device_ids': sorted({ident for request in requests for ident in request.get('DeviceIDs') or []}),
                             'all_devices_requested': any(request.get('Count') == -1 for request in requests),
                             'restart_policy': row['HostConfig']['RestartPolicy']['Name']}
        containers = docker.call('GET', '/containers/json', params={'all': 'true'})
        tulshe_gpu = []
        for info in containers:
            if not any(name.lstrip('/').startswith('tulshe-') for name in info.get('Names', [])):
                continue
            row = docker.inspect(info['Id'])
            if row['HostConfig'].get('DeviceRequests'):
                tulshe_gpu.append({'running': row['State']['Running'],
                                   'restart_disabled': row['HostConfig']['RestartPolicy']['Name'] == 'no'})
        tulshe_summary = {'gpu_request_container_count': len(tulshe_gpu),
                          'running_count': sum(row['running'] for row in tulshe_gpu),
                          'restart_disabled_count': sum(row['restart_disabled'] for row in tulshe_gpu)}
    finally:
        docker.client.close()

    hardware = []
    output = subprocess.check_output(['nvidia-smi', '--query-gpu=index,name,memory.used,memory.free,memory.total',
                                      '--format=csv,noheader,nounits'], text=True, timeout=10)
    for line in output.splitlines():
        index, name, used, free, total = [value.strip() for value in line.split(',')]
        if 'A100' in name:
            hardware.append({'device': int(index), 'name': name, 'memory_used_mib': int(used),
                             'memory_free_mib': int(free), 'memory_total_mib': int(total)})

    spec = importlib.util.spec_from_file_location('current_state_owned_services', ROOT / 'tools/dev-services.py')
    manager = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(manager)
    services = {}
    for name in manager.SERVICES:
        record = manager.record(name)
        alive = manager.alive(record)
        profile = None
        if alive:
            try:
                environment = Path(f"/proc/{record['pid']}/environ").read_bytes().split(b'\0')
                profile = next((item.partition(b'=')[2].decode() for item in environment
                                if item.startswith(b'TULSHE_GPU_PROFILE=')), None)
            except OSError:
                errors.append('managed_service_environment_unreadable:' + name)
        services[name] = {'alive': alive, 'gpu_profile': profile}
    if not all(row['alive'] for row in services.values()):
        errors.append('managed_service_not_alive')

    http = {}
    with httpx.Client(timeout=30, trust_env=False) as client:
        for name, url in [('api', 'http://127.0.0.1:8000/healthz'),
                          ('api_s3', 'http://127.0.0.1:8001/healthz'),
                          ('web', 'http://127.0.0.1:5173/')]:
            response = client.get(url)
            http[name] = {'port': httpx.URL(url).port, 'status_code': response.status_code}
            if name != 'web' and response.status_code == 200:
                info = response.json()
                http[name].update({key: info.get(key) for key in ['status', 'profile', 'version']})
            if response.status_code != 200:
                errors.append('http_health:' + name)
        response = client.post('http://127.0.0.1:8000/v1/auth/dev-session', json={'user_id': 'user_alice'})
        response.raise_for_status()
        session = response.json()
        client.headers.update({'Authorization': 'Bearer ' + session['token'], 'X-Workspace-ID': 'workspace_alpha'})
        response = client.get('http://127.0.0.1:8000/v1/capabilities')
        response.raise_for_status()
        catalog = response.json()
        capabilities = []
        for cap in catalog['capabilities']:
            row = {key: cap.get(key) for key in ['id', 'mode', 'route', 'environment_profile', 'available',
                                                 'qualified', 'unavailable_code', 'unavailable_reason']}
            try:
                row['physical_device'] = physical_device(cap)
            except GPUProfileError:
                row['physical_device'] = None
                row['physical_mapping_rejected'] = True
            capabilities.append(row)

    with transaction() as conn:
        conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
        database_time = conn.execute('SELECT now() observed_at').fetchone()['observed_at'].isoformat()
        metrics = database_metrics(conn)
        counts = conn.execute("""SELECT
            (SELECT count(*) FROM jobs WHERE state NOT IN ('completed','partial','failed','cancelled')) nonterminal_jobs,
            (SELECT count(*) FROM outbox WHERE NOT done AND lease_until>now()) active_execution_leases,
            (SELECT count(*) FROM outbox WHERE lease_until>now()) all_live_execution_leases,
            (SELECT count(*) FROM outbox WHERE NOT done) unfinished_outbox,
            (SELECT COALESCE(sum(held),0) FROM credit_lots) held_credits,
            (SELECT count(*) FROM admin_actions WHERE kind='training.music_verify' AND state IN ('queued','running')) active_gpu_training
            """).fetchone()
        financial = {key: metrics[key] for key in ['unbalanced_journals', 'wallet_projection_drift',
                                                  'terminal_unsettled', 'runtime_purge_pending', 'deletion_backlog']}
    if any(counts.values()):
        errors.append('outstanding_jobs_leases_or_holds')
    if any(financial.values()):
        errors.append('financial_or_cleanup_backlog')
    fences = {str(device): {'maintenance': capacity.in_maintenance(device),
                            'unavailable_for_admission': capacity.device_unavailable(device)}
              for device in current['allowed_devices']}
    gpu_caps = [cap for cap in capabilities if cap.get('physical_device') is not None]
    native_caps = [cap for cap in capabilities if cap.get('environment_profile') in {'gpu-staging', 'research-staging'}]
    result = {
        'schema_version': '1.0.0', 'client_as_of': datetime.now(ZoneInfo(CLIENT_TIMEZONE)).date().isoformat(), 'client_timezone': CLIENT_TIMEZONE,
        'observation_started_at_utc': started, 'observed_at_utc': stamp(), 'database_observed_at_utc': database_time,
        'scope': 'Current CPU-service, configured GPU-container, authenticated catalog and financial observation; no model start, inference, release qualification or foreign-workload changes.',
        'collector_path': str(Path(__file__).resolve().relative_to(ROOT)),
        'collector_sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        'source_commit': subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip(),
        'gpu_profile_environment': os.environ.get('TULSHE_GPU_PROFILE'), 'two_a100_status': current,
        'cold_profile_groups': layout['groups'], 'maximum_running_cells_per_device': layout['maximum_running_cells_per_device'],
        'automatic_model_start': layout['automatic_model_start'], 'all_tulshe_gpu_containers': tulshe_summary,
        'foreign_allocations_by_allowed_device': foreign_by_device, 'foreign_containers': foreign,
        'foreign_allocation_blocks_activation': any(foreign_by_device.values()), 'hardware_a100_inventory': hardware,
        'admission_fences': fences, 'http_health': http, 'managed_services': services,
        'managed_services_alive': sum(row['alive'] for row in services.values()), 'managed_services_total': len(services),
        'database': dict(counts), 'financial': financial,
        'authenticated_catalog': {'status_code': response.status_code, 'actor': 'Alice development session',
                                  'workspace': 'workspace_alpha', 'price_version': catalog['price_version'],
                                  'total_capabilities': len(capabilities),
                                  'available_capabilities': sum(bool(cap['available']) for cap in capabilities),
                                  'physical_gpu_capabilities': len(gpu_caps),
                                  'available_physical_gpu_capabilities': sum(bool(cap['available']) for cap in gpu_caps),
                                  'native_profiles': len(native_caps),
                                  'available_native_profiles': sum(bool(cap['available']) for cap in native_caps),
                                  'available_by_environment': dict(Counter(cap['environment_profile'] for cap in capabilities if cap['available'])),
                                  'capabilities': capabilities},
        'development_sessions_created': 1, 'docker_mutations': 0, 'model_starts': 0,
        'generation_jobs_submitted': 0, 'model_generation_calls': 0, 'live_model_qualification': False,
        'observation_errors': errors, 'snapshot_checks_passed': not errors,
    }
    TARGET.parent.mkdir(parents=True, exist_ok=True)
    TARGET.write_text(json.dumps(result, indent=2) + '\n')
    print(json.dumps({'output': str(TARGET.relative_to(ROOT)), 'snapshot_checks_passed': not errors,
                      'observed_at_utc': result['observed_at_utc'], 'managed_services_alive': result['managed_services_alive'],
                      'http_health': {key: row['status_code'] for key, row in http.items()}, 'database': dict(counts),
                      'financial': financial, 'available_native_profiles': result['authenticated_catalog']['available_native_profiles'],
                      'available_physical_gpu_capabilities': result['authenticated_catalog']['available_physical_gpu_capabilities'],
                      'foreign_allocation_blocks_activation': result['foreign_allocation_blocks_activation'],
                      'observation_errors': errors}))


if __name__ == '__main__':
    main()
