"""Observe the current PostgreSQL session, without opening another connection.

Production TLS needs a parsed explicit verify-full policy, a mounted CA file,
matching active libpq parameters, and pg_stat_ssl proof for this backend only.
An environment string is never database storage-encryption evidence. The opt-in
AWS RDS verifier binds actual RDS/KMS metadata to this verified TLS endpoint.
Development/local recovery observations do not qualify managed storage.

References: https://www.postgresql.org/docs/current/libpq-ssl.html
https://www.postgresql.org/docs/current/monitoring-stats.html#MONITORING-PG-STAT-SSL-VIEW
https://www.psycopg.org/psycopg3/docs/api/conninfo.html
"""
from datetime import datetime, timezone
import os
from pathlib import Path
import re
import stat

from cryptography import x509
from psycopg.conninfo import conninfo_to_dict
from . import database_storage

MAX_CA_BYTES = 1024 * 1024
TLS_VERSIONS = {'TLSv1.2', 'TLSv1.3'}
QUERY = 'SELECT ssl,version,cipher,bits FROM pg_stat_ssl WHERE pid=pg_backend_pid()'


def unavailable():
    return {'client_policy_verified': False, 'ca_file_valid': False, 'connection_parameters_match': False,
        'tls_observed': False, 'ssl': None, 'version': None, 'cipher': None, 'bits': None,
        'tls_verified': False, **database_storage.unavailable()}


def ca_file(value):
    """A public CA file is permitted; writable/link/URL/system shortcuts are not."""
    try:
        if type(value) is not str: return False
        path = Path(value)
        if not path.is_absolute() or path.resolve(strict=True) != path: return False
        before = path.lstat()
        if not stat.S_ISREG(before.st_mode) or before.st_mode & 0o022 or not 0 < before.st_size <= MAX_CA_BYTES: return False
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(descriptor, 'rb') as stream:
            current = os.fstat(stream.fileno())
            if not stat.S_ISREG(current.st_mode) or current.st_mode & 0o022 or \
                (before.st_dev, before.st_ino, before.st_size) != (current.st_dev, current.st_ino, current.st_size): return False
            data = stream.read(MAX_CA_BYTES + 1)
        if len(data) > MAX_CA_BYTES: return False
        certificates = x509.load_pem_x509_certificates(data); now = datetime.now(timezone.utc)
        for certificate in certificates:
            try: authority = certificate.extensions.get_extension_for_class(x509.BasicConstraints).value.ca
            except x509.ExtensionNotFound: authority = False
            if authority and certificate.not_valid_before_utc <= now <= certificate.not_valid_after_utc: return True
        return False
    except Exception: return False


def observe(conn, dsn):
    """Return sanitized facts; optional probe failure rolls back its savepoint."""
    result = unavailable()
    try:
        parsed = conninfo_to_dict(dsn)
        result['ca_file_valid'] = ca_file(parsed.get('sslrootcert'))
        result['client_policy_verified'] = parsed.get('sslmode') == 'verify-full' and result['ca_file_valid']
        active = conn.info.get_parameters()
        result['connection_parameters_match'] = result['client_policy_verified'] and \
            all(active.get(key) == parsed.get(key) for key in ('sslmode', 'sslrootcert'))
    except Exception: pass
    try:
        # readiness already owns a transaction. A nested transaction is a
        # savepoint, so a denied/unavailable stats view cannot abort dev health.
        with conn.transaction(): row = conn.execute(QUERY).fetchone()
        if type(row) is not dict or set(row) != {'ssl', 'version', 'cipher', 'bits'} or type(row['ssl']) is not bool: raise ValueError('Invalid current-session TLS observation')
        result['tls_observed'] = True; result['ssl'] = row['ssl']
        result['version'] = row['version'] if row['version'] in TLS_VERSIONS else 'unsupported' if row['version'] is not None else None
        result['cipher'] = row['cipher'] if type(row['cipher']) is str and re.fullmatch(r'[A-Za-z0-9_:-]{1,128}', row['cipher']) else None
        result['bits'] = row['bits'] if type(row['bits']) is int and 0 <= row['bits'] <= 4096 else None
        result['tls_verified'] = result['connection_parameters_match'] and row['ssl'] and row['version'] in TLS_VERSIONS and \
            result['cipher'] is not None and result['bits'] is not None and result['bits'] >= 128
    except Exception: pass
    result.update(database_storage.observe(conn, dsn, result))
    return result
