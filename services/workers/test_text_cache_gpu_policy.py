"""Signed cache state cannot authorize an excluded physical GPU; CPU fakes only."""
from types import SimpleNamespace
import time

import pytest

from . import text_cache, text_registry
from .test_text_cache import CacheFixture
from .text_adapter import RuntimeConfig, TextAdapterError


@pytest.fixture
def cache(monkeypatch):
    monkeypatch.delenv('TULSHE_GPU_PROFILE', raising=False)
    value = CacheFixture(); value.setup_cache()
    try:
        yield value
    finally:
        value.cleanup_cache()


def hardware(device):
    return {'State': {'Running': True},
            'HostConfig': {'DeviceRequests': [{'DeviceIDs': [str(device)], 'Count': 0}],
                           'Runtime': 'runc', 'Devices': [], 'Privileged': False},
            'Config': {'Env': []}}


@pytest.mark.parametrize('device', [1, 2, 3, 4])
def test_registration_cannot_expose_a_signed_cache_on_an_excluded_or_wrong_route_device(cache, monkeypatch, device):
    monkeypatch.setattr(cache, 'cache_hardware', lambda: hardware(device))
    cache.raw['base_url'] = 'http://runtime.test:8001'
    with pytest.raises(text_cache.CacheError) as error:
        cache.register('cache-other', 'workspace_other', 'b' * 64)
    assert error.value.code == 'CACHE_PHYSICAL_DEVICE_POLICY'
    assert [row['id'] for row in cache.store.status()] == ['cache-alpha']


@pytest.mark.parametrize('observed', [
    {'State': {'Running': True}},
    {'State': None},
    {'State': {'Running': False}, 'HostConfig': {}},
    {'State': {'Running': True}, 'HostConfig': {'DeviceRequests': []}},
    {'State': {'Running': True}, 'HostConfig': {'DeviceRequests': [{'DeviceIDs': ['0', '4'], 'Count': 0}]}},
    {'State': {'Running': True}, 'HostConfig': {'DeviceRequests': [{'DeviceIDs': ['0'], 'Count': -1}]}},
    {**hardware(0), 'HostConfig': {**hardware(0)['HostConfig'], 'Privileged': True}},
])
def test_missing_or_broad_hardware_cannot_be_a_registration_attestation(cache, monkeypatch, observed):
    monkeypatch.setattr(cache, 'cache_hardware', lambda: observed)
    cache.raw['base_url'] = 'http://runtime.test:8001'
    with pytest.raises(text_cache.CacheError):
        cache.register('cache-unverified', 'workspace_other', 'b' * 64)
    assert len(cache.store.status()) == 1


def test_default_registration_checks_actual_docker_assignment_before_control_network(cache, monkeypatch):
    cache.hardware.return_value = hardware(1)
    monkeypatch.setattr(text_cache.httpx, 'Client', lambda *_a, **_k: pytest.fail('Excluded cache reached network'))
    cache.raw['base_url'] = 'http://runtime.test:8001'
    with pytest.raises(text_cache.CacheError) as error:
        cache.store.register(cache.raw, cell_id='cache-unverified', workspace_id='workspace_other',
                             container_id='b' * 64, service_token_file=cache.service,
                             control_token_file=cache.control, proof_path=cache.proof,
                             expires_at=time.time() + 600)
    assert error.value.code == 'CACHE_PHYSICAL_DEVICE_POLICY'
    cache.hardware.assert_called_once()
    assert len(cache.store.status()) == 1


@pytest.mark.parametrize('device', [1, 2, 4])
def test_existing_signed_profile_fails_lookup_and_inference_admission_without_retiring_state(cache, device):
    cache.hardware.return_value = hardware(device)
    with pytest.raises(text_cache.CacheError) as error:
        cache.store.resolve('workspace_alpha')
    assert error.value.code == 'CACHE_PHYSICAL_DEVICE_POLICY'
    with pytest.raises(text_cache.CacheError):
        cache.store.acquire(RuntimeConfig(**cache.cfg), 'workspace_alpha', time.time() + 30)
    state = cache.store.status()[0]
    assert state['state'] == 'active' and state['active_leases'] == 0


def test_existing_gpu1_profile_is_unavailable_to_catalog_and_direct_worker_before_network(cache, monkeypatch):
    monkeypatch.setenv('TULSHE_GPU_PROFILE', 'legacy-four-a100')
    cache.raw['base_url'] = 'http://runtime.test:8001'
    monkeypatch.setattr(cache, 'cache_hardware', lambda: hardware(1))
    config = cache.register('cache-historic', 'workspace_historic', 'b' * 64)
    cache.hardware.return_value = hardware(1)
    monkeypatch.delenv('TULSHE_GPU_PROFILE')
    monkeypatch.setattr(text_cache.httpx, 'Client', lambda *_a, **_k: pytest.fail('Excluded cache reached network'))
    assert text_registry.dedicated_capabilities(7, 'workspace_historic') == []
    with pytest.raises(TextAdapterError):
        text_registry.dedicated_configuration('workspace_historic', config['cache_profile']['manifest']['profile_id'])
    with cache.store.connection() as connection:
        record = dict(connection.execute("SELECT * FROM cells WHERE id='cache-historic'").fetchone())
    assert text_registry.dedicated_ready(record) is False
    assert record['state'] == 'active'


def test_gpu0_profile_remains_usable_with_signed_namespace_and_leased_admission(cache):
    record = cache.store.resolve('workspace_alpha')
    permit = cache.store.acquire(RuntimeConfig(**cache.cfg), 'workspace_alpha', time.time() + 30)
    try:
        assert record['id'] == 'cache-alpha' and permit.valid()
    finally:
        permit.close()
    assert cache.store.status()[0]['active_leases'] == 0


def test_excluded_old_cache_can_still_be_retired_and_destroyed_without_starting_it(cache, monkeypatch):
    cache.hardware.return_value = hardware(1)
    cache.store.invalidate('workspace_alpha', event_id='synthetic-retirement')
    with cache.store.connection() as connection:
        record = dict(connection.execute("SELECT * FROM cells WHERE id='cache-alpha'").fetchone())
    calls = []
    def command(args, **_kwargs):
        calls.append(args)
        return SimpleNamespace(returncode=1 if args[1] == 'inspect' else 0, stdout='', stderr='')
    monkeypatch.setattr(text_cache.subprocess, 'run', command)
    text_cache.destroy_container(record)
    assert calls == [['docker', 'rm', '--force', 'a' * 64], ['docker', 'inspect', 'a' * 64]]
