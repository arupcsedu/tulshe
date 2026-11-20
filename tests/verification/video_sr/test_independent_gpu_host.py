"""Independent fake GPU controller adversaries; no GPU, Docker, or model calls."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from infra.gpu import qualify_video_sr as host
from infra.gpu import qualify_video_sr_worker as worker
from tests.verification.video_sr.test_independent_host import CID, RUN, UUID, row_for


def gpu_row(folder):
    row = row_for(folder)
    row['Name'] = '/tulshe-video-sr-gpu-' + RUN
    row['HostConfig']['Runtime'] = 'nvidia'
    row['HostConfig']['DeviceRequests'] = [{'Driver': 'nvidia', 'DeviceIDs': ['4'], 'Capabilities': [['gpu']]}]
    row['Mounts'].append({'Type': 'bind', 'Source': str(host.DEVICE_LOCK.parent), 'Destination': '/shared', 'RW': True})
    return row


@pytest.mark.parametrize('change', ['gpu3', 'all-gpus', 'wrong-runtime', 'foreign-lock', 'readonly-lock', 'extra-mount', 'model-writable', 'published-port'])
def test_gpu_isolation_refuses_other_devices_or_scope(tmp_path, change):
    row = gpu_row(tmp_path)
    if change == 'gpu3': row['HostConfig']['DeviceRequests'][0]['DeviceIDs'] = ['3']
    elif change == 'all-gpus': row['HostConfig']['DeviceRequests'][0]['DeviceIDs'] = ['0', '1', '2', '4']
    elif change == 'wrong-runtime': row['HostConfig']['Runtime'] = 'unknown-runtime'
    elif change == 'foreign-lock': row['Mounts'][-1]['Source'] = '/foreign/locks'
    elif change == 'readonly-lock': row['Mounts'][-1]['RW'] = False
    elif change == 'extra-mount': row['Mounts'].append({'Type': 'bind', 'Source': '/tmp', 'Destination': '/extra', 'RW': True})
    elif change == 'model-writable': row['Mounts'][0]['RW'] = True
    else: row['HostConfig']['PortBindings'] = {'8000/tcp': [{'HostPort': '8000'}]}
    with pytest.raises(RuntimeError): host.gpu_isolation(row, tmp_path)


def test_gpu_launch_is_one_exact_gpu4_offline_readonly_source_scope(tmp_path):
    args = host.gpu_launch(tmp_path, 'tulshe-video-sr-gpu-' + RUN)
    assert args[args.index('--gpus') + 1] == 'device=4'
    assert args[args.index('--network') + 1] == 'none'
    assert '--privileged' not in args and '--publish' not in args and '-p' not in args
    assert args[-3:] == ['/worker.py', '--phase', 'gpu']
    assert worker.IMAGE in args and 'CUDA_VISIBLE_DEVICES=0' in args
    assert 'TORCHINDUCTOR_AUTOTUNE_IN_SUBPROC=0' in args
    mounts = [args[index + 1] for index, value in enumerate(args) if value == '--mount']
    assert len(mounts) == 6 and sum(value.endswith(',readonly') for value in mounts) == 4


@pytest.fixture
def fake_gpu(tmp_path, monkeypatch):
    from infra.gpu import resident_hardening
    root = tmp_path / 'project'; root.mkdir()
    source = tmp_path / 'frozen-worker.py'; source.write_bytes(Path(worker.__file__).read_bytes())
    lock = tmp_path / 'locks/gpu4.lock'; lock.parent.mkdir()
    monkeypatch.setattr(host, 'ROOT', root); monkeypatch.setattr(host, 'SOURCE', source); monkeypatch.setattr(host, 'DEVICE_LOCK', lock)
    monkeypatch.setattr(host, 'verify_snapshot', lambda *_args: {'all_file_hashes_verified': True})
    monkeypatch.setattr(host, 'source_lineage', lambda _output: {'independent_fake_lineage': True})
    request = {**worker.FIXED, 'run_id': RUN, 'gpu_uuid': UUID, 'worker_sha256': worker.sha(source)}
    cpu = {'passed': True, 'request_scope': request, 'worker_sha256': request['worker_sha256'],
           'controller_sha256': worker.sha(Path(host.__file__)), 'worker_result': {
               'state': 'cpu_compatible', 'request_scope': request, 'worker_sha256': request['worker_sha256'],
               'allocator_configuration': {'environment': 'expandable_segments:True', 'backend': 'native', 'cuda_graphs': False}}}
    cpu_file = tmp_path / 'cpu.json'; cpu_file.write_text(json.dumps(cpu))
    folder = root / '.data/video-sr' / RUN / 'gpu'; output = tmp_path / 'gpu-result'
    state = {'mode': None, 'row': None, 'runs': 0, 'removed': 0, 'paused': 0, 'restored': 0,
             'maintenance_enter': 0, 'maintenance_exit': 0, 'clock': 0., 'samples': 0,
             'inventory_calls': 0, 'events': [], 'drift': False, 'kill_times': []}
    inventory = {f'canonical-{index}': {'id': str(index), 'image': 'pinned', 'configuration_sha256': 'unchanged'} for index in range(11)}
    def current_inventory():
        state['inventory_calls'] += 1
        value = deepcopy(inventory)
        if state['mode'] == 'resident-drift' and state['inventory_calls'] >= 3: value['canonical-0']['configuration_sha256'] = 'changed'
        return value
    monkeypatch.setattr(host, 'canonical_inventory', current_inventory)
    class Maintenance:
        def __enter__(self): state['maintenance_enter'] += 1
        def __exit__(self, *args): state['maintenance_exit'] += 1
    monkeypatch.setattr(resident_hardening, 'private_json', lambda _path: [{'cell': 'tulshe-video-gpu4'}])
    monkeypatch.setattr(resident_hardening, 'maintenance', lambda _plan: Maintenance())
    def pause(run, saved):
        assert run == RUN; state['paused'] += 1; saved['fixture'] = {'unchanged_previous_control': True}
    def restore(saved, run):
        assert saved and run == RUN; state['restored'] += 1
        if state['mode'] == 'cleanup-overrun': state['clock'] = 901.
        if state['mode'] == 'control-restore-failure': raise RuntimeError('MODEL_CONTROL_CHANGED_DURING_SR')
    def drained():
        if state['mode'] == 'not-drained': raise RuntimeError('GPU4_ADMISSION_NOT_DRAINED')
    monkeypatch.setattr(host, 'pause_models', pause); monkeypatch.setattr(host, 'restore_models', restore); monkeypatch.setattr(host, 'require_drained', drained)
    def sample():
        state['samples'] += 1
        return {'index': 4, 'uuid': 'GPU-' + '0' * 36 if state['mode'] == 'wrong-uuid' else UUID,
                'name': 'NVIDIA A100-SXM4-80GB', 'total_mib': 81153, 'used_mib': 44000,
                'free_mib': 33 * 1024 if state['mode'] == 'initial-headroom' else
                            1024 if state['mode'] == 'live-headroom' and state['samples'] > 1 else 35 * 1024,
                'utilization_percent': 0}
    monkeypatch.setattr(host, 'device_sample', sample)
    def sleep(_seconds):
        if state['mode'] in {'cooperative825', 'force850'} and state['row'] and state['row']['State']['Running']:
            state['clock'] += 75
    monkeypatch.setattr(host, 'time', SimpleNamespace(monotonic=lambda: state['clock'], sleep=sleep, time=lambda: 1.))
    original_sha = worker.sha
    def sha(path):
        if state['mode'] == 'controller-drift' and state['drift'] and Path(path) == Path(host.__file__): return '0' * 64
        return original_sha(path)
    monkeypatch.setattr(worker, 'sha', sha)
    def decode(path, result):
        state['drift'] = True
        if state['mode'] == 'worker-drift': source.write_bytes(source.read_bytes() + b'\n# synthetic source drift\n')
        return {'_sandbox': {'full_decode': True}, 'independent_fake_decode': True}
    monkeypatch.setattr(host, 'decode_result', decode)
    def inspect(ident):
        return deepcopy(state['row']) if state['row'] and ident in {CID, 'tulshe-video-sr-gpu-' + RUN} else None
    def command(args, *, timeout=30):
        state['events'].append(list(args))
        if args[:3] == ['docker', 'run', '-d']:
            state['runs'] += 1; state['row'] = gpu_row(folder)
            mode = state['mode']; running = mode in {'deadline', 'live-headroom', 'lost-run-ack', 'kill-failure', 'remove-failure', 'cooperative825', 'force850'}
            state['row']['State']['Running'] = running
            if mode == 'wrong-image': state['row']['Image'] = 'sha256:' + '0' * 64
            result = {'state': 'processing' if running else 'completed', 'request_scope': deepcopy(request),
                      'worker_sha256': request['worker_sha256'], 'cuda_synchronized_before_release': not running,
                      'allocator_configuration': {'environment': 'expandable_segments:True', 'backend': 'native', 'cuda_graphs': False,
                                                  'effective_settings': {'expandable_segments': True}}}
            if mode == 'result-source': result['worker_sha256'] = '0' * 64
            if mode == 'result-scope': result['request_scope']['maximum_seconds'] = 901
            (folder / 'runtime/result.json').write_text(json.dumps(result))
            if mode in {'deadline', 'kill-failure', 'remove-failure'}: state['clock'] = 901.
            if mode == 'cooperative825': state['clock'] = 826.
            if mode == 'force850': state['clock'] = 851.
            if mode == 'lost-run-ack': raise TimeoutError('Synthetic lost Docker-run acknowledgment')
            return CID + '\n'
        if args[:2] == ['docker', 'kill']:
            assert args[-1] == CID
            state['kill_times'].append((state['clock'], '--signal=SIGINT' in args))
            if state['mode'] == 'cooperative825' and '--signal=SIGINT' in args:
                state['row']['State']['Running'] = False
                result = json.loads((folder / 'runtime/result.json').read_text())
                result.update(state='failed_or_unsupported', cuda_synchronized_before_release=True)
                (folder / 'runtime/result.json').write_text(json.dumps(result))
            if '--signal=SIGINT' not in args:
                if state['mode'] == 'kill-failure': raise RuntimeError('SYNTHETIC_KILL_ACK_FAILURE')
                state['row']['State']['Running'] = False
            return ''
        if args[:2] == ['docker', 'logs']:
            assert not state['row']['State']['Running'], 'Running CUDA candidate must stop before slow log collection'
            return 'Independent fake GPU process log\n'
        if args[:3] == ['docker', 'rm', '-f']:
            assert args[-1] == CID
            if state['mode'] == 'remove-failure': raise RuntimeError('SYNTHETIC_REMOVE_FAILURE')
            state['removed'] += 1; state['row'] = None; return ''
        raise AssertionError('Unexpected command: ' + repr(args))
    monkeypatch.setattr(host, 'inspect', inspect); monkeypatch.setattr(host, 'command', command)
    return state, cpu_file, output, lock


@pytest.mark.parametrize('mode', [None, 'initial-headroom', 'wrong-uuid', 'not-drained', 'wrong-image',
                                 'result-source', 'result-scope', 'worker-drift', 'controller-drift',
                                 'deadline', 'live-headroom', 'lost-run-ack', 'kill-failure',
                                 'remove-failure', 'resident-drift', 'control-restore-failure', 'cleanup-overrun', 'cooperative825', 'force850'])
def test_gpu_controller_never_retries_and_restores_only_owned_scope_on_failure(fake_gpu, mode):
    state, cpu_file, output, lock = fake_gpu
    state['mode'] = mode
    if mode is None: host.gpu_proof(cpu_file, output)
    else:
        with pytest.raises(RuntimeError): host.gpu_proof(cpu_file, output)
    result = json.loads((output / 'result.json').read_text())
    assert result['passed'] is (mode is None)
    assert state['maintenance_enter'] == state['maintenance_exit'] == 1
    assert state['paused'] == state['restored'] == 1
    assert state['runs'] == (0 if mode in {'initial-headroom', 'wrong-uuid', 'not-drained'} else 1)
    assert result['resident_cells_preserved'] is (mode != 'resident-drift')
    assert result['controls_restored'] is (mode != 'control-restore-failure')
    if mode not in {'wrong-image', 'remove-failure'}:
        assert state['row'] is None
    if mode in {'deadline', 'live-headroom', 'lost-run-ack', 'kill-failure', 'remove-failure', 'force850'}:
        assert Path(str(lock) + '.poison').is_file() and result['unconfirmed_drain_fenced'] is True
    if mode == 'cooperative825':
        assert state['kill_times'] == [(826., True)] and result['device_fenced'] is False
    if mode == 'force850':
        assert state['kill_times'] == [(851., True), (851., False)]
    # The persistent per-CPU-proof GPU folder blocks a second admission after
    # any outcome. A new output directory cannot replay that inference intent.
    with pytest.raises(RuntimeError, match='GPU_ATTEMPT_ALREADY_RECORDED|CPU_GATE_STALE'):
        host.gpu_proof(cpu_file, output.with_name('second-attempt'))
    assert state['runs'] <= 1
