"""Explicitly invoked disposable PG custody; importing starts no resources.

The caller owns the context and keeps its DSN private. Campaigns check the
private custody.json receipt and live PostgreSQL identity before app imports.
Only exact nonce-labeled resources created by this context may be removed.
"""
from contextlib import contextmanager
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import time

IMAGE = 'postgres@sha256:ef257d85f76e48da1c64832459b59fcaba1a4dac97bf5d7450c77753542eee94'
IMAGE_ID = 'sha256:d741b376874687de90374fd34f55c6b2760e8f7bd7e4ae5cd47f50757fc08cf8'
LABEL = 'com.tulshe.cpu-campaign'


def docker(args):
    result = subprocess.run(['docker', *args], capture_output=True, text=True, timeout=30)
    if result.returncode:
        raise RuntimeError('Owned Docker command failed: ' + args[0])
    return result.stdout.strip()


def inspect(kind, name):
    result = subprocess.run(['docker', kind, 'inspect', name], capture_output=True,
                            text=True, timeout=10)
    if result.returncode:
        if 'no such' in result.stderr.lower() or 'not found' in result.stderr.lower():
            return None
        raise RuntimeError('Owned Docker inspection failed')
    return json.loads(result.stdout)[0]


@contextmanager
def owned_postgres(folder):
    import psycopg
    from psycopg.conninfo import make_conninfo
    folder = Path(folder).resolve()
    folder.mkdir(parents=True, exist_ok=False, mode=0o700)
    nonce = secrets.token_hex(12)
    name = 'tulshe-cpu-pg-' + nonce
    volume = name + '-data'
    network = name + '-net'
    assert inspect('image', IMAGE)['Id'] == IMAGE_ID
    assert all(inspect(kind, item) is None for kind, item in
               [('container', name), ('volume', volume), ('network', network)])
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        port = sock.getsockname()[1]
    assert port != 55432
    password = secrets.token_hex(32)
    envfile = folder / 'postgres.env'
    envfile.write_text('POSTGRES_USER=cpu_qa\nPOSTGRES_DB=cpu_qa\nPOSTGRES_PASSWORD=' + password + '\n')
    envfile.chmod(0o600)
    receipt = {'started_at': datetime.now(timezone.utc).isoformat(),
               'nonce': nonce, 'image_id': IMAGE_ID, 'name': name,
               'loopback_port': port, 'main_database_touched': False,
               'container_removed': False, 'volume_removed': False, 'network_removed': False}
    cid = nid = None
    volume_created = False
    def record():
        path = folder / 'custody.json'
        path.write_text(json.dumps(receipt, indent=2) + '\n')
        path.chmod(0o600)
    record()
    try:
        nid = docker(['network', 'create', '--driver', 'bridge', '--label', LABEL + '=' + nonce, network])
        receipt['network_id'] = nid
        docker(['volume', 'create', '--label', LABEL + '=' + nonce, volume])
        volume_created = True
        cid = docker(['run', '-d', '--pull', 'never', '--name', name,
                      '--label', LABEL + '=' + nonce, '--network', network,
                      '--cpus', '1', '--memory', '512m', '--pids-limit', '128',
                      '--env-file', str(envfile), '-v', volume + ':/var/lib/postgresql/data',
                      '-p', '127.0.0.1:' + str(port) + ':5432', IMAGE])
        receipt['container_id'] = cid
        row = inspect('container', cid)
        assert row['NetworkSettings']['Ports'].get('5432/tcp') == [{'HostIp':'127.0.0.1','HostPort':str(port)}], 'Observed loopback PG binding differs'
        assert row['NetworkSettings']['Networks'][network]['NetworkID'] == nid
        receipt['observed_loopback_binding_verified'] = True
        receipt['network_kind'] = 'own bridge; PG published only on explicit loopback port'
        record()
        dsn = make_conninfo(host='127.0.0.1', port=port, user='cpu_qa',
                            dbname='cpu_qa', password=password, connect_timeout=1)
        deadline = time.monotonic() + 45
        while True:
            row = inspect('container', cid)
            assert row and row['Id'] == cid and row['Image'] == IMAGE_ID
            if not row['State']['Running']:
                raise RuntimeError('Owned PG exited before readiness')
            try:
                with psycopg.connect(dsn) as conn:
                    assert conn.execute('SELECT current_database(),current_user').fetchone() == ('cpu_qa', 'cpu_qa')
                    system = conn.execute('SELECT system_identifier::text FROM pg_control_system()').fetchone()[0]
                break
            except psycopg.OperationalError:
                if time.monotonic() >= deadline:
                    raise TimeoutError('Owned PG readiness expired')
                time.sleep(.1)
        receipt['system_identifier'] = system
        receipt['ready'] = True
        record()
        yield dsn, receipt
    finally:
        if cid is None:
            candidate = inspect('container', name)
            if candidate and candidate['Config']['Labels'].get(LABEL) == nonce and candidate['Image'] == IMAGE_ID:
                cid = candidate['Id']
                receipt['container_id'] = cid
        if cid is not None:
            row = inspect('container', cid)
            if row:
                assert (row['Id'] == cid and row['Name'] == '/' + name and row['Image'] == IMAGE_ID
                        and row['Config']['Labels'].get(LABEL) == nonce)
                assert any(m['Type'] == 'volume' and m['Name'] == volume
                           and m['Destination'] == '/var/lib/postgresql/data' for m in row['Mounts'])
                assert row['NetworkSettings']['Networks'][network]['NetworkID'] == nid
                docker(['rm', '-f', cid])
            receipt['container_removed'] = inspect('container', cid) is None
        if volume_created:
            row = inspect('volume', volume)
            if row:
                assert row['Name'] == volume and row['Labels'].get(LABEL) == nonce
                docker(['volume', 'rm', volume])
            receipt['volume_removed'] = inspect('volume', volume) is None
        if nid:
            row = inspect('network', nid)
            if row:
                assert (row['Id'] == nid and row['Name'] == network and row['Internal'] is False
                        and row['Labels'].get(LABEL) == nonce and not row.get('Containers'))
                docker(['network', 'rm', nid])
            receipt['network_removed'] = inspect('network', nid) is None
        envfile.unlink(missing_ok=True)
        receipt['finished_at'] = datetime.now(timezone.utc).isoformat()
        record()
