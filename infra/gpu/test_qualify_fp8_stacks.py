"""Candidate identity, signal registration and restoration without GPU calls."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time
from unittest.mock import Mock

import pytest

from infra.gpu import qualify_fp8_stacks as stacks
from infra.gpu.test_fp8_recovery import plan, canonical


@pytest.fixture(autouse=True)
def historical_gpu2_fixture(monkeypatch):
    # CPU fakes retain the old diagnostic's physical assignment and no GPU access.
    monkeypatch.setenv('TULSHE_GPU_PROFILE', 'legacy-four-a100')


@pytest.mark.parametrize('mutation', [
    lambda row: row.update(Name='/' + stacks.base.CANONICAL),
    lambda row: row.update(Id='f' * 64),
    lambda row: row.update(Image='sha256:' + 'f' * 64),
    lambda row: row['Config']['Labels'].update({stacks.base.LABEL: 'f' * 16}),
    lambda row: row['State'].update(Running=False),
])
def test_foreign_or_canonical_process_is_never_signaled(monkeypatch, mutation):
    ident = 'a' * 64; run = 'b' * 16
    row = {'Id': ident, 'Name': '/tulshe-fp8-recovery-' + run, 'Image': stacks.base.IMAGE,
           'Config': {'Labels': {stacks.base.LABEL: run}}, 'State': {'Running': True}}
    mutation(row); command = Mock()
    monkeypatch.setattr(stacks.base, 'inspection', lambda _ident: row)
    monkeypatch.setattr(stacks.base, 'command', command)
    with pytest.raises(stacks.base.RecoveryError):
        stacks.signal_round(ident, run)
    command.assert_not_called()


def test_instrumentation_is_readonly_and_prior_flags_and_plan_remain_fixed(tmp_path):
    original = plan(tmp_path); flags = stacks.base.candidate_plan(original, tmp_path, 'a' * 16)['flags']
    candidate = stacks.instrument_plan(original, tmp_path, 'a' * 16)
    assert candidate['flags'] == flags and original['python_path'] == '/opt/tulshe'
    added = candidate['mounts'][-1]
    assert added['destination'] == '/diagnostics' and added['readonly'] is True
    assert (Path(added['source']) / 'sitecustomize.py').read_bytes() == stacks.INSTRUMENT.read_bytes()
    assert candidate['python_path'] == '/diagnostics:/opt/tulshe'
    args = stacks.base.launch_args(candidate, 'a' * 16)
    assert '--gpus' in args and args[args.index('--gpus') + 1] == 'device=2'
    assert stacks.base.IMAGE in args


def test_real_cpu_handler_and_fork_child_write_separate_private_stacks(tmp_path):
    traces = tmp_path / 'traces'; ready = tmp_path / 'ready.json'
    code = r'''
import json,os,time
from pathlib import Path
child=os.fork()
if child==0:
 while True:time.sleep(.01)
Path(os.environ['TEST_READY']).write_text(json.dumps({'parent':os.getpid(),'child':child}))
while True:time.sleep(.01)
'''
    env = dict(os.environ, PYTHONPATH=str(stacks.INSTRUMENT.parent),
               TULSHE_FAULT_TRACE_ROOT=str(traces), TEST_READY=str(ready))
    process = subprocess.Popen([sys.executable, '-c', code], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, start_new_session=True)
    try:
        deadline = time.monotonic() + 5
        while not ready.exists() and time.monotonic() < deadline:
            time.sleep(.01)
        assert ready.exists()
        ids = json.loads(ready.read_text())
        while len(list(traces.glob('*.json'))) < 2 and time.monotonic() < deadline:
            time.sleep(.01)
        markers = [json.loads(path.read_text()) for path in traces.glob('*.json')]
        assert {row['pid'] for row in markers} == set(ids.values())
        for row in markers:
            assert row['source_sha256'] == stacks.base.sha(stacks.INSTRUMENT)
        # A stale registration names this pytest process but has the wrong
        # start tick. The actual namespace signal helper must refuse it.
        (traces / ('python-' + str(os.getpid()) + '-0.json')).write_text(json.dumps(
            {'pid': os.getpid(), 'start_ticks': '0', 'signal': 'SIGUSR1',
             'source_sha256': stacks.base.sha(stacks.INSTRUMENT)}))
        script = stacks.SIGNAL_SCRIPT.replace("Path('/runtime/stack-traces')", 'Path(' + repr(str(traces)) + ')')
        capture = subprocess.run([sys.executable, '-S', '-c', script, stacks.base.sha(stacks.INSTRUMENT), 'signal'],
                                 capture_output=True, text=True, timeout=3, check=True)
        receipt = json.loads(capture.stdout)
        assert receipt['registered_live'] == 2 and receipt['stale_or_invalid'] == 1
        assert {row['pid'] for row in receipt['processes']} == set(ids.values())
        assert all(row['signal_delivered'] for row in receipt['processes'])
        while not all(path.stat().st_size for path in traces.glob('*.trace')) and time.monotonic() < deadline:
            time.sleep(.01)
        for path in traces.glob('*.trace'):
            text = path.read_text()
            assert 'File "<string>"' in text and 'TEST_READY' not in text and 'PYTHONPATH' not in text
            assert path.stat().st_mode & 0o077 == 0
    finally:
        os.killpg(process.pid, signal.SIGKILL); process.wait(timeout=3)
        if process.stderr:
            process.stderr.close()


def test_fast_terminal_request_never_signals_or_retries(monkeypatch):
    call = Mock(return_value={'state': 'completed'}); capture = Mock()
    monkeypatch.setattr(stacks.base, 'one_native_stream', call)
    monkeypatch.setattr(stacks, 'signal_round', capture)
    result, rounds = stacks.request_with_capture('http://private:8000', 'secret', {}, 'b' * 16, 'a' * 64)
    assert result == {'state': 'completed'} and rounds == []
    assert call.call_count == 1; capture.assert_not_called()


def test_trace_metadata_omits_parent_paths_and_bounds_frames(tmp_path, monkeypatch):
    monkeypatch.setattr(stacks, 'ROOT', tmp_path)
    root = tmp_path / 'candidate/runtime/stack-traces'; root.mkdir(parents=True)
    path = root / 'python-1-99.trace'
    path.write_text('  File "/private/operator/path/model_runner.py", line 123 in forward\n' * 520)
    summary = stacks.trace_summary(tmp_path / 'candidate')
    value = summary['files'][0]
    assert value['frames_censored'] is True and len(value['frames']) == 512 and value['frame_count'] == 520
    assert '/private/operator' not in json.dumps(summary)
    assert value['frames'][0] == {'file': 'model_runner.py', 'line': 123, 'function': 'forward'}


def test_cleanup_error_still_restores_exact_canonical_and_controls(tmp_path, monkeypatch):
    monkeypatch.setattr(stacks, 'ROOT', tmp_path)
    data = tmp_path / '.data'; data.mkdir()
    (data / 'research-runtime.json').write_text('{}')
    (data / 'research-runtime.token').write_text('s' * 32)
    (data / 'research-runtime.token').chmod(0o600)
    monkeypatch.setattr(stacks.base, 'canonical_plan', lambda: plan(tmp_path))
    monkeypatch.setattr(stacks.base, 'inspection', lambda _ident: canonical())
    monkeypatch.setattr(stacks.base.hardening, 'fingerprint', lambda *_a: 'fingerprint')
    monkeypatch.setattr(stacks.base.hardening, 'host_lock', lambda *_a: tmp_path / 'gpu2.lock')
    events = []
    @contextmanager
    def maintenance(_plan):
        events.append('entered')
        try:
            yield
        finally:
            events.append('exited')
    monkeypatch.setattr(stacks.base.hardening, 'maintenance', maintenance)
    monkeypatch.setattr(stacks.base.hardening, 'idle', lambda _plan: True)
    monkeypatch.setattr(stacks, 'fenced', lambda _path: False)
    monkeypatch.setattr(stacks.base, 'prepare_native_input', lambda _secret: {'input_ids': [1], 'input_tokens': 1})
    monkeypatch.setattr(stacks.base, 'verify_snapshot', lambda: {'all_file_hashes_verified': True})
    monkeypatch.setattr(stacks.base, 'require_empty_gpu', lambda: None)
    monkeypatch.setattr(stacks.base, 'pause_model', lambda _run, saved: saved.update(old=None))
    monkeypatch.setattr(stacks.base, 'restore_control', lambda *_a: events.append('controls_restored'))
    monkeypatch.setattr(stacks.base, 'restore_canonical', lambda *_a: events.append('canonical_restored') or {'model_ids': ['Qwen/Qwen3.8-27B']})
    monkeypatch.setattr(stacks.base, 'cleanup_candidate', Mock(side_effect=RuntimeError('synthetic cleanup error')))
    monkeypatch.setattr(stacks.base, 'command', lambda *_a, **_k: 'candidate-id')
    monkeypatch.setattr(stacks, 'candidate_identity', lambda *_a: {'NetworkSettings': {'Networks': {'tulshe-fp8-recovery-' + '1' * 16: {'IPAddress': '172.20.0.2'}}}})
    monkeypatch.setattr(stacks, 'isolation', lambda *_a: {'passed': 16})
    monkeypatch.setattr(stacks.secrets, 'token_hex', lambda count: '1' * (2 * count))
    monkeypatch.setattr(stacks.base, 'await_ready', lambda *_a, **_k: {'model_ids': [stacks.base.MODEL_ID]})
    monkeypatch.setattr(stacks.base, 'gpu_snapshot', lambda: {'index': 2})
    monkeypatch.setattr(stacks, 'signal_round', lambda *_a, **_k: {'registered_live': 2})
    request = Mock(return_value=({'state': 'failed_or_uncertain'}, []))
    monkeypatch.setattr(stacks, 'request_with_capture', request)
    output = tmp_path / 'result'
    with pytest.raises(stacks.base.RecoveryError, match='FP8_INFERENCE_NOT_VERIFIED'):
        stacks.main(['--run', '--output-directory', str(output)])
    result = json.loads((output / 'result.json').read_text())
    assert result['canonical_restored'] is True and result['controls_restored'] is True
    assert result['cleanup_error_code'] == 'RuntimeError' and request.call_count == 1
    assert events == ['entered', 'canonical_restored', 'controls_restored', 'exited']
