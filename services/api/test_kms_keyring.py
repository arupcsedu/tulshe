"""Injected fake SDK only; no AWS credentials, network or KMS qualification."""
import base64
import json
import os
import sys
from types import SimpleNamespace

import pytest

from . import crypto, kms_keyring as kms

REGION = 'us-east-1'
ARN = 'arn:aws:kms:us-east-1:123456789012:key/12345678-1234-1234-1234-123456789abc'
PINS = {'region': REGION, 'key_arn': ARN, 'environment': 'isolated-test'}


class FakeKMS:
    def __init__(self):
        self.values = {}; self.calls = []; self.failure = None; self.response = None
        self.metadata = {'Arn': ARN, 'AWSAccountId': '123456789012', 'KeyManager': 'CUSTOMER',
            'KeyState': 'Enabled', 'Enabled': True, 'KeyUsage': 'ENCRYPT_DECRYPT', 'KeySpec': 'SYMMETRIC_DEFAULT'}

    def describe_key(self, **kwargs):
        self.calls.append(('describe', kwargs))
        if self.failure: raise RuntimeError(self.failure)
        return {'KeyMetadata': self.metadata.copy()}

    def generate_data_key(self, **kwargs):
        self.calls.append(('generate', kwargs)); blob = b'fake-wrapped-' + bytes([len(self.values) + 1])
        clear = bytes([len(self.values) + 64]) * 32
        self.values[blob] = (kwargs['EncryptionContext'].copy(), clear)
        return {'KeyId': ARN, 'CiphertextBlob': blob, 'Plaintext': clear}

    def decrypt(self, **kwargs):
        self.calls.append(('decrypt', kwargs))
        expected, clear = self.values[kwargs['CiphertextBlob']]
        if kwargs['EncryptionContext'] != expected: raise RuntimeError('secret provider detail')
        return self.response or {'KeyId': ARN, 'EncryptionAlgorithm': 'SYMMETRIC_DEFAULT', 'Plaintext': clear}


@pytest.fixture
def world(tmp_path):
    tmp_path.chmod(0o700); client = FakeKMS(); path = tmp_path / 'wrapped.json'
    result = kms.provision(path, **PINS, client=client)
    return path, client, result


def ring(world):
    return kms.KMSKeyring(world[0], **PINS, client=world[1])


def rewrite(path, edit):
    value = json.loads(path.read_bytes()); edit(value); path.write_text(json.dumps(value)); path.chmod(0o600)


def test_wrapped_only_provision_and_actual_application_envelope_roundtrip(world, tmp_path):
    path, client, result = world; current = ring(world); name, keys = current.read()
    raw = path.read_bytes(); assert path.stat().st_mode & 0o777 == 0o600
    assert keys[name] not in raw and base64.b64encode(keys[name]) not in raw
    assert result['plaintext_key_written'] is result['managed_kms_qualified'] is result['production_eligible'] is False
    clear = tmp_path / 'original'; clear.write_bytes(b'original isolated envelope bytes')
    encrypted = tmp_path / 'encrypted'; restored = tmp_path / 'restored'
    crypto.encrypt_file(clear, encrypted, context='test:own:1', keyring=current)
    crypto.decrypt_file(encrypted, restored, context='test:own:1', keyring=current)
    assert restored.read_bytes() == clear.read_bytes()
    assert current.status() == {'active_key_id': name, 'retained_key_ids': [name],
        'algorithm': 'AES-256-GCM-chunked-v1', 'backend': 'aws-kms', 'workload_identity_required': True}
    for operation, request in client.calls:
        assert request['KeyId'] == ARN
        if operation in {'generate', 'decrypt'}:
            assert request['EncryptionContext'] == kms.context(PINS['environment'], name)


def test_rotation_is_new_file_and_retains_old_ciphertext_decryption(world, tmp_path):
    path, client, result = world; before = path.read_bytes(); old = ring(world)
    sealed = crypto.seal_json({'original': True}, context='own:record', keyring=old)
    updated = tmp_path / 'wrapped-v2.json'
    kms.provision(updated, **PINS, previous=path, client=client)
    current = kms.KMSKeyring(updated, **PINS, client=client)
    assert path.read_bytes() == before and len(current.read()[1]) == 2
    assert crypto.open_json(sealed, context='own:record', keyring=current) == {'original': True}
    with pytest.raises(crypto.EncryptionError): kms.provision(path, **PINS, client=client)
    assert path.read_bytes() == before


@pytest.mark.parametrize('field,value', [('KeyManager', 'AWS'), ('Arn', ARN[:-1] + 'd'),
    ('AWSAccountId', '999999999999'), ('Enabled', False), ('KeyState', 'PendingDeletion'),
    ('KeySpec', 'RSA_2048'), ('KeyUsage', 'SIGN_VERIFY')])
def test_wrong_managed_key_identity_or_capability_fails_before_decrypt(world, field, value):
    path, client, _ = world; client.metadata[field] = value; client.calls.clear()
    with pytest.raises(crypto.EncryptionError, match=kms.MESSAGE): ring(world).read()
    assert [name for name, _ in client.calls] == ['describe']


@pytest.mark.parametrize('response', [{'KeyId': ARN, 'EncryptionAlgorithm': 'SYMMETRIC_DEFAULT', 'Plaintext': b'x' * 31},
    {'KeyId': ARN[:-1] + 'd', 'EncryptionAlgorithm': 'SYMMETRIC_DEFAULT', 'Plaintext': b'x' * 32},
    {'KeyId': ARN, 'EncryptionAlgorithm': 'RSAES_OAEP_SHA_256', 'Plaintext': b'x' * 32}])
def test_decrypt_response_must_bind_exact_arn_algorithm_and_aes_length(world, response):
    world[1].response = response
    with pytest.raises(crypto.EncryptionError): ring(world).read()


@pytest.mark.parametrize('change', ['region', 'arn', 'environment', 'key_id', 'extra', 'plain_key', 'duplicate', 'oversize'])
def test_wrong_or_unbounded_metadata_never_reaches_aws(world, change):
    path, client, _ = world; client.calls.clear()
    if change == 'duplicate': path.write_bytes(b'{"version":1,"version":1}')
    elif change == 'oversize': path.write_bytes(b'x' * (kms.MAX_BYTES + 1))
    else:
        def edit(value):
            if change == 'region': value['region'] = 'us-west-2'
            elif change == 'arn': value['key_arn'] = ARN[:-1] + 'd'
            elif change == 'environment': value['environment'] = 'other'
            elif change == 'key_id': value['keys'] = {'other-key': next(iter(value['keys'].values()))}; value['active'] = 'missing'
            elif change == 'extra': value['plaintext'] = 'forbidden'
            else: value['keys'][value['active']] = 'bad%%base64'
        rewrite(path, edit)
    with pytest.raises(crypto.EncryptionError): ring(world).read()
    assert not client.calls


def test_validly_encoded_key_alias_cannot_change_encryption_context(world):
    path, _, _ = world
    def edit(value):
        value['keys'] = {'wrong-context': next(iter(value['keys'].values()))}; value['active'] = 'wrong-context'
    rewrite(path, edit)
    with pytest.raises(crypto.EncryptionError, match=kms.MESSAGE): ring(world).read()


@pytest.mark.parametrize('kind', ['symlink', 'hardlink', 'readable'])
def test_linked_or_public_metadata_rejected(world, tmp_path, kind):
    path, client, _ = world; client.calls.clear()
    if kind == 'symlink':
        actual = tmp_path / 'actual'; path.rename(actual); path.symlink_to(actual)
    elif kind == 'hardlink': os.link(path, tmp_path / 'alias')
    else: path.chmod(0o644)
    with pytest.raises(crypto.EncryptionError): ring(world).read()
    assert not client.calls


def test_provider_failures_sanitized_and_never_fall_back_to_local(world, monkeypatch):
    world[1].failure = 'SECRET_PROVIDER_DETAILS'
    with pytest.raises(crypto.EncryptionError) as caught: ring(world).read()
    assert str(caught.value) == kms.MESSAGE
    monkeypatch.setenv('TULSHE_CRYPTO_BACKEND', 'aws-kms')
    monkeypatch.setenv('TULSHE_CRYPTO_KEYRING_FILE', str(world[0]))
    for key in ('TULSHE_KMS_REGION', 'TULSHE_KMS_KEY_ARN', 'TULSHE_KMS_ENVIRONMENT'): monkeypatch.delenv(key, raising=False)
    with pytest.raises(crypto.EncryptionError): crypto.configured()
    monkeypatch.setenv('TULSHE_CRYPTO_BACKEND', 'misspelled')
    with pytest.raises(crypto.EncryptionError): crypto.configured()


def test_crypto_default_local_and_explicit_kms_are_compatible(world, monkeypatch):
    monkeypatch.delenv('TULSHE_CRYPTO_BACKEND', raising=False)
    monkeypatch.setenv('TULSHE_CRYPTO_KEYRING_FILE', str(world[0]))
    assert type(crypto.configured()) is crypto.Keyring
    monkeypatch.setenv('TULSHE_CRYPTO_BACKEND', 'aws-kms')
    for key, value in {'TULSHE_KMS_REGION': REGION, 'TULSHE_KMS_KEY_ARN': ARN, 'TULSHE_KMS_ENVIRONMENT': PINS['environment']}.items(): monkeypatch.setenv(key, value)
    assert type(crypto.configured()) is kms.KMSKeyring


@pytest.mark.parametrize('method', ['iam-role', 'container-role', 'assume-role-with-web-identity', 'assume-role', 'env', 'shared-credentials-file', 'custom-process', None])
def test_sdk_identity_and_bounded_verified_endpoint_configuration(monkeypatch, method):
    calls = []
    class Session:
        def get_credentials(self): return SimpleNamespace(method=method) if method else None
        def client(self, service, **kwargs): calls.append((service, kwargs)); return 'injected-sdk-client'
    monkeypatch.setitem(sys.modules, 'boto3', SimpleNamespace(session=SimpleNamespace(Session=Session)))
    monkeypatch.setitem(sys.modules, 'botocore.config', SimpleNamespace(Config=lambda **kwargs: kwargs))
    if method not in kms.METHODS:
        with pytest.raises(crypto.EncryptionError): kms.client_for(REGION)
        assert not calls
    else:
        assert kms.client_for(REGION) == 'injected-sdk-client'
        service, kwargs = calls[0]; assert service == 'kms' and kwargs['region_name'] == REGION
        assert kwargs['verify'] is kwargs['use_ssl'] is True
        assert kwargs['config'] == {'connect_timeout': 2, 'read_timeout': 3,
            'retries': {'mode': 'standard', 'total_max_attempts': 2}, 'ignore_configured_endpoint_urls': True, 'proxies': {}}
        assert not {'aws_access_key_id', 'aws_secret_access_key', 'aws_session_token', 'endpoint_url'} & set(kwargs)


@pytest.mark.parametrize('changes', [{'region': 'us-west-2'}, {'key_arn': 'alias/unpinned'},
    {'key_arn': ARN.replace('arn:aws:', 'arn:aws-cn:')}, {'environment': 'raw/private/prompt'}])
def test_constructor_rejects_unpinned_or_sensitive_context(changes):
    with pytest.raises(crypto.EncryptionError): kms.KMSKeyring('/irrelevant', **{**PINS, **changes})

