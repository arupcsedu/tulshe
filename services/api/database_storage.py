"""Optional AWS RDS storage proof bound to this already verified TLS session.

No SDK is imported or called for an absent backend, invalid pins or an unverified
session. Synthetic injected clients exercise contracts; they do not qualify a
real AWS deployment. No provider response, ARN, hostname or DSN is made public.
"""
import argparse
import hashlib
import json
import os
import re

from psycopg.conninfo import conninfo_to_dict

REGION = r'[a-z]{2}(?:-[a-z]+)+-[1-9][0-9]?'
RDS_ARN = re.compile(r'arn:(aws|aws-us-gov|aws-cn):rds:(' + REGION + r'):([0-9]{12}):db:([a-z][a-z0-9]*(?:-[a-z0-9]+)*)')
KEY_ID = r'(?:[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}|mrk-[a-f0-9]{32})'
KMS_ARN = re.compile(r'arn:(aws|aws-us-gov|aws-cn):kms:(' + REGION + r'):([0-9]{12}):key/(' + KEY_ID + ')')
ENV_KEYS = ('TULSHE_DATABASE_STORAGE_BACKEND', 'TULSHE_DATABASE_RDS_ARN', 'TULSHE_DATABASE_KMS_KEY_ARN')
SCOPE = 'aws_rds_postgresql_storage_bound_to_current_verify_full_tls_session'


class StorageError(ValueError):
    pass


def require(value, code='invalid'):
    if not value: raise StorageError(code)


def unavailable(status='unconfigured', backend='unconfigured'):
    return {'storage_encryption_verified': False, 'storage_encryption_scope': 'not_verified',
        'storage_backend': backend, 'storage_verification_status': status, 'storage_profile_sha256': None,
        'storage_session_bound': False, 'storage_provider_proof_observed': False, 'production_qualified': False}


def profile(environment):
    rds = environment.get(ENV_KEYS[1]); key = environment.get(ENV_KEYS[2])
    match = RDS_ARN.fullmatch(rds) if type(rds) is str else None
    kms = KMS_ARN.fullmatch(key) if type(key) is str else None
    require(match and kms and tuple(match[index] for index in (1, 2, 3)) == tuple(kms[index] for index in (1, 2, 3)) and len(match[4]) <= 63, 'configuration_invalid')
    partition, region, account, name = match.groups()
    require((partition == 'aws-cn') == region.startswith('cn-') and
            (partition == 'aws-us-gov') == region.startswith('us-gov-'), 'configuration_invalid')
    result = {'rds_arn': rds, 'kms_key_arn': key, 'partition': partition, 'region': region, 'account': account, 'name': name}
    result['digest'] = hashlib.sha256(json.dumps(result, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    return result


def endpoint(host, pinned):
    suffix = 'rds.amazonaws.com.cn' if pinned['partition'] == 'aws-cn' else 'rds.amazonaws.com'
    require(type(host) is str and len(host) <= 253 and re.fullmatch(re.escape(pinned['name']) +
        r'\.[a-z0-9][a-z0-9-]{0,62}\.' + re.escape(pinned['region'] + '.' + suffix), host), 'session_binding_invalid')
    return host


def session_binding(conn, dsn, tls, pinned):
    require(type(tls) is dict and all(tls.get(key) is True for key in
        ('client_policy_verified', 'ca_file_valid', 'connection_parameters_match', 'tls_observed', 'tls_verified', 'ssl')),
        'tls_session_unverified')
    require(tls.get('version') in {'TLSv1.2', 'TLSv1.3'} and type(tls.get('bits')) is int and tls['bits'] >= 128, 'tls_session_unverified')
    parsed = conninfo_to_dict(dsn); active = conn.info.get_parameters()
    host = endpoint(parsed.get('host'), pinned); port = parsed.get('port')
    require(type(port) is str and re.fullmatch('[1-9][0-9]{0,4}', port) and 1 <= int(port) <= 65535, 'session_binding_invalid')
    require(not parsed.get('hostaddr') and not active.get('hostaddr') and parsed.get('sslmode') == 'verify-full' and
            type(parsed.get('sslrootcert')) is str and all(active.get(key) == parsed.get(key) for key in
            ('host', 'port', 'sslmode', 'sslrootcert')), 'session_binding_invalid')
    pid = conn.info.backend_pid
    require(type(pid) is int and pid > 0, 'session_binding_invalid')
    return {'host': host, 'port': int(port), 'backend_pid': pid, 'sslrootcert': parsed['sslrootcert']}


def clients_for(region):
    """Share hardened pre-credential SDK defaults with the managed keyring."""
    try:
        require(not any(name == 'AWS_ENDPOINT_URL' or name.startswith('AWS_ENDPOINT_URL_') for name in os.environ))
        from . import kms_keyring
        import boto3
        core = kms_keyring.core_session(region)
        session = boto3.session.Session(botocore_session=core)
        credentials = session.get_credentials()
        require(credentials is not None and credentials.method in kms_keyring.METHODS)
        return {service: session.client(service, region_name=region, use_ssl=True, verify=True,
            config=core.get_default_client_config()) for service in ('rds', 'kms')}
    except Exception: raise StorageError('provider_unavailable_or_invalid') from None


def provider_proof(clients, pinned, bound):
    require(type(clients) is dict and set(clients) == {'rds', 'kms'}, 'provider_unavailable_or_invalid')
    response = clients['rds'].describe_db_instances(DBInstanceIdentifier=pinned['rds_arn'], MaxRecords=20)
    require(type(response) is dict and not response.get('Marker') and type(response.get('DBInstances')) is list and
            len(response['DBInstances']) == 1, 'provider_unavailable_or_invalid')
    instance = response['DBInstances'][0]
    require(type(instance) is dict and instance.get('DBInstanceArn') == pinned['rds_arn'] and
            instance.get('DBInstanceIdentifier') == pinned['name'] and instance.get('DBInstanceStatus') == 'available' and
            instance.get('Engine') == 'postgres' and instance.get('StorageEncrypted') is True and
            instance.get('KmsKeyId') == pinned['kms_key_arn'], 'provider_unavailable_or_invalid')
    address = instance.get('Endpoint')
    require(type(address) is dict and endpoint(address.get('Address'), pinned) == bound['host'] and
            type(address.get('Port')) is int and address['Port'] == bound['port'], 'provider_unavailable_or_invalid')
    key = clients['kms'].describe_key(KeyId=pinned['kms_key_arn']).get('KeyMetadata')
    require(type(key) is dict and key.get('Arn') == pinned['kms_key_arn'] and key.get('AWSAccountId') == pinned['account'] and
            key.get('KeyManager') == 'CUSTOMER' and key.get('Enabled') is True and key.get('KeyState') == 'Enabled' and
            key.get('KeyUsage') == 'ENCRYPT_DECRYPT' and key.get('KeySpec') == 'SYMMETRIC_DEFAULT', 'provider_unavailable_or_invalid')


def observe(conn, dsn, tls, *, environment=None, _clients=None):
    env = os.environ if environment is None else environment
    backend = env.get(ENV_KEYS[0])
    if not backend: return unavailable()
    if backend != 'aws-rds': return unavailable('backend_unsupported', 'unsupported')
    result = unavailable('configuration_invalid', 'aws-rds')
    try:
        initial = tuple(env.get(key) for key in ENV_KEYS)
        pinned = profile(env); result['storage_profile_sha256'] = pinned['digest']
        bound = session_binding(conn, dsn, tls, pinned)
        result['storage_session_bound'] = True
        provider_proof(clients_for(pinned['region']) if _clients is None else _clients, pinned, bound)
        require(tuple(env.get(key) for key in ENV_KEYS) == initial and session_binding(conn, dsn, tls, pinned) == bound,
            'session_or_configuration_changed')
        result.update(storage_encryption_verified=True, storage_encryption_scope=SCOPE,
            storage_verification_status='verified', storage_provider_proof_observed=True)
    except StorageError as error:
        result['storage_verification_status'] = error.args[0] if error.args[0] in {
            'configuration_invalid', 'tls_session_unverified', 'session_binding_invalid', 'session_or_configuration_changed'} else 'provider_unavailable_or_invalid'
    except Exception: result['storage_verification_status'] = 'provider_unavailable_or_invalid'
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--probe', action='store_true', help='Explicitly observe the configured current database session and opt-in AWS RDS/KMS metadata')
    args = parser.parse_args()
    if not args.probe: print(json.dumps(unavailable('not_probed'), sort_keys=True)); return 0
    if os.getenv(ENV_KEYS[0]) != 'aws-rds': print(json.dumps(unavailable(), sort_keys=True)); return 2
    try:
        profile(os.environ)  # Reject missing pins before opening a connection.
        from . import config, database_security
        from .db import transaction
        with transaction() as conn: result = database_security.observe(conn, config.DATABASE_URL)
        print(json.dumps(result, sort_keys=True)); return 0 if result['storage_encryption_verified'] else 2
    except Exception:
        print(json.dumps(unavailable('provider_unavailable_or_invalid', 'aws-rds'), sort_keys=True)); return 2


if __name__ == '__main__': raise SystemExit(main())
