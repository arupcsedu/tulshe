"""Synthetic key-custody controls: no live DB, keyring, Docker or KMS calls."""
from contextlib import contextmanager
import re

import pytest

from infra import key_lifecycle as lifecycle
from . import crypto


class Query:
    def __init__(self, rows): self.rows = rows
    def fetchone(self): return self.rows[0] if self.rows else None
    def fetchall(self): return self.rows


class Connection:
    def __init__(self, envelopes=None, *, active_parents=None):
        self.envelopes = envelopes or {}
        self.active_parents = active_parents or {}
        self.statements = []

    def execute(self, query, args=None):
        text = query if isinstance(query, str) else query.as_string()
        self.statements.append(text)
        if text == 'SELECT to_regclass(%s) name':
            table = args[0]
            return Query([{'name': table if table in self.envelopes or table in self.active_parents else None}])
        if text.startswith('SELECT count(*) n FROM jobs') or text.startswith('SELECT count(*) n FROM assets'):
            return Query([{'n': 0}])
        match = re.search(r'FROM "([a-z_]+)"', text)
        if match and match[1] in self.active_parents and text.startswith('SELECT count(*) n'):
            return Query([{'n': self.active_parents[match[1]]}])
        assert match and match[1] in self.envelopes, text
        records = self.envelopes[match[1]]
        groups = {}
        for envelope in records:
            key = envelope.get('key_id') if isinstance(envelope, dict) else None
            group = groups.setdefault(key, {'key_id': key, 'n': 0, 'invalid': 0})
            group['n'] += 1
            group['invalid'] += int(envelope is not None and (not isinstance(key, str) or not key))
        return Query(list(groups.values()))


@pytest.fixture
def fixture(tmp_path, monkeypatch):
    # These two disposable local files are the only keys used by these tests.
    filename = tmp_path/'synthetic-keys.json';crypto.create_keyring(filename)
    ring = crypto.Keyring(filename)
    monkeypatch.setattr(lifecycle.config, 'DATA_ROOT', tmp_path/'no-deployment-data')
    def database(conn):
        @contextmanager
        def transaction(): yield conn
        monkeypatch.setattr(lifecycle, 'transaction', transaction)
    return tmp_path, filename, ring, database


def test_three_phase_envelopes_keep_both_rotated_keys_referenced(fixture):
    root, filename, ring, database = fixture
    attestation = crypto.seal_json({'scope': 'synthetic'}, context='profile:synthetic', keyring=ring)
    parent = crypto.seal_json({'value': 1}, context='phase:synthetic', keyring=ring)
    ring.rotate()
    worker = crypto.seal_json({'value': 2}, context='worker:synthetic', keyring=ring)
    conn = Connection({'model_lab_phase_collections': [attestation],
        'model_lab_phase_intents': [None, parent], 'model_lab_phase_worker_receipts': [None, worker]})
    database(conn)
    actual = lifecycle.inventory(keyrings=[filename])
    assert actual['key_reference_counts'] == {attestation['key_id']: 2, worker['key_id']: 1}
    assert actual['unknown_key_reference_ids'] == [] and actual['invalid_encrypted_headers'] == 0
    assert all(any('FROM "'+table+'"' in query for query in conn.statements)
        for table in ['model_lab_phase_collections','model_lab_phase_intents','model_lab_phase_worker_receipts'])


def test_missing_retained_phase_key_is_reported_without_decrypting(fixture):
    root, filename, ring, database = fixture
    sealed = crypto.seal_json({'scope': 'synthetic'}, context='profile:synthetic', keyring=ring)
    other = root/'unrelated-test-keys.json';crypto.create_keyring(other)
    database(Connection({'model_lab_phase_collections': [sealed]}))
    actual = lifecycle.inventory(keyrings=[other])
    assert actual['unknown_key_reference_ids'] == [sealed['key_id']]
    assert actual['key_reference_counts'][sealed['key_id']] == 1


@pytest.mark.parametrize('table', ['model_lab_phase_collections', 'model_lab_phase_intents', 'model_lab_phase_worker_receipts'])
def test_retirement_blocked_before_key_mutation_for_each_phase_field(fixture, monkeypatch, table):
    root, filename, ring, database = fixture
    sealed = crypto.seal_json({'receipt': 'synthetic'}, context='retire:synthetic', keyring=ring)
    ring.rotate();before = filename.read_bytes()
    database(Connection({table: [sealed]}))
    monkeypatch.setattr(lifecycle.Keyring, 'retire', lambda *_a, **_k: pytest.fail('A referenced key must never reach key mutation'))
    with pytest.raises(ValueError, match='Key remains referenced'):
        lifecycle.retire(filename, sealed['key_id'])
    assert filename.read_bytes() == before


def test_prior_model_lab_reviews_and_scoped_evidence_are_key_dependencies(fixture):
    root, filename, ring, database = fixture
    sealed = crypto.seal_json({'review': 'synthetic'}, context='retained:synthetic', keyring=ring)
    tables = ['model_lab_reviews','model_lab_source_reviews','model_lab_campaign_assessments','model_lab_campaign_safety_scans']
    conn = Connection({table: [sealed] for table in tables});database(conn)
    actual = lifecycle.inventory(keyrings=[filename])
    assert actual['key_reference_counts'] == {sealed['key_id']: 4}
    assessment_query = next(query for query in conn.statements if 'FROM "model_lab_campaign_assessments"' in query)
    assert '"content"->\'attestation_ciphertext\'->>\'key_id\'' in assessment_query
    assert actual['invalid_encrypted_headers'] == 0


def test_malformed_nonnull_phase_envelope_blocks_retirement(fixture, monkeypatch):
    root, filename, ring, database = fixture
    old = ring.status()['active_key_id'];ring.rotate();before = filename.read_bytes()
    database(Connection({'model_lab_phase_collections': [{'ciphertext': 'missing-key-id'}]}))
    assert lifecycle.inventory()['invalid_encrypted_headers'] == 1
    monkeypatch.setattr(lifecycle.Keyring, 'retire', lambda *_a, **_k: pytest.fail('Unknown encrypted custody must block retirement'))
    with pytest.raises(ValueError, match='Key remains referenced'):lifecycle.retire(filename, old)
    assert filename.read_bytes() == before


@pytest.mark.parametrize('table', ['model_lab_experiments','model_lab_campaign_runs'])
def test_running_parent_before_first_job_is_not_quiescent_for_retirement(fixture, monkeypatch, table):
    root, filename, ring, database = fixture
    old = ring.status()['active_key_id'];ring.rotate();before = filename.read_bytes()
    database(Connection(active_parents={table: 1}))
    monkeypatch.setattr(lifecycle.Keyring, 'retire', lambda *_a, **_k: pytest.fail('An active encrypted writer must block retirement'))
    with pytest.raises(ValueError, match='Quiesce ModelLab parents'):lifecycle.retire(filename, old)
    assert filename.read_bytes() == before


def test_absent_pre_migration_phase_tables_do_not_break_inventory(fixture):
    root, filename, ring, database = fixture
    database(Connection())
    actual = lifecycle.inventory(keyrings=[filename])
    assert actual['key_reference_counts'] == {} and actual['unknown_key_reference_ids'] == []
    assert actual['invalid_encrypted_headers'] == 0
