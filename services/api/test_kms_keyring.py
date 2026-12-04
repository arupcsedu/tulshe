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
    class Core:
        def __init__(self): self.settings = {}; self.config = None
        def set_config_variable(self, name, value): self.settings[name] = value
        def set_default_client_config(self, config): self.config = config
        def get_default_client_config(self): return self.config
    class Session:
        def __init__(self, *, botocore_session):
            self.core = botocore_session
            assert self.core.settings == {'region': REGION, 'ignore_configured_endpoint_urls': True, 'ca_bundle': True,
                'sts_regional_endpoints': 'regional', 'metadata_service_timeout': 2, 'metadata_service_num_attempts': 1,
                'ec2_metadata_service_endpoint': kms.IMDS, 'ec2_metadata_service_endpoint_mode': 'ipv4',
                'ec2_metadata_v1_disabled': True}
            assert self.core.provider_methods == kms.METHODS
            assert self.core.config['retries']['total_max_attempts'] == 2
        def get_credentials(self):
            assert self.core.settings['ignore_configured_endpoint_urls'] is self.core.settings['ca_bundle'] is True
            assert self.core.config['connect_timeout'] == 2 and self.core.config['read_timeout'] == 3
            return SimpleNamespace(method=method) if method else None
        def client(self, service, **kwargs): calls.append((service, kwargs)); return 'injected-sdk-client'
    monkeypatch.setitem(sys.modules, 'boto3', SimpleNamespace(session=SimpleNamespace(Session=Session)))
    monkeypatch.setitem(sys.modules, 'botocore.config', SimpleNamespace(Config=lambda **kwargs: kwargs))
    monkeypatch.setitem(sys.modules, 'botocore.session', SimpleNamespace(Session=Core))
    monkeypatch.setattr(kms, 'workload_resolver', lambda core, environment: setattr(core, 'provider_methods', kms.METHODS))
    for name in tuple(os.environ):
        if name == 'AWS_ENDPOINT_URL' or name.startswith('AWS_ENDPOINT_URL_'): monkeypatch.delenv(name)
    if method not in kms.METHODS:
        with pytest.raises(crypto.EncryptionError): kms.client_for(REGION)
        assert not calls
    else:
        assert kms.client_for(REGION) == 'injected-sdk-client'
        service, kwargs = calls[0]; assert service == 'kms' and kwargs['region_name'] == REGION
        assert kwargs['verify'] is kwargs['use_ssl'] is True
        assert kwargs['config'] == {'region_name': REGION, 'connect_timeout': 2, 'read_timeout': 3,
            'retries': {'mode': 'standard', 'total_max_attempts': 2}, 'ignore_configured_endpoint_urls': True, 'proxies': {}}
        assert not {'aws_access_key_id', 'aws_secret_access_key', 'aws_session_token', 'endpoint_url'} & set(kwargs)


@pytest.mark.parametrize('name', ['AWS_ENDPOINT_URL', 'AWS_ENDPOINT_URL_STS', 'AWS_ENDPOINT_URL_KMS', 'AWS_ENDPOINT_URL_OTHER'])
def test_endpoint_environment_rejected_before_any_credential_resolution(monkeypatch, name):
    monkeypatch.setenv(name, 'https://not-an-aws-credential-endpoint.invalid')
    monkeypatch.setattr(kms, 'core_session', lambda _: pytest.fail('credential session must not be constructed'))
    with pytest.raises(crypto.EncryptionError, match=kms.MESSAGE): kms.client_for(REGION)


def test_installed_sdk_internal_unsigned_sts_inherits_core_safety_without_credentials_or_request(tmp_path, monkeypatch):
    from botocore import UNSIGNED
    from botocore.config import Config
    config_file=tmp_path/'hostile-config'
    config_file.write_text('[default]\nendpoint_url = http://outside.invalid\nca_bundle = /untrusted.pem\nec2_metadata_service_endpoint = http://outside.invalid\nec2_metadata_service_endpoint_mode = ipv6\n')
    monkeypatch.setenv('AWS_CONFIG_FILE', str(config_file))
    monkeypatch.setenv('AWS_SHARED_CREDENTIALS_FILE', str(tmp_path / 'absent-credentials'))
    monkeypatch.setenv('AWS_EC2_METADATA_DISABLED', 'true')
    # Deliberately hostile process settings must be overridden on the core
    # session before the same UNSIGNED configuration used by web identity.
    for name in tuple(os.environ):
        if name == 'AWS_ENDPOINT_URL' or name.startswith('AWS_ENDPOINT_URL_') or name == 'AWS_EC2_METADATA_SERVICE_ENDPOINT': monkeypatch.delenv(name)
    monkeypatch.setenv('AWS_CA_BUNDLE', str(tmp_path / 'untrusted.pem'))
    core = kms.core_session(REGION)
    monkeypatch.setattr(core, 'get_credentials', lambda: pytest.fail('unsigned STS construction must not resolve credentials'))
    client = core.create_client('sts', config=Config(signature_version=UNSIGNED))
    try:
        assert client.meta.endpoint_url == 'https://sts.us-east-1.amazonaws.com'
        config = client.meta.config
        assert config.connect_timeout == 2 and config.read_timeout == 3
        assert config.retries['total_max_attempts'] == 2 and config.proxies == {}
        assert core.get_config_variable('ignore_configured_endpoint_urls') is True
        assert core.get_default_client_config().ignore_configured_endpoint_urls is True
        assert client._endpoint.http_session._verify is True
    finally: client.close()


@pytest.mark.parametrize('changes', [{'region': 'us-west-2'}, {'key_arn': 'alias/unpinned'},
    {'key_arn': ARN.replace('arn:aws:', 'arn:aws-cn:')}, {'environment': 'raw/private/prompt'}])
def test_constructor_rejects_unpinned_or_sensitive_context(changes):
    with pytest.raises(crypto.EncryptionError): kms.KMSKeyring('/irrelevant', **{**PINS, **changes})


def isolated_sdk_environment(monkeypatch,tmp_path):
    for name in tuple(os.environ):
        if name.startswith('AWS_'): monkeypatch.delenv(name)
    monkeypatch.setenv('AWS_CONFIG_FILE',str(tmp_path/'absent-config'))
    monkeypatch.setenv('AWS_SHARED_CREDENTIALS_FILE',str(tmp_path/'absent-credentials'))
    monkeypatch.setenv('AWS_EC2_METADATA_DISABLED','true')


def test_real_sdk_resolver_excludes_process_static_shared_sso_and_assumed_role_before_load(monkeypatch,tmp_path):
    from botocore import credentials
    isolated_sdk_environment(monkeypatch,tmp_path)
    config=tmp_path/'config';config.write_text('[default]\ncredential_process = must-never-execute\naws_access_key_id = synthetic-static-key\naws_secret_access_key = synthetic-static-secret\n')
    monkeypatch.setenv('AWS_CONFIG_FILE',str(config))
    for provider in (credentials.ProcessProvider,credentials.EnvProvider,credentials.SharedCredentialProvider,
        credentials.SSOProvider,credentials.AssumeRoleProvider):
        monkeypatch.setattr(provider,'load',lambda self:pytest.fail('forbidden credential provider loaded'))
    core=kms.core_session(REGION);resolver=core.get_component('credential_provider')
    assert [type(p)for p in resolver.providers]==[credentials.AssumeRoleWithWebIdentityProvider,
        credentials.ContainerProvider,credentials.InstanceMetadataProvider]
    calls=[]
    for provider in resolver.providers:
        original=provider.load
        def load(provider=provider,original=original):
            calls.append(provider.METHOD)
            # Real web/container load paths have no configured token/URI and
            # return None. Only IMDS is replaced to guarantee no HTTP probe.
            return None if provider.METHOD=='iam-role'else original()
        monkeypatch.setattr(provider,'load',load)
    assert core.get_credentials() is None
    assert calls==['assume-role-with-web-identity','container-role','iam-role']


def test_real_imds_and_container_sessions_are_fixed_v2_bounded_and_ignore_proxies(monkeypatch,tmp_path):
    from botocore.exceptions import MetadataRetrievalError
    isolated_sdk_environment(monkeypatch,tmp_path)
    monkeypatch.setenv('AWS_EC2_METADATA_DISABLED','false')
    monkeypatch.setenv('HTTP_PROXY','http://proxy.invalid:3128');monkeypatch.setenv('HTTPS_PROXY','http://proxy.invalid:3128')
    monkeypatch.setenv('ALL_PROXY','http://proxy.invalid:3128');monkeypatch.setenv('NO_PROXY','')
    core=kms.core_session(REGION);providers=core.get_component('credential_provider').providers
    instance=providers[2]._role_fetcher;container=providers[1]._fetcher
    assert instance.get_base_url()==kms.IMDS and instance._imds_v1_disabled is True
    assert instance._timeout==2 and instance._num_attempts==1
    assert container.TIMEOUT_SECONDS==2 and container.RETRY_ATTEMPTS==1 and container.SLEEP_TIME==0
    for fetcher in (instance,container):
        session=fetcher._session
        assert session._verify is True and session._timeout==2
        assert session._proxy_config.proxy_url_for('http://169.254.169.254/') is None
        assert session._proxy_config.proxy_url_for('http://169.254.170.23/v1/credentials') is None
        monkeypatch.setattr(session,'send',lambda *args,**kwargs:pytest.fail('no actual HTTP in construction tests'))
    with pytest.raises(MetadataRetrievalError): instance._get_request('latest/meta-data/iam/security-credentials/',None,token=None)
    assert os.environ['HTTP_PROXY']=='http://proxy.invalid:3128'  # No global environment rewrite.


@pytest.mark.parametrize('environment',[
    {'AWS_EC2_METADATA_SERVICE_ENDPOINT':'http://outside.invalid/'},
    {'AWS_CONTAINER_CREDENTIALS_RELATIVE_URI':'//outside.invalid/v2/credentials/key'},
    {'AWS_CONTAINER_CREDENTIALS_RELATIVE_URI':'/v2/credentials/key?forward=1'},
    {'AWS_CONTAINER_CREDENTIALS_RELATIVE_URI':'/v2/credentials/../secret'},
    {'AWS_CONTAINER_CREDENTIALS_FULL_URI':'https://outside.invalid/v1/credentials'},
    {'AWS_CONTAINER_CREDENTIALS_FULL_URI':'http://localhost/v1/credentials'},
    {'AWS_CONTAINER_CREDENTIALS_FULL_URI':'http://169.254.170.23/v1/credentials?extra=1'},
    {'AWS_CONTAINER_CREDENTIALS_FULL_URI':'http://169.254.170.2/v1/credentials'},
    {'AWS_CONTAINER_CREDENTIALS_RELATIVE_URI':'/v2/credentials/key','AWS_CONTAINER_CREDENTIALS_FULL_URI':'http://169.254.170.23/v1/credentials'},
])
def test_credential_endpoint_rejected_before_any_sdk_provider_or_token_load(monkeypatch,tmp_path,environment):
    import botocore.session
    isolated_sdk_environment(monkeypatch,tmp_path)
    for name,value in environment.items():monkeypatch.setenv(name,value)
    monkeypatch.setenv('AWS_CONTAINER_AUTHORIZATION_TOKEN_FILE',str(tmp_path/'must-not-be-read'))
    monkeypatch.setattr(botocore.session,'Session',lambda:pytest.fail('endpoint must be rejected before SDK construction'))
    with pytest.raises(crypto.EncryptionError,match=kms.MESSAGE):kms.core_session(REGION)


@pytest.mark.parametrize('environment',[
    {'AWS_CONTAINER_CREDENTIALS_RELATIVE_URI':'/v2/credentials/12345678-1234-1234-1234-123456789abc'},
    {'AWS_CONTAINER_CREDENTIALS_FULL_URI':'http://169.254.170.2/v2/credentials/synthetic-id'},
    {'AWS_CONTAINER_CREDENTIALS_FULL_URI':'http://169.254.170.23/v1/credentials'},
])
def test_standard_container_endpoints_only_and_projected_token_symlink_is_supported(monkeypatch,tmp_path,environment):
    isolated_sdk_environment(monkeypatch,tmp_path)
    actual=tmp_path/'projected-token';actual.write_text('synthetic-projected-workload-token')
    link=tmp_path/'token';link.symlink_to(actual)
    for name,value in environment.items():monkeypatch.setenv(name,value)
    monkeypatch.setenv('AWS_CONTAINER_AUTHORIZATION_TOKEN_FILE',str(link))
    core=kms.core_session(REGION);provider=core.get_component('credential_provider').providers[1]
    assert provider._build_headers()=={'Authorization':'synthetic-projected-workload-token'}
    assert provider._environ['AWS_CONTAINER_AUTHORIZATION_TOKEN_FILE']==str(link)
    fetcher=provider._fetcher
    monkeypatch.setattr(fetcher._session,'send',lambda *args,**kwargs:pytest.fail('must not send token to rejected URL'))
    with pytest.raises(crypto.EncryptionError):fetcher.retrieve_full_uri('https://outside.invalid/credentials',headers={'Authorization':'synthetic'})

