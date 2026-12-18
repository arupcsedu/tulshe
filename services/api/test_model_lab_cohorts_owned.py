"""Metadata-only cohort safety in a nonce-owned PostgreSQL campaign."""
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import pytest
from fastapi import HTTPException

from . import db, model_lab_cohorts as cohorts, model_lab_curriculum as core
from .test_operations import environment
from .test_model_lab_curriculum_owned import owned, owned_boundary, create
from ml.ltx_lab.kubric import digest as import_digest


def sha(text):
    return hashlib.sha256(text.encode()).hexdigest()


def private_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    path.write_text(json.dumps(value, sort_keys=True, separators=(',', ':')))
    path.chmod(0o600)
    return path


def make_import(env, seed=1, train=('scn00001',), validation=('scn00002',), test=('scn00003', 'scn00004', 'scn00005'), fingerprints=None, mutate=None):
    root = env['cohort_root']; import_id = sha('import-' + str(seed))
    folder = root / 'imports' / import_id
    folder.mkdir(parents=True, mode=0o700)
    manifest = {'schema_version': 'tulshe-kubric5d-import-v1', 'dataset_id': 'kubric5d-tiny-v1',
                'import_id': import_id, 'status': 'validated',
                'source': {'sha256': 'a' * 64, 'license': 'CC-BY-4.0'}, 'splits': {},
                'validation': {'all_media_decoded': True, 'all_camera_arrays_valid': True,
                               'group_disjoint': True, 'exact_media_duplicates_across_splits': 0}}
    for name, groups in [('train', train), ('validation', validation), ('test', test)]:
        records = []
        for group in groups:
            for camera in range(16):
                row = {'dataset_id': manifest['dataset_id'], 'group_id': group,
                       'sample_id': group + '-cam%02d' % camera, 'split': name,
                       'video': f'raw/Kubric5D_tiny/{group}/rgb/cam{camera:02}.mp4',
                       'reference': 'never-read-reference.png', 'pose': 'never-read-pose.npz',
                       'provenance': {'archive_sha256': 'a' * 64,
                                      'metadata_sha256': (fingerprints or {}).get(group, sha(group))}}
                if mutate:
                    mutate(row, name)
                records.append(row)
        raw = b''.join(json.dumps(r, sort_keys=True).encode() + b'\n' for r in records)
        path = folder / (name + '.jsonl'); path.write_bytes(raw); path.chmod(0o600)
        manifest['splits'][name] = {'groups': len(groups), 'records': len(records),
            'records_file': f'imports/{import_id}/{name}.jsonl', 'sha256': hashlib.sha256(raw).hexdigest()}
    manifest['manifest_digest'] = import_digest(manifest)
    private_json(folder / 'manifest.json', manifest)
    return manifest


def register_import(campaign, manifest):
    with db.transaction() as conn:
        row = core._find(conn, campaign['id'], 'workspaceA')
        core._append_import(conn, row, manifest)


def selector(env, campaign, manifest, groups=('scn00003',)):
    value = {'schema_version': 'ltx-final-cohort-v1', 'campaign_id': campaign['id'],
             'head_epoch': campaign['head_epoch'], 'dataset_manifest_digest': manifest['manifest_digest'],
             'import_id': manifest['import_id'], 'test_split_sha256': manifest['splits']['test']['sha256'],
             'groups': list(groups)}
    return private_json(env['cohort_root'] / ('selector-' + campaign['id'] + '.json'), value)


def declare(campaign, path, user='operator', workspace='workspaceA'):
    with db.transaction() as conn:
        return cohorts.register_final_cohort_from_file(conn, campaign['id'], path, workspace_id=workspace, operator_id=user)


def exposure(env, campaign, declared, **extra):
    value = {'schema_version': 'ltx-heldout-exposure-v1', 'campaign_id': campaign['id'],
             'head_epoch': campaign['head_epoch'], 'dataset_manifest_digest': declared['dataset_manifest_digest'],
             'cohort_digest': declared['cohort_digest'], 'purpose': 'final_evaluation', 'recorded_before_read': True, **extra}
    return private_json(env['cohort_root'] / ('exposure-' + campaign['id'] + '.json'), value)


def expose(campaign, path):
    with db.transaction() as conn:
        return cohorts.register_heldout_exposure_from_file(conn, campaign['id'], path, workspace_id='workspaceA', operator_id='operator')


def advance(campaign):
    """Fixture-only direct linear head transition; no production custody bypass."""
    with db.transaction() as conn:
        parent = core._find(conn, campaign['id'], 'workspaceA'); ident = db.uid('campaign')
        row = conn.execute('INSERT INTO model_lab_campaigns(id,workspace_id,operator_id,dataset_id,request_id,idempotency_key,request_hash,policy,config_sha256,revision,head_epoch,supersedes_campaign_id,revision_reason)VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)RETURNING *',
            (ident, 'workspaceA', 'operator', parent['dataset_id'], ident, ident, 'a'*64, db.jsonb(parent['policy']), parent['config_sha256'], parent['revision']+1, parent['head_epoch']+1, parent['id'], 'Fixture-only correction creates a new immutable campaign.')).fetchone()
        conn.execute('UPDATE model_lab_curriculum_heads SET campaign_id=%s,epoch=%s WHERE workspace_id=%s AND dataset_id=%s',
                     (ident, row['head_epoch'], 'workspaceA', row['dataset_id']))
        return dict(row)


@pytest.fixture
def cohort_env(owned):
    root = Path(owned['tmp']) / 'cohort-metadata' if 'tmp' in owned else Path(core.config.DATA_ROOT) / 'cohort-metadata'
    root.mkdir(mode=0o700)
    owned['monkeypatch'].setenv('TULSHE_KUBRIC_DATA_ROOT', str(root))
    owned['cohort_root'] = root
    return owned


def test_full_group_declaration_is_immutable_replayable_and_zero_media_read(cohort_env):
    env = cohort_env; campaign = create(env).json(); manifest = make_import(env); register_import(campaign, manifest)
    path = selector(env, campaign, manifest)
    real_open = os.open; reads = []
    def metadata_only(path, *args, **kwargs):
        path = Path(path); reads.append(str(path))
        assert path.suffix in {'.json', '.jsonl'}, 'Sealed media was opened'
        return real_open(path, *args, **kwargs)
    env['monkeypatch'].setattr(cohorts.os, 'open', metadata_only)
    result = declare(campaign, path)
    assert result['groups'] == 1 and result['records'] == 16
    assert result['metadata_only'] is True and result['quality_qualified'] is False
    assert declare(campaign, path) == result
    receipt = exposure(env, campaign, result); exposed = expose(campaign, receipt)
    assert exposed['exposure_recorded'] is True
    assert expose(campaign, receipt) == exposed
    assert declare(campaign, path) == result
    assert reads and not any('.mp4' in p or '.npz' in p or '.png' in p for p in reads)
    with db.transaction() as conn:
        assert conn.execute('SELECT count(*) AS n FROM model_lab_heldout_exposures').fetchone()['n'] == 1
        assert conn.execute('SELECT count(*) AS n FROM model_lab_curriculum_receipts').fetchone()['n'] == 1
    selector(env, campaign, manifest, ('scn00004',))
    with pytest.raises(HTTPException) as error:
        declare(campaign, path)
    assert error.value.detail['code'] == 'model_lab_final_cohort_exists'


@pytest.mark.parametrize('prior_split', ['train', 'validation'])
def test_previous_designation_cannot_be_relabelled_fresh_final(cohort_env, prior_split):
    env = cohort_env; first = create(env).json(); old = make_import(env); register_import(first, old)
    second = advance(first)
    reused = 'scn00001' if prior_split == 'train' else 'scn00002'
    changed = make_import(env, 2, train=('scn00006',), validation=('scn00007',), test=(reused, 'scn00008'))
    register_import(second, changed)
    with pytest.raises(HTTPException) as error:
        declare(second, selector(env, second, changed, (reused,)))
    assert error.value.detail['code'] == 'model_lab_final_cohort_not_fresh'


def test_scene_rename_with_same_fingerprint_cannot_be_fresh(cohort_env):
    env = cohort_env; first = create(env).json(); old = make_import(env); register_import(first, old)
    second = advance(first)
    changed = make_import(env, 2, train=('scn00006',), validation=('scn00007',), test=('scn00008',),
                          fingerprints={'scn00008': sha('scn00001')})
    register_import(second, changed)
    with pytest.raises(HTTPException) as error:
        declare(second, selector(env, second, changed, ('scn00008',)))
    assert error.value.detail['code'] == 'model_lab_final_cohort_not_fresh'


@pytest.mark.parametrize('renamed', [False, True])
def test_exposure_stays_spent_after_revision_with_new_caption_manifest(cohort_env, renamed):
    env = cohort_env; first = create(env).json(); old = make_import(env); register_import(first, old)
    declared = declare(first, selector(env, first, old)); expose(first, exposure(env, first, declared))
    second = advance(first)
    spent = 'scn00008' if renamed else 'scn00003'
    changed = make_import(env, 2, train=('scn00006',), validation=('scn00007',), test=(spent, 'scn00004', 'scn00005'),
                          fingerprints={spent: sha('scn00003')})
    register_import(second, changed)
    with pytest.raises(HTTPException) as error:
        declare(second, selector(env, second, changed, (spent,)))
    assert error.value.detail['code'] == 'model_lab_final_cohort_not_fresh'
    assert declare(second, selector(env, second, changed, ('scn00004',)))['groups'] == 1
    with db.transaction() as conn:
        assert conn.execute('SELECT count(*) AS n FROM model_lab_heldout_exposures WHERE campaign_id=%s', (second['id'],)).fetchone()['n'] == 0


def test_superseded_campaign_rejects_both_local_helpers_before_reading_file(cohort_env):
    env = cohort_env; first = create(env).json(); old = make_import(env); register_import(first, old)
    path = selector(env, first, old); declared = declare(first, path); receipt = exposure(env, first, declared)
    advance(first)
    def forbidden(*args, **kwargs):
        pytest.fail('Archived campaign attempted a metadata read')
    env['monkeypatch'].setattr(cohorts, '_read', forbidden)
    for operation, proof in [(declare, path), (expose, receipt)]:
        with pytest.raises(HTTPException) as error:
            operation(first, proof)
        assert error.value.detail['code'] == 'campaign_superseded'


@pytest.mark.parametrize('mutation', ['epoch', 'digest', 'test_hash', 'partial_sample', 'duplicate', 'noncanonical'])
def test_selector_rejects_stale_or_partial_identity(cohort_env, mutation):
    env = cohort_env; campaign = create(env).json(); manifest = make_import(env); register_import(campaign, manifest)
    path = selector(env, campaign, manifest); value = json.loads(path.read_text())
    if mutation == 'epoch': value['head_epoch'] += 1
    if mutation == 'digest': value['dataset_manifest_digest'] = 'f'*64
    if mutation == 'test_hash': value['test_split_sha256'] = 'f'*64
    if mutation == 'partial_sample': value['groups'] = ['scn00003-cam00']
    if mutation == 'duplicate': value['groups'] = ['scn00003', 'scn00003']
    if mutation == 'noncanonical': value['groups'] = ['scn10000']
    private_json(path, value)
    with pytest.raises(HTTPException) as error: declare(campaign, path)
    assert error.value.detail['code'] == 'model_lab_final_cohort_invalid'


@pytest.mark.parametrize('damage', ['split_bytes', 'manifest_bytes', 'scene_path', 'alias_fingerprint', 'symlink'])
def test_tampered_metadata_or_source_alias_cannot_declare(cohort_env, damage):
    env = cohort_env; campaign = create(env).json()
    def mutate(row, split):
        if damage == 'scene_path' and split == 'test': row['video'] = row['video'].replace(row['group_id'], 'scn00099')
        if damage == 'alias_fingerprint' and split == 'test': row['provenance']['metadata_sha256'] = sha('same-copy')
    manifest = make_import(env, mutate=mutate); register_import(campaign, manifest)
    path = selector(env, campaign, manifest); folder = env['cohort_root'] / 'imports' / manifest['import_id']
    if damage == 'split_bytes':
        with (folder/'test.jsonl').open('ab') as stream: stream.write(b'\n')
    if damage == 'manifest_bytes':
        value = json.loads((folder/'manifest.json').read_text()); value['caption_change'] = True
        private_json(folder/'manifest.json', value)
    if damage == 'symlink':
        original = folder/'test.jsonl'; other = folder/'other.jsonl'; original.rename(other); original.symlink_to(other)
    with pytest.raises(HTTPException) as error: declare(campaign, path)
    assert error.value.detail['code'] == 'model_lab_final_cohort_invalid'


def test_authority_workspace_and_exposure_pins_are_enforced(cohort_env):
    env = cohort_env; campaign = create(env).json(); manifest = make_import(env); register_import(campaign, manifest)
    path = selector(env, campaign, manifest)
    for user, workspace in [('owner', 'workspaceA'), ('other', 'workspaceB')]:
        with pytest.raises(HTTPException) as error: declare(campaign, path, user, workspace)
        assert error.value.status_code in {403, 404}
    declared = declare(campaign, path)
    with pytest.raises(HTTPException): expose(campaign, exposure(env, campaign, declared, recorded_before_read=False))
    with db.transaction() as conn:
        assert conn.execute('SELECT count(*) AS n FROM model_lab_heldout_exposures').fetchone()['n'] == 0
    good = exposure(env, campaign, declared); expose(campaign, good)
    good.write_text(good.read_text() + '\n')
    with pytest.raises(HTTPException): expose(campaign, good)
    with pytest.raises(Exception), db.transaction() as conn:
        conn.execute('DELETE FROM model_lab_heldout_exposures WHERE campaign_id=%s', (campaign['id'],))
    with pytest.raises(Exception), db.transaction() as conn:
        conn.execute('DELETE FROM model_lab_final_cohorts WHERE campaign_id=%s', (campaign['id'],))
