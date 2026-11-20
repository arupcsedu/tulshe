"""Fake-Docker CPU controller scope/isolation/cleanup regressions; no model call."""
from copy import deepcopy
import json
import os
from pathlib import Path

import pytest

from infra.gpu import qualify_video_sr as host
from infra.gpu import qualify_video_sr_worker as worker

UUID = 'GPU-65be4c86-ba09-d1e9-808c-982249492645'
RUN = 'c' * 16
CID = 'd' * 64


def row_for(folder):
    return {'Id': CID, 'Name': '/tulshe-video-sr-cpu-' + RUN, 'Image': worker.IMAGE,
            'Config': {'User': f'{os.getuid()}:{os.getgid()}', 'Labels': {host.LABEL: RUN}},
            'HostConfig': {'Runtime': 'runc', 'DeviceRequests': [], 'Devices': [], 'PortBindings': {},
                           'NetworkMode': 'none', 'ReadonlyRootfs': True, 'Privileged': False,
                           'CapDrop': ['ALL'], 'SecurityOpt': ['no-new-privileges'],
                           'Memory': 96 * 1024 ** 3, 'MemorySwap': 96 * 1024 ** 3,
                           'NanoCpus': 8 * 10 ** 9, 'PidsLimit': 512},
            'State': {'Running': False, 'ExitCode': 0},
            'Mounts': [{'Type': 'bind', 'Source': str(source), 'Destination': target, 'RW': writable}
                       for source, target, writable in [
                           (host.BASE, '/models/base', False), (host.SR, '/models/sr', False),
                           (folder / 'worker.py', '/worker.py', False),
                           (folder / 'request.json', '/run/request.json', False),
                           (folder / 'runtime', '/runtime', True)]]}


@pytest.mark.parametrize('change', ['duplicate-mount', 'runtime-readonly', 'input-writable', 'volume-type', 'gpu-device', 'published-port', 'foreign-model-path'])
def test_cpu_isolation_rejects_ambiguous_or_privileged_mount_device_configuration(tmp_path, change):
    row = row_for(tmp_path)
    if change == 'duplicate-mount': row['Mounts'].append(deepcopy(row['Mounts'][0]))
    elif change == 'runtime-readonly': row['Mounts'][-1]['RW'] = False
    elif change == 'input-writable': row['Mounts'][0]['RW'] = True
    elif change == 'volume-type': row['Mounts'][0]['Type'] = 'volume'
    elif change == 'gpu-device': row['HostConfig']['Devices'] = [{'PathOnHost': '/dev/nvidia0', 'PathInContainer': '/dev/nvidia0'}]
    elif change == 'published-port': row['HostConfig']['PortBindings'] = {'8000/tcp': [{'HostPort': '8000'}]}
    else: row['Mounts'][0]['Source'] = '/foreign/model'
    with pytest.raises(RuntimeError, match='CPU_ISOLATION_FAILED'):
        host.cpu_isolation(row, tmp_path)


def test_cpu_launch_pins_one_image_and_no_gpu_network_or_unbounded_mounts(tmp_path):
    args = host.cpu_launch(tmp_path, 'tulshe-video-sr-cpu-' + RUN)
    assert args[:3] == ['docker', 'run', '-d']
    assert '--gpus' not in args and args[args.index('--runtime') + 1] == 'runc'
    assert args[args.index('--network') + 1] == 'none'
    assert worker.IMAGE in args and args[-2:] == ['--phase', 'cpu']
    mounts = [args[index + 1] for index, value in enumerate(args) if value == '--mount']
    assert len(mounts) == 5 and sum(value.endswith(',readonly') for value in mounts) == 4
    assert all(value.startswith('type=bind,src=') for value in mounts)
    assert 'NVIDIA_VISIBLE_DEVICES=void' in args and 'HF_HUB_OFFLINE=1' in args and 'TRANSFORMERS_OFFLINE=1' in args


@pytest.mark.parametrize('mutation', [None, 'worker-source', 'request-scope', 'result-state', 'container-exit', 'lost-run-ack'])
def test_cpu_result_scope_failure_never_passes_and_owned_candidate_is_removed(tmp_path, monkeypatch, mutation):
    root = tmp_path / 'project'; root.mkdir(); output = tmp_path / 'receipt'
    folder = root / '.data/video-sr' / RUN
    monkeypatch.setattr(host, 'ROOT', root)
    monkeypatch.setattr(host.secrets, 'token_hex', lambda count: RUN)
    monkeypatch.setattr(host, 'verify_snapshot', lambda *args: {'all_file_hashes_verified': True})
    monkeypatch.setattr(host, 'source_lineage', lambda _output: {'independent_fake_lineage': True})
    state = {'row': None, 'runs': 0, 'removed': 0}
    def inspect(ident):
        return deepcopy(state['row']) if state['row'] and ident in {CID, 'tulshe-video-sr-cpu-' + RUN} else None
    def command(args, *, timeout=30):
        if args[0] == 'nvidia-smi': return UUID + '\n'
        if args[:3] == ['docker', 'run', '-d']:
            state['runs'] += 1; state['row'] = row_for(folder)
            scope = json.loads((folder / 'request.json').read_text())
            result = {'state': 'cpu_compatible', 'worker_sha256': scope['worker_sha256'],
                      'request_scope': deepcopy(scope), 'generation_chains': 0, 'cuda_initialized': False,
                      'allocator_configuration': {'environment': 'expandable_segments:True', 'backend': 'native', 'cuda_graphs': False}}
            if mutation == 'worker-source': result['worker_sha256'] = '0' * 64
            elif mutation == 'request-scope': result['request_scope']['maximum_seconds'] = 901
            elif mutation == 'result-state': result['state'] = 'failed_or_unsupported'
            elif mutation == 'container-exit': state['row']['State']['ExitCode'] = 1
            (folder / 'runtime/result.json').write_text(json.dumps(result))
            if mutation == 'lost-run-ack': raise TimeoutError('Synthetic ambiguous Docker-run acknowledgment')
            return CID + '\n'
        if args[:2] == ['docker', 'logs']: return 'Independent fake CPU process log\n'
        if args[:3] == ['docker', 'rm', '-f']:
            assert args[-1] == CID; state['removed'] += 1; state['row'] = None; return ''
        raise AssertionError('Unexpected command ' + repr(args))
    monkeypatch.setattr(host, 'inspect', inspect); monkeypatch.setattr(host, 'command', command)
    if mutation is None:
        host.cpu_proof(output)
    else:
        with pytest.raises(RuntimeError): host.cpu_proof(output)
    receipt = json.loads((output / 'result.json').read_text())
    assert receipt['passed'] is (mutation is None)
    assert state == {'row': None, 'runs': 1, 'removed': 1}
    assert (output / 'executed-worker.py').is_file()
