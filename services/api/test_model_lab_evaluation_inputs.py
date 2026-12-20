"""Inert SQL/canonical-boundary doubles, not genuine scientific qualification."""
from copy import deepcopy
import hashlib
from datetime import timedelta
from types import SimpleNamespace

import pytest

from . import model_lab_evaluation_inputs as inputs, model_lab_curriculum as core
from . import model_lab_production as parents, model_lab_production_jobs as children, assets, jobs, retention
from .db import digest, now


@pytest.fixture
def world(monkeypatch):
    row = {'id': 'campaign_control', 'workspace_id': 'workspace_control', 'head_epoch': 1, 'config_sha256': 'a'*64}
    pair = {'campaign_id': row['id'], 'workspace_id': row['workspace_id'], 'head_epoch': 1,
        'parameters': {'seed': 42}}
    cfg = {'production': pair, 'dataset': {'digest': 'c'*64},
        'evaluation': {'samples': [{'id': 'sample_control', 'seed': 42, 'prompt_digest': 'd'*64}]}}
    parent = {'id': 'lab_control', 'workspace_id': row['workspace_id'], 'status': 'completed',
        'operation': 'production_evaluation', 'config': cfg, 'config_sha256': digest(cfg)}
    receipt = {'id': parent['id'], 'state': 'completed', 'all_agent_jobs_completed': True,
        'campaign_id': row['id'], 'head_epoch': 1, 'settings_digest': 'e'*64, 'prompt_digest': 'd'*64, 'pair_digest': 'f'*64}
    profile = {'campaign_id': row['id'], 'workspace_id': row['workspace_id'], 'operator_id': 'operator_control',
        'head_epoch': 1, 'campaign_config_sha256': row['config_sha256'], 'experiment_id': parent['id'],
        'experiment_config_sha256': parent['config_sha256'], 'dataset_digest': 'c'*64,
        'limits': {'encoded_bytes_per_variant': 1024, 'decoded_bytes_per_variant': 65536, 'frames': 8}}
    job_rows = []; child_rows = {}; asset_rows = {}; leases = {}; purges = {}; outboxes = {}; queries = []
    for variant in ['baseline', 'candidate']:
        ident = 'job_'+variant; asset_id = 'asset_'+variant
        job_rows.append({'id': ident, 'workspace_id': row['workspace_id'], 'state': 'completed',
            'created_at': now(), 'payload': {'route': 'native-story-video', 'retention_days': 7}})
        child_rows[ident] = {'id': ident, 'asset_id': asset_id, 'variant': variant, 'state': 'completed',
            'experiment_id': parent['id'], 'experiment_config_sha256': parent['config_sha256'],
            'pair_digest': 'f'*64, 'settings_digest': 'e'*64, 'prompt_digest': 'd'*64,
            'native_worker_lease': 'synthetic-raw-token-never-export', 'output_sha256': '1'*64, 'output_size_bytes': 512,
            **{key: True for key in ['native_execution_verified', 'native_process_drained', 'prior_profile_restored', 'original_sources_unchanged']}}
        asset_rows[asset_id] = {'id': asset_id, 'workspace_id': row['workspace_id'], 'project_id': 'project_control',
            'status': 'ready', 'mime_type': 'video/mp4', 'checksum': '1'*64, 'size_bytes': 512,
            'object_key': row['workspace_id']+'/'+asset_id, 'expires_at': now()+timedelta(days=1),
            'metadata': {'manifest': {'width': 32, 'height': 32, 'frame_count': 3, 'frame_rate': 24}}}
        leases[ident] = [{'job_id': ident, 'claim_ordinal': 1, 'clock_anomaly': False,
            'closed_at': now(), 'close_reason': 'completed', 'lease_token_sha256': hashlib.sha256(b'synthetic-raw-token-never-export').hexdigest()}]
        purges[ident] = {'job_id': ident, 'workspace_id': row['workspace_id'], 'route': 'native-story-video',
            'state': 'done', 'attempts': 1, 'last_error_class': None, 'updated_at': now()}
        outboxes[ident] = {'done': True, 'lease_token': None}
    class Connection:
        staff = True
        def execute(self, query, params=()):
            queries.append(query)
            assert not any(value in query for value in ['FOR UPDATE', 'INSERT ', 'UPDATE ', 'DELETE '])
            if query.startswith('SELECT 1 FROM users'):
                assert params == ('operator_control', row['workspace_id'])
                return SimpleNamespace(fetchone=lambda: {'ok': 1} if self.staff else None)
            if query.startswith('SELECT * FROM model_lab_experiments'):
                assert params == (parent['id'], row['workspace_id'])
                return SimpleNamespace(fetchone=lambda: deepcopy(parent))
            ident = params[0]
            if 'FROM execution_leases' in query: return SimpleNamespace(fetchall=lambda: deepcopy(leases[ident]))
            if 'FROM runtime_purges' in query: return SimpleNamespace(fetchone=lambda: deepcopy(purges[ident]))
            if 'FROM outbox' in query: return SimpleNamespace(fetchone=lambda: deepcopy(outboxes[ident]))
            raise AssertionError(query)
    conn = Connection(); current = [True]
    def find(_conn, campaign_id, workspace_id, *, lock):
        assert campaign_id == row['id'] and workspace_id == row['workspace_id'] and lock is False; return deepcopy(row)
    def require_current(_conn, _row, *, lock):
        assert lock is False
        if not current[0]: raise ValueError('synthetic superseded campaign')
    monkeypatch.setattr(core, '_find', find); monkeypatch.setattr(core, 'require_current', require_current)
    monkeypatch.setattr(parents, 'canonical_parent_receipt', lambda *_: deepcopy(receipt))
    monkeypatch.setattr(children, '_children', lambda *_: deepcopy(job_rows))
    monkeypatch.setattr(children, 'canonical_child_receipt', lambda _conn, ident, _workspace: deepcopy(child_rows[ident]))
    monkeypatch.setattr(assets, 'get_asset', lambda _conn, _workspace, ident: deepcopy(asset_rows[ident]))
    monkeypatch.setattr(jobs, 'get_job', lambda _conn, _workspace, ident: {'id': ident})
    return SimpleNamespace(conn=conn, profile=profile, row=row, parent=parent, receipt=receipt, current=current,
        jobs=job_rows, children=child_rows, assets=asset_rows, leases=leases, purges=purges, outboxes=outboxes, queries=queries,
        capture=lambda: inputs.capture(conn, profile))


def test_original_two_variants_and_private_receipt_hashes_are_resolved_without_writes(world):
    value = world.capture()
    assert value['content_sha256'] == digest(value['content'])
    assert set(value['content']['variants']) == {'baseline', 'candidate'}
    assert 'synthetic-raw-token' not in str(value['content'])
    for variant in ['baseline', 'candidate']:
        child = value['content']['variants'][variant]
        assert child['canonical_child_receipt_sha256'] == digest(world.children['job_'+variant])
        assert child['bindings']['seed'] == 42 and child['geometry']['frame_count'] == 3
        assert child['worker_closure_sha256'] and child['runtime_purge_ack_sha256']
    assert len(value['assets']) == 2


def test_nonstaff_rejects_before_canonical_receipts(world, monkeypatch):
    world.conn.staff = False
    monkeypatch.setattr(parents, 'canonical_parent_receipt', lambda *_: pytest.fail('canonical access before staff'))
    with pytest.raises(ValueError, match='STAFF_PERMISSION'): world.capture()


@pytest.mark.parametrize('change', [{'head_epoch': 2}, {'head_epoch': True}, {'campaign_config_sha256': '0'*64}])
def test_exact_current_campaign_identity_is_mandatory(world, change):
    world.profile.update(change)
    with pytest.raises(ValueError, match='CAMPAIGN_CHANGED'): world.capture()


def test_superseded_campaign_and_archived_project_cannot_read_bytes(world, monkeypatch):
    world.current[0] = False
    with pytest.raises(ValueError, match='superseded'): world.capture()
    world.current[0] = True
    monkeypatch.setattr(jobs, 'get_job', lambda *_: (_ for _ in ()).throw(ValueError('synthetic archived project')))
    with pytest.raises(ValueError, match='archived'): world.capture()


@pytest.mark.parametrize('damage', ['parent_state', 'config', 'crossworkspace', 'missing_agent', 'safety', 'seed'])
def test_original_parent_full_config_agents_and_scope_are_not_caller_claims(world, damage):
    if damage == 'parent_state': world.parent['status'] = 'failed'
    if damage == 'config': world.parent['config']['changed'] = True
    if damage == 'crossworkspace': world.parent['config']['production']['workspace_id'] = 'other'
    if damage == 'missing_agent': world.receipt['all_agent_jobs_completed'] = False
    if damage == 'safety': world.parent['config']['campaign_safety'] = {'case_id': 'protected'}
    if damage == 'seed': world.parent['config']['evaluation']['samples'][0]['seed'] = 43
    if damage in {'crossworkspace', 'safety', 'seed'}:
        checksum = digest(world.parent['config']); world.parent['config_sha256'] = checksum
        world.profile['experiment_config_sha256'] = checksum
        for child in world.children.values(): child['experiment_config_sha256'] = checksum
    with pytest.raises(ValueError): world.capture()


@pytest.mark.parametrize('damage', ['expired', 'removed', 'failed', 'foreignworkspace', 'duplicatevariant', 'undrained', 'config'])
def test_retention_and_exact_original_children_fail_closed(world, damage):
    job = world.jobs[0]; child = world.children[job['id']]
    if damage == 'expired': job['created_at'] = now()-timedelta(days=8)
    if damage == 'removed': job['payload']['content_removed'] = True
    if damage == 'failed': job['state'] = 'failed'
    if damage == 'foreignworkspace': job['workspace_id'] = 'another'
    if damage == 'duplicatevariant': world.children['job_candidate']['variant'] = 'baseline'
    if damage == 'undrained': child['native_process_drained'] = False
    if damage == 'config': child['experiment_config_sha256'] = '0'*64
    with pytest.raises(ValueError): world.capture()


@pytest.mark.parametrize('damage', ['hash', 'size', 'foreignworkspace', 'frames', 'pixels', 'rawbytes', 'bool'])
def test_exact_asset_and_predecode_caps_are_required(world, damage):
    asset = world.assets['asset_baseline']; geometry = asset['metadata']['manifest']
    if damage == 'hash': asset['checksum'] = '0'*64
    if damage == 'size': asset['size_bytes'] = 2048
    if damage == 'foreignworkspace': asset['workspace_id'] = 'another'
    if damage == 'frames': geometry['frame_count'] = 9
    if damage == 'pixels': geometry['width'] = 99999
    if damage == 'rawbytes': world.profile['limits']['decoded_bytes_per_variant'] = 1
    if damage == 'bool': geometry['frame_rate'] = True
    with pytest.raises(ValueError): world.capture()


@pytest.mark.parametrize('damage', ['lease2', 'anomaly', 'open', 'lost', 'outbox', 'purge', 'purgeerror', 'purgeforeign', 'purgebool'])
def test_original_worker_and_runtime_cleanup_ack_are_required(world, damage):
    lease = world.leases['job_baseline'][0]; purge = world.purges['job_baseline']
    if damage == 'lease2': world.leases['job_baseline'].append(deepcopy(lease))
    if damage == 'anomaly': lease['clock_anomaly'] = True
    if damage == 'open': lease['closed_at'] = None
    if damage == 'lost': lease['close_reason'] = 'lease_lost'
    if damage == 'outbox': world.outboxes['job_baseline']['lease_token'] = 'still-live'
    if damage == 'purge': purge['state'] = 'pending'
    if damage == 'purgeerror': purge['last_error_class'] = 'uncertain'
    if damage == 'purgeforeign': purge['workspace_id'] = 'another'
    if damage == 'purgebool': purge['attempts'] = True
    with pytest.raises(ValueError): world.capture()


def test_post_decode_equivalence_includes_asset_expiry_worker_and_native_receipts(world):
    first = world.capture()
    world.assets['asset_baseline']['expires_at'] += timedelta(seconds=1)
    with pytest.raises(ValueError, match='CANONICAL_AUTHORITY_CHANGED'): inputs.unchanged(first, world.capture())


def test_cached_foreign_canonical_module_cannot_claim_this_checkout(world, monkeypatch):
    monkeypatch.setattr(children, '__file__', '/another/checkout/services/api/model_lab_production_jobs.py')
    with pytest.raises(ValueError, match='SOURCE_ORIGIN'): world.capture()
    assert not world.queries
