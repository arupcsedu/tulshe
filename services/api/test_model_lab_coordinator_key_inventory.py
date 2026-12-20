"""Synthetic envelopes and temporary keys only; no deployment DB/KMS/key use."""
import pytest

from infra import key_lifecycle as lifecycle
from . import crypto
from .test_model_lab_phase_key_inventory import fixture, Connection

FIELDS = (
    ('model_lab_coordinator_collections', 'attestation'),
    ('model_lab_coordinator_intents', 'receipt'),
    ('model_lab_coordinator_worker_receipts', 'receipt'),
    ('model_lab_scanner_bootstrap_collections', 'attestation'),
    ('model_lab_scanner_bootstrap_intents', 'receipt'),
)


def test_fixed_fields_match_new_authenticated_envelopes():
    assert all((table, column, None) in lifecycle.ENCRYPTED_DB_FIELDS for table, column in FIELDS)
    assert len(lifecycle.ENCRYPTED_DB_FIELDS) == len(set(lifecycle.ENCRYPTED_DB_FIELDS))


def test_coordinator_and_bootstrap_keep_both_rotated_keys_referenced(fixture):
    root, filename, ring, database = fixture
    old = crypto.seal_json({'synthetic': 'profile'}, context='synthetic-coordinator', keyring=ring)
    ring.rotate()
    new = crypto.seal_json({'synthetic': 'receipt'}, context='synthetic-bootstrap', keyring=ring)
    conn = Connection({table: [None, old if index < 3 else new]
                       for index, (table, _) in enumerate(FIELDS)})
    database(conn)
    result = lifecycle.inventory(keyrings=[filename])
    assert result['key_reference_counts'] == {old['key_id']: 3, new['key_id']: 2}
    assert result['unknown_key_reference_ids'] == []
    assert result['invalid_encrypted_headers'] == 0
    for table, column in FIELDS:
        query = next(q for q in conn.statements if 'FROM "'+table+'"' in q)
        assert '"'+column+'"->>\'key_id\'' in query


@pytest.mark.parametrize('table,column', FIELDS)
def test_each_retained_new_envelope_blocks_retirement_before_mutation(fixture, monkeypatch, table, column):
    root, filename, ring, database = fixture
    sealed = crypto.seal_json({'synthetic': 'retained'}, context='synthetic-key-custody', keyring=ring)
    ring.rotate()
    before = filename.read_bytes()
    database(Connection({table: [sealed]}))
    monkeypatch.setattr(lifecycle.Keyring, 'retire', lambda *_a, **_k: pytest.fail('Referenced key mutation'))
    with pytest.raises(ValueError, match='Key remains referenced'):
        lifecycle.retire(filename, sealed['key_id'])
    assert filename.read_bytes() == before


@pytest.mark.parametrize('table,column', FIELDS)
def test_malformed_new_envelope_never_counts_as_no_key_dependency(fixture, monkeypatch, table, column):
    root, filename, ring, database = fixture
    old = ring.status()['active_key_id']; ring.rotate()
    before = filename.read_bytes()
    database(Connection({table: [{'ciphertext': 'synthetic-missing-key-id'}]}))
    assert lifecycle.inventory()['invalid_encrypted_headers'] == 1
    monkeypatch.setattr(lifecycle.Keyring, 'retire', lambda *_a, **_k: pytest.fail('Unknown custody mutation'))
    with pytest.raises(ValueError, match='Key remains referenced'):
        lifecycle.retire(filename, old)
    assert filename.read_bytes() == before


def test_missing_old_key_remains_visible_without_decrypting(fixture):
    root, filename, ring, database = fixture
    sealed = crypto.seal_json({'synthetic': True}, context='synthetic-missing-key', keyring=ring)
    unrelated = root/'unrelated-synthetic-keyring.json'; crypto.create_keyring(unrelated)
    database(Connection({table: [sealed] for table, _ in FIELDS}))
    result = lifecycle.inventory(keyrings=[unrelated])
    assert result['unknown_key_reference_ids'] == [sealed['key_id']]
    assert result['key_reference_counts'][sealed['key_id']] == 5


@pytest.mark.parametrize('table', ['model_lab_coordinator_intents', 'model_lab_scanner_bootstrap_intents'])
def test_active_original_writer_blocks_even_after_parent_and_jobs_terminal(fixture, monkeypatch, table):
    root, filename, ring, database = fixture
    old = ring.status()['active_key_id']; ring.rotate(); before = filename.read_bytes()
    conn = Connection({table: [None]}, active_parents={table: 1}); database(conn)
    monkeypatch.setattr(lifecycle.Keyring, 'retire', lambda *_a, **_k: pytest.fail('Active writer key mutation'))
    with pytest.raises(ValueError, match='Quiesce ModelLab parents'):
        lifecycle.retire(filename, old)
    assert filename.read_bytes() == before
    assert any('FROM "'+table+'" WHERE status=\'started\'' in query for query in conn.statements)


def test_pre_migration_absent_tables_keep_existing_inventory_behavior(fixture):
    root, filename, ring, database = fixture
    database(Connection())
    result = lifecycle.inventory(keyrings=[filename])
    assert result['key_reference_counts'] == {}
    assert result['unknown_key_reference_ids'] == []
    assert result['invalid_encrypted_headers'] == 0
