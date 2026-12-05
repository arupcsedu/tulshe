#!/usr/bin/env python3
"""Isolated, CPU-only clone development stack. Never uses the main runtime file.

All Docker actions are scoped to a randomly named owned Compose project.
Stopping a stack preserves its database, object keys and artifact volumes.
"""
import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import secrets
import shutil
import stat
import subprocess
import sys
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
NODE = 'v22.23.5'
POSTGRES = 'postgres:17.6-alpine@sha256:ef257d85f76e48da1c64832459b59fcaba1a4dac97bf5d7450c77753542eee94'
SCHEMA = 'tulshe-isolated-cpu-dev-v1'
BROKER_SCHEMA = 'tulshe-isolated-cpu-dev-broker-v2'
NAME = re.compile(r'[a-z][a-z0-9-]{0,23}')
DEFAULT_PORTS = {'web': 5188, 'api': 8018, 'postgres': 55448}
FORBIDDEN_PORTS = {5173, 8000, 55432}
LABEL = 'org.tulshe.cpu-dev.owner'


class Error(RuntimeError): pass


def packed(value): return (json.dumps(value, sort_keys=True, indent=2) + '\n').encode()


def run(argv, *, cwd=ROOT, env=None, capture=False):
    result = subprocess.run([str(v) for v in argv], cwd=cwd, env=env, check=True,
                            stdout=subprocess.PIPE if capture else None, text=True)
    return result.stdout.strip() if capture else None


def private_write(path, data):
    parent = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fd = os.open(path.name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=parent)
        with os.fdopen(fd, 'wb') as out: out.write(data); out.flush(); os.fsync(out.fileno())
        os.fsync(parent)
    finally: os.close(parent)


def private_read(path):
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077 or info.st_nlink != 1 or info.st_size > 131072:
        raise Error('owned private stack file changed')
    return path.read_bytes()


def directory(path):
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise Error('owned private stack directory changed')


def stack_path(name):
    if not NAME.fullmatch(name): raise Error('name must be 1–24 lowercase letters, digits or hyphens, starting with a letter')
    # Refuse symlinked intermediate state roots. Never import .data/runtime-env.
    for path in (ROOT / '.data', ROOT / '.data/cpu-dev'):
        if path.exists() or path.is_symlink():
            if path.is_symlink() or not path.is_dir(): raise Error('stack parent is not a real directory')
    return ROOT / '.data/cpu-dev' / name


def validate_ports(ports):
    if set(ports) != set(DEFAULT_PORTS) or any(type(p) is not int or not 1024 <= p <= 65535 or p in FORBIDDEN_PORTS for p in ports.values()) or len(set(ports.values())) != 3:
        raise Error('use three distinct unprivileged ports, excluding the main development ports')


def render_legacy(root, project, owner, ports, password):
    validate_ports(ports)
    environment = {
        'DATABASE_URL': f'postgresql://tulshe:{password}@postgres:5432/tulshe',
        'TULSHE_PROFILE': 'cpu-dev', 'TULSHE_DATA_ROOT': '/data',
        'TULSHE_WEB_ORIGIN': f'http://localhost:{ports["web"]}',
        'TULSHE_SIGNING_KEY_FILE': '/data/dev-keys/session.key',
        'TULSHE_CRYPTO_BACKEND': 'local', 'TULSHE_OBJECT_ENCRYPTION': '1',
        'TULSHE_CRYPTO_KEYRING_FILE': '/data/dev-keys/objects.json',
        'TULSHE_DECODE_MODE': 'host', 'TULSHE_PROVIDER_ENABLED': '0',
        'TULSHE_MODEL_PREPARATION_ENABLED': '0', 'TULSHE_ASSET_KEY_CUTOVER_ENABLED': '0',
    }
    common = {
        'image': f'{project}-app:local', 'labels': {LABEL: owner},
        'runtime': 'runc',
        'read_only': True, 'cap_drop': ['ALL'], 'security_opt': ['no-new-privileges:true'],
        'tmpfs': ['/tmp:rw,nosuid,size=256m', '/dev/shm/tulshe:rw,nosuid,mode=0700,uid=10001,gid=10001,size=256m'],
        'cpus': 2, 'mem_limit': '2g', 'pids_limit': 256,
    }
    def app(command):
        return {**common, 'command': command, 'environment': dict(environment),
                'volumes': ['artifacts:/data'], 'depends_on': {'api': {'condition': 'service_healthy'}}}
    api = app(['python', '-m', 'uvicorn', 'services.api.main:app', '--host', '0.0.0.0', '--port', '8000', '--no-access-log'])
    api.update(build={'context': str(root), 'dockerfile': 'infra/Dockerfile'},
               ports=[f'127.0.0.1:{ports["api"]}:8000'],
               depends_on={'postgres': {'condition': 'service_healthy'}},
               healthcheck={'test': ['CMD', 'python', '-c', "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8000/healthz',timeout=3)"], 'interval': '3s', 'timeout': '5s', 'retries': 40})
    keys = {**common, 'command': ['python', 'tools/cpu_dev.py', 'container-init'],
            'environment': {'TULSHE_DATA_ROOT': '/data'}, 'volumes': ['artifacts:/data']}
    worker = app(['python', '-m', 'services.api.worker'])
    web = {**common, 'command': ['python', 'tools/cpu_web.py', '--root', '/web', '--api', 'http://api:8000'],
           'volumes': [{'type': 'bind', 'source': str(root / 'apps/web/dist'), 'target': '/web', 'read_only': True}],
           'ports': [f'127.0.0.1:{ports["web"]}:8080'], 'depends_on': {'api': {'condition': 'service_healthy'}},
           'healthcheck': {'test': ['CMD', 'python', '-c', "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8080/healthz',timeout=3)"], 'interval': '3s', 'timeout': '5s', 'retries': 20}}
    postgres = {
        'image': POSTGRES, 'runtime': 'runc', 'labels': {LABEL: owner}, 'environment': {'POSTGRES_USER': 'tulshe', 'POSTGRES_PASSWORD': password, 'POSTGRES_DB': 'tulshe'},
        'ports': [f'127.0.0.1:{ports["postgres"]}:5432'], 'volumes': ['postgres:/var/lib/postgresql/data'],
        'healthcheck': {'test': ['CMD-SHELL', 'pg_isready -U tulshe -d tulshe'], 'interval': '2s', 'timeout': '3s', 'retries': 30},
        'cpus': 2, 'mem_limit': '2g', 'pids_limit': 256,
    }
    return {'name': project, 'services': {'postgres': postgres, 'keys': keys, 'api': api, 'worker': worker, 'web': web},
            'volumes': {v: {'labels': {LABEL: owner}} for v in ('postgres', 'artifacts')},
            'networks': {'default': {'internal': False, 'labels': {LABEL: owner}}}}


def render(root, project, owner, ports, password, decode_secret):
    if not re.fullmatch(r'[A-Za-z0-9_-]{64}',decode_secret):raise Error('invalid fresh broker credential')
    value=render_legacy(root,project,owner,ports,password)
    socket_folder=root/'.data/cpu-dev'/project.removeprefix('tulshe-cpu-').rsplit('-',1)[0]/'decode-socket'
    # The instance name is already validated and bound into the project. Host
    # parents remain0700; only this bind's root permits container UID10001 search.
    mount={'type':'bind','source':str(socket_folder),'target':'/run/cpu-decoder','read_only':True}
    for name in('api','worker'):
        env=value['services'][name]['environment'];env.update(TULSHE_DECODE_MODE='broker',
            TULSHE_DECODE_BROKER_SOCKET='/run/cpu-decoder/broker.sock',
            TULSHE_DECODE_BROKER_TOKEN_FILE='/data/dev-keys/decode-broker.token')
        value['services'][name]['volumes'].append(dict(mount))
    value['services']['keys']['environment']['TULSHE_CPU_DECODE_TOKEN']=decode_secret
    return value


def init(name, ports):
    validate_ports(ports); path = stack_path(name)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    path.mkdir(mode=0o700)  # Existing instances are never adopted or reset.
    owner = secrets.token_hex(16); project = f'tulshe-cpu-{name}-{owner[:8]}'
    decode_secret=secrets.token_urlsafe(48)
    socket_folder=path/'decode-socket';socket_folder.mkdir(mode=0o711);socket_folder.chmod(0o711)
    private_write(path/'decode-host.token',(decode_secret+'\n').encode())
    info=socket_folder.stat()
    private_write(path/'decode-host-seal.json',packed({'device':info.st_dev,'inode':info.st_ino,'uid':info.st_uid,
                 'mode':0o711,'token_sha256':hashlib.sha256((decode_secret+'\n').encode()).hexdigest()}))
    spec = render(ROOT, project, owner, ports, secrets.token_hex(24),decode_secret)
    raw = packed(spec)
    private_write(path / 'compose.json', raw)
    record = {'schema': BROKER_SCHEMA, 'root': str(ROOT), 'name': name, 'project': project, 'owner': owner,
              'ports': ports, 'compose_sha256': hashlib.sha256(raw).hexdigest()}
    private_write(path / 'stack.json', packed(record))
    return record


def load(name):
    path = stack_path(name); directory(path)
    record = json.loads(private_read(path / 'stack.json'))
    raw = private_read(path / 'compose.json')
    if set(record) != {'schema', 'root', 'name', 'project', 'owner', 'ports', 'compose_sha256'} or record['schema'] not in(SCHEMA,BROKER_SCHEMA) or record['name'] != name or record['root'] != str(ROOT) or not re.fullmatch(r'[a-f0-9]{32}', record['owner']) or record['project'] != f'tulshe-cpu-{name}-{record["owner"][:8]}' or hashlib.sha256(raw).hexdigest() != record['compose_sha256']:
        raise Error('stack metadata changed; refusing Docker actions')
    spec = json.loads(raw)
    password = spec['services']['postgres']['environment']['POSTGRES_PASSWORD']
    if record['schema']==BROKER_SCHEMA:
        secret=spec['services']['keys']['environment']['TULSHE_CPU_DECODE_TOKEN']
        expected=render(ROOT,record['project'],record['owner'],record['ports'],password,secret)
    else:expected=render_legacy(ROOT,record['project'],record['owner'],record['ports'],password)
    if not re.fullmatch(r'[a-f0-9]{48}', password) or spec != expected:
        raise Error('stack configuration changed; refusing Docker actions')
    return path, record


def decode_module():
    import importlib.util
    specification=importlib.util.spec_from_file_location('tulshe_cpu_decode',Path(__file__).with_name('cpu_decode.py'))
    module=importlib.util.module_from_spec(specification);specification.loader.exec_module(module)
    return module


def clean_env():
    # Do not inherit ambient Compose project, Docker context, production API,
    # Vite endpoint or application/runtime flags from the operator shell.
    env = {k: v for k, v in os.environ.items() if not k.startswith(('COMPOSE_', 'TULSHE_', 'VITE_', 'DOCKER_')) and k not in ('DATABASE_URL', 'S3_ENDPOINT_URL', 'TEMPORAL_ADDRESS', 'NODE_OPTIONS', 'PYTHONPATH', 'PYTHONHOME')}
    env['COMPOSE_DISABLE_ENV_FILE'] = '1'
    env['DOCKER_CONTEXT'] = 'default'
    return env


def compose(path, record, args):
    return run([ROOT / 'tools/compose', '--project-name', record['project'], '--project-directory', ROOT,
                '--env-file', '/dev/null', '-f', path / 'compose.json', *args], env=clean_env())


def assert_owned(record):
    # A random project name is additionally checked against exact custom owner
    # labels before creating/reusing/stopping anything. No force/adoption.
    env = clean_env()
    for kind, listing, inspect in (
        ('container', ['ps', '-aq'], ['inspect']),
        ('volume', ['volume', 'ls', '-q'], ['volume', 'inspect']),
        ('network', ['network', 'ls', '-q'], ['network', 'inspect']),
    ):
        ids = run(['docker', *listing, '--filter', f'label=com.docker.compose.project={record["project"]}'], env=env, capture=True).split()
        for ident in ids:
            rows = json.loads(run(['docker', *inspect, ident], env=env, capture=True))
            labels = (rows[0].get('Config') or {}).get('Labels', {}) if kind == 'container' else rows[0].get('Labels', {})
            if labels.get(LABEL) != record['owner']:
                raise Error('foreign resource in isolated project; no action taken')


def node_env():
    env = clean_env(); local = ROOT / '.tools/node-v22.23.5-linux-x64/bin'
    if (local / 'node').is_file(): env['PATH'] = str(local) + os.pathsep + env.get('PATH', '')
    if run(['node', '--version'], env=env, capture=True) != NODE:
        raise Error('Node22.23.5 is required; run bootstrap or install that exact version')
    return env


def bootstrap():
    configured = ROOT / '.data/runtime-env.json'
    if configured.exists() or configured.is_symlink():
        raise Error('bootstrap requires a clean checkout; existing application environment is preserved')
    if platform.system() != 'Linux' or platform.machine() not in ('x86_64', 'AMD64'):
        raise Error('automated bootstrap currently supports Linuxamd64; see docs/CPU_DEV.md')
    if sys.version_info[:2] != (3, 12): raise Error('run bootstrap with Python3.12')
    if (ROOT / '.venv').is_symlink(): raise Error('refusing a symlinked virtual environment')
    run([sys.executable, '-m', 'venv', ROOT / '.venv'])
    run([ROOT / '.venv/bin/python', '-m', 'pip', 'install', '-r', ROOT / 'requirements.lock'])
    run([ROOT / 'tools/install-local-tools.sh'], env=clean_env())
    run(['npm', 'ci'], cwd=ROOT / 'apps/web', env=node_env())


def dist_digest(root):
    root = Path(root)
    if root.is_symlink() or not (root / 'index.html').is_file(): raise Error('web build is missing; run build first')
    digest = hashlib.sha256(); count = 0
    for path in sorted(root.rglob('*')):
        if path.is_symlink(): raise Error('web build contains a symlink')
        if path.is_file():
            count += 1; digest.update(str(path.relative_to(root)).encode() + b'\0')
            with path.open('rb') as stream: digest.update(hashlib.file_digest(stream, 'sha256').digest())
    if not 1 <= count <= 4096: raise Error('web build file count is invalid')
    return digest.hexdigest()


def container_init(root=Path('/data/dev-keys')):
    # Runs once in the owned volume as image UID10001, before API import.
    root.mkdir(mode=0o700, exist_ok=True); directory(root)
    session = root / 'session.key'; ring = root / 'objects.json'; marker = root / 'initialized.json'
    if marker.exists() or marker.is_symlink():
        expected = {'schema': SCHEMA, 'session_sha256': hashlib.sha256(private_read(session)).hexdigest(),
                    'objects_sha256': hashlib.sha256(private_read(ring)).hexdigest()}
        if json.loads(private_read(marker)) != expected:
            raise Error('initialized local keys changed; refusing regeneration')
        return
    if not session.exists(): private_write(session, secrets.token_urlsafe(48).encode() + b'\n')
    if len(private_read(session).strip()) < 32: raise Error('invalid local session key')
    if not ring.exists():
        key = 'key-' + secrets.token_hex(8)
        private_write(ring, packed({'version': 1, 'active': key, 'keys': {key: base64.b64encode(secrets.token_bytes(32)).decode()}}))
    from services.api.crypto import Keyring
    private_read(ring); Keyring(ring).read()
    private_write(marker, packed({'schema': SCHEMA, 'session_sha256': hashlib.sha256(private_read(session)).hexdigest(),
                                 'objects_sha256': hashlib.sha256(private_read(ring)).hexdigest()}))


def health(record):
    for service, port, route in [('api', record['ports']['api'], '/healthz'), ('web', record['ports']['web'], '/healthz'), ('proxy', record['ports']['web'], '/v1/artifact-signing-key')]:
        with urllib.request.urlopen(f'http://127.0.0.1:{port}{route}', timeout=10) as response:
            if response.status != 200: raise Error(f'{service} health failed')
            response.read(1024)
    print(f'CPU development stack healthy: http://localhost:{record["ports"]["web"]}')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=['bootstrap', 'init', 'build', 'up', 'health', 'down', 'container-init','decoder-build','broker'])
    parser.add_argument('--name', default='local')
    for service, default in DEFAULT_PORTS.items(): parser.add_argument(f'--{service}-port', type=int, default=default)
    args = parser.parse_args()
    try:
        if args.command == 'bootstrap': return bootstrap()
        if args.command == 'container-init':
            container_init();return decode_module().container_token(sys.modules[__name__])
        if args.command == 'init':
            record = init(args.name, {service: getattr(args, service + '_port') for service in DEFAULT_PORTS})
            print(f'Created isolated CPU stack {record["name"]}; build it next.'); return
        path, record = load(args.name); assert_owned(record)
        if args.command=='decoder-build':
            decode_module().build(ROOT,sys.modules[__name__]);print('Pinned CPU decoder ready.');return
        if args.command=='broker':return decode_module().serve(ROOT,path,record,sys.modules[__name__])
        if args.command == 'build':
            run(['npm', 'run', 'build'], cwd=ROOT / 'apps/web', env=node_env())
            compose(path, record, ['build', 'api'])
            digest = dist_digest(ROOT / 'apps/web/dist')
            # The generated public web assets must be readable by image UID10001
            # even when the operator uses umask077 on the host. Symlinks were
            # rejected by dist_digest before changing any mode.
            for entry in [ROOT / 'apps/web/dist', *(ROOT / 'apps/web/dist').rglob('*')]:
                entry.chmod(0o755 if entry.is_dir() else 0o644)
            marker = path / 'web-build.sha256'
            if marker.exists():
                private_read(marker)
                marker.unlink()
            private_write(marker, (digest + '\n').encode())
        elif args.command == 'up':
            if record['schema']!=BROKER_SCHEMA:raise Error('create a new broker-capable CPU instance; existing data is preserved')
            decode_module().ready(ROOT,path,record,sys.modules[__name__])
            if private_read(path / 'web-build.sha256').decode().strip() != dist_digest(ROOT / 'apps/web/dist'):
                raise Error('web build changed; run build again')
            # Run/validate the one-shot key initializer separately: Compose
            # --wait should only wait for long-running services, not a finished
            # initializer. A retry never replaces already generated keys.
            compose(path, record, ['run', '--rm', '--no-deps', 'keys'])
            compose(path, record, ['up', '-d', '--wait', '--wait-timeout', '240', '--no-build', 'postgres', 'api', 'worker', 'web'])
            health(record)
        elif args.command == 'health':
            if record['schema']==BROKER_SCHEMA:decode_module().ready(ROOT,path,record,sys.modules[__name__])
            health(record)
        elif args.command == 'down':
            compose(path, record, ['down', '--timeout', '30'])
            print('Owned CPU stack stopped. Database, objects and keys remain in its volumes.')
    except (Error, RuntimeError, OSError, ValueError, subprocess.CalledProcessError):
        # Compose/pip may emit their own diagnostics, but never dump generated
        # JSON/environment/DSNs from this command's exception representation.
        parser.exit(1, 'CPU development command failed; check prerequisites and owned stack files. No reset was performed.\n')


if __name__ == '__main__': main()
