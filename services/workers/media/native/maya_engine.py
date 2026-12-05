"""CPU-only parent and one fenced, offline Bengali stock-voice CUDA child."""
from contextlib import nullcontext
import gc
import hashlib
import json
import os
from pathlib import Path
import queue
import re
import signal
import subprocess
import sys
import threading
import time

from . import maya, maya_profiling
from .maya_custody import _device_custody, _identity, _signal_owned
from .validation import MediaError, validate_wav

ROOTS = {'model': '/models/model', 'mimi': '/models/mimi', 'code': '/models/code'}
ASSETS = '/run/maya-assets.json'
ENGINE_DRAINED = True


def _generate(body, path, gpu_uuid, cancelled, profiling=None):
    global ENGINE_DRAINED
    toolchain = maya.runtime_toolchain()
    os.environ['CC'] = toolchain['compiler_path']
    assets = maya.strict_json(maya.read_private(ASSETS, 2 * 1024**2))
    pins = maya.verify_assets(assets, ROOTS)
    maya.need(all(body[k] == v for k, v in pins.items()), 'CHILD_RELEASE_CHANGED')
    params = maya.settings(body['prompt'], body['parameters'])
    maya.need(body['wheel_manifest_sha256'] == maya.WHEEL_SHA256
              and hashlib.sha256(Path('/opt/maya-wheel-manifest.json').read_bytes()).hexdigest()
              == maya.WHEEL_SHA256, 'RUNTIME_VERSION_CHANGED')
    maya.need(all(os.getenv(k) == '1' for k in ('HF_HUB_OFFLINE', 'TRANSFORMERS_OFFLINE')), 'OFFLINE_REQUIRED')
    if cancelled():
        raise InterruptedError('Cancelled before model import')
    import torch
    torch.set_num_threads(1)
    torch.set_num_interop_threads(1)
    maya.need(torch.__version__.split('+')[0] == '2.8.0' and torch.version.cuda == '12.8', 'RUNTIME_VERSION_CHANGED')
    maya.need(torch.cuda.device_count() == 1 and torch.cuda.get_device_capability(0) == (8, 0), 'A100_REQUIRED')
    properties = torch.cuda.get_device_properties(0)
    observed = str(properties.uuid)
    observed = observed if observed.startswith('GPU-') else 'GPU-' + observed
    maya.need(observed == gpu_uuid and 'A100' in properties.name, 'PHYSICAL_GPU_IDENTITY_CHANGED')
    maya.need(torch.cuda.mem_get_info(0)[0] >= maya.MIN_FREE_BYTES, 'GPU_HEADROOM')
    torch.cuda.set_per_process_memory_fraction(maya.MAX_TORCH_BYTES / properties.total_memory)
    torch.cuda.reset_peak_memory_stats()

    def forbidden(*_args, **_kwargs):
        raise MediaError('OFFLINE_ASSETS_ONLY', 'Only reviewed local safetensors and named stock voices are permitted.')
    torch.load = forbidden  # No .pt/DCP/ECAPA fallback, including weights_only pickle.
    import huggingface_hub
    huggingface_hub.hf_hub_download = forbidden
    huggingface_hub.snapshot_download = forbidden
    os.environ['MAYA3_BACKBONE_FROM_CONFIG'] = '1'
    for location in (Path(ROOTS['model']) / 'backbone/config.json',
                     Path(ROOTS['model']) / 'backbone/tokenizer_config.json', Path(ROOTS['mimi']) / 'config.json'):
        configuration = maya.strict_json(location.read_bytes())
        maya.need(not configuration.get('auto_map'), 'REMOTE_CODE_FORBIDDEN')
    sys.path.insert(0, ROOTS['code'])
    from maya3.api import Maya3TTS
    from maya3.engine import Engine, EngineConfig
    from maya3.prompt import Voice, NamedSpeakerBuilder
    metadata = maya.strict_json((Path(ROOTS['model']) / 'voices/voices.json').read_bytes())
    maya.stock_voice_records(metadata)
    # An explicit INDEX FILE bypasses load_s3's directory model.pt precedence.
    index = Path(ROOTS['model']) / 'model.safetensors.index.json'
    content = maya.strict_json(index.read_bytes())
    approved = {r['path'] for r in assets['model']['files'] if r['path'].endswith('.safetensors')}
    maya.need(type(content.get('weight_map')) is dict and set(content['weight_map'].values()) == approved,
              'SAFETENSORS_INDEX_CHANGED')
    engine = None
    request = None
    started = time.monotonic()
    chunks = []
    samples = 0
    end = None
    if profiling is not None:
        profiling.start(torch, pins, toolchain)
    phase = profiling.phase if profiling is not None else lambda _name: nullcontext()
    try:
        # Construction itself allocates CUDA and may fail part way through.
        # No known Engine object means its teardown cannot be certified.
        ENGINE_DRAINED = False
        with phase('load'):
            engine = Engine(str(index), ROOTS['model'] + '/backbone', ROOTS['mimi'],
                            EngineConfig(max_seats=1, capacity=1024, max_admit_per_tick=1, seed=params['seed']),
                            device='cuda:0', model_config=ROOTS['model'] + '/maya3_config.json', log=lambda *_a: None)
        with phase('warmup'):
            for name in maya.VOICES:
                engine.registry.add(Voice(name, 'named', builder=NamedSpeakerBuilder(), meta={'name': name}), replace=False)
            tts = Maya3TTS(engine, ecapa_dir=None)  # No hub.resolve and no speaker encoder.
            maya.need(tts._ecapa is None, 'SPEAKER_ENCODER_FORBIDDEN')
        with phase('generation'):
            events = queue.Queue(maxsize=1024)
            text = tts._prep_text(body['prompt'], 'bn', True)
            request = engine.submit(text, 'bn', engine.registry.get(params['voice']),
                                    on_event=lambda kind, value: events.put_nowait((kind, value)),
                                    max_frames=params['duration_seconds'] * 25 // 2,
                                    split=False, sampling={'seed': params['seed']})
            while end is None:
                if cancelled() or time.monotonic() - started >= maya.EXECUTION_SECONDS - 90:
                    raise InterruptedError('Bengali speech stopped before its bounded completion')
                try:
                    kind, value = events.get(timeout=.05)
                except queue.Empty:
                    maya.need(engine.failed is None, 'NATIVE_GENERATION_FAILED')
                    continue
                if kind == 'audio':
                    import numpy as np
                    audio = np.asarray(value)
                    maya.need(audio.dtype == np.int16 and audio.ndim == 1 and audio.size > 0, 'MALFORMED_OUTPUT')
                    samples += int(audio.size)
                    maya.need(samples <= 24000 * params['duration_seconds'], 'DURATION_EXCEEDED')
                    chunks.append(audio.astype('<i2', copy=False).tobytes())
                elif kind == 'end':
                    maya.need(isinstance(value, dict), 'MALFORMED_OUTPUT')
                    end = value
                else:
                    raise MediaError('NATIVE_GENERATION_FAILED', 'The original Bengali speech request did not complete.')
            maya.need(samples >= 2400 and tts._ecapa is None, 'EMPTY_AUDIO')
            import wave
            with wave.open(str(path), 'wb') as stream:
                stream.setnchannels(1)
                stream.setsampwidth(2)
                stream.setframerate(24000)
                stream.writeframes(b''.join(chunks))
            checked = validate_wav(Path(path).read_bytes(), duration_seconds=params['duration_seconds'])
            return {**checked, **pins, 'wheel_manifest_sha256': maya.WHEEL_SHA256,
                    'voice': params['voice'], 'language': 'bn', 'seed': params['seed'],
                    'engineering_only': True, 'human_reviewed': False, 'quality_qualified': False,
                    'physical_gpu_uuid': observed, 'physical_device': 4, 'logical_cuda_device': 0,
                    'duration_limit_seconds': params['duration_seconds'], 'stock_named_voice': True,
                    'speaker_embedding_used': False, 'reference_audio_used': False, 'input_training_included': False,
                    'generation_chains': 1, 'completion_seconds': time.monotonic() - started,
                    'torch_peak_allocated_bytes': torch.cuda.max_memory_allocated(),
                    'torch_peak_reserved_bytes': torch.cuda.max_memory_reserved(),
                    'toolchain_manifest_sha256': toolchain['system_manifest_sha256'],
                    'compiler_sha256': toolchain['compiler_sha256'],
                    'native_finish_reason': str(end.get('reason', 'unknown'))[:80],
                    'text_completion_qualified': False, 'license': 'Apache-2.0 Maya/code; CC-BY-4.0 Mimi attribution retained'}
    finally:
        primary = sys.exc_info()
        if profiling is None:
            if request is not None:
                request.cancel()
            if engine is not None:
                engine.close()
                maya.need(engine._thread is None or not engine._thread.is_alive(), 'ENGINE_THREAD_DRAIN_UNCONFIRMED')
                ENGINE_DRAINED = True
        else:
            # Optional profiling boundaries must never prevent mandatory model
            # cleanup. A failed boundary makes measurement null, independently
            # of the actual Engine/CUDA/profiler drain predicates below.
            cleanup = boundary = (None, None, None)
            scope = None
            entered = False
            try:
                try:
                    scope = phase('teardown')
                    scope.__enter__()
                    entered = True
                except BaseException:
                    boundary = sys.exc_info()
                try:
                    if request is not None:
                        request.cancel()
                except BaseException:
                    cleanup = sys.exc_info()
                try:
                    if engine is not None:
                        engine.close()
                        maya.need(engine._thread is None or not engine._thread.is_alive(), 'ENGINE_THREAD_DRAIN_UNCONFIRMED')
                        ENGINE_DRAINED = True
                except BaseException:
                    if cleanup[0] is None:
                        cleanup = sys.exc_info()
                finally:
                    if entered:
                        try:
                            scope.__exit__(*(primary if primary[0] is not None else cleanup))
                        except BaseException:
                            boundary = sys.exc_info()
            finally:
                completion = primary if primary[0] is not None else cleanup if cleanup[0] is not None else boundary
                try:
                    profiling.finish(completion)
                except BaseException:
                    if primary[0] is None:
                        raise
            if primary[0] is None and cleanup[0] is not None:
                raise cleanup[1].with_traceback(cleanup[2])
            if primary[0] is None and isinstance(boundary[1], (KeyboardInterrupt, SystemExit)):
                raise boundary[1].with_traceback(boundary[2])


class NativeMayaGenerator:
    suffix = '.wav'
    capability_id = maya.CAPABILITY

    def __init__(self, runtime_digest):
        maya.need(type(runtime_digest) is str and runtime_digest.startswith('sha256:')
                  and maya.sha(runtime_digest[7:]), 'RUNTIME_PIN')
        self.runtime_digest = runtime_digest
        self.toolchain = maya.runtime_toolchain()
        self.assets = maya.strict_json(maya.read_private(ASSETS, 2 * 1024**2))
        self.pins = maya.verify_assets(self.assets, ROOTS)
        self.wheel_sha = hashlib.sha256(Path('/opt/maya-wheel-manifest.json').read_bytes()).hexdigest()
        maya.need(self.wheel_sha == maya.WHEEL_SHA256, 'RUNTIME_VERSION_CHANGED')
        self.lock = threading.Lock()
        self.active = False

    def health(self):
        from services.workers.gpu_device import fenced
        blocked = fenced('/shared/gpu4.lock')
        return {'ready': not blocked, 'device_fenced': blocked, 'capability_id': maya.CAPABILITY,
                'model_id': maya.MODEL, 'release_id': maya.RELEASE, 'upstream_revision': maya.REVISION,
                **self.pins, 'adapter_digest': maya.source_digest(), 'runtime_image_digest': self.runtime_digest,
                'wheel_manifest_sha256': self.wheel_sha, 'toolchain_ready': True,
                'toolchain_manifest_sha256': self.toolchain['system_manifest_sha256'],
                'resource_pool_id': 'gpu-media', 'max_execution_seconds': maya.EXECUTION_SECONDS,
                'languages': ['bn'], 'voices': list(maya.VOICES), 'reference_audio': False,
                'engineering_only': True, 'human_reviewed': False,
                'resident_model_loads': 0, 'models_loaded': False, 'active_child': self.active, 'qualified': False}

    def validate(self, body):
        maya.need(not body.get('lyrics') and not body.get('style'), 'UNSUPPORTED_OPTION')
        maya.need(body.get('capability_id') == maya.CAPABILITY, 'UNSUPPORTED_CAPABILITY')
        return maya.settings(body.get('prompt'), body.get('parameters'))

    def generate_job(self, body, path, *, cancelled):
        params = self.validate(body)
        maya.need(os.getenv('TULSHE_MEDIA_GPU_LOCK') == '/shared/gpu4.lock', 'DEVICE_LOCK_SCOPE')
        uuid = os.getenv('TULSHE_MAYA_GPU_UUID', '')
        maya.need(re.fullmatch(r'GPU-[a-f0-9-]{36}', uuid) and 'torch' not in sys.modules, 'CPU_PARENT_REQUIRED')
        maya.need(self.lock.acquire(blocking=False), 'GPU_BUSY')
        self.active = True
        process = identity = None
        result = {}
        original_result = None
        selection = None
        reaped = forced = sent = False
        supervision_reason = None
        drain_error = None
        started = time.monotonic()
        try:
            path = Path(path)
            raw = path.parent / ('raw-' + path.stem)
            raw.mkdir(mode=0o700, exist_ok=False)
            output, receipt = raw / 'output.wav', raw / 'result.json'
            # The durable Store schema stays closed; these pins are internal.
            request = {**body, **self.pins, 'wheel_manifest_sha256': self.wheel_sha}
            selection = maya_profiling.select(body, uuid, self.runtime_digest, self.pins, self.toolchain)
            envelope = {'body': request, 'gpu_uuid': uuid}
            if selection is not None:
                envelope['profiling'] = selection
            payload = maya.packed(envelope)
            maya.need(len(payload) <= 16000, 'CHILD_INPUT_BOUND')
            scope = hashlib.sha256(payload).hexdigest()
            maya_profiling.claim(selection, payload)

            def drain_confirmed():
                return (reaped and result.get('scope_sha256') == scope
                          and result.get('adapter_digest') == maya.source_digest()
                          and result.get('cuda_synchronized_before_exit') is True
                          and (selection is None or process is None or maya_profiling.checked_parent_result(
                              result.get('kernel_profile'), selection, scope, identity)))

            def drained():
                nonlocal drain_error
                if drain_confirmed(): return
                details = {'child_reaped': reaped, 'forced_exit': forced, 'cuda_synchronized_before_exit': False,
                           'parent_supervision_reason': supervision_reason or 'source-error'}
                primary = sys.exc_info()[1]
                if primary is not None and primary is not drain_error:
                    # Preserve a real parent/model error while still throwing
                    # from the unchanged custody callback, retaining the fence.
                    try: primary.details = {**getattr(primary, 'details', {}), **details}
                    except Exception: pass
                    raise primary
                if drain_error is None:
                    drain_error = MediaError('CHILD_CUDA_DRAIN_UNCONFIRMED', 'The child CUDA drain was not confirmed.')
                    drain_error.details = details
                raise drain_error

            with _device_custody(cancelled, drained) as descriptor:
                try:
                    if cancelled():
                        supervision_reason = 'cancel'
                        raise InterruptedError('Cancelled before the native child')
                    process = subprocess.Popen([sys.executable, '-m', __name__, '--child',
                                                '--output', str(output), '--result', str(receipt)],
                                               stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                               start_new_session=True, close_fds=True, pass_fds=(descriptor,),
                                               env={**os.environ, 'TULSHE_MAYA_LOCK_FD': str(descriptor)})
                    identity = _identity(process)
                    process.stdin.write(payload)
                    process.stdin.close()
                    while process.poll() is None:
                        elapsed = time.monotonic() - started
                        if maya_profiling.finalization_expired(selection, scope, identity):
                            forced = True
                            supervision_reason = 'finalization_deadline'
                            _signal_owned(process, identity, signal.SIGKILL)
                            break
                        if not sent and (cancelled() or elapsed >= maya.EXECUTION_SECONDS - 75):
                            (raw / 'cancel').touch()
                            if (raw / 'ready').is_file() or elapsed >= maya.EXECUTION_SECONDS - 75:
                                sent = True
                                supervision_reason = 'cancel' if cancelled() else 'native_deadline'
                                _signal_owned(process, identity, signal.SIGINT)
                        if elapsed >= maya.EXECUTION_SECONDS - 50:
                            forced = True
                            supervision_reason = 'native_deadline'
                            _signal_owned(process, identity, signal.SIGKILL)
                            break
                        time.sleep(.1)
                    process.wait(timeout=10)
                    reaped = True
                except BaseException:
                    supervision_reason = supervision_reason or 'source-error'
                    raise
                finally:
                    primary_before_cleanup = sys.exc_info()
                    cleanup_error = None
                    try:
                        if process is not None and process.poll() is None:
                            forced = True
                            supervision_reason = supervision_reason or 'signal'
                            _signal_owned(process, identity, signal.SIGKILL)
                            process.wait(timeout=10)
                            reaped = True
                    except BaseException:
                        cleanup_error = sys.exc_info()
                        supervision_reason = supervision_reason or 'source-error'
                    try:
                        if receipt.exists():
                            original_result = maya_profiling.private_read(receipt)
                            parsed = maya.strict_json(original_result)
                            maya.need(type(parsed) is dict, 'MALFORMED_OUTPUT')
                            result = parsed
                        if process is None:
                            reaped = True
                            result = {'scope_sha256': scope, 'adapter_digest': maya.source_digest(),
                                      'cuda_synchronized_before_exit': True}
                        elif original_result is None:
                            supervision_reason = supervision_reason or 'source-error'
                    except BaseException:
                        supervision_reason = supervision_reason or 'source-error'
                        cleanup_error = cleanup_error or sys.exc_info()
                    finally:
                        if selection is not None:
                            try:
                                maya_profiling.retain_result(selection, result, identity, scope,
                                    original_raw=original_result, artifact=output if result.get('state') == 'completed' else None,
                                    reaped=reaped, forced=forced, supervision_reason=supervision_reason,
                                    drain_confirmed=bool(drain_confirmed()))
                            except Exception:
                                # Optional diagnostics cannot replace a valid
                                # artifact, primary error or existing GPU fence.
                                try: print('MAYA_PROFILE_PARENT_RESULT_RETENTION_FAILED', flush=True)
                                except Exception: pass
                    if primary_before_cleanup[0] is None and cleanup_error is not None:
                        raise cleanup_error[1].with_traceback(cleanup_error[2])
                drained()
                if cancelled() or result.get('state') == 'cancelled':
                    raise InterruptedError('The native Bengali request was cancelled')
                if forced or process is None or process.returncode != 0 or result.get('state') != 'completed':
                    error = MediaError('NATIVE_GENERATION_FAILED', 'The original Bengali attempt failed without replay.')
                    error.details = {key: str(result.get(key, 'unknown'))[:100]
                                     for key in ('error_class', 'error_code')}
                    error.details.update(child_reaped=reaped, forced_exit=forced,
                                         cuda_synchronized_before_exit=result.get('cuda_synchronized_before_exit') is True,
                                         parent_supervision_reason=supervision_reason)
                    raise error
                metadata = result.get('metadata')
                maya.need(isinstance(metadata, dict), 'MALFORMED_OUTPUT')
                remaining = started + maya.EXECUTION_SECONDS - time.monotonic()
                maya.need(remaining > 1, 'ATTEMPT_UNKNOWN')
                checked = maya.validate_audio(output, duration_seconds=params['duration_seconds'], expected=metadata,
                                              cancelled=cancelled, timeout=min(45, remaining))
                maya.need(time.monotonic() < started + maya.EXECUTION_SECONDS, 'ATTEMPT_UNKNOWN')
                if cancelled():
                    raise InterruptedError('Cancelled before speech quarantine')
                output.replace(path)
                return {**metadata, **checked, 'child_execution': {**identity, 'reaped': True, 'forced': False,
                        'cuda_synchronized_before_exit': True}, 'cuda_synchronized_before_release': True}
        finally:
            self.active = False
            self.lock.release()


def _child(output, receipt):
    import fcntl
    maya.need(output.parent == receipt.parent and output.parent.parent == Path('/runtime/attempts')
              and re.fullmatch('raw-[a-f0-9]{64}', output.parent.name)
              and output.name == 'output.wav' and receipt.name == 'result.json', 'CHILD_PATH_SCOPE')
    fd = int(os.environ['TULSHE_MAYA_LOCK_FD'])
    maya.need(Path(f'/proc/self/fd/{fd}').resolve() == Path('/shared/gpu4.lock'), 'INHERITED_DEVICE_LOCK_REQUIRED')
    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    maya.need(Path('/shared/gpu4.lock.poison').is_file(), 'DURABLE_DEVICE_CUSTODY_REQUIRED')
    raw = sys.stdin.buffer.read(16001)
    maya.need(len(raw) <= 16000, 'CHILD_INPUT_BOUND')
    envelope = maya.strict_json(raw)
    maya.need(isinstance(envelope, dict) and set(envelope) in ({'body', 'gpu_uuid'}, {'body', 'gpu_uuid', 'profiling'}), 'CHILD_INPUT_FIELDS')
    maya.need(('profiling' in envelope) == (os.getenv(maya_profiling.FLAG) == '1'), 'KERNEL_PROFILE_CHILD_SCOPE')
    body = envelope['body']
    maya.settings(body['prompt'], body['parameters'])
    maya.need(body['model_id'] == maya.MODEL and body['release_id'] == maya.RELEASE
              and body['adapter_digest'] == maya.source_digest(), 'CHILD_RELEASE_CHANGED')
    result = {'scope_sha256': hashlib.sha256(raw).hexdigest(), 'adapter_digest': maya.source_digest(),
              'state': 'failed', 'cuda_synchronized_before_exit': False}
    (output.parent / 'ready').write_text(result['scope_sha256'])
    profiling = None
    try:
        if 'profiling' in envelope:
            profiling = maya_profiling.Session(body, raw, envelope['profiling'])
        metadata = _generate(body, output, envelope['gpu_uuid'], lambda: (output.parent / 'cancel').exists(), profiling=profiling)
        if profiling is not None:
            state = profiling.result()
            maya.need(state['profiler_drained'] and state['cuda_drained'], 'PROFILER_DRAIN_UNCONFIRMED')
        result.update(state='completed', metadata={**metadata, 'schema_version': '1.0.0', 'model_id': maya.MODEL,
                      'release_id': maya.RELEASE, 'upstream_revision': maya.REVISION, 'capability_id': maya.CAPABILITY,
                      'runtime_image_digest': body['runtime_image_digest'], 'adapter_digest': maya.source_digest(),
                      'engine': 'maya3-native-stock', 'synthetic': False, 'qualified': False,
                      'environment_profile': 'gpu-staging'})
    except BaseException as error:
        result.update(state='cancelled' if isinstance(error, (KeyboardInterrupt, InterruptedError)) else 'failed',
                      error_class=type(error).__name__, error_code=getattr(error, 'code', 'NATIVE_GENERATION_FAILED'))
        output.unlink(missing_ok=True)
    finally:
        gc.collect()
        try:
            torch = sys.modules.get('torch')
            if torch is not None and torch.cuda.is_initialized():
                torch.cuda.synchronize()
            if profiling is not None:
                result['kernel_profile'] = profiling.result()
            result['cuda_synchronized_before_exit'] = ENGINE_DRAINED and (profiling is None or (
                result['kernel_profile']['profiler_drained'] and result['kernel_profile']['cuda_drained']))
        except BaseException:
            result['cuda_synchronized_before_exit'] = False
        receipt.write_bytes(maya.packed(result))
        receipt.chmod(0o600)
    return result['cuda_synchronized_before_exit']


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument('--child', action='store_true', required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--result', type=Path, required=True)
    args = parser.parse_args()
    sys.exit(0 if _child(args.output, args.result) else 1)
