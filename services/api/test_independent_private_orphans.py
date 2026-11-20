"""Independent adversarial orphan ownership/lease tests; Docker/model calls are fake.

Actual isolated CPU reclamation evidence is a separate owner-run receipt.
"""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import fcntl
import hashlib
import json
import os
import sqlite3

import httpx
import psycopg
import pytest

from ml import launch_private, private_client
from ml.pipeline import TrainingError, digest
from ml.test_private_registry import world, create
from . import config, db, identity, private_adapter
from .test_operations import environment
from .test_private_adapter import private_world


RELEASE = 'private-release-' + 'a' * 24
NAMESPACE = 'workspaceA'
ACTION = 'admin_orphan_independent'
SOURCE = 'pretrained-release-' + 'a' * 16


def signed_intent(release=RELEASE, namespace=NAMESPACE, state='dispatching'):
    return {digest({'qualification_event': ACTION}): {
        'request_hash': digest({'release_id': release, 'namespace': namespace, 'event_id': ACTION}),
        'release_id': release, 'workspace_namespace': namespace, 'state': state,
    }}


def seed_action(environment):
    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO admin_actions(id,operator_id,session_hash,idempotency_key,request_hash,kind,parameters,state,lease_token,lease_until) "
            "VALUES(%s,'operator',%s,'independent-orphan','request-hash','private.verify_fixture',%s,'running','positive-test-lease',clock_timestamp()+interval '120 seconds')",
            (ACTION, identity.token_hash(environment['sessions']['operator']['token']), db.jsonb({'workspace_id': NAMESPACE, 'source_release_id': SOURCE})),
        )


class CallbackRegistry:
    def __init__(self):
        self.signed_state = {'qualifications': signed_intent(), 'warm': {RELEASE: {'workspace_namespace': NAMESPACE}}}
        self.manifest = {'source_release_id': SOURCE, 'release_id': RELEASE,
                         'workspace_namespace': NAMESPACE, 'checkpoint_digest': 'e' * 64}
        self.calls = 0
        self.claim_fence_held = False
        self.approved = None

    def read(self, release, namespace, *, allow_retired=False):
        if release != RELEASE or namespace != NAMESPACE or not allow_retired:
            raise ValueError('unowned fixture')
        return self.manifest

    def reconcile(self, *, active_release_ids, approved_release_ids=None):
        self.calls += 1
        # Probe from another PostgreSQL session: the caller must retain its
        # transaction-level claim lock while evaluating the registry callback.
        with psycopg.connect(config.DATABASE_URL, autocommit=True) as conn:
            got = conn.execute('SELECT pg_try_advisory_lock(7092124)').fetchone()[0]
            self.claim_fence_held = not got
            if got:
                conn.execute('SELECT pg_advisory_unlock(7092124)')
        self.approved = approved_release_ids(self.signed_state) if callable(approved_release_ids) else approved_release_ids
        return active_release_ids(self.signed_state)


@pytest.mark.parametrize('mutation', [
    None,
    "UPDATE admin_actions SET state='queued'",
    "UPDATE admin_actions SET state='failed'",
    "UPDATE admin_actions SET cancel_requested=true",
    "UPDATE admin_actions SET lease_token=NULL",
    "UPDATE admin_actions SET lease_token=''",
    "UPDATE admin_actions SET lease_until=clock_timestamp()-interval '1 second'",
    "UPDATE users SET is_staff=false WHERE id='operator'",
    "UPDATE users SET deleted_at=clock_timestamp() WHERE id='operator'",
    "UPDATE sessions SET revoked_at=clock_timestamp() WHERE user_id='operator'",
    "UPDATE sessions SET expires_at=clock_timestamp()-interval '1 second' WHERE user_id='operator'",
    "UPDATE session_stepups SET expires_at=clock_timestamp()-interval '1 second'",
    "UPDATE admin_actions SET parameters=jsonb_set(parameters,'{workspace_id}','\"workspaceB\"')",
    "UPDATE admin_actions SET parameters=jsonb_set(parameters,'{source_release_id}','\"pretrained-release-bbbbbbbbbbbbbbbb\"')",
])
def test_hook_preserves_only_current_bound_authorized_staff_lease(environment, monkeypatch, mutation):
    seed_action(environment)
    registry = CallbackRegistry()
    monkeypatch.setattr('ml.private_registry.configured', lambda: registry)
    if mutation:
        with db.transaction() as conn:
            conn.execute(mutation)
    assert private_adapter.reconcile() == (frozenset({RELEASE}) if mutation is None else frozenset())
    assert registry.calls == 1 and registry.claim_fence_held


@pytest.mark.parametrize('change', ['missing-event', 'namespace', 'request-hash', 'uncertain', 'different-release'])
def test_hook_requires_latest_exact_signed_qualification_binding(environment, monkeypatch, change):
    seed_action(environment)
    registry = CallbackRegistry()
    event = next(iter(registry.signed_state['qualifications'].values()))
    if change == 'missing-event':
        registry.signed_state['qualifications'] = {}
    elif change == 'namespace':
        event['workspace_namespace'] = 'workspaceB'
    elif change == 'request-hash':
        event['request_hash'] = 'b' * 64
    elif change == 'uncertain':
        event['state'] = 'uncertain'
    else:
        event['release_id'] = 'private-release-' + 'b' * 24
    monkeypatch.setattr('ml.private_registry.configured', lambda: registry)
    assert private_adapter.reconcile() == frozenset()
    assert registry.claim_fence_held


def test_hook_reads_signed_state_at_callback_time_instead_of_prior_snapshot(environment, monkeypatch):
    seed_action(environment)
    registry = CallbackRegistry()
    original = registry.reconcile
    def latest(*, active_release_ids, approved_release_ids=None):
        registry.signed_state['qualifications'] = signed_intent(state='qualified')
        return original(active_release_ids=active_release_ids, approved_release_ids=approved_release_ids)
    monkeypatch.setattr(registry, 'reconcile', latest)
    monkeypatch.setattr('ml.private_registry.configured', lambda: registry)
    assert private_adapter.reconcile() == frozenset({RELEASE})


@pytest.mark.parametrize('state', ['queued', 'running', 'failed', 'cancelled'])
def test_orphan_reclamation_does_not_create_durable_public_serving_approval(private_world, state):
    with db.transaction() as conn:
        conn.execute('UPDATE admin_actions SET state=%s,result=NULL', (state,))
        assert private_adapter.approved_release(conn, private_world['cap']) is False
    from fastapi import HTTPException
    with pytest.raises(HTTPException) as rejected:
        private_world['quote']()
    assert rejected.value.status_code == 403
    with db.transaction() as conn:
        assert conn.execute('SELECT count(*)n FROM jobs').fetchone()['n'] == 0
        assert conn.execute('SELECT COALESCE(sum(held),0)n FROM credit_lots').fetchone()['n'] == 0


@pytest.mark.parametrize('mutation', [None, 'running', 'failed', 'cancelled', 'cancel-requested',
                                    'namespace', 'release', 'checkpoint', 'not-actual', 'string-actual'])
def test_cleanup_approval_callback_requires_exact_completed_postgresql_receipt(environment, monkeypatch, mutation):
    seed_action(environment)
    registry = CallbackRegistry()
    result = {'workspace_namespace': NAMESPACE, 'release_id': RELEASE,
              'checkpoint_digest': registry.manifest['checkpoint_digest'], 'actual_cpu_output': True}
    if mutation == 'namespace': result['workspace_namespace'] = 'workspaceB'
    elif mutation == 'release': result['release_id'] = 'private-release-' + 'b' * 24
    elif mutation == 'checkpoint': result['checkpoint_digest'] = '0' * 64
    elif mutation == 'not-actual': result['actual_cpu_output'] = False
    elif mutation == 'string-actual': result['actual_cpu_output'] = 'true'
    with db.transaction() as conn:
        conn.execute("UPDATE admin_actions SET state=%s,result=%s,cancel_requested=%s WHERE id=%s",
                     (mutation if mutation in {'running', 'failed', 'cancelled'} else 'completed',
                      db.jsonb(result), mutation == 'cancel-requested', ACTION))
    monkeypatch.setattr('ml.private_registry.configured', lambda: registry)
    private_adapter.reconcile()
    assert registry.approved == (frozenset({RELEASE}) if mutation is None else frozenset())
    assert registry.claim_fence_held


class FakeDocker:
    """One exact candidate and one unrelated cell; mutations are recorded by ID."""
    def __init__(self, registry, manifest, model):
        release = manifest['release_id']; namespace = manifest['workspace_namespace']
        self.release = release
        self.network = 'tulshe-private-' + release.removeprefix('private-release-')
        state = registry.root / 'cells' / release
        state.mkdir(parents=True, mode=0o700)
        self.row = {
            'Id': 'd' * 64, 'Name': '/tulshe-' + release,
            'Image': manifest['runtime_image_digest'], 'State': {'Running': True},
            'Config': {'User': f'{os.getuid()}:{os.getgid()}', 'Labels': {
                launch_private.LABEL: release,
                'com.tulshe.private-namespace': hashlib.sha256(namespace.encode()).hexdigest(),
            }, 'Env': ['NVIDIA_VISIBLE_DEVICES=void']},
            'HostConfig': {'NetworkMode': self.network, 'PortBindings': {},
                           'DeviceRequests': [], 'ReadonlyRootfs': True,
                           'CapDrop': ['ALL'], 'SecurityOpt': ['no-new-privileges'],
                           'NanoCpus': 2_000_000_000, 'Memory': 3 * 1024 ** 3,
                           'PidsLimit': 128},
            'Mounts': [
                {'Type': 'bind', 'Source': str(source.resolve()), 'Destination': target, 'RW': writable}
                for source, target, writable in [
                    (model, '/model', False), (registry.path(release), '/release', False),
                    (registry.path(release) / 'policy', '/policy', False), (state, '/state', True),
                ]
            ],
            'NetworkSettings': {'Networks': {self.network: {'IPAddress': '10.55.0.2', 'NetworkID': 'e' * 64}}, 'Ports': {}},
        }
        self.net = {'Name': self.network, 'Id': 'e' * 64, 'Internal': True,
                    'Labels': {launch_private.LABEL: release},
                    'Containers': {'d' * 64: {'Name': 'tulshe-' + release}}}
        self.calls = []
        self.foreign_release = 'private-release-' + '9' * 24
        self.foreign = {'Id': 'f' * 64, 'Name': '/tulshe-' + self.foreign_release,
                        'State': {'Running': True}, 'Image': 'sha256:' + '0' * 64}

    def inspect(self, name):
        if name in {self.foreign['Id'], self.foreign['Name'].lstrip('/')}:
            return deepcopy(self.foreign)
        return deepcopy(self.row) if self.row and name in {self.row['Id'], self.row['Name'].lstrip('/')} else None

    def inspect_network(self, name):
        return deepcopy(self.net) if self.net and name in {self.network, self.net['Id']} else None

    def docker(self, args, timeout=30):
        if args[0] == 'ps':
            own = (self.row['Id'] + ' ' + self.release + '\n') if self.row else ''
            return own + self.foreign['Id'] + ' ' + self.foreign_release + '\nmalformed-discovery-line\n'
        self.calls.append(list(args))
        if args[0] == 'stop':
            assert self.row and args[-1] == self.row['Id'], 'Attempt to stop another cell'
            self.row['State']['Running'] = False
        elif args[0] == 'rm':
            assert self.row and args[-1] == self.row['Id'], 'Attempt to remove another cell'
            self.row = None
            self.net['Containers'] = {}
        elif args[:2] == ['network', 'rm']:
            assert args[-1] in {self.network, 'e' * 64} and self.net and not self.net['Containers']
            self.net = None
        else:
            raise AssertionError('Unexpected Docker mutation: ' + repr(args))
        return ''


@pytest.fixture
def orphan(world, tmp_path, monkeypatch):
    registry, lineage, source, _build = world
    data = json.loads((config.ROOT / 'ml/fixtures/dataset.json').read_text())
    public_data = lineage.register_dataset(data, [{
        'object_id': 'original-public-object', 'source_id': 'original-public-source',
        'account_id': 'public_author', 'sha256': digest(data),
        'sample_sha256': [hashlib.sha256(text.encode()).hexdigest() for text in data['train'] + data['evaluation']],
        'workspace_namespace': 'public-synthetic', 'region': 'us',
        'retain_until': (datetime.now(timezone.utc) + timedelta(days=1)).isoformat(),
        'license': 'CC0-1.0', 'rights_approved': True, 'rights_evidence': 'original-cc0-proof',
        'training_consent': False, 'consent_required': False, 'consent_evidence': None,
    }])
    lineage.index_release(source, SOURCE, public_data, 'public-synthetic')
    manifest = create(world)
    model = tmp_path / 'immutable-model'; model.mkdir()
    monkeypatch.setenv('TULSHE_TRAINING_BASE_PATH', str(model))
    fake = FakeDocker(registry, manifest, model)
    monkeypatch.setattr(launch_private, 'inspect', fake.inspect)
    monkeypatch.setattr(launch_private, 'inspect_network', fake.inspect_network, raising=False)
    monkeypatch.setattr(launch_private, 'docker', fake.docker)
    monkeypatch.setattr(launch_private.subprocess, 'run', lambda *_a, **_k: (_ for _ in ()).throw(AssertionError('Real Docker is forbidden in independent adversarial tests')))
    state = registry.state()
    state['qualifications'] = signed_intent(manifest['release_id'], manifest['workspace_namespace'], 'uncertain')
    registry.save(state)
    return registry, lineage, source, manifest, fake


def test_pre_warm_commit_orphan_is_reclaimed_once_without_withdrawing_account_or_public_source(orphan, world):
    registry, lineage, source, manifest, fake = orphan
    other = create(world, event_id='independent_other_deployment', namespace='workspace_two')
    before_source = source.read(manifest['source_release_id'])
    initial_intent = deepcopy(registry.state()['qualifications'])
    assert manifest['release_id'] not in registry.state()['warm']
    registry.reconcile(active_release_ids=frozenset())
    assert fake.row is None and fake.net is None
    assert fake.foreign['State']['Running'] is True
    assert lineage.is_withdrawn(manifest['release_id'])
    assert registry.state()['qualifications'] == initial_intent
    assert registry.read(other['release_id'], 'workspace_two') == other
    assert source.read(manifest['source_release_id']) == before_source
    assert not lineage.is_withdrawn(manifest['source_release_id'])
    assert 'original-public-source' not in lineage._state()['source_tombstones']
    assert not lineage._state()['account_tombstones']
    called = deepcopy(fake.calls)
    registry.reconcile(active_release_ids=frozenset())
    assert fake.calls == called


@pytest.mark.parametrize('mutation', [
    'image', 'name', 'release-label', 'namespace-label', 'state-root', 'state-readonly',
    'release-root', 'release-writable', 'policy-root', 'model-root', 'extra-mount',
    'gpu', 'published-port', 'foreign-network', 'network-label', 'external-network',
])
def test_unattested_or_foreign_cells_are_never_stopped(orphan, tmp_path, mutation):
    registry, lineage, _source, manifest, fake = orphan
    mounts = {item['Destination']: item for item in fake.row['Mounts']}
    if mutation == 'image': fake.row['Image'] = 'sha256:' + 'f' * 64
    elif mutation == 'name': fake.row['Name'] = '/unrelated-cell'
    elif mutation == 'release-label': fake.row['Config']['Labels'][launch_private.LABEL] = RELEASE
    elif mutation == 'namespace-label': fake.row['Config']['Labels']['com.tulshe.private-namespace'] = '0' * 64
    elif mutation == 'state-root': mounts['/state']['Source'] = str(tmp_path / 'another-root' / 'cells' / manifest['release_id'])
    elif mutation == 'state-readonly': mounts['/state']['RW'] = False
    elif mutation == 'release-root': mounts['/release']['Source'] = str(tmp_path / 'foreign-release')
    elif mutation == 'release-writable': mounts['/release']['RW'] = True
    elif mutation == 'policy-root': mounts['/policy']['Source'] = str(tmp_path / 'foreign-policy')
    elif mutation == 'model-root': mounts['/model']['Source'] = str(tmp_path / 'foreign-model')
    elif mutation == 'extra-mount': fake.row['Mounts'].append({'Type': 'bind', 'Source': '/tmp', 'Destination': '/foreign', 'RW': True})
    elif mutation == 'gpu': fake.row['HostConfig']['DeviceRequests'] = [{'Count': -1, 'Capabilities': [['gpu']]}]
    elif mutation == 'published-port': fake.row['HostConfig']['PortBindings'] = {'18210/tcp': [{'HostPort': '18210'}]}
    elif mutation == 'foreign-network': fake.row['HostConfig']['NetworkMode'] = 'some-other-network'
    elif mutation == 'network-label': fake.net['Labels'][launch_private.LABEL] = RELEASE
    elif mutation == 'external-network': fake.net['Internal'] = False
    registry.reconcile(active_release_ids=frozenset())
    assert fake.calls == [] and fake.row is not None
    assert not lineage.is_withdrawn(manifest['release_id'])


def test_positive_active_release_callback_preserves_unrecorded_candidate(orphan):
    registry, lineage, _source, manifest, fake = orphan
    observations = []
    def active(state):
        with (registry.root / '.lock').open('a+b') as probe:
            with pytest.raises(BlockingIOError):
                fcntl.flock(probe, fcntl.LOCK_EX | fcntl.LOCK_NB)
        observations.append(state['qualifications'])
        return frozenset({manifest['release_id']})
    registry.reconcile(active_release_ids=active)
    assert observations and fake.calls == [] and not lineage.is_withdrawn(manifest['release_id'])


def test_completed_verified_exact_warm_cell_is_preserved_without_inference(orphan):
    registry, lineage, _source, manifest, fake = orphan
    release = manifest['release_id']; namespace = manifest['workspace_namespace']
    state = registry.state()
    state['warm'][release] = {'container_id': fake.row['Id'], 'port': 18210,
                              'workspace_namespace': namespace, 'base_url': 'http://10.55.0.2:18210'}
    state['verified'][release] = {'release_id': release, 'workspace_namespace': namespace,
                                   'actual_cpu_output': True, 'foreign_namespace_denied': True,
                                   'purge_acknowledged': True}
    state['current'][namespace] = release
    state['qualifications'] = signed_intent(release, namespace, 'qualified')
    registry.save(state)
    registry.reconcile(active_release_ids=frozenset())
    assert fake.calls == [] and not lineage.is_withdrawn(release)


def test_default_rights_reconciliation_does_not_claim_orphan_authority(orphan):
    registry, _lineage, _source, _manifest, fake = orphan
    registry.reconcile()
    assert fake.calls == []


def test_verified_warm_metadata_cannot_protect_a_different_container_identity(orphan):
    registry, lineage, _source, manifest, fake = orphan
    release = manifest['release_id']; namespace = manifest['workspace_namespace']
    state = registry.state()
    state['warm'][release] = {'container_id': '0' * 64, 'port': 18210,
                              'workspace_namespace': namespace, 'base_url': 'http://10.55.0.2:18210'}
    state['verified'][release] = {'release_id': release, 'workspace_namespace': namespace,
                                   'actual_cpu_output': True, 'foreign_namespace_denied': True,
                                   'purge_acknowledged': True}
    state['current'][namespace] = release
    registry.save(state)
    registry.reconcile(active_release_ids=frozenset())
    assert fake.row is None and lineage.is_withdrawn(release)


def test_pre_warm_orphan_purge_is_offline_namespace_scoped_and_idempotent(orphan, monkeypatch):
    registry, _lineage, _source, manifest, fake = orphan
    release = manifest['release_id']; namespace = manifest['workspace_namespace']
    store = registry.root / 'cells' / release / 'attempts.sqlite'
    with sqlite3.connect(store) as conn:
        conn.execute('CREATE TABLE attempts(request_id TEXT PRIMARY KEY,workspace_id TEXT,body_hash TEXT,state TEXT,response TEXT,created_at REAL)')
        conn.execute("INSERT INTO attempts VALUES('job-owned',?,'body','completed','encrypted-synthetic-response',0)", (namespace,))
    registry.reconcile(active_release_ids=frozenset())
    assert fake.row is None and release not in registry.state()['warm']
    monkeypatch.setattr(private_client, 'configured', lambda: registry)
    monkeypatch.setattr(httpx, 'Client', lambda **_kw: (_ for _ in ()).throw(AssertionError('An acknowledged orphan purge must not contact a removed cell')))
    assert private_client.purge('job-owned', namespace, release) is True
    assert private_client.purge('job-owned', namespace, release) is True
    assert private_client.purge('job-not-started', namespace, release) is True
    with sqlite3.connect(store) as conn:
        assert conn.execute('SELECT state,response FROM attempts WHERE request_id=?', ('job-owned',)).fetchone() == ('purged', None)
        assert conn.execute('SELECT state,response FROM attempts WHERE request_id=?', ('job-not-started',)).fetchone() == ('purged', None)
        conn.execute("INSERT INTO attempts VALUES('job-foreign','workspace_other','body','completed','foreign-encrypted-response',0)")
    with pytest.raises(TrainingError):
        private_client.purge('job-foreign', namespace, release)
    with pytest.raises(TrainingError):
        private_client.purge('job-owned', 'workspace_other', release)
    with pytest.raises(TrainingError):
        private_client.purge('../outside', namespace, release)
    with sqlite3.connect(store) as conn:
        assert conn.execute('SELECT state,response FROM attempts WHERE request_id=?', ('job-foreign',)).fetchone() == ('completed', 'foreign-encrypted-response')


@pytest.mark.parametrize('change', ['image', 'namespace', 'state-root', 'published-port', 'gpu'])
def test_recorded_warm_reference_cannot_stop_a_cell_that_fails_ownership(orphan, tmp_path, change):
    registry, _lineage, _source, manifest, fake = orphan
    release = manifest['release_id']; namespace = manifest['workspace_namespace']
    state = registry.state()
    state['warm'][release] = {'container_id': fake.row['Id'], 'port': 18210,
                              'workspace_namespace': namespace, 'base_url': 'http://10.55.0.2:18210'}
    registry.save(state)
    if change == 'image': fake.row['Image'] = 'sha256:' + 'f' * 64
    elif change == 'namespace': fake.row['Config']['Labels']['com.tulshe.private-namespace'] = '0' * 64
    elif change == 'state-root':
        next(m for m in fake.row['Mounts'] if m['Destination'] == '/state')['Source'] = str(tmp_path / 'outside-this-registry')
    elif change == 'published-port': fake.row['HostConfig']['PortBindings'] = {'18210/tcp': [{'HostPort': '18210'}]}
    else: fake.row['HostConfig']['DeviceRequests'] = [{'Count': -1, 'Capabilities': [['gpu']]}]
    try:
        launch_private.stop_owned(registry, release)
    except TrainingError:
        pass
    assert fake.calls == [] and fake.row['State']['Running'] is True


def test_interrupted_removal_is_fenced_and_retries_only_the_original_owned_cell(orphan, monkeypatch):
    registry, lineage, _source, manifest, fake = orphan
    release = manifest['release_id']
    original = fake.docker
    def fail_remove(args, timeout=30):
        if args[0] == 'rm':
            raise TrainingError('PRIVATE_CELL_CONTROL_FAILED', 'Synthetic Docker acknowledgment failure')
        return original(args, timeout=timeout)
    monkeypatch.setattr(launch_private, 'docker', fail_remove)
    with pytest.raises(TrainingError):
        registry.reconcile(active_release_ids=frozenset())
    record = registry.state()['orphaned_cells'][release]
    assert record['fenced'] is True and record['removed'] is False and record['container_id'] == fake.row['Id']
    assert lineage.is_withdrawn(release)
    monkeypatch.setattr(launch_private, 'docker', original)
    registry.reconcile(active_release_ids=frozenset())
    final = registry.state()['orphaned_cells'][release]
    assert fake.row is None and final['removed'] and final['payloads_purged'] and final['network_removed']
    assert fake.foreign['State']['Running'] is True


@pytest.mark.parametrize('mutation', ['root-pin', 'namespace', 'image', 'removed', 'reappeared-running-cell'])
def test_offline_orphan_purge_requires_exact_durable_and_current_removal_attestation(orphan, monkeypatch, mutation):
    registry, _lineage, _source, manifest, fake = orphan
    release = manifest['release_id']; namespace = manifest['workspace_namespace']; original_cell = deepcopy(fake.row)
    registry.reconcile(active_release_ids=frozenset())
    state = registry.state(); record = state['orphaned_cells'][release]
    if mutation == 'root-pin': record['custody_root_sha256'] = '0' * 64
    elif mutation == 'namespace': record['workspace_namespace'] = 'workspace_other'
    elif mutation == 'image': record['runtime_image_digest'] = 'sha256:' + '0' * 64
    elif mutation == 'removed': record['removed'] = False
    else: fake.row = original_cell
    registry.save(state)
    store = registry.root / 'cells' / release / 'attempts.sqlite'
    with sqlite3.connect(store) as conn:
        conn.execute("INSERT INTO attempts VALUES('job-still-owned',?,'body','completed','must-remain-encrypted',0)", (namespace,))
    monkeypatch.setattr(private_client, 'configured', lambda: registry)
    with pytest.raises(TrainingError):
        private_client.purge('job-still-owned', namespace, release)
    with sqlite3.connect(store) as conn:
        assert conn.execute("SELECT response FROM attempts WHERE request_id='job-still-owned'").fetchone() == ('must-remain-encrypted',)


def test_offline_purge_refuses_receipt_store_symlink_outside_custody(orphan, monkeypatch, tmp_path):
    registry, _lineage, _source, manifest, _fake = orphan
    release = manifest['release_id']; namespace = manifest['workspace_namespace']
    registry.reconcile(active_release_ids=frozenset())
    foreign = tmp_path / 'foreign.sqlite'
    with sqlite3.connect(foreign) as conn:
        conn.execute('CREATE TABLE attempts(request_id TEXT PRIMARY KEY,workspace_id TEXT,body_hash TEXT,state TEXT,response TEXT,created_at REAL)')
        conn.execute("INSERT INTO attempts VALUES('job-foreign',?,'body','completed','outside-store-payload',0)", (namespace,))
    store = registry.root / 'cells' / release / 'attempts.sqlite'
    store.unlink(); store.symlink_to(foreign)
    monkeypatch.setattr(private_client, 'configured', lambda: registry)
    with pytest.raises(TrainingError):
        private_client.purge('job-foreign', namespace, release)
    with sqlite3.connect(foreign) as conn:
        assert conn.execute('SELECT response FROM attempts').fetchone() == ('outside-store-payload',)


def test_recovery_never_removes_same_name_replacement_network(orphan, monkeypatch):
    registry, _lineage, _source, manifest, fake = orphan
    original = fake.docker
    def interrupted(args, timeout=30):
        if args[:2] == ['network', 'rm']:
            raise TrainingError('PRIVATE_CELL_CONTROL_FAILED', 'Synthetic crash after cell removal before network acknowledgment')
        return original(args, timeout=timeout)
    monkeypatch.setattr(launch_private, 'docker', interrupted)
    with pytest.raises(TrainingError):
        registry.reconcile(active_release_ids=frozenset())
    assert fake.row is None
    assert registry.state()['orphaned_cells'][manifest['release_id']]['network_id'] == 'e' * 64
    fake.net['Id'] = '1' * 64
    fake.net['Containers'] = {fake.foreign['Id']: {'Name': fake.foreign['Name']}}
    replacement = deepcopy(fake.net)
    monkeypatch.setattr(launch_private, 'docker', original)
    registry.reconcile(active_release_ids=frozenset())
    assert fake.net == replacement
    assert not any(call[:2] == ['network', 'rm'] for call in fake.calls)
    assert registry.state()['orphaned_cells'][manifest['release_id']]['payloads_purged'] is True


@pytest.mark.parametrize('mode', ['legacy-standalone', 'unapproved', 'approved', 'approved-callback',
                                  'live-action', 'disabled-approved', 'disabled-unapproved', 'no-active-authority'])
def test_post_qualification_crash_requires_database_approval_or_current_active_action(orphan, monkeypatch, mode):
    registry, lineage, _source, manifest, fake = orphan
    release = manifest['release_id']; namespace = manifest['workspace_namespace']
    state = registry.state()
    state['warm'][release] = {'container_id': fake.row['Id'], 'port': 18210,
                              'workspace_namespace': namespace, 'base_url': 'http://10.55.0.2:18210'}
    state['verified'][release] = {'release_id': release, 'workspace_namespace': namespace,
                                   'actual_cpu_output': True, 'foreign_namespace_denied': True,
                                   'purge_acknowledged': True}
    state['current'][namespace] = release
    state['qualifications'] = signed_intent(release, namespace, 'qualified')
    registry.save(state)
    approved = None if mode == 'legacy-standalone' else frozenset({release}) if mode in {'approved', 'disabled-approved'} else frozenset()
    if mode == 'approved-callback':
        def approved_callback(latest):
            with (registry.root / '.lock').open('a+b') as probe:
                with pytest.raises(BlockingIOError): fcntl.flock(probe, fcntl.LOCK_EX | fcntl.LOCK_NB)
            assert latest['verified'][release]['actual_cpu_output'] is True
            return frozenset({release})
        approved = approved_callback
    active = None if mode == 'no-active-authority' else frozenset({release}) if mode == 'live-action' else frozenset()
    if mode.startswith('disabled-'): monkeypatch.setenv('TULSHE_PRIVATE_ADAPTER_FIXTURE_ENABLED', '0')
    registry.reconcile(active_release_ids=active, approved_release_ids=approved)
    reclaimed = mode in {'unapproved', 'disabled-unapproved'}
    assert (fake.row is None) is reclaimed
    assert lineage.is_withdrawn(release) is reclaimed
    if mode == 'disabled-approved':
        assert fake.row['State']['Running'] is False and fake.net is not None
        assert registry.state()['verified'][release]['actual_cpu_output'] is True
    if mode in {'approved', 'approved-callback', 'live-action', 'legacy-standalone', 'no-active-authority'}:
        assert fake.calls == []
