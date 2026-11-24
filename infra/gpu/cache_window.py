"""Host custody for a dedicated GPU0 cache; no CUDA/model imports."""
from contextlib import contextmanager
from pathlib import Path
import json
import os
import re
import sqlite3
import stat
import time
import httpx

from infra.gpu import two_a100 as controller
from infra.gpu.launch_policy import require_container_devices
from services.workers import text_cache

LABEL = 'com.tulshe.cache-launch'


def runtime_environment():
    path = controller.ROOT / '.data/runtime-env.json'
    if path.is_file():os.environ.update(json.loads(path.read_text()))
    os.environ['TULSHE_GPU_PROFILE'] = 'two-a100'


def dependencies(record=None):
    """Inspect existing registry state without creating an authority or database."""
    root = text_cache.root_path(); path = root / 'cells.sqlite'
    controller.require(not root.is_symlink(), 'Unsafe cache control-store path.')
    try:path.lstat()
    except FileNotFoundError:return
    controller.require(not path.is_symlink(), 'Unsafe cache control-store path.')
    with sqlite3.connect(path.absolute().as_uri() + '?mode=ro', uri=True) as db:
        db.row_factory = sqlite3.Row
        rows = db.execute("SELECT id,container_id FROM cells WHERE state='active'").fetchall()
        allowed = (record or {}).get('config', {}).get('deployment_cell_id')
        controller.require(all(row['id'] == allowed and row['container_id'] == record['container_id'] for row in rows),
                           'Retire existing dedicated-cache registrations before provisioning another cell.')
        controller.require(not db.execute('SELECT 1 FROM leases WHERE expires_at>? LIMIT 1', (time.time(),)).fetchone(),
                           'Drain dedicated-cache leases before changing the GPU0 runtime.')


def fault_free(*, cleanup=False):
    for base in (controller.STATE / 'devices/0', controller.ROOT / '.data/media-gpu4',
                 controller.ROOT / '.data/gpu1-shared', controller.ROOT / '.data/resident-hardening/devices'):
        try:info = base.lstat()
        except FileNotFoundError:continue
        controller.require(stat.S_ISDIR(info.st_mode), 'Unsafe GPU fault-control directory.')
        try:
            controller.require(info.st_mode & 0o444 and info.st_mode & 0o111,
                               'GPU fault-control directory cannot be inspected.')
            poisoned = False
            with os.scandir(base) as entries:
                for count, entry in enumerate(entries, 1):
                    controller.require(count <= 4096, 'GPU fault-control directory exceeds its bounded scan.')
                    poisoned = poisoned or entry.name.endswith('.poison')
        except OSError:raise RuntimeError('GPU fault-control directory cannot be inspected.') from None
        controller.require(cleanup or not poisoned,
                           'A GPU fault fence requires investigation; it is never cleared automatically.')


def poison(reason):
    controller.private(controller.STATE / 'devices/0/controller.poison', {'reason': reason, 'device': 0})


def validate_record(record):
    cfg = record.get('config') or {}
    controller.require(type(record.get('gpu')) is int and record['gpu'] == 0,
                       'Current cache records require physical GPU0.')
    controller.require(isinstance(record.get('launch_owner'), str) and
                       re.fullmatch(r'[a-f0-9]{32}', record['launch_owner']), 'Invalid private cache launch owner.')
    cell = cfg.get('deployment_cell_id', '')
    controller.require(isinstance(cell, str) and re.fullmatch(r'cache-[a-z0-9-]{1,64}', cell),
                       'Invalid cache deployment identity.')
    folder = Path(record.get('folder', ''))
    controller.require(folder.name == cell and folder.resolve().is_relative_to(
        (controller.ROOT / '.data/text-cache-candidates').resolve()), 'Cache record is outside project custody.')
    ids = [record.get('container_id', ''), *record.get('auxiliary_container_ids', [])]
    controller.require(len(ids) <= 2 and len(set(ids)) == len(ids) and all(
        isinstance(ident, str) and (ident == '' and index == 0 or re.fullmatch(r'[a-f0-9]{64}', ident))
        for index, ident in enumerate(ids)), 'Invalid exact cache container identities.')
    intents = record.get('creation_intents', [])
    controller.require(isinstance(intents, list) and len(intents) <= 2 and all(
        isinstance(intent, dict) and type(intent.get('primary')) is bool and
        intent.get('name') == 'tulshe-' + cell + ('' if intent['primary'] else '-tokenizer')
        for intent in intents), 'Invalid cache create intent.')


@contextmanager
def window(record=None, *, prepare=None, cleanup=False):
    """Share controller custody and the atomic admission fence during transitions."""
    if record is not None:validate_record(record)
    with controller.exclusive():
        docker = controller.Docker()
        try:
            deployment = controller.applied(docker)
            owned = {value['id'] for value in deployment['cells'].values()}
            if record:
                recover(docker, record)
                for index, ident in enumerate([record['container_id'], *record.get('auxiliary_container_ids', [])]):
                    if ident:
                        attest(docker, ident, record, primary=index == 0)
                owned.update([record['container_id'], *record.get('auxiliary_container_ids', [])])
            blocked = controller.foreign_allocations(docker, 0, owned)
            controller.require(not blocked, 'Foreign GPU allocation blocks cache transition: ' + ', '.join(blocked))
            fault_free(cleanup=cleanup); dependencies(record)
            if prepare is not None:prepare(docker)
            with controller.admission_maintenance(0):
                dependencies(record)
                if record is None:
                    try:
                        for key, value in deployment['cells'].items():
                            if controller.CELLS[key].device == 0:
                                row = docker.inspect(value['id'])
                                controller.attest_clone(key, row, value)
                                if row['State']['Running']:
                                    docker.stop(row['Id'])
                        controller.drained(0)
                    except BaseException:
                        poison('cache_unconfirmed_peer_eviction_or_drain'); raise
                    controller.require(controller.hardware(0) >= 65536,
                                       'A dedicated cache requires at least 64GiB free on the drained A100 0.')
                yield docker
        finally:
            docker.client.close()


def attest(docker, ident, record, *, primary):
    row = docker.inspect(ident)
    if row is None:
        return None
    cfg = record['config']; labels = row.get('Config', {}).get('Labels') or {}
    controller.require(row.get('Id') == ident and labels.get('com.tulshe.cache-cell') == cfg['deployment_cell_id']
                       and labels.get(LABEL) == record['launch_owner'], 'Cache container ownership changed.')
    image = docker.call('GET', '/images/' + row['Image'] + '/json')
    controller.require(row['Image'] == cfg['image_digest'] or
                       any(value.endswith('@' + cfg['image_digest']) for value in image.get('RepoDigests', [])),
                       'Cache container image changed.')
    require_container_devices(row)
    controller.require(controller.device_ids(row) == ([0] if primary else []),
                       'Cache physical device assignment changed.')
    return row


def retire(record):
    path = text_cache.root_path() / 'cells.sqlite'
    if not path.exists():
        return
    store = text_cache.configured()
    with store.connection() as db:
        row = db.execute('SELECT * FROM cells WHERE id=?', (record['config']['deployment_cell_id'],)).fetchone()
    if row is None:
        return
    controller.require(row['container_id'] == record['container_id'], 'Registered cache identity changed.')
    store.invalidate(row['workspace'], release_id=row['release_id'],
                     event_id='operator-cache-cleanup:' + row['container_id'], reason='operator_cleanup')


def recover(docker, record):
    """Reconcile lost create acknowledgements by exact private launch ownership."""
    for intent in record.get('creation_intents', []):
        row = docker.inspect(intent['name'])
        if row is None:
            continue
        attest(docker, row['Id'], record, primary=intent['primary'])
        if intent['primary']:
            controller.require(not record.get('container_id') or record['container_id'] == row['Id'],
                               'Cache creation identity changed.')
            record['container_id'] = row['Id']
        elif row['Id'] not in record['auxiliary_container_ids']:
            record['auxiliary_container_ids'].append(row['Id'])


def destroy(docker, record):
    """Remove only this launch's exact cells; preserve unconfirmed cleanup faults."""
    recover(docker, record)
    identities = ([(record['container_id'], True)] if record['container_id'] else [])
    identities += [(ident, False) for ident in record.get('auxiliary_container_ids', [])]
    rows = [attest(docker, ident, record, primary=primary) for ident, primary in identities]
    retire(record)
    record['native_reset_verified'] = False
    if record['container_id'] and rows and rows[0] and rows[0]['State']['Running']:
        try:
            from services.workers.text_registry import private_origin
            origin = private_origin(record['config']['base_url'], dedicated=True)
            secret = text_cache._token(Path(record['folder']) / 'control.token')
            with httpx.Client(base_url=origin, trust_env=False, follow_redirects=False, timeout=12) as client:
                response = client.post('/internal/cache/reset', headers={'Authorization': 'Bearer ' + secret},
                                       json={'timeout_seconds': 10})
                record['native_reset_verified'] = response.status_code == 200 and response.json().get('reset_verified') is True
        except Exception:
            pass # Verified exact destruction still removes an unavailable native cache.
    for (ident, _primary), row in zip(identities, rows):
        if row is None:
            continue
        try:
            docker.call('DELETE', '/containers/' + ident, params={'force': 'true', 'v': 'false'})
        except Exception:
            # A lost HTTP acknowledgement cannot resurrect an exact container.
            # Reconcile once; never repeat an uncertain mutation automatically.
            if docker.inspect(ident) is not None:raise
        else:
            controller.require(docker.inspect(ident) is None, 'Cache container destruction is unconfirmed.')
    record['cuda_drain_verified'] = False
    if any(primary and row is not None for (_ident, primary), row in zip(identities, rows)):
        controller.drained(0)
        record['cuda_drain_verified'] = True
    record['destroyed'] = True
