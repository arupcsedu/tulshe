"""Disposable SQL delivery registration; synthetic authority and mocked HTTP.

Only canonical science lookup is stubbed in this integration fixture.  The
protected bundle, mocked remote byte download, signed transport receipt,
scientific envelope verification and PostgreSQL registrar are real.  These
controls grant no actual scientific, legal, human or publication approval.
"""
from pathlib import Path
import base64
import re

import pytest
from fastapi import HTTPException
from psycopg.errors import CheckViolation

from . import db, model_lab_campaign_delivery as delivery
from . import model_lab_campaign_evidence as evidence, model_lab_curriculum as core
from .test_operations import environment
from .test_model_lab_curriculum_owned import (
    owned, owned_boundary, create, imported_fixture, import_request,
)
from services.model_lab import github_release as gh
from services.model_lab.test_github_release import prepared, Remote, client


@pytest.fixture
def delivery_case(owned, prepared, monkeypatch):
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives import serialization

    env, w = owned, prepared
    imported_fixture(env)
    ident = create(env).json()['id']
    assert import_request(env, ident).status_code == 200
    with db.transaction() as conn:
        row = core._find(conn, ident, 'workspaceA')
    m = w['manifest']
    m.update(campaign_id=ident, workspace_id='workspaceA', head_epoch=row['head_epoch'], dataset_digest='b' * 64)
    bundle = gh.bundle_directory(w['profile'], m)
    bundle.mkdir(mode=0o700)
    gh.write(bundle / 'manifest.json', gh.packed(m))
    for role, raw in w['assets'].items():
        gh.write(bundle / gh.ROLES[role], raw)
    remote = Remote(w)
    with client(remote) as active:
        receipt = gh.submit(w['profile'], m, lambda: m, client=active)

    # The 74 transport/bridge CPU controls separately test the real canonical
    # science/rights/human resolver.  Here the SQL boundary is under test; no
    # fictional approvals are inserted into any canonical science table.
    monkeypatch.setattr(delivery, 'authorize', lambda *_: {'synthetic_sql_fixture': True})
    monkeypatch.setattr(delivery, 'manifest', lambda *_: (m, w['assets']))
    key = Ed25519PrivateKey.generate()
    proof_root = w['root'] / 'science-proofs'
    proof_root.mkdir(mode=0o700)
    authority = {'schema_version': 'ltx-campaign-scientific-authority-v1',
        'public_key': base64.b64encode(key.public_key().public_bytes(
            serialization.Encoding.Raw, serialization.PublicFormat.Raw)).decode(),
        'proof_root': str(proof_root), 'allowed_kinds': ['release_delivery'],
        'source_digest': evidence.source_digest()}
    authority_file = w['root'] / 'science-authority.json'
    gh.write(authority_file, gh.packed(authority))
    monkeypatch.setenv('TULSHE_MODEL_LAB_SCIENTIFIC_AUTHORITY_FILE', str(authority_file))
    request = {'final_evaluation': {'evidence_id': 'synthetic-final', 'digest': '1' * 64},
        'rights_reference': {'evidence_id': 'synthetic-rights', 'digest': '2' * 64},
        'review_ids': ['synthetic-release-1', 'synthetic-release-2', 'synthetic-release-3'],
        'critical_safety_reference': {'evidence_id': 'synthetic-safety', 'digest': '3' * 64}}

    def envelope_file(checksum, name='delivery-envelope.json'):
        manifest = {'schema_version': evidence.SCHEMA, 'campaign_id': ident, 'workspace_id': 'workspaceA',
            'head_epoch': row['head_epoch'], 'dataset_digest': 'b' * 64,
            'kind': 'release_delivery', 'slot': 'synthetic-delivery',
            'payload': {'request': request, 'receipt_sha256': checksum}}
        envelope = {'algorithm': 'Ed25519', 'manifest': manifest,
            'signature': base64.b64encode(key.sign(gh.packed(manifest))).decode()}
        filename = w['root'] / name
        gh.write(filename, gh.packed(envelope))
        return filename, gh.sha(gh.packed(envelope))

    return {'env': env, 'id': ident, 'row': row, 'receipt': receipt, 'envelope_file': envelope_file}


def register(case, path, checksum):
    with db.transaction() as conn:
        return evidence.register_from_file(conn, case['id'], path, workspace_id='workspaceA',
            operator_id='operator', expected_sha256=checksum)


def test_authenticated_delivery_insert_is_replayable_without_intermediate_curriculum_closure(delivery_case):
    case = delivery_case
    path, checksum = case['envelope_file'](case['receipt']['receipt_sha256'])
    with db.transaction() as conn:
        before = core._receipts(conn, case['id'])
    result = register(case, path, checksum)
    assert result['kind'] == 'release_delivery'
    assert register(case, path, checksum) == result
    with db.transaction() as conn:
        records = conn.execute('SELECT * FROM model_lab_scientific_records WHERE campaign_id=%s', (case['id'],)).fetchall()
        assert len(records) == 1 and records[0]['kind'] == 'release_delivery'
        assert records[0]['content']['published'] is True
        assert records[0]['content']['all_remote_bytes_verified'] is True
        assert db.digest(records[0]['content']) == result['digest']
        assert core._receipts(conn, case['id']) == before
        assert conn.execute('SELECT count(*) n FROM jobs').fetchone()['n'] == 0
    assert 'release_delivery' not in evidence.SOURCES


def test_missing_original_transport_receipt_rolls_back_without_scientific_or_legacy_row(delivery_case):
    case = delivery_case
    path, checksum = case['envelope_file']('f' * 64)
    with pytest.raises(HTTPException) as denied:
        register(case, path, checksum)
    assert denied.value.status_code == 409
    with db.transaction() as conn:
        assert conn.execute('SELECT count(*) n FROM model_lab_scientific_records WHERE campaign_id=%s', (case['id'],)).fetchone()['n'] == 0
        assert {value['kind'] for value in core._receipts(conn, case['id'])} == {'dataset_import'}


def test_additive_migration_preserves_all_prior_kinds_and_legacy_delivery_is_still_rejected(owned):
    """Structural SQL contract only; none of these fixture rows is approval."""
    ident = create(owned).json()['id']
    previous = Path(__file__).with_name('migrations') / '057_campaign_review_targets.sql'
    old_check = previous.read_text().split('CHECK(kind IN (', 1)[1].split('));', 1)[0]
    old_kinds = re.findall(r"'([a-z_]+)'", old_check)
    assert len(old_kinds) > 30 and 'release_delivery' not in old_kinds
    with db.transaction() as conn:
        versions = {value['version'] for value in conn.execute('SELECT version FROM schema_migrations').fetchall()}
        assert '059_campaign_release_delivery.sql' in versions
        for index, kind in enumerate([*old_kinds, 'release_delivery']):
            content = {'synthetic_sql_kind_only': kind}
            conn.execute('INSERT INTO model_lab_scientific_records(id,campaign_id,workspace_id,head_epoch,kind,slot,authority_sha256,envelope_sha256,content,content_sha256,operator_id) VALUES(%s,%s,%s,1,%s,%s,%s,%s,%s,%s,%s)',
                ('synthetic-kind-' + str(index), ident, 'workspaceA', kind, 'synthetic-kind', 'a' * 64, 'b' * 64,
                 db.jsonb(content), db.digest(content), 'operator'))
    for kind in ['release_delivery', 'unknown_unreviewed_kind']:
        with pytest.raises(CheckViolation), db.transaction() as conn:
            conn.execute('INSERT INTO model_lab_curriculum_receipts(id,campaign_id,kind,slot,source,content,content_sha256) VALUES(%s,%s,%s,%s,%s,%s,%s)',
                ('synthetic-legacy-' + kind, ident, kind, 'transport', 'release_controller', db.jsonb({}), 'c' * 64))
    with pytest.raises(CheckViolation), db.transaction() as conn:
        conn.execute('INSERT INTO model_lab_scientific_records(id,campaign_id,workspace_id,head_epoch,kind,slot,authority_sha256,envelope_sha256,content,content_sha256,operator_id) VALUES(%s,%s,%s,1,%s,%s,%s,%s,%s,%s,%s)',
            ('synthetic-unknown-kind', ident, 'workspaceA', 'unknown_unreviewed_kind', 'synthetic-kind', 'a' * 64, 'b' * 64,
             db.jsonb({}), db.digest({}), 'operator'))
