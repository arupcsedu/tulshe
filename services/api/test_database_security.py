"""CPU parser/certificate/session-contract tests; no database or TLS connection."""
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.x509.oid import NameOID
from psycopg.conninfo import conninfo_to_dict, make_conninfo

from . import database_security as security


@pytest.fixture
def ca(tmp_path):
    key = Ed25519PrivateKey.generate()
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'Synthetic CPU-only test CA')])
    now = datetime.now(timezone.utc)
    certificate = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
        .serial_number(x509.random_serial_number()).not_valid_before(now - timedelta(days=1))
        .not_valid_after(now + timedelta(days=1)).add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .sign(key, None))
    path = tmp_path / 'ca.pem'; path.write_bytes(certificate.public_bytes(serialization.Encoding.PEM)); path.chmod(0o644)
    return path


def dsn(ca, **changes):
    return make_conninfo(host='db.example.test', user='test-user', password='synthetic-password', dbname='isolated',
        sslmode='verify-full', sslrootcert=str(ca), **changes)


class Connection:
    def __init__(self, conninfo, row=None, error=False):
        self.parameters = conninfo_to_dict(conninfo); self.parameters.pop('password', None)
        self.info = SimpleNamespace(get_parameters=lambda: self.parameters.copy())
        self.row = {'ssl': True, 'version': 'TLSv1.3', 'cipher': 'TLS_AES_256_GCM_SHA384', 'bits': 256} if row is None else row
        self.queries = []; self.error = error; self.aborted = False; self.rollback_count = 0

    @contextmanager
    def transaction(self):
        try: yield
        except Exception:
            self.aborted = False; self.rollback_count += 1; raise

    def execute(self, statement):
        if self.aborted: raise RuntimeError('aborted transaction')
        self.queries.append(statement)
        if statement == security.QUERY and self.error:
            self.aborted = True; raise RuntimeError('PRIVATE_PROVIDER_DIAGNOSTIC')
        return SimpleNamespace(fetchone=lambda: self.row)


def test_actual_parser_public_ca_and_current_backend_tls_proof(ca):
    value = dsn(ca); conn = Connection(value); report = security.observe(conn, value)
    assert report['tls_verified'] and report['ca_file_valid'] and report['connection_parameters_match']
    assert report['version'] == 'TLSv1.3' and report['bits'] == 256
    assert conn.queries == [security.QUERY] and 'pid=pg_backend_pid()' in conn.queries[0]
    assert report['storage_encryption_verified'] is report['production_qualified'] is False
    serialized = json.dumps(report)
    for private in (str(ca), 'test-user', 'db.example.test', 'synthetic-password'): assert private not in serialized


@pytest.mark.parametrize('kind', ['uri-password', 'keyword-password', 'dbname'])
def test_verify_full_substring_in_nonpolicy_field_is_not_proof(ca, kind):
    if kind == 'uri-password':
        value = 'postgresql://user:sslmode=verify-full@db.example.test/isolated?sslmode=disable&sslrootcert=' + str(ca)
    elif kind == 'keyword-password':
        value = make_conninfo(host='db.example.test', password='sslmode=verify-full', sslmode='prefer', sslrootcert=str(ca))
    else:
        value = make_conninfo(host='db.example.test', dbname='sslmode=verify-full', sslmode='require', sslrootcert=str(ca))
    assert 'sslmode=verify-full' in value
    report = security.observe(Connection(value), value)
    assert report['tls_observed'] and not report['client_policy_verified'] and not report['tls_verified']


@pytest.mark.parametrize('row', [
    {'ssl': False, 'version': None, 'cipher': None, 'bits': None},
    {'ssl': True, 'version': 'TLSv1.1', 'cipher': 'AES256-SHA', 'bits': 256},
    {'ssl': True, 'version': 'TLSv1.2', 'cipher': 'AES128-SHA', 'bits': 64},
    {'ssl': True, 'version': 'TLSv1.3', 'cipher': None, 'bits': 256},
    {'ssl': True, 'version': 'TLSv1.3', 'cipher': 'TLS_AES_256_GCM_SHA384', 'bits': True},
    {'ssl': 'true', 'version': 'TLSv1.3', 'cipher': 'TLS_AES_256_GCM_SHA384', 'bits': 256},
])
def test_unencrypted_old_weak_or_malformed_active_session_is_unverified(ca, row):
    value = dsn(ca); report = security.observe(Connection(value, row), value)
    assert report['tls_verified'] is False


@pytest.mark.parametrize('version', ['TLSv1.2', 'TLSv1.3'])
def test_supported_negotiated_tls_versions(ca, version):
    value = dsn(ca); conn = Connection(value); conn.row['version'] = version
    assert security.observe(conn, value)['tls_verified'] is True


@pytest.mark.parametrize('kind', ['missing', 'symlink', 'url', 'system', 'text', 'writable', 'relative'])
def test_root_ca_must_be_existing_bounded_regular_pem_without_link_or_url(ca, tmp_path, kind):
    if kind == 'missing': path = tmp_path / 'missing.pem'
    elif kind == 'symlink':
        path = tmp_path / 'alias.pem'; path.symlink_to(ca)
    elif kind == 'url': path = 'https://example.invalid/ca.pem'
    elif kind == 'system': path = 'system'
    elif kind == 'text':
        path = tmp_path / 'text.pem'; path.write_text('CA is verified'); path.chmod(0o644)
    elif kind == 'writable': path = ca; path.chmod(0o666)
    else: path = Path('relative.pem')
    value = make_conninfo(host='db.example.test', sslmode='verify-full', sslrootcert=str(path))
    report = security.observe(Connection(value), value)
    assert report['tls_observed'] and not report['ca_file_valid'] and not report['tls_verified']


@pytest.mark.parametrize('field,value', [('sslmode', 'require'), ('sslrootcert', '/other/ca.pem')])
def test_active_libpq_policy_must_match_parsed_config(ca, field, value):
    value_dsn = dsn(ca); conn = Connection(value_dsn); conn.parameters[field] = value
    report = security.observe(conn, value_dsn)
    assert report['client_policy_verified'] and not report['connection_parameters_match'] and not report['tls_verified']


def test_optional_stats_failure_rolls_back_savepoint_and_never_exports_error(ca):
    value = dsn(ca); conn = Connection(value, error=True); report = security.observe(conn, value)
    assert not report['tls_observed'] and not report['tls_verified'] and conn.rollback_count == 1
    assert conn.execute('SELECT 1').fetchone() == conn.row
    assert 'PRIVATE_PROVIDER_DIAGNOSTIC' not in json.dumps(report)


def test_malformed_dsn_cannot_claim_policy_but_still_observes_current_session(ca):
    value = dsn(ca); conn = Connection(value)
    report = security.observe(conn, 'not valid conninfo')
    assert report['tls_observed'] and not report['client_policy_verified'] and not report['tls_verified']


def test_storage_env_attestation_string_never_becomes_verification(ca, monkeypatch):
    monkeypatch.setenv('TULSHE_DATABASE_ENCRYPTION_AT_REST', 'verified')
    value = dsn(ca); report = security.observe(Connection(value), value)
    assert report['tls_verified'] and not report['storage_encryption_verified']


@pytest.mark.parametrize('profile,backend', [('cpu-dev', 'local'), ('staging', 'local'), ('staging', 'aws-kms')])
def test_readiness_gates_production_without_changing_development(ca, monkeypatch, profile, backend):
    from . import operations, config, crypto, safety
    from services.asset_processing import client as media
    value = dsn(ca); conn = Connection(value)

    @contextmanager
    def transaction(): yield conn

    monkeypatch.setattr(operations, 'transaction', transaction)
    monkeypatch.setattr(operations, 'database_metrics', lambda _: {'wallet_projection_drift': 0})
    monkeypatch.setattr(config, 'DATABASE_URL', value); monkeypatch.setattr(config, 'PROFILE', profile)
    monkeypatch.setattr(crypto, 'enabled', lambda: True)
    monkeypatch.setattr(crypto, 'configured', lambda: SimpleNamespace(status=lambda: {'backend': backend}))
    monkeypatch.setattr(safety, 'readiness', lambda: {'ready': True, 'mode': 'required'})
    monkeypatch.setattr(media, 'readiness', lambda: {'ready': True})
    monkeypatch.setenv('TULSHE_SAFETY_URL', 'http://private-scanner.invalid')
    monkeypatch.setenv('TULSHE_DATABASE_ENCRYPTION_AT_REST', 'verified')
    monkeypatch.delenv('TULSHE_WRITER_FENCE_REQUIRED', raising=False)
    report = operations.readiness()
    assert report['checks']['database_security']['tls_verified'] and report['production_qualified'] is False
    if profile == 'cpu-dev':
        assert report['ready'] and report['problems'] == []
    else:
        assert not report['ready'] and 'database_storage_encryption_unverified' in report['problems']
        assert ('managed_keyring_required' in report['problems']) == (backend != 'aws-kms')
        assert 'database_tls_required' not in report['problems']


def test_development_readiness_ignores_unavailable_optional_tls_probe(ca, monkeypatch):
    from . import operations, config, crypto, safety
    from services.asset_processing import client as media
    value = dsn(ca); conn = Connection(value, error=True)

    @contextmanager
    def transaction(): yield conn

    monkeypatch.setattr(operations, 'transaction', transaction)
    monkeypatch.setattr(operations, 'database_metrics', lambda _: {'wallet_projection_drift': 0})
    monkeypatch.setattr(config, 'DATABASE_URL', value); monkeypatch.setattr(config, 'PROFILE', 'cpu-dev')
    monkeypatch.setattr(crypto, 'enabled', lambda: False)
    monkeypatch.setattr(safety, 'readiness', lambda: {'ready': True, 'mode': 'development'})
    monkeypatch.setattr(media, 'readiness', lambda: {'ready': True})
    monkeypatch.delenv('TULSHE_WRITER_FENCE_REQUIRED', raising=False)
    report = operations.readiness()
    assert report['ready'] and not report['checks']['database_security']['tls_verified']
    assert report['checks']['database'] == 'ready' and conn.rollback_count == 1

