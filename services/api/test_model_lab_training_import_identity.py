"""Legacy receipt identity recovery from private metadata, never source pixels."""
from copy import deepcopy
import json

import pytest

from ml.ltx_lab import kubric
from . import model_lab_campaign_evidence as evidence


@pytest.fixture
def retained(tmp_path):
    ident = 'a' * 64
    folder = tmp_path / 'imports' / ident
    folder.mkdir(parents=True, mode=0o700)
    (tmp_path / 'imports').chmod(0o700)
    manifest = {'schema_version': 'tulshe-kubric5d-import-v1', 'status': 'validated',
        'dataset_id': kubric.DATASET_ID, 'import_id': ident,
        'source': {'sha256': kubric.ARCHIVE_SHA256, 'license': 'CC-BY-4.0'},
        'splits': {name: {'groups': count, 'records': count * 16, 'sha256': str(index) * 64}
            for index, (name, count) in enumerate([('train', 70), ('validation', 15), ('test', 15)], 1)}}
    manifest['manifest_digest'] = kubric.digest(manifest)
    path = folder / 'manifest.json'
    path.write_bytes(kubric.packed(manifest)); path.chmod(0o600)
    receipt = {'status': 'verified', 'dataset_id': kubric.DATASET_ID, 'manifest_digest': manifest['manifest_digest'],
        'archive_sha256': kubric.ARCHIVE_SHA256, 'license': 'CC-BY-4.0', 'splits': deepcopy(manifest['splits'])}
    return tmp_path, ident, path, manifest, receipt


def test_legacy_receipt_without_import_id_resolves_without_mutation_or_media(retained, monkeypatch):
    root, ident, _, _, receipt = retained
    before = deepcopy(receipt)
    monkeypatch.setattr(kubric, 'verify_import', lambda *_: pytest.fail('must not reopen Tiny media'))
    assert evidence._training_import_id(receipt, root) == ident
    assert receipt == before and 'import_id' not in receipt
    assert evidence._training_import_id({**receipt, 'import_id': ident}, root) == ident


@pytest.mark.parametrize('damage', ['wrong-id', 'wrong-archive', 'wrong-dataset', 'unknown-digest', 'wrong-license', 'wrong-split'])
def test_receipt_or_manifest_identity_conflict_rejected(retained, damage):
    root, ident, _, _, receipt = retained
    if damage == 'wrong-id': receipt['import_id'] = 'f' * 64
    elif damage == 'wrong-archive': receipt['archive_sha256'] = 'f' * 64
    elif damage == 'wrong-dataset': receipt['dataset_id'] = 'another-dataset'
    elif damage == 'unknown-digest': receipt['manifest_digest'] = 'f' * 64
    elif damage == 'wrong-license': receipt['license'] = 'unapproved'
    else: receipt['splits']['train']['groups'] += 1
    with pytest.raises(ValueError): evidence._training_import_id(receipt, root)


def test_changed_manifest_bytes_cannot_supply_legacy_identity(retained):
    root, _, path, manifest, receipt = retained
    manifest['source']['sha256'] = 'f' * 64
    path.write_bytes(kubric.packed(manifest))
    with pytest.raises(ValueError, match='MANIFEST_DIGEST'):
        evidence._training_import_id(receipt, root)


def test_self_consistent_wrong_archive_manifest_still_rejected(retained):
    root, _, path, manifest, receipt = retained
    manifest.pop('manifest_digest'); manifest['source']['sha256'] = 'f' * 64
    manifest['manifest_digest'] = kubric.digest(manifest)
    path.write_bytes(kubric.packed(manifest)); receipt['manifest_digest'] = manifest['manifest_digest']
    with pytest.raises(ValueError, match='MANIFEST_BINDING'):
        evidence._training_import_id(receipt, root)
