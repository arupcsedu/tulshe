"""Bounded source-only SR qualification; CPU compatibility precedes GPU action.

The CPU mode imports no local Torch or app worker and never exposes a GPU to its
offline container. An unsupported checkpoint stops before any GPU4 maintenance.
"""
from __future__ import annotations
import argparse
import fcntl
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import sys as _launch_policy_sys
_launch_policy_sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from infra.gpu.launch_policy import guard_docker, require_device
import secrets
import shutil
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from infra.gpu import qualify_video_sr_worker as worker
from services.workers.gpu_device import fenced

LABEL = 'com.tulshe.video-sr-qualification'
BASE = Path('/raid/arup/.cache/tulshe-models/Kandinsky-6.0-Lite-distill-5s-Diffusers') / worker.BASE_REVISION
SR = Path('/raid/arup/.cache/tulshe-models/Kandinsky-6.0-VSR-distilled2steps-5s-Diffusers') / worker.SR_REVISION
SOURCE = Path(worker.__file__).resolve()
DEVICE_LOCK = ROOT / '.data/media-gpu4/gpu4.lock'
NATIVE_CELLS = ['tulshe-text-gpu0', 'tulshe-research-gpu2', 'tulshe-image-gpu1',
                'tulshe-conditioned-wan-gpu1', 'tulshe-conditioned-audio-gpu1',
                'tulshe-speech-gpu4', 'tulshe-music-gpu4', 'tulshe-music-120-gpu4',
                'tulshe-video-gpu4', 'tulshe-effects-gpu4', 'tulshe-conditioned-image-gpu4']
GPU4_MODELS = ['Qwen/Qwen3-TTS-12Hz-0.6B-CustomVoice', 'ACE-Step/Ace-Step1.5',
               worker.BASE_MODEL, 'OpenMOSS-Team/MOSS-SoundEffect']
ORIGINAL_DIRECTORY = Path(__file__).resolve().parents[2] / 'artifacts/verification/video-sr/actual-20261120'
ORIGINAL_HASHES = {'result.json': 'd3d5d56baa3bbba0686968e562cb165ec8a95575df4250d00229fed909749e17',
                   'executed-controller.py': '5eeff05bbacb2d40709e2b1d7d0dabd253802bd90ca72437e90ad02cb0d678e2',
                   'executed-worker.py': 'd499655cff2e1e2382c682a364b274339e429c97cbbd02f58a0994002e41e903'}


def packed(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':')).encode()


def require(value, code):
    if not value:
        raise RuntimeError(code)


def command(arguments, *, timeout=30):
    guard_docker(arguments)
    result = subprocess.run(arguments, capture_output=True, text=True, timeout=timeout)
    require(result.returncode == 0, 'CONTAINER_CONTROL_FAILED')
    return result.stdout + result.stderr if arguments[:2] == ['docker', 'logs'] else result.stdout


def inspect(ident):
    result = subprocess.run(['docker', 'inspect', '--type', 'container', ident], capture_output=True, text=True, timeout=10)
    if result.returncode:
        require('No such' in result.stderr or 'not found' in result.stderr, 'CONTAINER_INSPECTION_FAILED')
        return None
    return json.loads(result.stdout)[0]


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    path.write_text(json.dumps(value, indent=2, default=str) + '\n'); path.chmod(0o600)


def verify_snapshot(folder, model, revision, expected):
    value = worker.snapshot(folder, model, revision, expected)
    manifest = json.loads((folder / 'snapshot-manifest.json').read_text())
    for item in manifest['files']:
        require(worker.sha(folder / item['path']) == item['sha256'], 'CHECKPOINT_BYTES_CHANGED')
    return {**value, 'all_file_hashes_verified': True,
            'manifest_sha256': worker.sha(folder / 'snapshot-manifest.json')}


def new_request(run_id, gpu_uuid):
    return {**worker.FIXED, 'run_id': run_id, 'gpu_uuid': gpu_uuid, 'worker_sha256': worker.sha(SOURCE)}


def allocator_receipt_valid(result, *, effective=False):
    value = result.get('allocator_configuration', {})
    return (isinstance(value, dict) and value.get('environment') == worker.FIXED['allocator_conf'] and
            value.get('backend') == 'native' and value.get('cuda_graphs') is False and
            (not effective or value.get('effective_settings', {}).get('expandable_segments') is True))


def source_lineage(output):
    """Keep the original failed trial immutable and capture reused host helpers."""
    for name, digest in ORIGINAL_HASHES.items():
        require(worker.sha(ORIGINAL_DIRECTORY / name) == digest, 'ORIGINAL_EXPERIMENT_CHANGED')
    shared = {}
    directory = Path(__file__).resolve().parents[2]
    for relative in ('services/workers/gpu_device.py', 'infra/gpu/resident_hardening.py'):
        path = directory / relative
        target = output / ('shared-' + path.name)
        shutil.copyfile(path, target)
        shared[relative] = worker.sha(target)
    return {'experiment_profile': worker.FIXED['experiment_profile'],
            'original_experiment': {'path': 'artifacts/verification/video-sr/actual-20261120', 'sha256': ORIGINAL_HASHES},
            'shared_host_source_sha256': shared, 'changed_source': 'executed-controller.py and executed-worker.py',
            'allocator_environment': {'PYTORCH_ALLOC_CONF': worker.FIXED['allocator_conf']},
            'unchanged_math': 'BF16; base10; SR2 per tile;6tiles;121frames; source audio; CPU Lanczos1280x720'}


def cpu_launch(folder, name):
    require(name.startswith('tulshe-video-sr-cpu-') and len(name) == len('tulshe-video-sr-cpu-') + 16, 'CPU_NAME')
    args = ['docker', 'run', '-d', '--name', name, '--label', LABEL + '=' + name.removeprefix('tulshe-video-sr-cpu-'),
            '--runtime', 'runc', '--network', 'none', '--ipc', 'none', '--read-only', '--cap-drop', 'ALL',
            '--security-opt', 'no-new-privileges', '--user', str(os.getuid()) + ':' + str(os.getgid()),
            '--cpus', '8', '--memory', '96g', '--memory-swap', '96g', '--pids-limit', '512',
            '--ulimit', 'core=0:0', '--log-driver', 'local', '--log-opt', 'max-size=1m', '--log-opt', 'max-file=2',
            '--tmpfs', '/tmp:rw,nosuid,nodev,size=4g,uid=' + str(os.getuid()) + ',gid=' + str(os.getgid()) + ',mode=0700']
    environment = {'PYTHONPATH': '/opt/tulshe', 'NVIDIA_VISIBLE_DEVICES': 'void', 'PYTHONDONTWRITEBYTECODE': '1',
                   'HF_HUB_OFFLINE': '1', 'TRANSFORMERS_OFFLINE': '1', 'HF_HUB_DISABLE_TELEMETRY': '1',
                   'DO_NOT_TRACK': '1', 'HOME': '/runtime/home', 'HF_HOME': '/runtime/hf',
                   'USER': 'tulshe-qualification', 'LOGNAME': 'tulshe-qualification',
                   'PYTORCH_ALLOC_CONF': worker.FIXED['allocator_conf'],
                   'OMP_NUM_THREADS': '4', 'MKL_NUM_THREADS': '4', 'OPENBLAS_NUM_THREADS': '1', 'MAX_JOBS': '2'}
    for key, value in environment.items():
        args += ['-e', key + '=' + value]
    for source, destination, readonly in [(BASE, '/models/base', True), (SR, '/models/sr', True),
                                         (folder / 'worker.py', '/worker.py', True),
                                         (folder / 'request.json', '/run/request.json', True),
                                         (folder / 'runtime', '/runtime', False)]:
        args += ['--mount', 'type=bind,src=' + str(source) + ',dst=' + destination + (',readonly' if readonly else '')]
    return args + ['--entrypoint', '/usr/bin/python3', worker.IMAGE, '/worker.py', '--phase', 'cpu']


def owned(ident, name, run_id):
    row = inspect(ident)
    require(row is not None and row['Id'] == ident and row['Name'] == '/' + name and
            row['Image'] == worker.IMAGE and row['Config']['Labels'].get(LABEL) == run_id, 'CANDIDATE_IDENTITY_CHANGED')
    return row


def cpu_isolation(row, folder):
    host = row['HostConfig']; mounts = {v['Destination']: v for v in row['Mounts']}
    checks = {'immutable_image': row['Image'] == worker.IMAGE,
              'cpu_runc': host['Runtime'] == 'runc' and not host.get('DeviceRequests') and not host.get('Devices'),
              'network_none': host['NetworkMode'] == 'none' and not host.get('PortBindings'), 'read_only_root': host['ReadonlyRootfs'] is True,
              'no_privilege': not host['Privileged'] and host['CapDrop'] == ['ALL'] and
                              'no-new-privileges' in host.get('SecurityOpt', []),
              'nonroot': row['Config']['User'] == str(os.getuid()) + ':' + str(os.getgid()) and os.getuid() != 0,
              'bounded_ram_cpu_pid': host['Memory'] == host['MemorySwap'] == 96 * 1024 ** 3 and
                                     host['NanoCpus'] == 8 * 10 ** 9 and host['PidsLimit'] == 512,
              'exact_mounts': len(row['Mounts']) == 5 and all(m['Type'] == 'bind' for m in row['Mounts']) and
                              set(mounts) == {'/models/base', '/models/sr', '/worker.py', '/run/request.json', '/runtime'} and
                              mounts['/models/base']['Source'] == str(BASE) and mounts['/models/sr']['Source'] == str(SR) and
                              mounts['/worker.py']['Source'] == str(folder / 'worker.py') and
                              mounts['/run/request.json']['Source'] == str(folder / 'request.json') and
                              mounts['/runtime']['Source'] == str(folder / 'runtime') and mounts['/runtime']['RW'] is True,
              'readonly_inputs': all(not mounts[name]['RW'] for name in ('/models/base', '/models/sr', '/worker.py', '/run/request.json'))}
    require(all(checks.values()), 'CPU_ISOLATION_FAILED')
    return checks


def cpu_proof(output):
    output.mkdir(parents=True, exist_ok=False); run_id = secrets.token_hex(8)
    shutil.copyfile(Path(__file__), output / 'executed-controller.py')
    shutil.copyfile(SOURCE, output / 'executed-worker.py')
    folder = ROOT / '.data/video-sr' / run_id; folder.mkdir(parents=True, mode=0o700)
    (folder / 'runtime/home').mkdir(parents=True)
    shutil.copyfile(SOURCE, folder / 'worker.py'); (folder / 'worker.py').chmod(0o400)
    raw = command(['nvidia-smi', '-i', '4', '--query-gpu=uuid', '--format=csv,noheader,nounits']).strip()
    request = new_request(run_id, raw); worker.validate_request(request); write(folder / 'request.json', request)
    record = {'schema_version': '1.0.0', 'phase': 'cpu', 'started_at': datetime.now(timezone.utc).isoformat(),
              'run_id': run_id, 'request_scope': request, 'private_state': str(folder.relative_to(ROOT)),
              'image': worker.IMAGE, 'worker_sha256': worker.sha(SOURCE),
              'controller_sha256': worker.sha(Path(__file__)), 'gpu_generation_chains': 0,
              'source_lineage': source_lineage(output),
              'snapshots': [verify_snapshot(BASE, worker.BASE_MODEL, worker.BASE_REVISION, worker.BASE_CHECKPOINT),
                            verify_snapshot(SR, worker.SR_MODEL, worker.SR_REVISION, worker.SR_CHECKPOINT)]}
    name = 'tulshe-video-sr-cpu-' + run_id; ident = None; started = time.monotonic()
    try:
        ident = command(cpu_launch(folder, name)).strip(); row = owned(ident, name, run_id)
        record['container_id'] = ident; record['isolation'] = cpu_isolation(row, folder)
        while row['State']['Running']:
            require(time.monotonic() - started < 900, 'CPU_LOAD_DEADLINE')
            time.sleep(.5); row = owned(ident, name, run_id)
        record['container_exit_code'] = row['State']['ExitCode']
        result_file = folder / 'runtime/result.json'
        record['worker_result'] = json.loads(result_file.read_text()) if result_file.exists() else {'state': 'crashed_before_result'}
        require(record['worker_result'].get('worker_sha256') == worker.sha(SOURCE), 'CPU_RESULT_SOURCE_CHANGED')
        require(record['worker_result'].get('request_scope') == request, 'CPU_RESULT_SCOPE_CHANGED')
    except BaseException as error:
        record['error_code'] = str(error) if isinstance(error, RuntimeError) else type(error).__name__
    finally:
        row = inspect(ident or name)
        if row is not None:
            owned(row['Id'], name, run_id)
            try:
                content = command(['docker', 'logs', row['Id']], timeout=10)
                (folder / 'cpu.log').write_text(content); (folder / 'cpu.log').chmod(0o600)
                record['private_log_sha256'] = hashlib.sha256(content.encode()).hexdigest()
            except Exception as error:
                record['log_error_code'] = type(error).__name__
            finally:
                command(['docker', 'rm', '-f', row['Id']], timeout=30)
        record['wall_seconds'] = time.monotonic() - started
        record['completed_at'] = datetime.now(timezone.utc).isoformat()
        result = record.get('worker_result', {})
        if worker.sha(Path(__file__)) != record['controller_sha256']:
            record['error_code'] = 'CONTROLLER_SOURCE_CHANGED'
        record['passed'] = (not record.get('error_code') and not record.get('log_error_code') and
                            record.get('container_exit_code') == 0 and result.get('state') == 'cpu_compatible' and
                            result.get('worker_sha256') == record['worker_sha256'] == worker.sha(SOURCE) and
                            result.get('request_scope') == request and allocator_receipt_valid(result))
        write(output / 'result.json', record)
    print(json.dumps({'phase': 'cpu', 'passed': record['passed'], 'state': record.get('worker_result', {}).get('state'),
                      'error_code': record.get('worker_result', {}).get('error_code'), 'wall_seconds': record['wall_seconds']}), flush=True)
    require(record['passed'], 'CPU_COMPATIBILITY_NOT_VERIFIED')


def device_sample():
    raw = command(['nvidia-smi', '-i', '4', '--query-gpu=index,uuid,name,memory.total,memory.used,memory.free,utilization.gpu',
                   '--format=csv,noheader,nounits'], timeout=5).strip().split(',')
    raw = [v.strip() for v in raw]
    require(len(raw) == 7 and raw[0] == '4' and 'A100' in raw[2], 'PHYSICAL_GPU4_CHANGED')
    return {'index': 4, 'uuid': raw[1], 'name': raw[2], 'total_mib': int(raw[3]),
            'used_mib': int(raw[4]), 'free_mib': int(raw[5]), 'utilization_percent': int(raw[6])}


def canonical_inventory():
    result = {}
    for name in NATIVE_CELLS:
        row = inspect(name); require(row is not None and row['State']['Running'], 'RESIDENT_CELL_NOT_RUNNING')
        if name == 'tulshe-video-gpu4':
            require(row['Image'] == worker.IMAGE, 'BASE_VIDEO_IMAGE_CHANGED')
        stable = {key: row[key] for key in ('Id', 'Image', 'Config', 'HostConfig', 'Mounts')}
        stable['Mounts'] = sorted(stable['Mounts'], key=lambda value: (value['Destination'], packed(value)))
        result[name] = {'id': row['Id'], 'image': row['Image'], 'configuration_sha256': hashlib.sha256(packed(stable)).hexdigest()}
    return result


def pause_models(run_id, saved):
    from services.api.db import transaction, audit
    with transaction() as conn:
        conn.execute("SET LOCAL lock_timeout='5s'")
        conn.execute("SET LOCAL statement_timeout='10s'")
        conn.execute('LOCK TABLE workspaces IN ACCESS EXCLUSIVE MODE')
        operator = conn.execute('SELECT id FROM users WHERE is_staff=true AND deleted_at IS NULL ORDER BY id LIMIT 1').fetchone()
        require(operator is not None, 'STAFF_OPERATOR_MISSING')
        for model in GPU4_MODELS:
            old = conn.execute("SELECT * FROM operations_controls WHERE scope='model' AND resource_id=%s FOR UPDATE", (model,)).fetchone()
            require(not old or not old['unsafe'], 'EXISTING_UNSAFE_MODEL_CONTROL')
            if old and old['paused']:
                saved[model] = {'old': old, 'changed': False}
                continue
            row = conn.execute("INSERT INTO operations_controls(scope,resource_id,paused,unsafe,reason_code,operator_id,expires_at) VALUES('model',%s,true,false,'maintenance',%s,NULL) ON CONFLICT(scope,resource_id) DO UPDATE SET paused=true,unsafe=false,reason_code='maintenance',operator_id=excluded.operator_id,expires_at=NULL,updated_at=now() RETURNING updated_at", (model, operator['id'])).fetchone()
            saved[model] = {'old': old, 'changed': True, 'updated_at': row['updated_at'], 'operator_id': operator['id']}
        audit(conn, None, operator['id'], 'operations.video_sr_pause', run_id, {'models': GPU4_MODELS})


def restore_models(saved, run_id):
    from services.api.db import transaction, audit
    with transaction() as conn:
        conn.execute("SET LOCAL lock_timeout='5s'")
        conn.execute("SET LOCAL statement_timeout='10s'")
        for model, entry in saved.items():
            current = conn.execute("SELECT * FROM operations_controls WHERE scope='model' AND resource_id=%s FOR UPDATE", (model,)).fetchone()
            if current == entry['old']:
                continue
            require(entry['changed'] and current is not None and current['paused'] and not current['unsafe'] and
                    current['updated_at'] == entry['updated_at'] and current['operator_id'] == entry['operator_id'], 'MODEL_CONTROL_CHANGED_DURING_SR')
            if entry['old'] is None:
                conn.execute("DELETE FROM operations_controls WHERE scope='model' AND resource_id=%s", (model,))
            else:
                old = entry['old']
                conn.execute("UPDATE operations_controls SET paused=%s,unsafe=%s,reason_code=%s,operator_id=%s,expires_at=%s,updated_at=%s WHERE scope='model' AND resource_id=%s",
                             tuple(old[key] for key in ('paused', 'unsafe', 'reason_code', 'operator_id', 'expires_at', 'updated_at')) + (model,))
        audit(conn, None, None, 'operations.video_sr_restore', run_id, {'models': list(saved)})


def require_drained():
    from services.api.db import transaction
    with transaction() as conn:
        pending = conn.execute("SELECT count(*) n FROM jobs j LEFT JOIN job_capacity c ON c.job_id=j.id WHERE j.state NOT IN ('completed','partial','failed','cancelled') AND(c.pool_id='gpu-media' OR j.payload->>'model_id'=ANY(%s))", (GPU4_MODELS,)).fetchone()['n']
        training = conn.execute("SELECT count(*) n FROM admin_actions WHERE kind='training.music_verify' AND state IN ('queued','running')").fetchone()['n']
    require(pending == training == 0, 'GPU4_ADMISSION_NOT_DRAINED')


def gpu_launch(folder, name):
    run_id = name.removeprefix('tulshe-video-sr-gpu-')
    require(name.startswith('tulshe-video-sr-gpu-') and len(run_id) == 16, 'GPU_NAME')
    args = cpu_launch(folder, 'tulshe-video-sr-cpu-' + run_id)
    args[args.index('--name') + 1] = name
    args.remove('--runtime'); args.remove('runc')
    args[args.index('NVIDIA_VISIBLE_DEVICES=void')] = 'CUDA_VISIBLE_DEVICES=0'
    at = args.index('--entrypoint')
    args[at:at] = ['--gpus', 'device=4', '--shm-size', '1g', '--mount',
                  'type=bind,src=' + str(DEVICE_LOCK.parent) + ',dst=/shared',
                  '-e', 'TRITON_CACHE_DIR=/runtime/cache/triton',
                  '-e', 'TORCHINDUCTOR_CACHE_DIR=/runtime/cache/inductor',
                  '-e', 'TORCHINDUCTOR_COMPILE_THREADS=2', '-e', 'TORCHINDUCTOR_AUTOTUNE_IN_SUBPROC=0',
                  '-e', 'XDG_CACHE_HOME=/runtime/cache/xdg']
    args[-1] = 'gpu'
    return args


def gpu_isolation(row, folder):
    host = row['HostConfig']; mounts = {m['Destination']: m for m in row['Mounts']}
    require(len(row['Mounts']) == 6 and all(m['Type'] == 'bind' for m in row['Mounts']) and
            set(mounts) == {'/models/base', '/models/sr', '/worker.py', '/run/request.json', '/runtime', '/shared'}, 'GPU_MOUNT_SCOPE')
    require(mounts['/shared']['Source'] == str(DEVICE_LOCK.parent) and mounts['/shared']['RW'] is True, 'GPU_SHARED_MUTEX_SCOPE')
    fake = {**row, 'Mounts': [m for m in row['Mounts'] if m['Destination'] != '/shared'],
            'HostConfig': {**host, 'Runtime': 'runc', 'DeviceRequests': []}}
    checks = cpu_isolation(fake, folder)
    require(not host.get('Devices') and len(host.get('DeviceRequests', [])) == 1 and
            host['DeviceRequests'][0].get('DeviceIDs') == ['4'] and host.get('Runtime') in {'runc', 'nvidia'}, 'ONE_PHYSICAL_GPU4_REQUIRED')
    checks.update(one_physical_gpu4=True, common_device_mutex=True, network_none=True)
    return checks


def decode_result(path, result):
    from services.asset_processing.client import probe
    require(path.is_file() and worker.sha(path) == result['output_sha256'] and path.stat().st_size == result['output_bytes'], 'OUTPUT_HASH_OR_SIZE')
    info = probe(path, count_frames=True, timeout=30, max_duration_seconds=5.1, max_width=1280,
                 max_height=720, max_tracks=2, max_frame_rate=24, max_frames=121)
    require(info.get('_sandbox', {}).get('full_decode') is True, 'FULL_OFFLINE_DECODE_REQUIRED')
    streams = info['streams']; videos = [s for s in streams if s['codec_type'] == 'video']; audios = [s for s in streams if s['codec_type'] == 'audio']
    require(len(streams) == 2 and len(videos) == len(audios) == 1, 'OUTPUT_TRACKS')
    video, audio = videos[0], audios[0]
    require((video['width'], video['height'], video['codec_name'], int(video['nb_read_frames'])) == (1280, 720, 'h264', 121) and audio['codec_name'] == 'aac', 'OUTPUT_GEOMETRY_OR_CODEC')
    require(int(audio['sample_rate']) == result['sample_rate'] and int(audio['channels']) == 2, 'OUTPUT_AUDIO_RATE_OR_CHANNELS')
    require(5 <= float(video['duration']) <= 5.1 and 4.9 <= float(audio['duration']) <= 5.1 and
            abs(float(video['duration']) - float(audio['duration'])) <= .1, 'OUTPUT_AV_DRIFT')
    return info


def gpu_proof(cpu_file, output):
    from infra.gpu import resident_hardening
    cpu = json.loads(cpu_file.read_text()); request = worker.validate_request(cpu['request_scope'])
    require(cpu['passed'] is True and cpu['worker_sha256'] == worker.sha(SOURCE) and
            cpu['worker_result']['state'] == 'cpu_compatible' and
            cpu['worker_result']['request_scope'] == request and cpu['worker_result']['worker_sha256'] == worker.sha(SOURCE) and
            allocator_receipt_valid(cpu['worker_result']), 'CPU_GATE_STALE')
    output.mkdir(parents=True, exist_ok=False); run_id = request['run_id']
    folder = ROOT / '.data/video-sr' / run_id / 'gpu'
    require(not folder.exists(), 'GPU_ATTEMPT_ALREADY_RECORDED')
    folder.mkdir(parents=True, mode=0o700); (folder / 'runtime/home').mkdir(parents=True)
    shutil.copyfile(SOURCE, folder / 'worker.py'); (folder / 'worker.py').chmod(0o400); write(folder / 'request.json', request)
    shutil.copyfile(Path(__file__), output / 'executed-controller.py'); shutil.copyfile(SOURCE, output / 'executed-worker.py')
    record = {'schema_version': '1.0.0', 'phase': 'gpu', 'started_at': datetime.now(timezone.utc).isoformat(),
              'request_scope': request, 'worker_sha256': worker.sha(SOURCE), 'controller_sha256': worker.sha(Path(__file__)),
              'cpu_receipt_sha256': worker.sha(cpu_file), 'cpu_controller_sha256': cpu['controller_sha256'],
              'image': worker.IMAGE, 'private_state': str(folder.relative_to(ROOT)), 'automatic_retries': 0,
              'source_lineage': source_lineage(output),
              'public_activation': False, 'quality_qualified': False, 'explicit_generation_chains_requested': 0,
              'controls_restored': False, 'resident_cells_preserved': False, 'device_samples': [],
              'snapshots': [verify_snapshot(BASE, worker.BASE_MODEL, worker.BASE_REVISION, worker.BASE_CHECKPOINT),
                            verify_snapshot(SR, worker.SR_MODEL, worker.SR_REVISION, worker.SR_CHECKPOINT)]}
    before = canonical_inventory(); record['resident_cells_before'] = before
    plan = next(p for p in resident_hardening.private_json(ROOT / '.data/resident-hardening/plans.json') if p['cell'] == 'tulshe-video-gpu4')
    maintenance = resident_hardening.maintenance(plan); entered = False; saved = {}; ident = None
    name = 'tulshe-video-sr-gpu-' + run_id; started = None; forced = False; cancel_sent = False
    try:
        maintenance.__enter__(); entered = True; started = time.monotonic()
        record['maintenance_started_at'] = datetime.now(timezone.utc).isoformat()
        require(not fenced(DEVICE_LOCK), 'GPU_DEVICE_FENCED'); pause_models(run_id, saved); require_drained()
        sample = device_sample(); record['device_samples'].append(sample)
        require(sample['uuid'] == request['gpu_uuid'] and sample['free_mib'] >= 34 * 1024, 'INITIAL_34GIB_HEADROOM_REQUIRED')
        with DEVICE_LOCK.open('a') as stream:
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB); fcntl.flock(stream, fcntl.LOCK_UN)
        require(canonical_inventory() == before, 'RESIDENT_CONFIGURATION_CHANGED')
        write(folder / 'attempt-intent.json', {'request_scope': request, 'explicit_generation_chains': 1, 'retries': 0})
        record['explicit_generation_chains_requested'] = 1
        record['gpu_launch_started_at'] = datetime.now(timezone.utc).isoformat()
        print('STARTING_ONE_GPU4_BASE_SR_CHAIN_ALL_RESIDENTS_RETAINED', flush=True)
        ident = command(gpu_launch(folder, name)).strip(); row = owned(ident, name, run_id)
        record['container_id'] = ident; record['isolation'] = gpu_isolation(row, folder)
        while row['State']['Running']:
            elapsed = time.monotonic() - started; sample = device_sample()
            record['device_samples'].append({'seconds': elapsed, **sample})
            require(sample['uuid'] == request['gpu_uuid'], 'PHYSICAL_GPU4_CHANGED')
            if not cancel_sent and (elapsed >= 825 or sample['free_mib'] < 2048):
                cancel_sent = True
                (folder / 'runtime/cancel').touch()
                try:
                    command(['docker', 'kill', '--signal=SIGINT', ident], timeout=5)
                except Exception:
                    pass
            if elapsed >= 850:
                forced = True; raise TimeoutError('GPU_CHAIN_CLEANUP_RESERVE')
            if sample['free_mib'] < 2048:
                raise RuntimeError('GPU_LIVE_2GIB_HEADROOM')
            time.sleep(.5); row = owned(ident, name, run_id)
        record['container_exit_code'] = row['State']['ExitCode']
        record['execution_seconds'] = time.monotonic() - started
        require(record['execution_seconds'] <= 900, 'GPU_CHAIN_900S_DEADLINE')
        result_file = folder / 'runtime/result.json'
        result = json.loads(result_file.read_text()) if result_file.exists() else {'state': 'crashed_before_result'}
        record['worker_result'] = result
        require(result.get('request_scope') == request and result.get('worker_sha256') == worker.sha(SOURCE), 'GPU_RESULT_SCOPE_OR_SOURCE_CHANGED')
        require(row['State']['ExitCode'] == 0 and result.get('state') == 'completed' and result.get('cuda_synchronized_before_release') is True and
                allocator_receipt_valid(result, effective=True), 'GPU_CHAIN_NOT_VERIFIED')
        record['full_decode'] = decode_result(folder / 'runtime/output.mp4', result)
    except BaseException as error:
        record['error_code'] = str(error) if isinstance(error, (RuntimeError, TimeoutError)) else type(error).__name__
    finally:
        try:
            row = inspect(ident or name)
            if row is not None:
                owned(row['Id'], name, run_id)
                try:
                    if row['State']['Running']:
                        forced = True
                        # On kill failure, the enclosing finally still removes
                        # this exact candidate before any slow log collection.
                        command(['docker', 'kill', row['Id']], timeout=5)
                    try:
                        content = command(['docker', 'logs', row['Id']], timeout=10)
                        (folder / 'gpu.log').write_text(content); (folder / 'gpu.log').chmod(0o600)
                        record['private_log_sha256'] = hashlib.sha256(content.encode()).hexdigest()
                    except Exception as error:
                        record['log_error_code'] = type(error).__name__
                finally:
                    command(['docker', 'rm', '-f', row['Id']], timeout=30)
        except Exception as error:
            record['cleanup_error_code'] = str(error) if isinstance(error, RuntimeError) else type(error).__name__
            forced = record['explicit_generation_chains_requested'] > 0
        result_file = folder / 'runtime/result.json'
        try:
            if result_file.exists() and 'worker_result' not in record:
                record['worker_result'] = json.loads(result_file.read_text())
        except (ValueError, OSError) as error:
            record['result_capture_error'] = type(error).__name__
        captured = record.get('worker_result', {})
        drained = (captured.get('cuda_synchronized_before_release') is True and captured.get('request_scope') == request and
                   captured.get('worker_sha256') == record['worker_sha256'])
        if forced and not drained:
            poison = Path(str(DEVICE_LOCK) + '.poison')
            try:
                fd = os.open(poison, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
                with os.fdopen(fd, 'w') as target:
                    json.dump({'version': 1, 'error_class': 'UnconfirmedSRContextDrain', 'created_at': time.time()}, target)
            except FileExistsError:
                pass
            record['unconfirmed_drain_fenced'] = True
        record['device_fenced'] = fenced(DEVICE_LOCK)
        try:
            record['resident_cells_after'] = canonical_inventory()
            record['resident_cells_preserved'] = record['resident_cells_after'] == before
        except Exception as error:
            record['restore_error_code'] = str(error) if isinstance(error, RuntimeError) else type(error).__name__
        try:
            if saved:
                restore_models(saved, run_id)
            record['controls_restored'] = True
        except Exception as error:
            record['control_restore_error_code'] = str(error) if isinstance(error, RuntimeError) else type(error).__name__
        record['window_seconds'] = time.monotonic() - started if started is not None else 0
        record['forced_termination'] = forced
        record['completed_at'] = datetime.now(timezone.utc).isoformat()
        record['maximum_total_window_seconds'] = 900
        record['host_cooperative_cancel_seconds'] = 825
        record['host_force_deadline_seconds'] = 850
        if worker.sha(SOURCE) != record['worker_sha256'] or worker.sha(Path(__file__)) != record['controller_sha256']:
            record['error_code'] = 'QUALIFICATION_SOURCE_CHANGED'
        record['passed'] = (not record.get('error_code') and not record.get('cleanup_error_code') and record['controls_restored'] and record['resident_cells_preserved'] and
                            not record['device_fenced'] and record['window_seconds'] <= 900 and bool(record.get('full_decode')) and
                            record.get('worker_result', {}).get('state') == 'completed')
        try:
            write(output / 'result.json', record)
        finally:
            if entered:
                maintenance.__exit__(None, None, None)
    print(json.dumps({k: record[k] for k in ('passed', 'controls_restored', 'resident_cells_preserved', 'device_fenced', 'window_seconds')}), flush=True)
    require(record['passed'], 'SR_ENGINEERING_QUALIFICATION_NOT_VERIFIED')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--cpu-only', action='store_true')
    parser.add_argument('--run', action='store_true')
    parser.add_argument('--cpu-proof', type=Path)
    parser.add_argument('--output-directory', type=Path, required=True)
    args = parser.parse_args(argv); require(args.cpu_only != args.run, 'ONE_EXPLICIT_PHASE_REQUIRED')
    if args.cpu_only:
        cpu_proof(args.output_directory.resolve())
    else:
        require(args.cpu_proof is not None, 'CPU_GATE_REQUIRED_BEFORE_GPU')
        gpu_proof(args.cpu_proof.resolve(), args.output_directory.resolve())


if __name__ == '__main__':
    main()
