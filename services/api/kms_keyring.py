"""Opt-in AWS KMS wrapped AES keyring; plaintext data keys exist in memory only.

Provider qualification, KMS/IAM policy and storage encryption are deployment
facts. The offline fake-client tests do not establish them.
"""
import argparse
import base64
import json
import os
from pathlib import Path
import re
import secrets
import stat

from .crypto import EncryptionError

MAX_BYTES = 320 * 1024
MAX_KEYS = 32
MAX_CIPHERTEXT = 6144
ID = re.compile(r'[A-Za-z0-9_-]{1,64}')
REGION = re.compile(r'[a-z]{2}(?:-[a-z]+)+-[1-9][0-9]?')
ARN = re.compile(r'arn:(aws|aws-us-gov|aws-cn):kms:([a-z0-9-]+):([0-9]{12}):key/([a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12})')
METHODS = {'iam-role', 'container-role', 'assume-role-with-web-identity'}
MESSAGE = 'Managed encryption keyring is unavailable or invalid'
IMDS = 'http://169.254.169.254/'
ECS_PATH = re.compile(r'/v2/credentials/[A-Za-z0-9_-]{1,128}')


def require(value):
    if not value: raise EncryptionError(MESSAGE)


def pins(region, key_arn, environment):
    match = ARN.fullmatch(key_arn) if type(key_arn) is str else None
    require(type(region) is str and REGION.fullmatch(region) and match and match[2] == region and
        type(environment) is str and re.fullmatch(r'[a-z][a-z0-9-]{0,31}', environment))
    require((match[1] == 'aws-cn') == region.startswith('cn-') and
        (match[1] == 'aws-us-gov') == region.startswith('us-gov-'))


def container_url(value):
    return type(value) is str and (value == 'http://169.254.170.23/v1/credentials' or
        value.startswith('http://169.254.170.2') and ECS_PATH.fullmatch(value[len('http://169.254.170.2'):]) is not None)


def credential_environment():
    """Validate endpoints before any provider can read a token or execute load."""
    require(not any(name == 'AWS_ENDPOINT_URL' or name.startswith('AWS_ENDPOINT_URL_') for name in os.environ))
    require('AWS_EC2_METADATA_SERVICE_ENDPOINT' not in os.environ)
    relative = os.environ.get('AWS_CONTAINER_CREDENTIALS_RELATIVE_URI')
    full = os.environ.get('AWS_CONTAINER_CREDENTIALS_FULL_URI')
    require(not (relative is not None and full is not None))
    if relative is not None: require(ECS_PATH.fullmatch(relative) is not None)
    if full is not None: require(container_url(full))
    # A snapshot limits container inputs. Do not change the process environment
    # shared by unrelated application/cloud clients.
    return {name: os.environ[name] for name in ('AWS_CONTAINER_CREDENTIALS_RELATIVE_URI',
        'AWS_CONTAINER_CREDENTIALS_FULL_URI', 'AWS_CONTAINER_AUTHORIZATION_TOKEN',
        'AWS_CONTAINER_AUTHORIZATION_TOKEN_FILE', 'AWS_EC2_METADATA_DISABLED') if name in os.environ}


def workload_resolver(session, environment):
    """Build the three permitted SDK providers, never load the default chain."""
    from botocore.credentials import (CredentialResolver, ContainerProvider,
        InstanceMetadataProvider, AssumeRoleWithWebIdentityProvider)
    from botocore.utils import InstanceMetadataFetcher, ContainerMetadataFetcher
    from botocore.httpsession import URLLib3Session

    class ContainerFetcher(ContainerMetadataFetcher):
        RETRY_ATTEMPTS = 1
        SLEEP_TIME = 0
        def _validate_allowed_url(self, full_url): require(container_url(full_url))

    instance = InstanceMetadataFetcher(timeout=2, num_attempts=1, base_url=IMDS, env=environment,
        config={'ec2_metadata_service_endpoint': IMDS, 'ec2_metadata_service_endpoint_mode': 'ipv4',
            'ec2_metadata_v1_disabled': True})
    # The installed SDK's IMDS constructor resolves ambient proxies. Replace
    # that unused session before a provider can load; assert its known shape.
    require(type(instance._session) is URLLib3Session and instance.get_base_url() == IMDS and
        instance._imds_v1_disabled is True and instance._num_attempts == 1 and instance._timeout == 2)
    instance._session.close()
    instance._session = URLLib3Session(verify=True, proxies={}, timeout=2)
    container = ContainerFetcher(session=URLLib3Session(verify=True, proxies={}, timeout=2))
    web = AssumeRoleWithWebIdentityProvider(load_config=lambda: session.full_config,
        client_creator=session.create_client, profile_name=session.get_config_variable('profile') or 'default', cache={})
    providers = [web, ContainerProvider(environ=environment, fetcher=container), InstanceMetadataProvider(instance)]
    require({provider.METHOD for provider in providers} == METHODS)
    session.register_component('credential_provider', CredentialResolver(providers))


def core_session(region):
    """Defaults apply to internal web-identity STS clients as well as KMS."""
    environment = credential_environment()
    from botocore.config import Config
    from botocore.session import Session
    session = Session()
    for name, value in {'region': region, 'ignore_configured_endpoint_urls': True, 'ca_bundle': True,
        'sts_regional_endpoints': 'regional', 'metadata_service_timeout': 2, 'metadata_service_num_attempts': 1,
        'ec2_metadata_service_endpoint': IMDS, 'ec2_metadata_service_endpoint_mode': 'ipv4',
        'ec2_metadata_v1_disabled': True}.items():
        session.set_config_variable(name, value)
    session.set_default_client_config(Config(region_name=region, connect_timeout=2, read_timeout=3,
        retries={'mode': 'standard', 'total_max_attempts': 2}, ignore_configured_endpoint_urls=True, proxies={}))
    workload_resolver(session, environment)
    return session


def client_for(region):
    """Configure safety before the SDK resolves workload credentials."""
    try:
        require(not any(name == 'AWS_ENDPOINT_URL' or name.startswith('AWS_ENDPOINT_URL_') for name in os.environ))
        import boto3
        core = core_session(region)
        session = boto3.session.Session(botocore_session=core)
        credentials = session.get_credentials()
        require(credentials is not None and credentials.method in METHODS)
        return session.client('kms', region_name=region, use_ssl=True, verify=True,
            config=core.get_default_client_config())
    except Exception: raise EncryptionError(MESSAGE) from None


def context(environment, key_id):
    return {'app': 'tulshe', 'environment': environment, 'key_id': key_id}


def private_path(path):
    path = Path(path)
    require(path.is_absolute() and path.resolve() == path)
    info = path.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid() and
        stat.S_IMODE(info.st_mode) == 0o600 and info.st_nlink == 1 and 0 < info.st_size <= MAX_BYTES)
    return path, info


def read_metadata(path, region, key_arn, environment):
    path, before = private_path(path)
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        with os.fdopen(descriptor, 'rb') as stream:
            current = os.fstat(stream.fileno())
            require((before.st_dev, before.st_ino, before.st_size) == (current.st_dev, current.st_ino, current.st_size))
            raw = stream.read(MAX_BYTES + 1); require(len(raw) <= MAX_BYTES)
        def pairs(rows):
            result = {}
            for name, value in rows: require(name not in result); result[name] = value
            return result
        value = json.loads(raw, object_pairs_hook=pairs,
            parse_constant=lambda _: (_ for _ in ()).throw(EncryptionError(MESSAGE)))
        require(type(value) is dict and set(value) == {'version', 'backend', 'region', 'key_arn', 'environment', 'active', 'keys'} and
            type(value['version']) is int and value['version'] == 1 and value['backend'] == 'aws-kms' and
            (value['region'], value['key_arn'], value['environment']) == (region, key_arn, environment) and
            type(value['keys']) is dict and 1 <= len(value['keys']) <= MAX_KEYS and value['active'] in value['keys'])
        for name, encoded in value['keys'].items():
            require(type(name) is str and ID.fullmatch(name) and type(encoded) is str and len(encoded) <= 8192)
            blob = base64.b64decode(encoded, validate=True)
            require(1 <= len(blob) <= MAX_CIPHERTEXT and base64.b64encode(blob).decode() == encoded)
        return value
    except Exception: raise EncryptionError(MESSAGE) from None


class KMSKeyring:
    def __init__(self, path, *, region, key_arn, environment, client=None):
        pins(region, key_arn, environment)
        self.path = Path(path); self.region = region; self.key_arn = key_arn; self.environment = environment
        self._client = client

    def provider(self):
        if self._client is None: self._client = client_for(self.region)
        return self._client

    def describe(self):
        metadata = self.provider().describe_key(KeyId=self.key_arn)['KeyMetadata']
        require(metadata.get('Arn') == self.key_arn and metadata.get('AWSAccountId') == ARN.fullmatch(self.key_arn)[3] and
            metadata.get('KeyManager') == 'CUSTOMER' and metadata.get('Enabled') is True and metadata.get('KeyState') == 'Enabled' and
            metadata.get('KeyUsage') == 'ENCRYPT_DECRYPT' and metadata.get('KeySpec') == 'SYMMETRIC_DEFAULT')

    def read(self):
        try:
            value = read_metadata(self.path, self.region, self.key_arn, self.environment)
            self.describe(); keys = {}
            for name, encoded in value['keys'].items():
                response = self.provider().decrypt(KeyId=self.key_arn, CiphertextBlob=base64.b64decode(encoded, validate=True),
                    EncryptionContext=context(self.environment, name), EncryptionAlgorithm='SYMMETRIC_DEFAULT')
                require(response.get('KeyId') == self.key_arn and response.get('EncryptionAlgorithm') == 'SYMMETRIC_DEFAULT' and
                    type(response.get('Plaintext')) is bytes and len(response['Plaintext']) == 32)
                keys[name] = response['Plaintext']
            return value['active'], keys
        except Exception: raise EncryptionError(MESSAGE) from None

    def status(self):
        active, keys = self.read()
        return {'active_key_id': active, 'retained_key_ids': sorted(keys), 'algorithm': 'AES-256-GCM-chunked-v1',
            'backend': 'aws-kms', 'workload_identity_required': True}


def configured():
    try:
        return KMSKeyring(os.environ['TULSHE_CRYPTO_KEYRING_FILE'], region=os.environ['TULSHE_KMS_REGION'],
            key_arn=os.environ['TULSHE_KMS_KEY_ARN'], environment=os.environ['TULSHE_KMS_ENVIRONMENT'])
    except Exception: raise EncryptionError(MESSAGE) from None


def provision(destination, *, region, key_arn, environment, previous=None, client=None):
    """Explicit KMS operation: create a NEW wrapped keyring, never replace one."""
    try:
        destination = Path(destination)
        require(destination.is_absolute() and destination.parent.resolve() == destination.parent and not destination.exists() and not destination.is_symlink())
        parent = destination.parent.stat()
        require(stat.S_ISDIR(parent.st_mode) and parent.st_uid == os.getuid() and stat.S_IMODE(parent.st_mode) == 0o700)
        ring = KMSKeyring(previous or destination, region=region, key_arn=key_arn, environment=environment, client=client)
        ring.describe()
        value = {'version': 1, 'backend': 'aws-kms', 'region': region, 'key_arn': key_arn,
            'environment': environment, 'keys': {}}
        if previous is not None:
            value = read_metadata(previous, region, key_arn, environment)
            ring.read()  # Authenticate every retained key before copying its wrapped material.
        require(len(value['keys']) < MAX_KEYS)
        name = 'key-' + secrets.token_hex(8)
        require(name not in value['keys'])
        response = ring.provider().generate_data_key(KeyId=key_arn, KeySpec='AES_256', EncryptionContext=context(environment, name))
        require(response.get('KeyId') == key_arn and type(response.get('Plaintext')) is bytes and len(response['Plaintext']) == 32 and
            type(response.get('CiphertextBlob')) is bytes and 1 <= len(response['CiphertextBlob']) <= MAX_CIPHERTEXT)
        value['active'] = name; value['keys'][name] = base64.b64encode(response['CiphertextBlob']).decode()
        response.pop('Plaintext', None)
        raw = json.dumps(value, sort_keys=True, separators=(',', ':')).encode() + b'\n'; require(len(raw) <= MAX_BYTES)
        descriptor = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        try:
            with os.fdopen(descriptor, 'wb') as stream: stream.write(raw); stream.flush(); os.fsync(stream.fileno())
            directory = os.open(destination.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            try: os.fsync(directory)
            finally: os.close(directory)
        except BaseException: destination.unlink(missing_ok=True); raise
        return {'backend': 'aws-kms', 'active_key_id': name, 'retained_key_ids': sorted(value['keys']),
            'plaintext_key_written': False, 'replaced_existing_file': False, 'managed_kms_qualified': False, 'production_eligible': False}
    except Exception: raise EncryptionError(MESSAGE) from None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('operation', choices=['provision', 'rotate']); parser.add_argument('--output', required=True)
    parser.add_argument('--previous'); parser.add_argument('--region', required=True); parser.add_argument('--key-arn', required=True)
    parser.add_argument('--environment', required=True); args = parser.parse_args(); os.umask(0o077)
    try:
        require((args.operation == 'rotate') == (args.previous is not None))
        result = provision(args.output, previous=args.previous, region=args.region, key_arn=args.key_arn, environment=args.environment)
    except Exception:
        print(json.dumps({'status': 'FAIL', 'code': 'kms_keyring_unavailable_or_invalid'})); return 1
    print(json.dumps({'status': 'PASS', **result}, sort_keys=True)); return 0


if __name__ == '__main__': raise SystemExit(main())
