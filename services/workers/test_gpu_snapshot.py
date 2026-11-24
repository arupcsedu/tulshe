"""CPU-only collector checks; Docker is injected or replaced by MockTransport."""
from copy import deepcopy
from datetime import datetime, timezone
import json
from types import SimpleNamespace
from unittest.mock import Mock

import httpx
import pytest

from . import gpu_snapshot as snapshot


@pytest.fixture
def fixture(tmp_path, monkeypatch):
    monkeypatch.setenv('TULSHE_GPU_PROFILE', 'two-a100')
    state = tmp_path / 'two-a100'; state.mkdir(); (state / 'applied.json').write_text('{}')
    cells = {name: {'container_id': 'private-container-' + name, 'device': device, 'running': False,
                    'image': 'private-image', 'environment': 'private-runtime-key'}
             for device, names in snapshot.GROUPS.items() for name in names}
    current = {'profile': 'two-a100', 'allowed_devices': [0, 4], 'cells': cells,
               'running_profiles': {0: [], 4: []}, 'private_path': '/private/model'}
    docker = SimpleNamespace(client=Mock())
    controller = SimpleNamespace(STATE=state, layout=Mock(), status=Mock(return_value=current),
                                 foreign_allocations=Mock(return_value=['private-foreign-name']))
    factory = Mock(return_value=docker)
    return SimpleNamespace(root=tmp_path, controller=controller, factory=factory, current=current, docker=docker)


def collect(fixture):
    return snapshot.collect_snapshot(data_root=fixture.root, controller=fixture.controller,
        docker_factory=fixture.factory, observed_at=datetime(2026, 11, 24, tzinfo=timezone.utc))


def test_observation_contains_fixed_groups_and_counts_without_private_inspection_data(fixture):
    value = collect(fixture)
    assert value['controller_state'] == 'observed'
    assert value['allowed_devices'] == [0, 4]
    assert [row['cold_profiles'] for row in value['devices']] == [list(names) for names in snapshot.GROUPS.values()]
    assert all(row['running_profiles'] == [] and row['foreign_allocation_count'] == 1 for row in value['devices'])
    for private in ['private-container', 'private-image', 'private-runtime-key', 'private-foreign-name', '/private/model']:
        assert private not in json.dumps(value)
    fixture.docker.client.close.assert_called_once()


def test_running_profile_and_faults_are_separate_from_model_readiness(fixture):
    fixture.current['cells']['text']['running'] = True
    fixture.current['running_profiles'][0] = ['text']
    folder = fixture.root / 'two-a100/devices/4'; folder.mkdir(parents=True)
    marker = folder / 'controller.poison'; marker.write_text('private fault detail')
    maintenance = fixture.root / 'two-a100/maintenance'; maintenance.mkdir()
    (maintenance / '0.json').write_text('private owner token')
    value = collect(fixture)
    assert value['devices'][0]['running_profiles'] == ['text']
    assert value['devices'][0]['blocked_reasons'] == ['maintenance', 'foreign_allocation']
    assert value['devices'][1]['blocked_reasons'] == ['fault', 'foreign_allocation']
    assert marker.read_text() == 'private fault detail'
    assert 'private owner token' not in json.dumps(value)
    assert value['model_health_checked'] is False and value['live_model_qualification'] is False


def test_missing_layout_is_explicitly_unconfigured_without_docker(fixture):
    (fixture.controller.STATE / 'applied.json').unlink()
    value = collect(fixture)
    assert value['controller_state'] == 'unconfigured' and value['reason_code'] == 'not_applied'
    assert all(row['running_profiles'] is None and row['foreign_allocation_count'] is None
               and 'unconfigured' in row['blocked_reasons'] for row in value['devices'])
    fixture.factory.assert_not_called()


@pytest.mark.parametrize('profile', ['legacy-four-a100', 'unknown', ''])
def test_disallowed_profile_cannot_open_docker(fixture, monkeypatch, profile):
    monkeypatch.setenv('TULSHE_GPU_PROFILE', profile)
    value = collect(fixture)
    assert value['controller_state'] == 'unavailable' and value['reason_code'] == 'profile_mismatch'
    fixture.factory.assert_not_called()


def test_controller_failure_does_not_serialize_exception_or_invent_empty_running_state(fixture):
    fixture.controller.status.side_effect = RuntimeError('private-token-and-container-command')
    value = collect(fixture)
    assert value['reason_code'] == 'observation_failed'
    assert all(row['running_profiles'] is None for row in value['devices'])
    assert 'private-token' not in json.dumps(value)
    fixture.docker.client.close.assert_called_once()


def test_unreadable_or_symlinked_fault_directory_remains_unknown(fixture, monkeypatch):
    directory = fixture.root / 'two-a100/devices/0'; directory.mkdir(parents=True)
    monkeypatch.setattr(snapshot.os, 'scandir', Mock(side_effect=PermissionError('private directory')))
    value = collect(fixture)
    assert value['devices'][0]['fault'] is None and 'observation_failed' in value['devices'][0]['blocked_reasons']


@pytest.mark.parametrize('legacy',['media-gpu4','gpu1-shared','resident-hardening/devices'])
def test_retained_legacy_fault_blocks_both_groups_without_clearing_it(fixture,legacy):
    folder=fixture.root/legacy;folder.mkdir(parents=True)
    marker=folder/'historical.poison';marker.write_text('private historical fault')
    value=collect(fixture)
    assert all(row['fault'] is True and 'fault' in row['blocked_reasons'] for row in value['devices'])
    assert marker.read_text()=='private historical fault'


@pytest.mark.parametrize('change', [
    lambda value: value.update(private_token='secret'),
    lambda value: value.update(allowed_devices=[0, 1]),
    lambda value: value.update(allowed_devices=[False, 4]),
    lambda value: value.update(maximum_a100_devices=2.0),
    lambda value: value.update(model_health_checked=True),
    lambda value: value.update(observed_at='2026-11-24'),
    lambda value: value['devices'][0].update(running_profiles=['speech']),
    lambda value: value['devices'][0].update(running_profiles=['text', 'image']),
    lambda value: value['devices'][0].update(foreign_allocation_count=None),
    lambda value: value['devices'][0].update(foreign_allocation_count=257),
    lambda value: value['devices'][0].update(blocked_reasons=[]),
])
def test_public_shape_rejects_extra_data_and_contradictory_known_states(fixture, change):
    value = deepcopy(collect(fixture)); change(value)
    with pytest.raises(ValueError): snapshot.sanitize_snapshot(value)


def test_docker_adapter_blocks_mutations_even_via_direct_future_client_calls(monkeypatch):
    from infra.gpu import two_a100
    requests = []
    def respond(request):
        requests.append((request.method, request.url.path))
        return httpx.Response(200, json={'ApiVersion': '1.53'} if request.url.path == '/version' else {})
    monkeypatch.setattr(httpx, 'HTTPTransport', lambda **kwargs: httpx.MockTransport(respond))
    docker = snapshot._docker(two_a100)
    try:
        assert docker.inspect('synthetic') == {}
        for operation in [lambda: docker.start('synthetic'), lambda: docker.stop('synthetic'),
                          lambda: docker.remove('synthetic'), lambda: docker.client.post('/future-helper')]:
            with pytest.raises(ValueError): operation()
        assert all(method == 'GET' for method, _ in requests)
        docker.deadline = 0
        with pytest.raises(TimeoutError): docker.inspect('synthetic')
    finally: docker.client.close()
