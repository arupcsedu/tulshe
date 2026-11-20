"""Bounded source-only SR qualification; CPU compatibility precedes GPU consent.

The CPU mode imports no local Torch or app worker and never exposes a GPU to its
offline container. An unsupported checkpoint stops before any GPU4 maintenance.
"""
from __future__ import annotations
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from infra.gpu import qualify_video_sr_worker as worker

LABEL = 'com.tulshe.video-sr-qualification'
BASE = Path('/raid/arup/.cache/tulshe-models/Kandinsky-6.0-Lite-distill-5s-Diffusers') / worker.BASE_REVISION
SR = Path('/raid/arup/.cache/tulshe-models/Kandinsky-6.0-VSR-distilled2steps-5s-Diffusers') / worker.SR_REVISION
SOURCE = Path(worker.__file__).resolve()


def packed(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':')).encode()


def require(value, code):
    if not value:
        raise RuntimeError(code)


def command(arguments, *, timeout=30):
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
                            result.get('request_scope') == request)
        write(output / 'result.json', record)
    print(json.dumps({'phase': 'cpu', 'passed': record['passed'], 'state': record.get('worker_result', {}).get('state'),
                      'error_code': record.get('worker_result', {}).get('error_code'), 'wall_seconds': record['wall_seconds']}), flush=True)
    require(record['passed'], 'CPU_COMPATIBILITY_NOT_VERIFIED')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--cpu-only', action='store_true')
    parser.add_argument('--output-directory', type=Path, required=True)
    args = parser.parse_args(argv); require(args.cpu_only, 'CPU_GATE_REQUIRED_BEFORE_GPU')
    cpu_proof(args.output_directory.resolve())


if __name__ == '__main__':
    main()
