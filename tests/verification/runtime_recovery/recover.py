"""Resume the exact stopped local model cells without replacing images or pins.

Default is a read-only preflight. --run resumes only the ten canonical names in
the saved November16 inventory. Private configuration and credentials never enter
the report. Each physical GPU initializes serially; separate GPUs may overlap.
"""
from __future__ import annotations
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path
import sys as _launch_policy_sys
_launch_policy_sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from infra.gpu.launch_policy import guard_docker, require_device
import subprocess
import sys
import time

import httpx

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
OUT = ROOT / 'artifacts/verification/runtime-recovery'
GROUPS = {
    0: ['tulshe-text-gpu0'],
    2: ['tulshe-research-gpu2'],
    1: ['tulshe-image-gpu1', 'tulshe-conditioned-audio-gpu1', 'tulshe-conditioned-wan-gpu1'],
    4: ['tulshe-speech-gpu4', 'tulshe-music-gpu4', 'tulshe-effects-gpu4', 'tulshe-video-gpu4', 'tulshe-conditioned-image-gpu4'],
}
PREFIXES = {
    'tulshe-text-gpu0': 'd33f5c23da40', 'tulshe-research-gpu2': '2e2a89d9ceab',
    'tulshe-image-gpu1': '0e4bbc8ed4f6', 'tulshe-conditioned-audio-gpu1': '278ce27f2dee',
    'tulshe-conditioned-wan-gpu1': '811797587d5d', 'tulshe-speech-gpu4': 'e820006d2add',
    'tulshe-music-gpu4': '940559207c27', 'tulshe-effects-gpu4': 'e37863435249',
    'tulshe-video-gpu4': 'e37863435249', 'tulshe-conditioned-image-gpu4': '3bb868e13c11',
}

def stamp(): return datetime.now(timezone.utc).isoformat()
def docker(*args):
    guard_docker(['docker', *args])
    result = subprocess.run(['docker', *args], capture_output=True, text=True, check=True)
    return result.stdout
def inspect(name): return json.loads(docker('inspect', name))[0]
def sha(value): return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
def state(row):
    return {
        'container_id': row['Id'], 'runtime_image_digest': row['Image'],
        'state': row['State']['Status'], 'started_at': row['State']['StartedAt'],
        'finished_at': row['State']['FinishedAt'],
        'gpu_device_ids': [device for request in row['HostConfig'].get('DeviceRequests', []) for device in request.get('DeviceIDs', [])],
        'configuration_sha256': sha({'Config': row['Config'], 'HostConfig': row['HostConfig'], 'Mounts': sorted(row['Mounts'], key=lambda m: m['Destination'])}),
    }

def preflight():
    os.environ.update(json.loads((ROOT / '.data/runtime-env.json').read_text()))
    from services.api.db import transaction
    with transaction() as conn:
        counts = conn.execute("SELECT (SELECT count(*) FROM jobs WHERE state NOT IN ('completed','partial','failed','cancelled')) nonterminal_jobs,(SELECT count(*) FROM outbox WHERE done=false) unfinished_outbox,(SELECT count(*) FROM outbox WHERE lease_until>clock_timestamp()) live_execution_leases").fetchone()
    if any(counts.values()): raise RuntimeError('Active work prevents bounded runtime recovery')
    locks = [ROOT / '.data/gpu1-shared/gpu1.lock', ROOT / '.data/media-gpu4/gpu4.lock',
             ROOT / '.data/resident-hardening/devices/gpu0.lock', ROOT / '.data/resident-hardening/devices/gpu2.lock']
    for lock in locks:
        if not lock.is_file() or Path(str(lock) + '.poison').exists(): raise RuntimeError('Missing or poisoned shared-device mutex')
        with lock.open('a') as stream:
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
            fcntl.flock(stream, fcntl.LOCK_UN)
    apps = subprocess.check_output(['nvidia-smi', '--query-compute-apps=pid,gpu_uuid,used_memory', '--format=csv,noheader'], text=True).strip()
    if apps: raise RuntimeError('Compute applications already hold the recovery GPUs')
    broker = ROOT / '.data/conditioned-runtime/broker'
    if not (broker / 'broker.sock').is_socket() or not (broker / 'token').is_file(): raise RuntimeError('Pinned private codec broker is absent')
    before = {}
    for gpu, names in GROUPS.items():
        for name in names:
            row = inspect(name)
            if row['Image'].removeprefix('sha256:')[:12] != PREFIXES[name]: raise RuntimeError('Canonical image differs from saved inventory: ' + name)
            if row['State']['Running']: raise RuntimeError('Canonical cell is already active: ' + name)
            if state(row)['gpu_device_ids'] != [str(gpu)]: raise RuntimeError('Physical GPU differs: ' + name)
            if any(not Path(m['Source']).exists() for m in row['Mounts']): raise RuntimeError('A required bind-mount source is absent: ' + name)
            if not row['HostConfig']['ReadonlyRootfs'] or row['Config']['User'] in {'', '0', 'root'}: raise RuntimeError('Isolation settings differ: ' + name)
            before[name] = state(row)
    return {'checked_at': stamp(), 'database': counts, 'mutexes_free_and_unpoisoned': True,
            'compute_applications_before': 0, 'display_gpu_excluded': 3, 'containers': before}

def conditioned_ready(name, image, timeout=480):
    from services.workers.media.native.conditioned_registry import configuration
    target = 'wan22-performer' if '-wan-' in name else 'kandinsky6-master-audio'
    cfg, secret = configuration(target)
    started = time.monotonic()
    with httpx.Client(timeout=2, trust_env=False, follow_redirects=False, headers={'Authorization': 'Bearer ' + secret}) as client:
        while time.monotonic() - started < timeout:
            row = inspect(name)
            if not row['State']['Running']: raise RuntimeError('Canonical conditioned cell exited: ' + name)
            try:
                response = client.get(cfg['base_url'] + '/healthz')
                info = response.json()
                if response.status_code == 200 and info.get('ready') is True and info.get('runtime_image_digest') == image:
                    if any(info.get(k) != cfg.get(k) for k in ['target', 'model_id', 'release_id', 'upstream_revision', 'adapter_digest', 'checkpoint_digest', 'resource_pool_id', 'max_execution_seconds'] if k in cfg):
                        raise RuntimeError('Authenticated conditioned health pin mismatch: ' + name)
                    return {k: info.get(k) for k in ['ready', 'target', 'runtime_image_digest', 'adapter_digest', 'checkpoint_digest', 'resource_pool_id', 'max_execution_seconds']}
            except (httpx.HTTPError, ValueError): pass
            time.sleep(.5)
    raise TimeoutError('Conditioned readiness timeout: ' + name)

def recover_group(gpu, before, plans):
    require_device(gpu)
    from infra.gpu import resident_hardening as resident, image_runtime
    records = []
    for name in GROUPS[gpu]:
        started = time.monotonic()
        row = inspect(name)
        if row['Id'] != before[name]['container_id'] or state(row)['configuration_sha256'] != before[name]['configuration_sha256']:
            raise RuntimeError('Canonical identity/configuration changed after preflight: ' + name)
        docker('start', name)
        image = row['Image']
        if name == 'tulshe-image-gpu1':
            image_runtime.proxy()
            image_runtime.wait_ready(image)
            health = {'ready': True, 'runtime_image_digest': image}
        elif name in plans:
            resident.ensure_proxy(plans[name], inspect(name))
            resident.ready(plans[name], image, timeout=480)
            health = {'ready': True, 'runtime_image_digest': image}
        else:
            health = conditioned_ready(name, image)
        after = state(inspect(name))
        if after['container_id'] != before[name]['container_id'] or after['runtime_image_digest'] != image:
            raise RuntimeError('Recovery replaced a canonical cell: ' + name)
        records.append({'name': name, 'gpu': gpu, 'startup_seconds': round(time.monotonic() - started, 3), 'health': health, 'after': after})
        print(json.dumps({'name': name, 'ready': True, 'seconds': records[-1]['startup_seconds']}), flush=True)
    return records

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run', action='store_true')
    args = parser.parse_args()
    if args.run:
        for gpu in GROUPS: require_device(gpu)
    OUT.mkdir(parents=True, exist_ok=True)
    report = {'schema_version': '1.0.0', 'started_at': stamp(), 'mode': 'restore' if args.run else 'preflight',
              'scope': 'Same-image local runtime restoration and authenticated readiness; no generation, provider calls or production qualification.',
              'preflight': preflight(), 'restored': [], 'errors': [], 'model_generation_calls': 0}
    (OUT / 'recovery.json').write_text(json.dumps(report, indent=2) + '\n')
    if args.run:
        plans = {p['cell']: p for p in json.loads((ROOT / '.data/resident-hardening/plans.json').read_text())}
        with ThreadPoolExecutor(max_workers=4) as pool:
            futures = {pool.submit(recover_group, gpu, report['preflight']['containers'], plans): gpu for gpu in GROUPS}
            for future in as_completed(futures):
                try: report['restored'].extend(future.result())
                except Exception as error:
                    report['errors'].append({'gpu': futures[future], 'type': type(error).__name__, 'message': str(error)})
                (OUT / 'recovery.json').write_text(json.dumps(report, indent=2) + '\n')
    report['completed_at'] = stamp()
    report['observed_after'] = {name: state(inspect(name)) for names in GROUPS.values() for name in names}
    report['success'] = not report['errors'] and (not args.run or len(report['restored']) == 10)
    (OUT / 'recovery.json').write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps({'success': report['success'], 'restored': len(report['restored']), 'errors': report['errors']}))
    if not report['success']: raise SystemExit(1)

if __name__ == '__main__': main()
