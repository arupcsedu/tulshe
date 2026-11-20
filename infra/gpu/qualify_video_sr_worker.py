"""Offline one-shot base+SR qualification worker; never an application adapter."""
from __future__ import annotations
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import time
import traceback

BASE_MODEL = 'kandinskylab/Kandinsky-6.0-Lite-distill-5s-Diffusers'
BASE_REVISION = '4c487e8b4aeeb9059e5a77905aa2ddb59ec28f81'
BASE_CHECKPOINT = '621637cdcb802269d61656707c06d5f7411dce73ee31fb3fbfb48daf165fc560'
SR_MODEL = 'kandinskylab/Kandinsky-6.0-VSR-distilled2steps-5s-Diffusers'
SR_REVISION = '3d6672923a4dfcd387961864654e123dd53b8ee4'
SR_CHECKPOINT = 'b0832608205fd60fd7bda7811cc5a4aae47c83c262fcfb3114fe091a073c11c4'
IMAGE = 'sha256:e3786343524994ac89040b248ff381d6ca711918c527ae750e0a9fc2e1c00649'
CUDA_DRAINED = False
GPU_PROGRESS = {'generation_chains_started': 0, 'base_evaluations': 0, 'sr_evaluations': 0}
PROMPT = 'An original blue paper sailboat drifting on calm clear water, soft ripples and gentle water sounds. No people, speech, logos or text.'
FIXED = {'schema_version': '1.0.0', 'base_model_id': BASE_MODEL, 'base_revision': BASE_REVISION,
         'experiment_profile': 'base-sr-upscaled720-native-expandable-v1',
         'allocator_conf': 'expandable_segments:True', 'cuda_graphs': False,
         'base_checkpoint_digest': BASE_CHECKPOINT, 'sr_model_id': SR_MODEL, 'sr_revision': SR_REVISION,
         'sr_checkpoint_digest': SR_CHECKPOINT, 'runtime_image_digest': IMAGE, 'prompt': PROMPT,
         'prompt_license': 'CC0-1.0 original qualification fixture', 'seed': 42,
         'base_width': 768, 'base_height': 432, 'frames': 121, 'fps': 24,
         'base_steps': 10, 'guidance_scale': 1.0, 'sr_scale': 2, 'sr_steps': 2,
         'tile_batch_size': 1, 'min_overlap': .2, 'output_width': 1280, 'output_height': 720,
         'maximum_seconds': 900, 'maximum_torch_bytes': 28 * 1024 ** 3,
         'minimum_live_free_bytes': 2 * 1024 ** 3}


def sha(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def require(value, code):
    if not value:
        raise RuntimeError(code)


class CompatibilityError(RuntimeError):
    def __init__(self, code, details):
        super().__init__(code)
        self.details = details


def validate_request(value):
    require(isinstance(value, dict) and set(value) == set(FIXED) | {'run_id', 'gpu_uuid', 'worker_sha256'}, 'REQUEST_FIELDS')
    require(all(value.get(key) == expected and type(value[key]) is type(expected) for key, expected in FIXED.items()), 'FIXED_PROFILE_CHANGED')
    require(isinstance(value['run_id'], str) and re.fullmatch(r'[a-f0-9]{16}', value['run_id']), 'REQUEST_ID')
    require(isinstance(value['gpu_uuid'], str) and re.fullmatch(r'GPU-[a-f0-9-]{36}', value['gpu_uuid']), 'GPU_IDENTITY')
    require(value['worker_sha256'] == sha(Path(__file__)), 'WORKER_SOURCE_CHANGED')
    return value


def physical_uuid(properties):
    value = str(properties.uuid)
    value = value if value.startswith('GPU-') else 'GPU-' + value
    require(re.fullmatch(r'GPU-[a-f0-9-]{36}', value), 'PHYSICAL_GPU_UUID_FORMAT')
    return value


def snapshot(folder, model, revision, expected):
    folder = Path(folder); manifest = json.loads((folder / 'snapshot-manifest.json').read_text())
    rows = manifest['files']
    packed = json.dumps(rows, sort_keys=True, separators=(',', ':')).encode()
    require(manifest['model_id'] == model and manifest['upstream_revision'] == revision and
            manifest['checkpoint_digest'] == expected == hashlib.sha256(packed).hexdigest(), 'CHECKPOINT_IDENTITY')
    # The host hashes every byte before this process is launched. Recheck scoped
    # regular files/size here without doubling the900s CUDA-window disk work.
    for row in rows:
        path = folder / row['path']
        require(path.resolve().is_relative_to(folder.resolve()) and not path.is_symlink() and
                path.is_file() and path.stat().st_size == row['size_bytes'], 'CHECKPOINT_FILE')
    return {'model_id': model, 'revision': revision, 'checkpoint_digest': expected, 'files': len(rows)}


def load_sr(folder):
    """Strict CPU state-dict gate; no missing/random or mismatched parameters."""
    import torch
    from diffusers import (Kandinsky6SRPipeline, Kandinsky6SRTransformer3DModel,
                           Kandinsky6SRVAE, Kandinsky6SRLatentUpscalerBank, PiflowScheduler)
    components = {}; information = {}
    for name, klass in [('transformer', Kandinsky6SRTransformer3DModel),
                        ('vae', Kandinsky6SRVAE), ('latent_upscaler', Kandinsky6SRLatentUpscalerBank)]:
        model, detail = klass.from_pretrained(str(Path(folder) / name), torch_dtype=torch.bfloat16,
                                             local_files_only=True, output_loading_info=True)
        problems = {key: detail.get(key, []) for key in ('missing_keys', 'unexpected_keys', 'mismatched_keys', 'error_msgs')}
        if any(problems.values()):
            raise CompatibilityError('SR_COMPONENT_KEYS_' + name.upper(),
                                     {'component': name, 'counts': {k: len(v) for k, v in problems.items()},
                                      'samples': {k: [str(item)[:200] for item in v[:32]] for k, v in problems.items()}})
        information[name] = {'class': klass.__name__, 'loading_info': problems,
                             'parameters': sum(p.numel() for p in model.parameters()),
                             'parameter_bytes': sum(p.numel() * p.element_size() for p in model.parameters()),
                             'effective_config': dict(model.config)}
        components[name] = model
    scheduler = PiflowScheduler.from_pretrained(str(Path(folder) / 'scheduler'), local_files_only=True)
    require(scheduler.config.nfe == 2 and scheduler.config.shift == 3.5, 'SR_SCHEDULER_CHANGED')
    scheduler.set_timesteps(2, device='cpu')
    require(len(scheduler.timesteps) == 2, 'SR_SCHEDULER_EVALUATIONS')
    pipe = Kandinsky6SRPipeline(**components, scheduler=scheduler)
    require(pipe.vae_scale_factor_spatial == 16 and pipe.vae_scale_factor_temporal == 4 and
            tuple(pipe.transformer_tile_sizes) == ((512, 512), (512, 768), (768, 512)), 'SR_GEOMETRY_CHANGED')
    information['scheduler'] = {'class': type(scheduler).__name__, 'evaluations': 2, 'shift': 3.5}
    return pipe, information


def install_compile_guard(torch_module=None, module=None):
    if torch_module is None:
        import torch as torch_module
    if module is None:
        from diffusers.models.transformers import transformer_kandinsky6_sr as module
    torch_module._dynamo.config.suppress_errors = False
    def forbidden():
        raise RuntimeError('SR_DENSE_EAGER_FORBIDDEN')
    module._warn_uncompiled_flex_attention = forbidden


def allocator_configuration(torch_module=None):
    """Bind the separately authorized allocator experiment before CUDA work."""
    require(os.environ.get('PYTORCH_ALLOC_CONF') == FIXED['allocator_conf'], 'ALLOCATOR_ENV_CHANGED')
    require(not os.environ.get('PYTORCH_CUDA_ALLOC_CONF'), 'AMBIGUOUS_ALLOCATOR_ENV')
    if torch_module is None:
        import torch as torch_module
        import torch._inductor.config
    require(torch_module.cuda.memory.get_allocator_backend() == 'native', 'NATIVE_ALLOCATOR_REQUIRED')
    # FX fullgraph compilation remains enabled; CUDA graph capture is a separate
    # setting and must stay off, as in the original executed image defaults.
    torch_module._inductor.config.triton.cudagraphs = False
    require(torch_module._inductor.config.triton.cudagraphs is False, 'CUDA_GRAPHS_FORBIDDEN')
    return {'environment': os.environ['PYTORCH_ALLOC_CONF'], 'backend': 'native', 'cuda_graphs': False}


def allocator_diagnostics(torch_module=None):
    """No device initialization, tensor operations, addresses or prompt data."""
    torch_module = torch_module or sys.modules.get('torch')
    result = {'environment': os.environ.get('PYTORCH_ALLOC_CONF'), 'cuda_initialized': False}
    if torch_module is None or not torch_module.cuda.is_initialized():
        return result
    result['cuda_initialized'] = True
    try:
        result['backend'] = torch_module.cuda.memory.get_allocator_backend()
        result['cuda_graphs'] = torch_module._inductor.config.triton.cudagraphs
        statistics = torch_module.cuda.memory_stats()
        fields = [name + '.' + suffix for name in ('allocated_bytes.all', 'reserved_bytes.all',
                  'inactive_split_bytes.all', 'active_bytes.all', 'requested_bytes.all')
                  for suffix in ('current', 'peak')] + ['num_alloc_retries', 'num_ooms']
        result['statistics'] = {key: int(statistics[key]) for key in fields if key in statistics}
        snapshot = torch_module.cuda.memory._snapshot()
        settings = snapshot.get('allocator_settings', {})
        result['allocator_settings'] = {key: settings[key] for key in
            ('PYTORCH_CUDA_ALLOC_CONF', 'expandable_segments', 'max_split_size', 'garbage_collection_threshold')
            if key in settings}
        result['segment_count'] = len(snapshot.get('segments', []))
        result['expandable_segment_count'] = sum(s.get('is_expandable') is True for s in snapshot.get('segments', []))
    except Exception as error:
        result['diagnostic_error_class'] = type(error).__name__
    return result


def require_effective_allocator(torch_module=None):
    configuration = allocator_configuration(torch_module)
    diagnostics = allocator_diagnostics(torch_module)
    require(diagnostics.get('backend') == 'native' and diagnostics.get('cuda_graphs') is False and
            diagnostics.get('allocator_settings', {}).get('expandable_segments') is True,
            'EXPANDABLE_ALLOCATOR_NOT_EFFECTIVE')
    return {**configuration, 'effective_settings': diagnostics['allocator_settings']}


def frame_signature(array):
    import numpy as np
    value = np.ascontiguousarray(array)
    return {'shape': list(value.shape), 'dtype': str(value.dtype),
            'sha256': hashlib.sha256(memoryview(value).cast('B')).hexdigest()}


def encode_generated_video(frames, audio, sample_rate, path):
    """The pinned encoder requires Torch audio even for NumPy pipeline output."""
    import numpy as np
    import torch
    from diffusers.utils import encode_video
    samples = torch.from_numpy(np.ascontiguousarray(audio)).float()
    if samples.ndim == 1:
        samples = samples[None]
    encode_video(frames, fps=24, output_path=str(path), audio=samples, audio_sample_rate=sample_rate)


def cpu_gate(request):
    import torch
    require(not torch.cuda.is_initialized() and not Path('/dev/nvidia0').exists(), 'CPU_GATE_GPU_VISIBLE')
    started = time.monotonic(); pipe, info = load_sr('/models/sr')
    require(not torch.cuda.is_initialized(), 'CPU_GATE_INITIALIZED_CUDA')
    configuration = allocator_configuration()
    require(not torch.cuda.is_initialized(), 'CPU_GATE_INITIALIZED_CUDA')
    return {'state': 'cpu_compatible', 'component_loading': info, 'wall_seconds': time.monotonic() - started,
            'cuda_initialized': False, 'generation_chains': 0, 'allocator_configuration': configuration}


def generate(request):
    global CUDA_DRAINED
    CUDA_DRAINED = False
    GPU_PROGRESS.clear()
    GPU_PROGRESS.update(generation_chains_started=0, base_evaluations=0, sr_evaluations=0)
    import gc
    import numpy as np
    import torch
    from PIL import Image
    from diffusers import Kandinsky6TI2VAPipeline
    from services.workers import gpu_device

    started = time.monotonic(); telemetry = []; calls = {'base': 0, 'sr': 0}
    def guard(phase):
        require(not Path('/runtime/cancel').exists(), 'CHAIN_CANCELLED')
        require(time.monotonic() - started < request['maximum_seconds'], 'CHAIN_DEADLINE')
        free, total = torch.cuda.mem_get_info()
        require(free >= request['minimum_live_free_bytes'], 'DEVICE_HEADROOM')
        require(torch.cuda.memory_reserved() <= request['maximum_torch_bytes'], 'TORCH_CAP_EXCEEDED')
        if len(telemetry) < 512:
            telemetry.append({'phase': phase, 'seconds': time.monotonic() - started,
                              'device_free_bytes': int(free), 'torch_allocated_bytes': torch.cuda.memory_allocated(),
                              'torch_reserved_bytes': torch.cuda.memory_reserved()})
        GPU_PROGRESS.update(phase=phase, seconds=time.monotonic() - started, observations=telemetry)
    def forward_guard(phase):
        def hook(_module, _args):
            guard(phase)
            if phase in calls:
                calls[phase] += 1
                GPU_PROGRESS[phase + '_evaluations'] = calls[phase]
                require(calls[phase] <= (10 if phase == 'base' else 12), 'UNEXPECTED_MODEL_EVALUATIONS')
        return hook

    def drain():
        global CUDA_DRAINED
        torch.cuda.synchronize()
        CUDA_DRAINED = True
    with gpu_device.serial('/shared/gpu4.lock', timeout=3, synchronize=drain):
        require(torch.cuda.device_count() == 1, 'ONE_VISIBLE_GPU_REQUIRED')
        props = torch.cuda.get_device_properties(0)
        require(physical_uuid(props).lower() == request['gpu_uuid'].lower() and 'A100' in props.name, 'PHYSICAL_GPU_CHANGED')
        torch.cuda.set_per_process_memory_fraction(request['maximum_torch_bytes'] / props.total_memory, device=0)
        torch.cuda.reset_peak_memory_stats()
        allocation = require_effective_allocator()
        GPU_PROGRESS['allocator_configuration'] = allocation
        guard('before_model_load')
        base = Kandinsky6TI2VAPipeline.from_pretrained('/models/base', torch_dtype=torch.bfloat16, local_files_only=True)
        base.enable_model_cpu_offload(gpu_id=0)
        hooks = [base.transformer.register_forward_pre_hook(forward_guard('base'))]
        for name in ('text_encoder', 'text_encoder_2', 'vocoder'):
            hooks.append(getattr(base, name).register_forward_pre_hook(forward_guard('base_' + name)))
        hooks.append(base.vae.decoder.register_forward_pre_hook(forward_guard('base_decode')))
        def step(_pipe, index, _time, values):
            guard('base_step_' + str(index)); return values
        guard('base_ready')
        GPU_PROGRESS['generation_chains_started'] = 1
        output = base(prompt=request['prompt'], width=768, height=432, num_frames=121, frame_rate=24,
                      num_inference_steps=10, guidance_scale=1.0, sample_audio=True, expand_prompts=False,
                      output_type='np',
                      generator=torch.Generator(device='cuda').manual_seed(42), callback_on_step_end=step)
        frames, audio, sample_rate = output.frames[0], np.ascontiguousarray(output.audio[0]), base.audio_sample_rate
        require(len(frames) == 121 and tuple(frames.shape[1:3]) == (432, 768), 'BASE_GEOMETRY')
        require(np.isfinite(audio).all() and audio.size > 1000 and float(np.square(audio.astype(np.float64)).mean()) > 1e-10, 'BASE_AUDIO')
        source_audio_sha256 = hashlib.sha256(audio.tobytes()).hexdigest()
        base_frame_signature = frame_signature(frames)
        for hook in hooks:
            hook.remove()
        del output, base; gc.collect(); torch.cuda.empty_cache()
        guard('base_offloaded')

        sr, loading = load_sr('/models/sr')
        sr.enable_model_cpu_offload(gpu_id=0)
        install_compile_guard(torch)
        torch._inductor.config.max_autotune = True
        sr.transformer.set_attention_backend('flex')
        sr.transformer.compile_repeated_blocks(fullgraph=True)
        compiled_blocks = sum(callable(getattr(block, '_compiled_call_impl', None)) for block in sr.transformer.visual_transformer_blocks)
        require(compiled_blocks == len(sr.transformer.visual_transformer_blocks) == 32, 'SR_BLOCKS_NOT_COMPILED')
        hooks = [sr.transformer.register_forward_pre_hook(forward_guard('sr')),
                 sr.vae.encoder.register_forward_pre_hook(forward_guard('sr_encode')),
                 sr.vae.decoder.register_forward_pre_hook(forward_guard('sr_decode')),
                 sr.latent_upscaler.register_forward_pre_hook(forward_guard('sr_latent_upscale'))]
        guard('sr_ready')
        refined = sr(video=frames, resolution_scale=2, num_inference_steps=2, lq_noise_scale=.7,
                     min_overlap=.2, tiles_batch_size=1, output_type='np',
                     generator=torch.Generator(device='cuda').manual_seed(42)).frames[0]
        require(len(refined) == 121 and tuple(refined.shape[1:3]) == (864, 1536), 'SR_GEOMETRY')
        require(calls == {'base': 10, 'sr': 12}, 'MODEL_EVALUATION_COUNT')
        sr_frame_signature = frame_signature(refined)
        for hook in hooks:
            hook.remove()
        del sr; gc.collect(); torch.cuda.empty_cache(); guard('sr_offloaded')
        final = []
        for frame in refined:
            require(np.isfinite(frame).all(), 'NONFINITE_SR_FRAME')
            image = Image.fromarray((np.clip(frame, 0, 1) * 255).round().astype(np.uint8))
            final.append(image.resize((1280, 720), resample=Image.Resampling.LANCZOS))
        path = Path('/runtime/output.mp4')
        final_frame_signature = frame_signature(np.stack([np.asarray(frame) for frame in final]))
        encode_generated_video(final, audio, sample_rate, path)
        require(1024 <= path.stat().st_size <= 20 * 1024 ** 2, 'OUTPUT_SIZE')
        guard('encoded')
        result = {'state': 'completed', 'generation_chains': 1, 'base_transformer_evaluations': calls['base'],
                  'sr_transformer_evaluations': calls['sr'], 'sr_tiles': 6, 'sr_steps_per_tile': 2,
                  'base_geometry': [768, 432], 'raw_sr_geometry': [1536, 864], 'final_geometry': [1280, 720],
                  'final_resize': 'Pillow Lanczos CPU downsample; no crop', 'native_720_generation': False,
                  'audio_source': 'Base-generated samples; pinned encoder duplicates mono to stereo before AAC encoding',
                  'source_audio_sha256': source_audio_sha256, 'source_audio_samples': int(audio.size),
                  'source_audio_dtype': str(audio.dtype), 'encoder_input_dtype': 'torch.float32',
                  'encoder_channel_policy': 'Pinned encoder duplicates mono to stereo; AAC encodes two channels',
                  'source_audio_channels': 1 if audio.ndim == 1 else int(audio.shape[0]),
                  'source_audio_samples_per_channel': int(audio.shape[-1]),
                  'base_frames': base_frame_signature, 'raw_sr_frames': sr_frame_signature,
                  'final_720_frames': final_frame_signature, 'compiled_sr_blocks': compiled_blocks,
                  'sample_rate': sample_rate, 'frame_count': 121, 'fps': 24,
                  'output_sha256': sha(path), 'output_bytes': path.stat().st_size,
                  'component_loading': loading, 'observations': telemetry,
                  'torch_peak_allocated_bytes': torch.cuda.max_memory_allocated(),
                  'torch_peak_reserved_bytes': torch.cuda.max_memory_reserved(),
                  'allocator_configuration': allocation,
                  'kernel_gpu_seconds': None, 'wall_seconds': time.monotonic() - started}
    result['cuda_synchronized_before_release'] = True
    return result


def main():
    parser = argparse.ArgumentParser(); parser.add_argument('--phase', choices=['cpu', 'gpu'], required=True)
    args = parser.parse_args(); request = validate_request(json.loads(Path('/run/request.json').read_text()))
    os.environ.update(OMP_NUM_THREADS='4', MKL_NUM_THREADS='4', OPENBLAS_NUM_THREADS='1', MAX_JOBS='2', TOKENIZERS_PARALLELISM='false')
    result = {'schema_version': '1.0.0', 'request_scope': request, 'worker_sha256': sha(Path(__file__)),
              'runtime_image_digest': IMAGE, 'public_activation': False, 'quality_qualified': False,
              'automatic_retries': 0}
    try:
        result['base_snapshot'] = snapshot('/models/base', BASE_MODEL, BASE_REVISION, BASE_CHECKPOINT)
        result['sr_snapshot'] = snapshot('/models/sr', SR_MODEL, SR_REVISION, SR_CHECKPOINT)
        result.update(cpu_gate(request) if args.phase == 'cpu' else generate(request))
    except BaseException as error:
        result.update(state='failed_or_unsupported', error_class=type(error).__name__,
                      error_code=str(error)[:240] if isinstance(error, RuntimeError) else None)
        result['error_message'] = str(error)[:512]
        result['error_frames'] = [{'file': Path(frame.filename).name, 'line': frame.lineno, 'function': frame.name}
                                  for frame in traceback.extract_tb(error.__traceback__)[-12:]]
        if isinstance(error, CompatibilityError):
            result['compatibility_details'] = error.details
    if args.phase == 'gpu':
        result['cuda_synchronized_before_release'] = CUDA_DRAINED
        result['attempt_progress'] = GPU_PROGRESS
        result['allocator_diagnostics'] = allocator_diagnostics()
    path = Path('/runtime/result.json'); path.write_text(json.dumps(result, indent=2, default=str) + '\n'); path.chmod(0o600)
    print(json.dumps({key: result.get(key) for key in ('state', 'error_class', 'error_code', 'generation_chains')}), flush=True)
    require(result['state'] in {'cpu_compatible', 'completed'}, 'QUALIFICATION_NOT_VERIFIED')


if __name__ == '__main__':
    main()
