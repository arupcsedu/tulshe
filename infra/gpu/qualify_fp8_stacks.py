"""One separately approved FP8 request with candidate-only Python stack capture.

Reuses the prior diagnostic's immutable identity, snapshot, pool and restoration
guards. This controller never updates the canonical profile or retries inference.
"""
from __future__ import annotations
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import sys as _launch_policy_sys
_launch_policy_sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from infra.gpu.launch_policy import guard_docker, require_device
import re
import secrets
import shutil
import sys
import threading
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from infra.gpu import qualify_fp8_recovery as base
from services.workers.gpu_device import fenced

INSTRUMENT = ROOT / 'infra/gpu/fp8_diagnostics/sitecustomize.py'
PROFILE = 'fp8-marlin-skipwarmup-8k-native-stacks-v1'
MAX_TRACE_BYTES = 16 * 1024 * 1024

# Runs with -S inside the verified candidate PID namespace. No host PID signaling.
SIGNAL_SCRIPT = r'''
import json,os,signal,sys
from pathlib import Path
root=Path('/runtime/stack-traces');expected=sys.argv[1];rows=[];skipped=0
files=list(root.glob('python-*.json'))
if len(files)>256:raise RuntimeError('REGISTRATION_LIMIT')
if sum(p.stat().st_size for p in root.glob('*.trace'))>16777216:raise RuntimeError('TRACE_BYTE_LIMIT')
for path in sorted(files):
 try:
  if path.is_symlink() or path.stat().st_size>4096:raise ValueError()
  v=json.loads(path.read_text());pid=v['pid'];ticks=v['start_ticks']
  if type(pid)is not int or pid<1 or pid==os.getpid() or v['source_sha256']!=expected or v['signal']!='SIGUSR1':raise ValueError()
  actual=Path('/proc/'+str(pid)+'/stat').read_text().rsplit(')',1)[1].split()[19]
  if actual!=ticks or path.name!='python-'+str(pid)+'-'+ticks+'.json':raise ValueError()
  rows.append({'pid':pid,'start_ticks':ticks})
 except (OSError,ValueError,KeyError,TypeError):skipped+=1
if not rows or len(rows)>16:raise RuntimeError('REGISTERED_PID_LIMIT')
for v in rows if sys.argv[2]=='signal' else []:
 # Recheck identity immediately before signaling the registered handler.
 try:
  descriptor=os.pidfd_open(v['pid'])
  try:
   actual=Path('/proc/'+str(v['pid'])+'/stat').read_text().rsplit(')',1)[1].split()[19]
   if actual!=v['start_ticks']:raise ValueError()
   signal.pidfd_send_signal(descriptor,signal.SIGUSR1)
  finally:os.close(descriptor)
 except (OSError,ValueError):v['signal_delivered']=False
 else:v['signal_delivered']=True
print(json.dumps({'registered_live':len(rows),'stale_or_invalid':skipped,'processes':rows}))
'''


def instrument_plan(plan, folder, run_id):
    candidate = base.candidate_plan(plan, folder, run_id)
    instrumentation = folder / 'instrumentation'
    instrumentation.mkdir(mode=0o700)
    shutil.copyfile(INSTRUMENT, instrumentation / 'sitecustomize.py')
    (instrumentation / 'sitecustomize.py').chmod(0o400)
    candidate['mounts'].append({'source': str(instrumentation), 'destination': '/diagnostics', 'readonly': True})
    candidate['python_path'] = '/diagnostics:' + candidate['python_path']
    candidate['plan_id'] = hashlib.sha256((candidate['plan_id'] + PROFILE + base.sha(INSTRUMENT)).encode()).hexdigest()
    return candidate


def candidate_identity(ident, run_id):
    row = base.inspection(ident)
    base.require(row is not None and row['Id'] == ident and row['Name'] == '/tulshe-fp8-recovery-' + run_id
                 and row['Image'] == base.IMAGE and row['Config']['Labels'].get(base.LABEL) == run_id
                 and row['State']['Running'] is True, 'STACK_CANDIDATE_IDENTITY_CHANGED')
    return row


def isolation(row, candidate, run_id):
    host = row['HostConfig']; env = dict(item.split('=', 1) for item in row['Config']['Env'] if '=' in item)
    mounts = {m['Destination']: m for m in row['Mounts']}
    network = json.loads(base.command(['docker', 'network', 'inspect', candidate['network']]))[0]
    checks = {
        'immutable_expected_image': row['Image'] == base.IMAGE,
        'read_only_root': host.get('ReadonlyRootfs') is True,
        'capabilities_dropped': host.get('CapDrop') == ['ALL'],
        'no_new_privileges': 'no-new-privileges' in host.get('SecurityOpt', []),
        'nonroot_user': row['Config'].get('User') == str(os.getuid()) + ':' + str(os.getgid()) and os.getuid() != 0,
        'one_gpu2': len(host.get('DeviceRequests', [])) == 1 and host['DeviceRequests'][0].get('DeviceIDs') == ['2'],
        'network_internal': network.get('Internal') is True and network.get('Labels', {}).get(base.LABEL) == run_id,
        'no_published_ports': not host.get('PortBindings'),
        'scoped_mounts': set(mounts) == {'/models', '/runtime', '/shared', '/run/cell.token', '/diagnostics'} and
                         all(mounts[m['destination']]['Source'] == m['source'] for m in candidate['mounts']),
        'model_and_token_readonly': not mounts['/models']['RW'] and not mounts['/run/cell.token']['RW'] and not mounts['/diagnostics']['RW'],
        'memory96g': host.get('Memory') == host.get('MemorySwap') == 96 * 1024 ** 3,
        'cpus8': host.get('NanoCpus') == 8 * 10 ** 9,
        'pids2048': host.get('PidsLimit') == 2048,
        'health_generation_disabled': env.get('SGLANG_ENABLE_HEALTH_ENDPOINT_GENERATION') == '0',
        'fp8_marlin_forced': env.get('SGLANG_FORCE_FP8_MARLIN') == '1',
        'offline_weights': env.get('HF_HUB_OFFLINE') == env.get('TRANSFORMERS_OFFLINE') == '1',
    }
    base.require(all(checks.values()) and env.get('PYTHONPATH', '').startswith('/diagnostics:'), 'STACK_ISOLATION_FAILED')
    return {'checks': checks, 'passed': sum(checks.values()), 'failed': sum(not v for v in checks.values()),
            'instrumentation_sha256': base.sha(INSTRUMENT), 'signal_scope': 'Verified candidate container PID namespace only'}


def signal_round(ident, run_id, *, deliver=True):
    candidate_identity(ident, run_id)
    raw = base.command(['docker', 'exec', ident, '/opt/sglang/bin/python3', '-S', '-c', SIGNAL_SCRIPT,
                        base.sha(INSTRUMENT), 'signal' if deliver else 'inspect'], timeout=10)
    result = json.loads(raw)
    base.require(type(result.get('registered_live')) is int and 1 <= result['registered_live'] <= 16, 'STACK_SIGNAL_RECEIPT_INVALID')
    return result


def request_with_capture(address, token, prepared, run_id, ident):
    stop = threading.Event(); rounds = []
    def capture():
        previous = 0
        for offset in (30, 90):
            if stop.wait(offset - previous):
                return
            previous = offset
            try:
                rounds.append({'offset_seconds': offset, **signal_round(ident, run_id)})
            except Exception as error:
                rounds.append({'offset_seconds': offset, 'error_code': str(error) if isinstance(error, base.RecoveryError) else type(error).__name__})
                return
    thread = threading.Thread(target=capture, daemon=True); thread.start()
    try:
        result = base.one_native_stream(address, token, prepared, run_id)
    finally:
        stop.set(); thread.join(timeout=12)
    base.require(not thread.is_alive(), 'STACK_CAPTURE_DID_NOT_CLOSE')
    return result, rounds


def trace_summary(folder):
    root = folder / 'runtime/stack-traces'; rows = []
    files = list(root.glob('*.trace'))
    total = sum(p.stat().st_size for p in files)
    base.require(len(files) <= 256 and total <= MAX_TRACE_BYTES and all(not p.is_symlink() for p in files), 'STACK_TRACE_LIMIT')
    for path in sorted(files):
        raw = path.read_bytes()
        frames = []
        for file, line, function in re.findall(r'File "([^"\n]+)", line ([0-9]+) in ([^\n]+)', raw.decode(errors='replace')):
            frames.append({'file': Path(file).name, 'line': int(line), 'function': function[:160]})
        rows.append({'file': path.name, 'sha256': hashlib.sha256(raw).hexdigest(), 'size_bytes': len(raw),
                     'frames': frames[:512], 'frame_count': len(frames), 'frames_censored': len(frames) > 512})
    return {'private_trace_root': str(root.relative_to(ROOT)), 'files': rows, 'bytes': total,
            'scope': 'Sampled Python call stacks only; C/CUDA execution and kernel attribution remain unmeasured.'}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run', action='store_true')
    parser.add_argument('--output-directory', type=Path, required=True)
    args = parser.parse_args(argv); base.require(args.run, 'EXPLICIT_RUN_REQUIRED')
    require_device(2)
    output = args.output_directory.resolve(); output.mkdir(parents=True, exist_ok=False)
    run_id = secrets.token_hex(8); folder = ROOT / '.data/fp8-stacks' / run_id
    folder.mkdir(parents=True, mode=0o700); (folder / 'runtime/home').mkdir(parents=True)
    token_path = folder / 'candidate.token'; token_path.write_text(secrets.token_hex(32)); token_path.chmod(0o600)
    token = token_path.read_text().strip(); plan = base.canonical_plan()
    original = base.inspection(base.CANONICAL); base.check_canonical(original)
    base.require(original['State']['Running'] is True, 'CANONICAL_MUST_START_HEALTHY')
    ident = original['Id']; fingerprint = base.hardening.fingerprint(original, 2)
    candidate = instrument_plan(plan, folder, run_id)
    config_file = ROOT / '.data/research-runtime.json'; config_bytes = config_file.read_bytes()
    secret = base.hardening.token_bytes(ROOT / '.data/research-runtime.token')
    prepared = base.prepare_native_input(secret)
    record = {'schema_version': '1.0.0', 'started_at': datetime.now(timezone.utc).isoformat(),
              'profile': PROFILE, 'snapshot': base.verify_snapshot(), 'canonical_container_id': ident,
              'image': base.IMAGE, 'canonical_fingerprint_before': fingerprint,
              'canonical_config_sha256_before': hashlib.sha256(config_bytes).hexdigest(),
              'candidate_flags': candidate['flags'], 'prepared_input': prepared, 'actual_explicit_requests': 0,
              'automatic_retries': 0, 'max_output_tokens': 32, 'request_deadline_seconds': 120,
              'maximum_maintenance_seconds': 900, 'canonical_restored': False, 'controls_restored': False,
              'dispatch_before_seconds': 360, 'candidate_startup_deadline_seconds': 180,
              'public_activation': False, 'quality_qualified': False, 'kernel_gpu_seconds': None,
              'source_sha256': base.sha(Path(__file__)), 'base_controller_sha256': base.sha(Path(base.__file__)),
              'instrumentation_sha256': base.sha(INSTRUMENT)}
    saved = {}; stopped = False; candidate_id = None; window = None
    lock = base.hardening.host_lock(plan); maintenance = base.hardening.maintenance(plan)
    entered = False
    try:
        maintenance.__enter__(); entered = True
        base.require(not fenced(lock), 'GPU_DEVICE_FENCED')
        base.pause_model(run_id, saved); base.require(base.hardening.idle(plan), 'RESEARCH_POOL_NOT_DRAINED')
        base.check_canonical(base.inspection(base.CANONICAL), ident)
        window = time.monotonic(); stopped = True
        print('STOPPING_EXACT_CANONICAL_GPU2_FOR_STACK_CAPTURE', flush=True)
        base.command(['docker', 'stop', '-t', '20', ident], timeout=35)
        base.require_empty_gpu(); base.require(not fenced(lock), 'GPU_DEVICE_FENCED')
        base.command(['docker', 'network', 'create', '--internal', '--label', base.LABEL + '=' + run_id, candidate['network']])
        candidate_id = base.command(['docker', *base.launch_args(candidate, run_id)], timeout=30).strip()
        live = candidate_identity(candidate_id, run_id)
        record['candidate_container_id'] = candidate_id
        record['isolation'] = isolation(live, candidate, run_id)
        address = 'http://' + live['NetworkSettings']['Networks'][candidate['network']]['IPAddress'] + ':8000'
        record['candidate_ready'] = base.await_ready(address, token, candidate_id, timeout=180)
        base.require(record['candidate_ready']['model_ids'] == [base.MODEL_ID], 'CANDIDATE_MODEL_ALIAS_CHANGED')
        record['hardware_ready'] = base.gpu_snapshot()
        record['registered_before_request'] = signal_round(candidate_id, run_id, deliver=False)
        base.require(record['registered_before_request']['registered_live'] >= 2, 'WORKER_STACK_REGISTRATION_MISSING')
        # Leave at least540s for the sole120s request, bounded cleanup and the
        # existing180s BF16 readiness deadline plus control restoration.
        base.require(time.monotonic() - window < 360, 'STACK_REQUEST_WINDOW_EXHAUSTED')
        print('INSTRUMENTED_CANDIDATE_READY_SENDING_ONE_NATIVE_REQUEST', flush=True)
        record['actual_explicit_requests'] = 1
        record['stream'], record['capture_rounds'] = request_with_capture(address, token, prepared, run_id, candidate_id)
        record['hardware_after_request'] = base.gpu_snapshot()
    except Exception as error:
        record['error_code'] = str(error) if isinstance(error, base.RecoveryError) else type(error).__name__
    finally:
        try:
            base.cleanup_candidate(candidate, candidate_id, run_id, token, secret, folder, record)
        except Exception as error:
            record['cleanup_error_code'] = str(error) if isinstance(error, base.RecoveryError) else type(error).__name__
        if stopped:
            try:
                print('RESTORING_EXACT_CANONICAL_GPU2', flush=True)
                record['restoration'] = base.restore_canonical(ident, fingerprint, config_file, config_bytes, secret, lock)
                record['canonical_restored'] = True; record['canonical_config_sha256_after'] = base.sha(config_file)
            except Exception as error:
                record['restore_error_code'] = str(error) if isinstance(error, base.RecoveryError) else type(error).__name__
        else:
            record['canonical_restored'] = True
        if saved and record['canonical_restored']:
            try:
                base.restore_control(saved, run_id); record['controls_restored'] = True
            except Exception as error:
                record['control_restore_error'] = str(error) if isinstance(error, base.RecoveryError) else type(error).__name__
        elif not saved:
            record['controls_restored'] = True
        try:
            record['traces'] = trace_summary(folder)
        except Exception as error:
            record['trace_error_code'] = str(error) if isinstance(error, base.RecoveryError) else type(error).__name__
        record['window_seconds'] = time.monotonic() - window if window is not None else 0
        record['within_maintenance_budget'] = record['window_seconds'] <= 900
        record['completed_at'] = datetime.now(timezone.utc).isoformat()
        try:
            (output / 'result.json').write_text(json.dumps(record, indent=2) + '\n')
            shutil.copyfile(Path(__file__), output / 'executed-controller.py')
            shutil.copyfile(Path(base.__file__), output / 'executed-base-controller.py')
            shutil.copyfile(INSTRUMENT, output / 'executed-sitecustomize.py')
        finally:
            if entered:
                maintenance.__exit__(None, None, None)
        print(json.dumps({key: record[key] for key in ('canonical_restored', 'controls_restored', 'window_seconds', 'actual_explicit_requests')}), flush=True)
    base.require(record['canonical_restored'] and record['controls_restored'] and record['within_maintenance_budget'], 'CANONICAL_RESTORATION_INCOMPLETE')
    base.require(record.get('stream', {}).get('state') == 'completed', 'FP8_INFERENCE_NOT_VERIFIED')


if __name__ == '__main__':
    main()
