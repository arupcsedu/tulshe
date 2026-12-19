"""CPU-only physical device binding; all hardware/controller calls are fakes."""
from contextlib import contextmanager
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace

import pytest

from infra.gpu import ltx_campaign_probe as probe
from infra.gpu.test_ltx_campaign_probe import checkpoint_fixture

UUIDS = {0: 'GPU-00000000-0000-0000-0000-000000000000', 4: probe.GPU_UUID}


@pytest.mark.parametrize('device', [0, 4])
def test_selected_physical_uuid_is_queried_and_another_cards_uuid_is_rejected(monkeypatch, device):
    calls = []
    def query(argv, **kwargs):
        calls.append(argv)
        assert kwargs == {'text': True, 'timeout': 10}
        return UUIDS[device] + '\n'
    monkeypatch.setattr(probe.subprocess, 'check_output', query)
    assert probe.verify_physical_uuid(device, UUIDS[device]) == UUIDS[device]
    with pytest.raises(ValueError, match='PROBE_PHYSICAL_GPU_CHANGED'):
        probe.verify_physical_uuid(device, UUIDS[4-device])
    assert calls == [['nvidia-smi', '-i', str(device), '--query-gpu=uuid', '--format=csv,noheader']]*2


@pytest.mark.parametrize('device', [True, False, -1, 1, 2, 5, '0', '4', None])
def test_device_scope_rejects_nonintegers_and_other_cards_before_any_query(monkeypatch, device):
    monkeypatch.setattr(probe.subprocess, 'check_output', lambda *_a, **_k: pytest.fail('No hardware query'))
    with pytest.raises(ValueError, match='PROBE_DEVICE_SCOPE'):
        probe.verify_physical_uuid(device, UUIDS[0])


def bindings(device):
    intent = {'device': device, 'gpu_uuid': UUIDS[device]}
    env = {'NVIDIA_VISIBLE_DEVICES': str(device), 'CUDA_VISIBLE_DEVICES': '0',
        'TULSHE_NATIVE_GPU_LOCK': f'/shared/gpu{device}.lock', 'TULSHE_NATIVE_GPU_UUID': UUIDS[device]}
    return intent, env


@pytest.mark.parametrize('device', [0, 4])
def test_child_custody_uses_exact_intent_device_config_uuid_and_lock(device):
    intent, env = bindings(device)
    assert probe.device_custody(intent, {'physical_device': device}, env) == {
        'device': device, 'path': f'/shared/gpu{device}.lock', 'uuid': UUIDS[device]}
    with pytest.raises(ValueError, match='PROBE_CONFIG_DEVICE_CHANGED'):
        probe.device_custody(intent, {'physical_device': 4-device}, env)
    for key in env:
        wrong = dict(env); wrong[key] = 'other'
        with pytest.raises(ValueError, match='PROBE_DEVICE_ENV_CHANGED'):
            probe.device_custody(intent, {'physical_device': device}, wrong)


@pytest.mark.parametrize('device', [0, 4])
def test_runtime_consumed_void_selector_preserves_other_strict_device_bindings(device):
    intent, env = bindings(device); env['NVIDIA_VISIBLE_DEVICES'] = 'void'
    assert probe.device_custody(intent, {'physical_device': device}, env, runtime=True)['device'] == device
    with pytest.raises(ValueError, match='PROBE_DEVICE_ENV_CHANGED'):
        probe.device_custody(intent, {'physical_device': device}, env)
    for key in ['CUDA_VISIBLE_DEVICES', 'TULSHE_NATIVE_GPU_UUID', 'TULSHE_NATIVE_GPU_LOCK']:
        wrong = dict(env); wrong[key] = 'other'
        with pytest.raises(ValueError, match='PROBE_DEVICE_ENV_CHANGED'):
            probe.device_custody(intent, {'physical_device': device}, wrong, runtime=True)


@pytest.mark.parametrize('selector', ['opposite', 'all', '', 'none', 'VOID', None])
@pytest.mark.parametrize('device', [0, 4])
def test_runtime_rejects_other_card_or_unregistered_selectors(device, selector):
    intent, env = bindings(device)
    env['NVIDIA_VISIBLE_DEVICES'] = str(4-device) if selector == 'opposite' else selector
    with pytest.raises(ValueError, match='PROBE_DEVICE_ENV_CHANGED'):
        probe.device_custody(intent, {'physical_device': device}, env, runtime=True)


def container(device, root):
    intent, env = bindings(device)
    intent.update(image_digest='sha256:'+'f'*64, native_action_id='original-action')
    row = {'HostConfig': {'DeviceRequests': [{'Driver': 'nvidia', 'Count': 0,
        'DeviceIDs': [str(device)], 'Capabilities': [['gpu']], 'Options': {}}], 'Devices': []},
        'Image': intent['image_digest'],
        'Config': {'Env': [k+'='+v for k, v in env.items()], 'Labels': {probe.LABEL: intent['native_action_id']}},
        'Mounts': [{'Destination': '/shared', 'Source': str(root/'devices'/str(device)),
            'Type': 'bind', 'RW': True}], 'State': {'Running': False}}
    return intent, row


@pytest.mark.parametrize('device', [0, 4])
def test_actual_container_device_attestation_accepts_only_selected_card(tmp_path, device):
    intent, row = container(device, tmp_path)
    probe.assert_container_device(row, intent, tmp_path)


@pytest.mark.parametrize('mutation', ['other', 'both', 'all', 'wrong_driver', 'wrong_capabilities',
    'options', 'extra_request', 'device_node', 'wrong_lock', 'wrong_uuid', 'wrong_visible',
    'duplicate_env', 'wrong_mount', 'readonly_mount', 'duplicate_mount', 'already_running', 'wrong_image', 'wrong_action', 'host_void'])
@pytest.mark.parametrize('device', [0, 4])
def test_actual_container_rejects_cross_device_requests_env_and_mounts(tmp_path, device, mutation):
    intent, row = container(device, tmp_path); request = row['HostConfig']['DeviceRequests'][0]
    if mutation == 'other': request['DeviceIDs'] = [str(4-device)]
    elif mutation == 'both': request['DeviceIDs'] = ['0', '4']
    elif mutation == 'all': request['Count'] = -1
    elif mutation == 'wrong_driver': request['Driver'] = 'other'
    elif mutation == 'wrong_capabilities': request['Capabilities'] = [['gpu', 'compute']]
    elif mutation == 'options': request['Options'] = {'unregistered': 'value'}
    elif mutation == 'extra_request': row['HostConfig']['DeviceRequests'].append(deepcopy(request))
    elif mutation == 'device_node': row['HostConfig']['Devices'] = [{'PathOnHost': '/dev/nvidia1'}]
    elif mutation in {'wrong_lock', 'wrong_uuid', 'wrong_visible'}:
        key = {'wrong_lock': 'TULSHE_NATIVE_GPU_LOCK', 'wrong_uuid': 'TULSHE_NATIVE_GPU_UUID',
            'wrong_visible': 'NVIDIA_VISIBLE_DEVICES'}[mutation]
        row['Config']['Env'] = [v if not v.startswith(key+'=') else key+'=other' for v in row['Config']['Env']]
    elif mutation == 'duplicate_env': row['Config']['Env'].append(row['Config']['Env'][0])
    elif mutation == 'wrong_mount': row['Mounts'][0]['Source'] = str(tmp_path/'devices'/str(4-device))
    elif mutation == 'readonly_mount': row['Mounts'][0]['RW'] = False
    elif mutation == 'duplicate_mount': row['Mounts'].append(deepcopy(row['Mounts'][0]))
    elif mutation == 'already_running': row['State']['Running'] = True
    elif mutation == 'wrong_image': row['Image'] = 'sha256:'+'e'*64
    elif mutation == 'wrong_action': row['Config']['Labels'][probe.LABEL] = 'another-action'
    elif mutation == 'host_void': row['Config']['Env'] = [v if not v.startswith('NVIDIA_VISIBLE_DEVICES=') else 'NVIDIA_VISIBLE_DEVICES=void' for v in row['Config']['Env']]
    with pytest.raises(ValueError): probe.assert_container_device(row, intent, tmp_path)


@pytest.mark.parametrize('device', [0, 4])
def test_uncertain_native_work_fences_only_its_selected_device(device):
    events = []
    class GPU:
        @contextmanager
        def admission_maintenance(self, selected):
            events.append(('maintenance', selected)); yield
        def fence_controller(self, selected, value): events.append(('fence', selected, value['device']))
    with pytest.raises(RuntimeError):
        with probe.maintained(GPU(), {'device': device, 'native_action_id': 'original', 'start_sent': True}):
            raise RuntimeError('synthetic uncertain child')
    assert events == [('maintenance', device), ('fence', device, device)]


@pytest.mark.parametrize('device', [0, 4])
def test_pre_eviction_queries_only_selected_physical_device_and_blocks_foreign(monkeypatch, device):
    calls = []
    def query(argv, **kwargs):
        calls.append(argv); return '12345\n'
    monkeypatch.setattr(probe.subprocess, 'check_output', query)
    with pytest.raises(ValueError, match='PROBE_FOREIGN_PHYSICAL_CONTEXT_BEFORE_EVICTION'):
        probe.assert_pre_eviction_contexts(None, None, device)
    assert calls == [['nvidia-smi', '-i', str(device), '--query-compute-apps=pid', '--format=csv,noheader,nounits']]


def peer_fixture(tmp_path, monkeypatch, *, running=False):
    tmp_path.chmod(0o700); (tmp_path/'inputs').mkdir(mode=0o700)
    intent = {'device': 0, 'native_action_id': 'original0', 'image_digest': 'sha256:'+'a'*64}
    probe.write(tmp_path/'inputs/intent.json', intent)
    events = []
    class Docker:
        def inspect(self, ident):
            events.append(('inspect', ident)); return {'Id': ident, 'State': {'Running': running}}
        def stop(self, *_): pytest.fail('The device0 probe must never stop an owned profile')
        def call(self, *_a, **_k): pytest.fail('Cold profiles have no allowable prior process list')
    class GPU:
        CELLS = {'research': SimpleNamespace(device=0), 'story': SimpleNamespace(device=4)}
        def attest_clone(self, *_): pytest.fail('No active device0 prior is permitted')
        def assert_activation_faults_clear(self, device): events.append(('faults', device))
        def hardware(self, device): events.append(('hardware', device)); return 81919
    monkeypatch.setattr(probe, '_physical_compute_pids', lambda device: set())
    monkeypatch.setattr(probe, 'wait_drained', lambda device: events.append(('drain', device)))
    deployed = {'cells': {'research': {'id': 'research0'}, 'story': {'id': 'story4'}}}
    return GPU(), Docker(), deployed, intent, events


def test_device0_cold_preparation_keeps_prior_none_and_never_touches_device4(tmp_path, monkeypatch):
    gpu, docker, deployed, intent, events = peer_fixture(tmp_path, monkeypatch)
    state = {'device': 0, 'peer_evicted': False}
    identity = probe.prepare_peer(gpu, docker, tmp_path, deployed, intent, state)
    assert identity['device'] == identity['physical_context_guard']['device'] == 0
    assert identity['prior_profile'] is identity['prior_record'] is None
    assert state['peer_evicted'] is False and state['prior_drained'] is True
    assert events == [('inspect', 'research0'), ('drain', 0), ('faults', 0), ('hardware', 0)]


def test_device0_running_owned_profile_blocks_before_journal_or_eviction(tmp_path, monkeypatch):
    gpu, docker, deployed, intent, events = peer_fixture(tmp_path, monkeypatch, running=True)
    with pytest.raises(ValueError, match='PROBE_GPU0_PRIOR_MUST_BE_COLD'):
        probe.prepare_peer(gpu, docker, tmp_path, deployed, intent, {'device': 0})
    assert events == [('inspect', 'research0')]
    assert not (tmp_path/'custody-intent.json').exists()


def test_state_device_mismatch_blocks_before_controller_inspection(tmp_path, monkeypatch):
    gpu, docker, deployed, intent, events = peer_fixture(tmp_path, monkeypatch)
    with pytest.raises(ValueError, match='PROBE_STATE_DEVICE_CHANGED'):
        probe.prepare_peer(gpu, docker, tmp_path, deployed, intent, {'device': 4})
    assert events == [] and not (tmp_path/'custody-intent.json').exists()


@pytest.mark.parametrize('device', [0, 4])
def test_post_stop_drain_checks_selected_physical_device_only(monkeypatch, device):
    calls = []
    def query(argv, **kwargs):
        calls.append(argv); return ''
    monkeypatch.setattr(probe.subprocess, 'check_output', query)
    probe.wait_drained(device)
    assert calls == [['nvidia-smi', '-i', str(device), '--query-compute-apps=pid', '--format=csv,noheader,nounits']]


def test_changed_image_source_is_rejected_before_uuid_controller_or_model_calls(tmp_path, monkeypatch):
    from ml.ltx_lab import spec
    tmp_path.chmod(0o700)
    monkeypatch.setattr(probe, 'load', lambda _: {'sources': {'changed.py': 'a'*64}})
    monkeypatch.setattr(probe, 'source_files', lambda: {'source.py': 'b'*64})
    def forbidden(*_a, **_k): pytest.fail('Changed source must block before hardware or model access')
    monkeypatch.setattr(spec, 'verify_base', forbidden)
    monkeypatch.setattr(probe, 'verify_physical_uuid', forbidden)
    monkeypatch.setattr(probe, '_deployment', forbidden)
    with pytest.raises(ValueError, match='PROBE_IMAGE_SOURCE_CHANGED'):
        probe._run_selected(SimpleNamespace(device=0, image_record=tmp_path/'fake-image.json'), tmp_path, {}, {})


def test_cross_device_checkpoint_is_rejected_by_original_config_binding(tmp_path):
    from ml.ltx_lab import spec
    tmp_path.chmod(0o700)
    checkpoint, config, records = checkpoint_fixture(tmp_path)
    other = deepcopy(config); other['physical_device'] = 0
    other['config_digest'] = spec.digest({k: v for k, v in other.items() if k != 'config_digest'})
    assert probe.resume_identity(checkpoint, config, records)['step'] == 1
    with pytest.raises(ValueError, match='CAMPAIGN_CHECKPOINT_BINDING'):
        probe.resume_identity(checkpoint, other, records)


@pytest.mark.parametrize('selector', ['selected', 'void'])
@pytest.mark.parametrize('device', [0, 4])
def test_child_passes_intent_device_to_engine_and_inherited_lock(tmp_path, monkeypatch, device, selector):
    import io
    from ml.native import custody
    from ml.ltx_lab import campaign_engine
    from infra.gpu import ltx_probe_inputs
    intent, env = bindings(device); events = []; receipts = {}; source = {'source.py': 'a'*64}
    if selector == 'void': env['NVIDIA_VISIBLE_DEVICES'] = 'void'
    ffmpeg = tmp_path/'ffmpeg'; ffmpeg.write_bytes(b'fake executable identity')
    intent.update(config_digest='b'*64, dataset_digest='c'*64,
        dataset_input_scope_digest=probe.checksum({}), executor_digest=probe.checksum(source),
        engine_digest='d'*64, ffmpeg_sha256='e'*64, ffmpeg_size_bytes=ffmpeg.stat().st_size)
    config = {'config_digest': 'b'*64, 'dataset_digest': 'c'*64, 'physical_device': device}
    documents = {'/probe/intent.json': intent, '/probe/config.json': config,
        '/probe/records.json': [], '/probe/dataset-input-scope.json': {}}
    monkeypatch.setattr(probe, 'load', lambda p: documents[str(p)])
    monkeypatch.setattr(probe, 'source_files', lambda: source)
    monkeypatch.setattr(probe, 'Path', lambda p: ffmpeg if str(p) == '/usr/local/bin/ffmpeg' else Path(p))
    monkeypatch.setattr(probe, 'file_sha', lambda p: 'd'*64 if str(p).endswith('campaign_engine.py') else 'e'*64)
    monkeypatch.setattr(probe, 'CheckpointStop', lambda *_: None)
    monkeypatch.setattr(probe, 'write', lambda p, v: receipts.update({str(p): v}))
    monkeypatch.setattr(probe.sys, 'stdin', SimpleNamespace(buffer=io.BytesIO(b'{"descriptor":10,"marker_hex":"00"}')))
    for key, value in env.items(): monkeypatch.setenv(key, value)
    monkeypatch.setattr(ltx_probe_inputs, 'verify_snapshot', lambda *_: None)
    monkeypatch.setattr(custody, 'inherited_descriptor', lambda bound, fd, marker: events.append(('lock', bound['device'], bound['path'], fd, marker)))
    monkeypatch.setattr(custody, 'verify_cuda', lambda bound: events.append(('fake_cuda', bound['device'])))
    def engine(*_, **kw):
        events.append(('fake_engine', kw['physical_device'], kw['physical_uuid']))
        return {'config_digest': config['config_digest']}
    monkeypatch.setattr(campaign_engine, 'run', engine)
    probe.child()
    assert events == [('lock', device, f'/shared/gpu{device}.lock', 10, b'\0'),
        ('fake_cuda', device), ('fake_engine', device, UUIDS[device])]
    assert receipts['/output/child-receipt.json']['state'] == 'completed'
    assert receipts['/output/child-receipt.json']['device'] == device


@pytest.mark.parametrize('arguments,device', [([], 4), (['--device', '0', '--gpu-uuid', UUIDS[0]], 0)])
def test_cli_default4_and_explicit0_are_passed_without_live_actions(monkeypatch, capsys, arguments, device):
    seen = []
    monkeypatch.setattr(probe.sys, 'argv', ['probe', 'run', *arguments])
    monkeypatch.setattr(probe, 'run', lambda args: seen.append(args) or {'fake': True})
    assert probe.main() == 0
    assert seen[0].device == device and seen[0].gpu_uuid == UUIDS[device]
    assert capsys.readouterr().out.strip() == '{"fake": true}'


def test_cli_rejects_an_unapproved_device_before_run(monkeypatch):
    monkeypatch.setattr(probe.sys, 'argv', ['probe', 'run', '--device', '1'])
    monkeypatch.setattr(probe, 'run', lambda _: pytest.fail('No live action'))
    with pytest.raises(SystemExit) as failure: probe.main()
    assert failure.value.code == 2


@pytest.mark.parametrize('boundary', ['device_binding', 'mutex_entry'])
def test_parent_early_failure_preserves_sanitized_diagnostic_without_spawning(monkeypatch, boundary):
    from ml.native import custody
    from ml.native.profiles import NativeError
    intent, env = bindings(0); intent['native_action_id'] = 'original-private-operation'
    diagnostics = []
    monkeypatch.setattr(probe, 'load', lambda _: intent)
    monkeypatch.setattr(probe, 'file_sha', lambda _: 'a'*64)
    monkeypatch.setattr(probe, 'write', lambda path, value: diagnostics.append((path, value)))
    for key, value in env.items(): monkeypatch.setenv(key, value)
    def forbidden(*_a, **_k): pytest.fail('An early parent failure must never spawn or signal a child')
    monkeypatch.setattr(probe.subprocess, 'Popen', forbidden)
    monkeypatch.setattr(custody, 'signal_owned', forbidden)
    if boundary == 'device_binding':
        def invalid(*_a, **_k): raise ValueError('private secret exception text')
        monkeypatch.setattr(probe, 'device_custody', invalid)
        monkeypatch.setattr(custody, 'owned_lock', forbidden)
    else:
        @contextmanager
        def locked(*_a, **_k):
            raise NativeError('GPU_DEVICE_FENCED', 'private secret exception text')
            yield  # Keep the same context-manager boundary as the real lock.
        monkeypatch.setattr(custody, 'owned_lock', locked)
    assert probe.container_parent() == 3
    assert len(diagnostics) == 1 and diagnostics[0][0] == '/output/parent-diagnostic.json'
    value = diagnostics[0][1]
    assert value['stage'] == boundary and value['device'] == 0
    assert value['child_spawned'] is value['child_reaped'] is value['forced_termination'] is False
    assert value['error_code'] == ('GPU_DEVICE_FENCED' if boundary == 'mutex_entry' else 'PROBE_PARENT_FAILED')
    assert value['intent_sha256'] == 'a'*64 and value['status_only'] is value['qualification_only'] is True
    assert len(value['frames']) <= 12 and all('/' not in frame['file'] for frame in value['frames'])
    assert 'private secret' not in probe.packed(value).decode()


def test_parent_diagnostic_cannot_replace_an_existing_original_record(tmp_path, monkeypatch):
    original = tmp_path/'parent-diagnostic.json'
    original.write_bytes(b'Original immutable diagnostic bytes.'); original.chmod(0o600)
    write = probe.write
    monkeypatch.setattr(probe, 'load', lambda _: {'device': 0})
    monkeypatch.setattr(probe, 'file_sha', lambda _: 'a'*64)
    monkeypatch.setattr(probe, 'write', lambda _path, value: write(original, value))
    def invalid(*_a, **_k): raise ValueError('PROBE_DEVICE_ENV_CHANGED')
    monkeypatch.setattr(probe, 'device_custody', invalid)
    assert probe.container_parent() == 3
    assert original.read_bytes() == b'Original immutable diagnostic bytes.'
