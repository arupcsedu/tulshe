"""Owned source-only upscaled720 cell; startup never loads resident models."""
from __future__ import annotations
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import sys as _launch_policy_sys
_launch_policy_sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from infra.gpu.launch_policy import guard_docker, require_device
import re
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import time

import httpx

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from services.workers.gpu_device import fenced

STATE = ROOT / '.data/video720-runtime'
NAME = 'tulshe-video-720-gpu4'
NETWORK = 'tulshe-video-720-private'
LABEL = 'com.tulshe.video720-cell'
PORT = 18112
BASE = 'sha256:e3786343524994ac89040b248ff381d6ca711918c527ae750e0a9fc2e1c00649'
DEVICE_LOCK = ROOT / '.data/media-gpu4/gpu4.lock'
CANONICAL = ('tulshe-text-gpu0', 'tulshe-research-gpu2', 'tulshe-image-gpu1',
             'tulshe-conditioned-wan-gpu1', 'tulshe-conditioned-audio-gpu1',
             'tulshe-speech-gpu4', 'tulshe-music-gpu4', 'tulshe-music-120-gpu4',
             'tulshe-video-gpu4', 'tulshe-effects-gpu4', 'tulshe-conditioned-image-gpu4')


def profile():
    from services.workers.media.native import video720
    return video720


def packed(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':')).encode()


def sha(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def private(path, value):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    temporary = path.with_name(path.name + '.tmp')
    temporary.write_text(json.dumps(value, indent=2) + '\n'); temporary.chmod(0o600)
    os.replace(temporary, path)


def command(args, *, timeout=30):
    guard_docker(args)
    return subprocess.run(args, capture_output=True, text=True, check=True, timeout=timeout)


def inspect(name):
    if name not in {NAME, *CANONICAL}:
        raise ValueError('Only explicitly owned canonical names may be inspected')
    result = subprocess.run(['docker', 'inspect', '--type', 'container', name], capture_output=True, text=True, timeout=10)
    if result.returncode:
        if 'no such' not in result.stderr.lower():
            raise RuntimeError('Container identity inspection failed')
        return None
    return json.loads(result.stdout)[0]


def fingerprint(row):
    value = {key: row[key] for key in ('Id', 'Image', 'Config', 'HostConfig', 'Mounts')}
    value['Mounts'] = sorted(value['Mounts'], key=lambda item: (item['Destination'], packed(item)))
    return hashlib.sha256(packed(value)).hexdigest()


def inventory():
    result = {}
    for name in CANONICAL:
        row = inspect(name)
        if not row or not row['State']['Running']:
            raise ValueError('All eleven existing canonical cells must remain running')
        if name == 'tulshe-video-gpu4' and row['Image'] != BASE:
            raise ValueError('The qualified immutable video image changed')
        result[name] = {'id': row['Id'], 'image': row['Image'], 'configuration_sha256': fingerprint(row)}
    return result


def source_files():
    result = {}
    for name in profile().SOURCE_FILES:
        path = ROOT / name
        if Path(name).is_absolute() or '..' in Path(name).parts or path.is_symlink() or not path.is_file() or not path.resolve().is_relative_to(ROOT.resolve()):
            raise ValueError('Exact regular local source files are required')
        result[name] = sha(path)
    return result


def snapshots():
    from services.workers.media.native.pins import verify_snapshot
    p = profile(); root = Path('/raid/arup/.cache/tulshe-models')
    base = root / 'Kandinsky-6.0-Lite-distill-5s-Diffusers' / p.REVISION
    sr = root / 'Kandinsky-6.0-VSR-distilled2steps-5s-Diffusers' / p.SR_REVISION
    for path, model, revision, digest in [(base, p.MODEL, p.REVISION, p.BASE_CHECKPOINT),
                                          (sr, p.SR_MODEL, p.SR_REVISION, p.SR_CHECKPOINT)]:
        if path.is_symlink() or not path.resolve().is_relative_to(root.resolve()):
            raise ValueError('Exact immutable checkpoint custody is required')
        verify_snapshot(path, model, revision, digest)
    return base, sr


def build():
    STATE.mkdir(parents=True, exist_ok=True, mode=0o700); STATE.chmod(0o700)
    before = inventory(); snapshots(); files = source_files(); p = profile()
    context = STATE / 'source'
    if context.exists(): shutil.rmtree(context)
    for name in files:
        target = context / name; target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / name, target); target.chmod(0o644)
    (context / 'Dockerfile').write_text('FROM ' + BASE + '\nCOPY services /opt/tulshe/services\n')
    for directory in [context, *[entry for entry in context.rglob('*') if entry.is_dir()]]: directory.chmod(0o755)
    (context / 'Dockerfile').chmod(0o644)
    tag = 'tulshe/video720-private:' + hashlib.sha256(packed({'base': BASE, 'source': files})).hexdigest()[:16]
    result = command(['docker', 'build', '--network', 'none', '--pull=false', '--label', LABEL + '=true', '-t', tag, str(context)], timeout=180)
    (STATE / 'build.log').write_text(result.stdout + result.stderr)
    image = command(['docker', 'image', 'inspect', tag, '--format', '{{.Id}}']).stdout.strip()
    if not re.fullmatch(r'sha256:[a-f0-9]{64}', image): raise ValueError('Immutable source image ID required')
    code = "import json,sys;from pathlib import Path;from services.workers.media.native import video720 as p;import services.workers.media.native.video720_server;assert not Path('/dev/nvidia0').exists();assert 'torch' not in sys.modules;assert p.capabilities('creator',180)==[];assert p.settings('A quiet original landscape')['width']==1280;print(json.dumps({'cpu_import_ready':True,'adapter_digest':p.source_digest(),'model_loads':0,'gpu_calls':0}))"
    probe = command(['docker', 'run', '--rm', '--runtime', 'runc', '--network', 'none', '--ipc', 'none',
        '--read-only', '--cap-drop', 'ALL', '--security-opt', 'no-new-privileges', '--user', f'{os.getuid()}:{os.getgid()}',
        '--pids-limit', '128', '--cpus', '2', '--memory', '2g', '--tmpfs', '/tmp:rw,nosuid,nodev,size=64m',
        '-e', 'NVIDIA_VISIBLE_DEVICES=void', '-e', 'TULSHE_VIDEO_720_ENABLED=0', '--entrypoint', '/usr/bin/python3', image, '-c', code], timeout=60)
    actual = json.loads(probe.stdout)
    if actual != {'cpu_import_ready': True, 'adapter_digest': p.source_digest(), 'model_loads': 0, 'gpu_calls': 0}:
        raise ValueError('CPU import/source-only gate failed')
    if inventory() != before or source_files() != files: raise ValueError('Source or canonical cell changed during CPU build')
    receipt = {'schema_version': '1.0.0', 'image_digest': image, 'base_image_digest': BASE,
               'source_sha256': files, 'adapter_digest': p.source_digest(), 'component_pins': p.COMPONENT_PINS,
               'full_checkpoint_gate_passed': True, 'cpu_import': actual, 'canonical_cells': before,
               'controller_sha256': sha(Path(__file__)), 'source_only': True, 'public_enabled': False,
               'resident_model_loads': 0, 'model_generation_calls': 0}
    private(STATE / 'build.json', receipt)
    return receipt


def idle():
    from services.api.db import transaction
    p = profile()
    with transaction() as conn:
        jobs = conn.execute("SELECT count(*) n FROM jobs j LEFT JOIN job_capacity c ON c.job_id=j.id WHERE j.state NOT IN ('completed','partial','failed','cancelled') AND(c.pool_id='gpu-media' OR j.payload->>'model_id'=%s OR j.payload->>'route'=%s)", (p.MODEL, p.ROUTE)).fetchone()['n']
        training = conn.execute("SELECT count(*) n FROM admin_actions WHERE kind='training.music_verify' AND state IN ('queued','running')").fetchone()['n']
    if jobs or training: raise ValueError('A paused/drained shared GPU4 media pool is required')


def free_mib():
    return int(command(['nvidia-smi', '-i', '4', '--query-gpu=memory.free', '--format=csv,noheader,nounits']).stdout.strip())


def expected_health(image):
    p = profile()
    return {'model_id': p.MODEL, 'upstream_revision': p.REVISION, 'release_id': p.RELEASE,
            'checkpoint_digest': p.CHECKPOINT, 'runtime_image_digest': image, 'adapter_digest': p.source_digest(),
            'resource_pool_id': 'gpu-media', 'max_execution_seconds': p.EXECUTION_SECONDS}


def attest(row, image):
    if not row: return False
    p = profile(); cache = Path('/raid/arup/.cache/tulshe-models')
    expected = {'/models/base': (cache / 'Kandinsky-6.0-Lite-distill-5s-Diffusers' / p.REVISION, False),
        '/models/sr': (cache / 'Kandinsky-6.0-VSR-distilled2steps-5s-Diffusers' / p.SR_REVISION, False),
        '/runtime': (STATE / 'cell', True), '/shared': (DEVICE_LOCK.parent, True),
        '/broker': (ROOT / '.data/conditioned-runtime/broker', False), '/run/cell.token': (STATE / 'service.token', False)}
    mounts = {item['Destination']: item for item in row.get('Mounts', [])}
    host = row.get('HostConfig', {}); environment = dict(item.split('=', 1) for item in row.get('Config', {}).get('Env', []) if '=' in item)
    devices = host.get('DeviceRequests') or []
    return (bool(re.fullmatch('[a-f0-9]{64}', row.get('Id', ''))) and row.get('Name') == '/' + NAME and row.get('Image') == image and
            row.get('Config', {}).get('Labels', {}).get(LABEL) == 'true' and
            row['Config'].get('User') == f'{os.getuid()}:{os.getgid()}' and os.getuid() != 0 and
            host.get('NetworkMode') == NETWORK and host.get('ReadonlyRootfs') is True and not host.get('Privileged') and
            not host.get('PortBindings') and not host.get('Devices') and len(devices) == 1 and devices[0].get('DeviceIDs') == ['4'] and
            'ALL' in host.get('CapDrop', []) and 'no-new-privileges' in host.get('SecurityOpt', []) and
            len(row.get('Mounts', [])) == len(expected) and set(mounts) == set(expected) and
            all(mounts[key].get('Type') == 'bind' and mounts[key].get('Source') == str(source) and mounts[key].get('RW') is writable for key, (source, writable) in expected.items()) and
            environment.get('PYTORCH_ALLOC_CONF') == 'expandable_segments:True' and not environment.get('PYTORCH_CUDA_ALLOC_CONF'))


def managed_proxy():
    try:
        value = json.loads((STATE / 'proxy.json').read_text()); pid = value['pid']
        fields = Path(f'/proc/{pid}/stat').read_text().split(); args = Path(f'/proc/{pid}/cmdline').read_bytes().split(b'\0')
        if fields[2] == 'Z' or fields[21] != value['start_ticks'] or os.getpgid(pid) != pid or b'ml.cell_proxy' not in args: return None
        for key, want in [(b'--address', value['address']), (b'--port', str(PORT))]:
            if key not in args or args[args.index(key) + 1].decode() != want: return None
        return value
    except (OSError, ValueError, KeyError, IndexError): return None


def proxy(row):
    net = json.loads(command(['docker', 'network', 'inspect', NETWORK]).stdout)[0]
    if net['Internal'] is not True or (net.get('Labels') or {}).get(LABEL) != 'true': raise ValueError('Owned internal network required')
    address = row['NetworkSettings']['Networks'][NETWORK]['IPAddress']; old = managed_proxy()
    if row['NetworkSettings']['Networks'][NETWORK]['NetworkID'] != net['Id']: raise ValueError('Private network identity changed')
    with socket.socket() as probe: listening = probe.connect_ex(('127.0.0.1', PORT)) == 0
    if listening and old and old['address'] == address: return
    if listening or old: raise ValueError('Existing proxy/listener requires explicit identity-checked maintenance')
    with (STATE / 'proxy.log').open('ab') as log:
        process = subprocess.Popen([sys.executable, '-m', 'ml.cell_proxy', '--address', address, '--port', str(PORT),
            '--subnet', net['IPAM']['Config'][0]['Subnet'], '--idle-timeout', '120', '--connection-timeout', '960'],
            cwd=ROOT, stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True)
    private(STATE / 'proxy.json', {'pid': process.pid, 'start_ticks': Path(f'/proc/{process.pid}/stat').read_text().split()[21], 'address': address, 'port': PORT})


def stop_proxy():
    owned = managed_proxy()
    if not owned: return
    os.killpg(owned['pid'], signal.SIGTERM)
    deadline = time.monotonic() + 5
    while managed_proxy() is not None:
        if time.monotonic() >= deadline: raise RuntimeError('Owned proxy did not stop')
        time.sleep(.05)


def launch_args(image, base, sr, token, gpu_uuid):
    if not re.fullmatch(r'GPU-[a-f0-9-]{36}', gpu_uuid): raise ValueError('Exact physical GPU4 UUID required')
    environment = {'PYTHONPATH': '/opt/tulshe', 'PYTHONDONTWRITEBYTECODE': '1', 'HOME': '/runtime/home',
        'HF_HOME': '/runtime/hf', 'HF_HUB_OFFLINE': '1', 'TRANSFORMERS_OFFLINE': '1', 'HF_HUB_DISABLE_TELEMETRY': '1',
        'DO_NOT_TRACK': '1', 'USER': 'tulshe-video720', 'LOGNAME': 'tulshe-video720', 'CUDA_VISIBLE_DEVICES': '0',
        'TULSHE_PROFILE': 'gpu-staging', 'TULSHE_CELL_TOKEN_FILE': '/run/cell.token',
        'TULSHE_VIDEO_720_GPU_UUID': gpu_uuid,
        'TULSHE_RUNTIME_IMAGE_DIGEST': image, 'TULSHE_MEDIA_RUNTIME_DIGEST': image,
        'TULSHE_MEDIA_GPU_LOCK': '/shared/gpu4.lock', 'TULSHE_DECODE_MODE': 'broker',
        'TULSHE_DECODE_BROKER_SOCKET': '/broker/broker.sock', 'TULSHE_DECODE_BROKER_TOKEN_FILE': '/broker/token',
        'PYTORCH_ALLOC_CONF': 'expandable_segments:True', 'TORCHINDUCTOR_AUTOTUNE_IN_SUBPROC': '0',
        'TORCHINDUCTOR_COMPILE_THREADS': '2', 'MAX_JOBS': '2', 'OMP_NUM_THREADS': '4',
        'MKL_NUM_THREADS': '4', 'OPENBLAS_NUM_THREADS': '1', 'TOKENIZERS_PARALLELISM': 'false', 'TMPDIR': '/tmp',
        'XDG_CACHE_HOME': '/runtime/cache/xdg', 'TRITON_CACHE_DIR': '/runtime/cache/triton',
        'TORCHINDUCTOR_CACHE_DIR': '/runtime/cache/inductor'}
    args = ['docker', 'run', '-d', '--name', NAME, '--label', LABEL + '=true', '--network', NETWORK,
        '--user', f'{os.getuid()}:{os.getgid()}', '--gpus', 'device=4', '--read-only', '--cap-drop', 'ALL',
        '--security-opt', 'no-new-privileges', '--cpus', '8', '--memory', '96g', '--memory-swap', '96g',
        '--pids-limit', '512', '--ulimit', 'core=0:0', '--shm-size', '1g',
        '--tmpfs', f'/tmp:rw,nosuid,nodev,size=4g,uid={os.getuid()},gid={os.getgid()},mode=0700']
    for key, value in environment.items(): args += ['-e', key + '=' + value]
    for source, target, readonly in [(base, '/models/base', True), (sr, '/models/sr', True),
        (STATE / 'cell', '/runtime', False), (DEVICE_LOCK.parent, '/shared', False),
        (ROOT / '.data/conditioned-runtime/broker', '/broker', True), (token, '/run/cell.token', True)]:
        args += ['--mount', f'type=bind,src={source},dst={target}' + (',readonly' if readonly else '')]
    return args + ['--entrypoint', '/usr/bin/python3', image, '-m', 'services.workers.media.native.video720_server',
                   '--base-path', '/models/base', '--sr-path', '/models/sr', '--root', '/runtime/attempts', '--port', str(PORT)]


def maintenance():
    from infra.gpu.resident_hardening import maintenance as shared_maintenance
    return shared_maintenance({'pool_id': 'gpu-media'})


def start(*, maintenance_confirmed):
    require_device(4)
    if not maintenance_confirmed: raise ValueError('A coordinated paused/drained GPU4 maintenance window is required')
    with maintenance(): return _start()


def _start():
    os.environ.update(json.loads((ROOT / '.data/runtime-env.json').read_text())); idle()
    if fenced(DEVICE_LOCK): raise ValueError('GPU4 is poisoned; no fence clearing or automatic recovery')
    with DEVICE_LOCK.open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB); fcntl.flock(lock, fcntl.LOCK_UN)
    before = inventory(); receipt = json.loads((STATE / 'build.json').read_text()); p = profile()
    if receipt['source_sha256'] != source_files() or receipt['adapter_digest'] != p.source_digest() or receipt['canonical_cells'] != before:
        raise ValueError('Reviewed source build or canonical inventory is stale')
    if receipt['cpu_import'] != {'cpu_import_ready': True, 'adapter_digest': p.source_digest(), 'model_loads': 0, 'gpu_calls': 0}:
        raise ValueError('CPU no-model import gate required')
    if inspect(NAME): raise ValueError('Existing720 cell retained; no implicit replacement or replay')
    if free_mib() < 34 * 1024: raise ValueError('At least34GiB free device headroom is required')
    gpu_uuid = command(['nvidia-smi', '-i', '4', '--query-gpu=uuid', '--format=csv,noheader,nounits']).stdout.strip()
    if not re.fullmatch(r'GPU-[a-f0-9-]{36}', gpu_uuid): raise ValueError('Exact physical GPU4 UUID required')
    base, sr = snapshots(); broker = ROOT / '.data/conditioned-runtime/broker'
    if not (broker / 'broker.sock').is_socket() or not (broker / 'token').is_file(): raise ValueError('Pinned decoder broker required')
    token = STATE / 'service.token'
    if not token.exists(): token.write_text(secrets.token_urlsafe(48)); token.chmod(0o600)
    if token.is_symlink() or not token.is_file() or token.stat().st_mode & 0o077 or not 32 <= len(token.read_text().strip()) <= 4096: raise ValueError('Private regular token required')
    (STATE / 'cell').mkdir(exist_ok=True, mode=0o700)
    existing = subprocess.run(['docker', 'network', 'inspect', NETWORK], capture_output=True, text=True, timeout=10)
    created_network = existing.returncode != 0
    if created_network: command(['docker', 'network', 'create', '--internal', '--label', LABEL + '=true', NETWORK])
    network = json.loads(command(['docker', 'network', 'inspect', NETWORK]).stdout)[0]
    if network['Internal'] is not True or (network.get('Labels') or {}).get(LABEL) != 'true' or network.get('Containers'):
        raise ValueError('Only an empty owned internal network is permitted')
    image = receipt['image_digest']; started = time.monotonic(); health = None
    try:
        command(launch_args(image, base, sr, token, gpu_uuid)); row = inspect(NAME)
        if not attest(row, image): raise ValueError('New cell ownership mismatch')
        proxy(row)
        with httpx.Client(timeout=3, trust_env=False, follow_redirects=False, headers={'Authorization': 'Bearer ' + token.read_text().strip()}) as client:
            while time.monotonic() - started < 300:
                row = inspect(NAME)
                if not attest(row, image) or not row['State']['Running']: raise RuntimeError('New private cell exited before readiness')
                if fenced(DEVICE_LOCK): raise RuntimeError('GPU4 poison fence appeared')
                try:
                    response = client.get('http://127.0.0.1:' + str(PORT) + '/healthz'); candidate = response.json()
                    if response.status_code == 200 and candidate.get('ready') is True: health = candidate; break
                except (httpx.HTTPError, ValueError): pass
                time.sleep(.5)
        required = {**expected_health(image), 'capability_id': p.CAPABILITY, 'component_pins': p.COMPONENT_PINS,
            'sr_model_id': p.SR_MODEL, 'sr_revision': p.SR_REVISION, 'sr_checkpoint_digest': p.SR_CHECKPOINT,
            'models_loaded': False, 'resident_model_loads': 0, 'qualified': False, 'native_720_generation': False}
        if health is None or any(health.get(key) != value or type(health.get(key)) is not type(value) for key, value in required.items()):
            raise ValueError('Exact authenticated no-resident-model health is required')
        if inventory() != before: raise ValueError('Existing canonical configurations changed')
        config = {'schema_version': '1.0.0', 'enabled': True, 'base_url': 'http://127.0.0.1:' + str(PORT), 'token_file': str(token), **expected_health(image)}
        private(STATE / 'runtime.json', config)
        result = {'schema_version': '1.0.0', 'startup_seconds': time.monotonic() - started,
                  'container_id': row['Id'], 'health': health, 'canonical_cells_before': before,
                  'canonical_cells_after': inventory(), 'existing_eleven_unchanged': True,
                  'gpu_uuid': gpu_uuid,
                  'resident_model_loads': 0, 'model_generation_calls': 0, 'public_enabled': False,
                  'production_qualified': False}
        private(STATE / 'startup.json', result)
        return result
    except BaseException as original:
        errors = {}; removed = False; absent = False
        try:
            row = inspect(NAME)
            absent = row is None
            if attest(row, image):
                command(['docker', 'rm', '-f', row['Id']], timeout=10)
                removed = inspect(NAME) is None
        except Exception as error: errors['cell_cleanup'] = type(error).__name__
        try: stop_proxy()
        except Exception as error: errors['proxy_cleanup'] = type(error).__name__
        if created_network and (removed or absent):
            try:
                result = subprocess.run(['docker', 'network', 'inspect', network['Id']], capture_output=True, text=True, timeout=10)
                if result.returncode == 0:
                    owned = json.loads(result.stdout)[0]
                    if owned['Id'] == network['Id'] and owned['Name'] == NETWORK and owned['Internal'] is True and (owned.get('Labels') or {}).get(LABEL) == 'true' and not owned.get('Containers'):
                        command(['docker', 'network', 'rm', owned['Id']], timeout=10)
            except Exception as error: errors['network_cleanup'] = type(error).__name__
        private(STATE / 'startup-failure.json', {'error_class': type(original).__name__, 'owned_cell_removed': removed, 'owned_cell_absent': removed or absent,
            'cleanup_errors': errors, 'model_generation_calls': 0, 'existing_eleven_unchanged': inventory() == before})
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__); parser.add_argument('action', choices=['build', 'start'])
    parser.add_argument('--maintenance-confirmed', action='store_true'); args = parser.parse_args()
    STATE.mkdir(parents=True, exist_ok=True, mode=0o700); STATE.chmod(0o700)
    with (STATE / 'maintenance.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        result = build() if args.action == 'build' else start(maintenance_confirmed=args.maintenance_confirmed)
    print(json.dumps(result, indent=2))


if __name__ == '__main__': main()
