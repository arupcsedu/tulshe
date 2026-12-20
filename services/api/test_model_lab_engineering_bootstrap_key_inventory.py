"""Temporary synthetic keys and inert SQL only; no deployment key or DB use."""
import re

import pytest

from infra import key_lifecycle as lifecycle
from . import crypto
from .test_model_lab_phase_key_inventory import fixture, Query

FIELDS = (
    ('model_lab_comparison_bootstraps', 'attestation'),
    ('model_lab_comparison_bootstraps', 'receipt'),
    ('model_lab_comparison_bootstrap_phases', 'receipt'),
    ('model_lab_critical_bootstrap_collections', 'attestation'),
    ('model_lab_critical_bootstrap_collections', 'receipt'),
    ('model_lab_critical_bootstrap_scan_intents', 'receipt'),
    ('model_lab_critical_bootstrap_scans', 'protected_evidence'),
    ('model_lab_metric_executions', 'receipt'),
    ('model_lab_qualification_collections', 'attestation'),
    ('model_lab_qualification_collections', 'receipt'),
    ('model_lab_qualification_pairs', 'receipt'),
)
WRITERS = {
    'model_lab_comparison_bootstraps': "status IN ('queued','running')",
    'model_lab_comparison_bootstrap_phases': "status='started'",
    'model_lab_critical_bootstrap_collections': "status IN ('pending','claimed','scanning','input_allowed','preparing','running')",
    'model_lab_critical_bootstrap_scan_intents': "status='started'",
    'model_lab_metric_executions': "status='started'",
    'model_lab_qualification_collections': "status IN ('queued','running')",
    'model_lab_qualification_pairs': "status IN ('started','queued')",
}


class Columns:
    """Distinguish two envelopes in one table instead of counting one twice."""
    def __init__(self, fields=None, *, active=None):
        self.fields = fields or {}; self.active = active or {}; self.queries = []

    def execute(self, query, args=None):
        text = query if type(query) is str else query.as_string(); self.queries.append(text)
        tables = {t for t, _ in self.fields} | set(self.active)
        if text == 'SELECT to_regclass(%s) name':
            return Query([{'name': args[0] if args[0] in tables else None}])
        if text.startswith(('SELECT count(*) n FROM jobs', 'SELECT count(*) n FROM assets')):
            return Query([{'n': 0}])
        table = re.search(r'FROM "([a-z_]+)"', text)
        assert table and table[1] in tables, text
        if text.startswith('SELECT count(*) n'):
            return Query([{'n': self.active.get(table[1], 0)}])
        column = re.match(r'SELECT "([a-z_]+)"', text); assert column, text
        groups = {}
        for record in self.fields.get((table[1], column[1]), []):
            key = record.get('key_id') if type(record) is dict else None
            group = groups.setdefault(key, {'key_id': key, 'n': 0, 'invalid': 0})
            group['n'] += 1
            group['invalid'] += int(record is not None and (type(key) is not str or not key))
        return Query(list(groups.values()))


def test_all_declared_encrypted_columns_have_fixed_unique_inventory_paths():
    assert all((table, column, None) in lifecycle.ENCRYPTED_DB_FIELDS for table, column in FIELDS)
    assert len(lifecycle.ENCRYPTED_DB_FIELDS) == len(set(lifecycle.ENCRYPTED_DB_FIELDS))


def test_separate_columns_keep_both_keys_visible_without_decryption(fixture):
    root, filename, ring, database = fixture
    old = crypto.seal_json({'synthetic': 'original-grant'}, context='bootstrap-test', keyring=ring)
    ring.rotate()
    new = crypto.seal_json({'synthetic': 'terminal-proof'}, context='bootstrap-test', keyring=ring)
    connection = Columns({field: [None, old if i < 3 else new] for i, field in enumerate(FIELDS)})
    database(connection)
    report = lifecycle.inventory(keyrings=[filename])
    assert report['key_reference_counts'] == {old['key_id']: 3, new['key_id']: 8}
    assert report['invalid_encrypted_headers'] == 0 and report['unknown_key_reference_ids'] == []
    for table, column in FIELDS:
        assert any('SELECT "'+column+'"' in q and 'FROM "'+table+'"' in q for q in connection.queries)


@pytest.mark.parametrize('field', FIELDS)
def test_each_retained_envelope_blocks_its_original_key_retirement(fixture, monkeypatch, field):
    root, filename, ring, database = fixture
    old = crypto.seal_json({'synthetic': 'retained'}, context='bootstrap-test', keyring=ring)
    ring.rotate(); before = filename.read_bytes()
    database(Columns({field: [old]}))
    monkeypatch.setattr(lifecycle.Keyring, 'retire', lambda *_: pytest.fail('Referenced key mutation'))
    with pytest.raises(ValueError, match='Key remains referenced'):
        lifecycle.retire(filename, old['key_id'])
    assert filename.read_bytes() == before


@pytest.mark.parametrize('field', FIELDS)
def test_nonnull_unknown_envelope_cannot_be_mistaken_for_an_empty_key_reference(fixture, monkeypatch, field):
    root, filename, ring, database = fixture
    old = ring.status()['active_key_id']; ring.rotate(); before = filename.read_bytes()
    database(Columns({field: [{'ciphertext': 'synthetic-missing-key-header'}]}))
    assert lifecycle.inventory()['invalid_encrypted_headers'] == 1
    monkeypatch.setattr(lifecycle.Keyring, 'retire', lambda *_: pytest.fail('Unknown key custody mutation'))
    with pytest.raises(ValueError, match='Key remains referenced'):
        lifecycle.retire(filename, old)
    assert filename.read_bytes() == before


@pytest.mark.parametrize('table', list(WRITERS))
def test_active_grant_or_original_scan_blocks_even_with_no_old_persisted_envelope(fixture, monkeypatch, table):
    root, filename, ring, database = fixture
    old = ring.status()['active_key_id']; ring.rotate()
    new = crypto.seal_json({'synthetic': 'current-key-only'}, context='bootstrap-test', keyring=ring)
    connection = Columns({field: [new] if field[1] == 'attestation' else [None]
        for field in FIELDS if field[0] == table}, active={table: 1})
    database(connection); before = filename.read_bytes()
    assert lifecycle.inventory()['key_reference_counts'].get(old, 0) == 0
    monkeypatch.setattr(lifecycle.Keyring, 'retire', lambda *_: pytest.fail('Active original writer mutation'))
    with pytest.raises(ValueError, match='Quiesce ModelLab parents'):
        lifecycle.retire(filename, old)
    assert filename.read_bytes() == before
    assert any('FROM "'+table+'" WHERE '+WRITERS[table] in q for q in connection.queries)


def test_pre_migration_absent_tables_preserve_existing_inventory(fixture):
    root, filename, ring, database = fixture; database(Columns())
    report = lifecycle.inventory(keyrings=[filename])
    assert report['key_reference_counts'] == {} and report['invalid_encrypted_headers'] == 0
