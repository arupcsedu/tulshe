"""Owned GPU0 text planning cycles; no foreign eviction or research resume.

Only trusted coordinators call this module. Browser bodies never contain its
owner record or private paths. Unknown original activation/stop intents are
status-only; successful release permits a new separately identified cycle.
"""
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re

CAPABILITY = 'text-qwen35-9b'
PROFILE = 'text'
SCHEMA = 'ltx-owned-planning-lane-v1'
ID = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_.:-]{0,159}$')
SHA = re.compile(r'^[a-f0-9]{64}$')


def require(value, code):
    if not value:
        raise ValueError(code)


def packed(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _write(path, value):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'wb') as stream:
        stream.write(packed(value)); stream.flush(); os.fsync(stream.fileno())
    fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _read(path):
    from infra.gpu.ltx_campaign_probe import load
    return load(path)


def _controller():
    from services.api import config
    from infra.gpu import two_a100 as gpu
    require(gpu.STATE == config.DATA_ROOT / 'two-a100', 'PLANNING_DEPLOYMENT_BINDING')
    return gpu


def _physical_guard(docker, ident):
    from infra.gpu.ltx_campaign_probe import assert_pre_eviction_contexts
    return assert_pre_eviction_contexts(docker, ident, device=0)


def _owner(value):
    fields = {'kind', 'id', 'config_sha256', 'capability_id'}
    require(type(value) is dict and set(value) in (fields, fields | {'cycle'}), 'PLANNING_OWNER')
    require(value['kind'] in {'model_lab_campaign', 'model_lab_production'}
            and type(value['id']) is str and ID.fullmatch(value['id'])
            and type(value['config_sha256']) is str and SHA.fullmatch(value['config_sha256'])
            and value['capability_id'] == CAPABILITY, 'PLANNING_OWNER')
    cycle = value.get('cycle', 'prepare')
    require(type(cycle) is str and ID.fullmatch(cycle), 'PLANNING_CYCLE')
    return {**value, 'cycle': cycle}


def _area(gpu, owner):
    parent_owner = {key: value for key, value in owner.items() if key != 'cycle'}
    parent = gpu.STATE.parent / 'model-lab/planning-lanes' / hashlib.sha256(packed(parent_owner)).hexdigest()
    directory = parent / hashlib.sha256(owner['cycle'].encode()).hexdigest()
    require(not any(p.is_symlink() for p in (directory, *directory.parents)), 'PLANNING_DIRECTORY')
    path=gpu.STATE.parent
    for part in ('model-lab','planning-lanes',parent.name,directory.name):
        path=path/part
        path.mkdir(mode=0o700,exist_ok=True)
        info = path.stat()
        require(info.st_uid == os.getuid() and not info.st_mode & 0o077, 'PLANNING_DIRECTORY')
    return directory


def _other_cycles(directory):
    siblings = list(directory.parent.iterdir())
    require(len(siblings) <= 256, 'PLANNING_CYCLE_LIMIT')
    for sibling in siblings:
        require(sibling.is_dir() and not sibling.is_symlink() and SHA.fullmatch(sibling.name), 'PLANNING_DIRECTORY')
        if sibling == directory:
            continue
        require((sibling / 'acquire-intent.json').exists() and (sibling / 'released.json').exists(),
                'PLANNING_OTHER_CYCLE_UNCONFIRMED')
        acquired=_read(sibling/'acquired.json');released=_read(sibling/'released.json')
        require(acquired['intent_sha256']==sha(sibling/'acquire-intent.json')
                and released['acquire_receipt_sha256']==sha(sibling/'acquired.json')
                and released['release_intent_sha256']==sha(sibling/'release-intent.json')
                and released.get('owned_profile_stopped')is True
                and released.get('physical_drain_confirmed')is True,'PLANNING_OTHER_CYCLE_UNCONFIRMED')


def _same(gpu, docker, deployed, receipt):
    record = deployed['cells'].get(PROFILE)
    require(record == receipt['container_record'], 'PLANNING_PROFILE_CHANGED')
    row = docker.inspect(record['id']); gpu.attest_clone(PROFILE, row, record)
    require(row['State']['Running'] is True and row['State']['StartedAt'] == receipt['started_at'],
            'PLANNING_START_CHANGED')
    require(receipt['source_sha256'] == sha(__file__), 'PLANNING_SOURCE_CHANGED')
    return row


def _record(directory, owner):
    path = directory / 'acquired.json'
    return {'schema_version': SCHEMA, 'owner': owner,
            'acquire_receipt_path': str(path), 'acquire_receipt_sha256': sha(path)}


@contextmanager
def _maintenance(gpu, directory, owner):
    # SQL/native-action fences also remain authoritative if cleanup fails.
    with gpu.admission_maintenance(0):
        try:
            yield
        except BaseException:
            if (directory / 'acquire-intent.json').exists():
                gpu.fence_controller(0, {'reason': 'planning_lane_transition_unconfirmed',
                                        'parent_id': owner['id'], 'cycle': owner['cycle']})
            raise


def acquire_owned_planning_lane(owner, *, guard):
    owner = _owner(owner); require(guard() is True, 'PLANNING_AUTHORITY')
    gpu = _controller(); directory = _area(gpu, owner)
    docker = gpu.Docker()
    try:
        with gpu.exclusive():
            require(guard() is True, 'PLANNING_AUTHORITY')
            require(not (directory / 'released.json').exists(), 'PLANNING_CYCLE_ALREADY_RELEASED')
            deployed = gpu.applied(docker)
            if (directory / 'acquired.json').exists():
                receipt = _read(directory / 'acquired.json')
                require(receipt['owner'] == owner and receipt['intent_sha256'] == sha(directory / 'acquire-intent.json'),
                        'PLANNING_RECEIPT_CHANGED')
                _same(gpu, docker, deployed, receipt)
                return _record(directory, owner)
            require(not (directory / 'acquire-intent.json').exists(), 'PLANNING_ORIGINAL_UNCERTAIN')
            _other_cycles(directory)
            with _maintenance(gpu, directory, owner):
                gpu.assert_activation_faults_clear(0)
                require(all(gpu.CELLS[key].device != 0 or not docker.inspect(record['id'])['State']['Running']
                            for key, record in deployed['cells'].items()), 'PLANNING_GPU0_NOT_COLD')
                require(not gpu.foreign_allocations(docker, 0, {r['id'] for r in deployed['cells'].values()}),
                        'PLANNING_FOREIGN_ALLOCATION')
                _physical_guard(docker, None); gpu.drained(0)
                record = deployed['cells'].get(PROFILE)
                require(record is not None and gpu.CELLS[PROFILE].device == 0, 'PLANNING_PROFILE_MISSING')
                require(guard() is True, 'PLANNING_AUTHORITY')
                _write(directory / 'acquire-intent.json', {'schema_version': SCHEMA, 'owner': owner,
                       'container_record': record, 'physical_device': 0, 'previous_profile': None,
                       'source_sha256': sha(__file__), 'research_pause_changed': False})
                gpu.activate_owned(docker, PROFILE, deployed)
                row = docker.inspect(record['id']); gpu.attest_clone(PROFILE, row, record)
                require(row['State']['Running'] is True, 'PLANNING_START_UNCONFIRMED')
                _write(directory / 'acquired.json', {'schema_version': SCHEMA, 'owner': owner,
                       'intent_sha256': sha(directory / 'acquire-intent.json'), 'container_record': record,
                       'started_at': row['State']['StartedAt'], 'source_sha256': sha(__file__),
                       'physical_device': 0, 'research_pause_changed': False})
            return _record(directory, owner)
    finally:
        docker.client.close()


def release_owned_planning_lane(record, *, guard, agent_jobs):
    require(type(record) is dict and set(record) == {'schema_version','owner','acquire_receipt_path','acquire_receipt_sha256'}
            and record['schema_version'] == SCHEMA, 'PLANNING_RECEIPT_CHANGED')
    owner = _owner(record['owner']); require(guard() is True, 'PLANNING_AUTHORITY')
    gpu = _controller(); directory = _area(gpu, owner); path = directory / 'acquired.json'
    require(str(path) == record['acquire_receipt_path'] and sha(path) == record['acquire_receipt_sha256'],
            'PLANNING_RECEIPT_CHANGED')
    acquired = _read(path); require(acquired['owner'] == owner, 'PLANNING_RECEIPT_CHANGED')
    rows = agent_jobs()
    require(type(rows) is list and len(rows) <= 4096
            and all(type(row)is dict and type(row.get('id'))is str and ID.fullmatch(row['id'])for row in rows)
            and len({row['id'] for row in rows}) == len(rows)
            and all(row.get('parent_id') == owner['id'] and row.get('capability_id') == CAPABILITY
                    and row.get('state') in {'completed','failed','cancelled','partial'} for row in rows),
            'PLANNING_AGENT_JOBS_NOT_TERMINAL')
    docker = gpu.Docker()
    try:
        with gpu.exclusive():
            require(guard() is True, 'PLANNING_AUTHORITY')
            deployed = gpu.applied(docker)
            if (directory / 'released.json').exists():
                receipt = _read(directory / 'released.json')
                require(receipt['acquire_receipt_sha256'] == sha(path), 'PLANNING_RECEIPT_CHANGED')
                gpu.drained(0)
                return receipt
            require(not (directory / 'release-intent.json').exists(), 'PLANNING_ORIGINAL_UNCERTAIN')
            with _maintenance(gpu, directory, owner):
                gpu.assert_activation_faults_clear(0); row = _same(gpu, docker, deployed, acquired)
                require(all(key == PROFILE or gpu.CELLS[key].device != 0 or not docker.inspect(r['id'])['State']['Running']
                            for key, r in deployed['cells'].items()), 'PLANNING_GPU0_PROFILE_CHANGED')
                _physical_guard(docker, row['Id'])
                _write(directory / 'release-intent.json', {'schema_version': SCHEMA, 'owner': owner,
                       'acquire_receipt_sha256': sha(path), 'agent_job_ids': sorted(r['id'] for r in rows),
                       'container_record': acquired['container_record'], 'started_at': acquired['started_at']})
                docker.stop(row['Id']); gpu.drained(0); gpu.stop_proxy(gpu.CELLS[PROFILE].port)
                require(docker.inspect(row['Id'])['State']['Running'] is False, 'PLANNING_STOP_UNCONFIRMED')
                receipt = {'schema_version': SCHEMA, 'owner': owner, 'acquire_receipt_sha256': sha(path),
                           'release_intent_sha256': sha(directory / 'release-intent.json'),
                           'physical_device': 0, 'owned_profile_stopped': True, 'physical_drain_confirmed': True,
                           'research_pause_changed': False, 'foreign_processes_signalled': False,
                           'released_at': datetime.now(timezone.utc).isoformat()}
                _write(directory / 'released.json', receipt)
                return receipt
    finally:
        docker.client.close()
