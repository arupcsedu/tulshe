"""External MP4 caching and bounded LTX-2.5 LoRA training.

This is an executor building block, never an HTTP admission path. Its caller
must hold the physical-GPU4 custody lock and bind all inputs in signed authority.
No model is loaded at import. Native qualification and production MP4 quality
are intentionally separate from successful optimizer updates.
"""
from pathlib import Path
import gc
import json
import math
import os
import random
import shutil
import subprocess
import time

from . import campaign, engine, spec


def _require(value, code):
    if not value:
        raise ValueError(code)


def _private_write(path, raw):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'wb') as stream:
        stream.write(raw); stream.flush(); os.fsync(stream.fileno())


def configure_determinism(policy):
    """Apply a new explicit research profile before any model computation.

    The controller must set CUBLAS_WORKSPACE_CONFIG before child Torch import.
    This intentionally does not change the legacy automatic profile.
    """
    import torch
    _require(type(policy) is dict and spec.packed(policy) == spec.packed(campaign.DETERMINISTIC_POLICY),
             'CAMPAIGN_DETERMINISTIC_POLICY')
    _require(os.environ.get('CUBLAS_WORKSPACE_CONFIG') == policy['cublas_workspace_config'],
             'CAMPAIGN_CUBLAS_ENVIRONMENT')
    torch.use_deterministic_algorithms(True, warn_only=False)
    torch.backends.cudnn.deterministic = True
    torch.backends.cudnn.benchmark = False
    torch.backends.cudnn.allow_tf32 = False
    torch.set_float32_matmul_precision('highest')
    torch.backends.cuda.matmul.allow_tf32 = False
    torch.backends.cuda.matmul.allow_fp16_reduced_precision_reduction = False
    torch.backends.cuda.matmul.allow_bf16_reduced_precision_reduction = False
    # These cover encoder/HF SDPA. The transformer additionally needs its own
    # callables pinned: its nested sdpa_kernel can override global flags.
    torch.backends.cuda.enable_flash_sdp(False)
    torch.backends.cuda.enable_mem_efficient_sdp(False)
    torch.backends.cuda.enable_cudnn_sdp(False)
    torch.backends.cuda.enable_math_sdp(True)
    observed = {
        'deterministic_algorithms': torch.are_deterministic_algorithms_enabled(),
        'warn_only': torch.is_deterministic_algorithms_warn_only_enabled(),
        'cudnn_deterministic': torch.backends.cudnn.deterministic,
        'cudnn_benchmark': torch.backends.cudnn.benchmark,
        'cudnn_allow_tf32': torch.backends.cudnn.allow_tf32,
        'matmul_allow_tf32': torch.backends.cuda.matmul.allow_tf32,
        'float32_matmul_precision': torch.get_float32_matmul_precision(),
        'allow_fp16_reduced_precision_reduction': torch.backends.cuda.matmul.allow_fp16_reduced_precision_reduction,
        'allow_bf16_reduced_precision_reduction': torch.backends.cuda.matmul.allow_bf16_reduced_precision_reduction,
        'flash_sdp': torch.backends.cuda.flash_sdp_enabled(),
        'memory_efficient_sdp': torch.backends.cuda.mem_efficient_sdp_enabled(),
        'cudnn_sdp': torch.backends.cuda.cudnn_sdp_enabled(),
        'math_sdp': torch.backends.cuda.math_sdp_enabled(),
    }
    _require(all(type(value) is type(policy[key]) and value == policy[key]
                 for key, value in observed.items()), 'CAMPAIGN_DETERMINISTIC_STATE')
    return observed


def pin_deterministic_attention(model):
    """Use the exact upstream ModuleOps, covering both Attention callables."""
    from ltx_core.loader.attention_ops import set_attention_module_op
    from ltx_core.model.transformer.attention import Attention, AttentionFunction, MaskedAttentionFunction
    operation = set_attention_module_op(AttentionFunction.SDPA_MATH, MaskedAttentionFunction.SDPA_MATH)
    _require(operation.matcher(model), 'CAMPAIGN_ATTENTION_LAYOUT')
    _require(operation.mutator(model) is model, 'CAMPAIGN_ATTENTION_MUTATION')
    modules = [module for module in model.modules() if isinstance(module, Attention)]
    unmasked = sorted({module.attention_function.label for module in modules})
    masked = sorted({module.masked_attention_function.label for module in modules})
    _require(modules and unmasked == masked == ['SDPA[MATH]'], 'CAMPAIGN_ATTENTION_POLICY')
    return {'module_count': len(modules), 'unmasked_labels': unmasked, 'masked_labels': masked,
            'upstream_operation': operation.name}


def source_video(root, row):
    root = Path(root)
    value = row.get('video')
    _require(root.is_absolute() and root.is_dir() and not root.is_symlink()
             and type(value) is str, 'CAMPAIGN_DATA_ROOT')
    relative = Path(value)
    _require(not relative.is_absolute() and relative.parts and '..' not in relative.parts,
             'CAMPAIGN_VIDEO_SCOPE')
    path = root / relative
    _require(path.is_file() and not any(part.is_symlink() for part in [path, *path.parents])
             and path.resolve().is_relative_to(root.resolve()), 'CAMPAIGN_VIDEO_SCOPE')
    expected = row.get('provenance', {}).get('video_sha256')
    _require(type(expected) is str and campaign.SHA.fullmatch(expected)
             and spec.file_sha(path) == expected, 'CAMPAIGN_VIDEO_CHANGED')
    return path


def decode_clip(path, value):
    """Decode a bounded beginning window; timing/crop policy is explicit."""
    import numpy as np
    value = campaign.recipe(value)
    # Published MP4 container timing differs from official 24Hz metadata. Decode
    # native frame indices, never an fps filter that duplicates 10Hz frames.
    filters = f'scale={value["width"]}:{value["height"]}:force_original_aspect_ratio=increase,'
    filters += f'crop={value["width"]}:{value["height"]}'
    # The qualified profile bind-mounts a checksum-pinned static executable.
    # Its image also contains an older ffmpeg earlier in PATH; do not select it.
    native_ffmpeg = Path('/usr/local/bin/ffmpeg')
    executable = str(native_ffmpeg) if native_ffmpeg.is_file() else shutil.which('ffmpeg')
    _require(executable is not None and (native_ffmpeg.is_file() or not os.getenv('TULSHE_NATIVE_GPU_UUID')),
             'CAMPAIGN_FFMPEG_UNAVAILABLE')
    command = [executable, '-hide_banner', '-loglevel', 'error', '-nostdin', '-threads', '2',
               '-filter_threads', '2',
               '-i', str(path), '-an', '-vf', filters, '-frames:v', str(value['frames']),
               '-fps_mode', 'passthrough', '-pix_fmt', 'rgb24', '-threads', '2', '-f', 'rawvideo', 'pipe:1']
    result = subprocess.run(command, capture_output=True, timeout=60, check=False)
    expected = value['frames'] * value['height'] * value['width'] * 3
    _require(result.returncode == 0 and len(result.stdout) == expected, 'CAMPAIGN_VIDEO_DECODE')
    return np.frombuffer(result.stdout, dtype=np.uint8).copy().reshape(
        value['frames'], value['height'], value['width'], 3)


def attach_lora(model, value):
    import torch
    value = campaign.recipe(value)
    torch.manual_seed(value['training_seed']); model.requires_grad_(False)
    names = campaign.target_names(len(model.transformer_blocks), value['modules'])
    # Validate every target before mutating the backbone.
    _require(all(type(model.get_submodule(name)) is torch.nn.Linear for name in names),
             'CAMPAIGN_LORA_TARGET')
    modules = {}

    class LoRALinear(torch.nn.Module):
        def __init__(self, base):
            super().__init__(); self.base = base; self.enabled = True
            self.dropout = torch.nn.Dropout(value['lora_dropout'])
            self.lora_A = torch.nn.Parameter(torch.randn(value['rank'], base.in_features,
                dtype=torch.float32, device=base.weight.device) * .01)
            self.lora_B = torch.nn.Parameter(torch.zeros(base.out_features, value['rank'],
                dtype=torch.float32, device=base.weight.device))
        def forward(self, inputs):
            output = self.base(inputs)
            if not self.enabled:
                return output
            residual = torch.nn.functional.linear(
                torch.nn.functional.linear(self.dropout(inputs.float()), self.lora_A), self.lora_B)
            return output + residual.to(output.dtype)

    for name in names:
        base = model.get_submodule(name); parent, leaf = name.rsplit('.', 1)
        module = LoRALinear(base); setattr(model.get_submodule(parent), leaf, module)
        modules[name] = module
    return modules


def sample_sigma(value, step, token_count, *, device):
    """Pinned upstream uniform or stretched shifted-logit-normal distribution.

    Isolated generators prevent method selection from changing dropout/noise RNG.
    The formula matches ltx_trainer.timestep_samplers at the pinned revision.
    """
    import torch
    value = campaign.recipe(value)
    generator = torch.Generator(device=device).manual_seed(value['training_seed'] + 1000003 * (step + 1))
    if value['timestep_sampling'] == 'uniform':
        return float(torch.rand((), device=device, generator=generator))
    shift = (2.05 - .95) / (4096 - 1024) * token_count + (.95 - (2.05 - .95) / (4096 - 1024) * 1024)
    normal = torch.randn((), device=device, generator=generator) + shift
    high = torch.sigmoid(torch.tensor(shift + 3.0902, device=device))
    low = torch.sigmoid(torch.tensor(shift - 2.5758, device=device))
    sample = (torch.sigmoid(normal) - low) / (high - low)
    sample = torch.where(sample >= .001, sample, .002 - sample).clamp(0, 1)
    uniform = .999 * torch.rand((), device=device, generator=generator) + .001
    choice = torch.rand((), device=device, generator=generator)
    return float(torch.where(choice > .1, sample, uniform))


def _cpu(value):
    import torch
    if isinstance(value, torch.Tensor):
        return value.detach().cpu().clone()
    if type(value) is dict:
        return {key: _cpu(item) for key, item in value.items()}
    if type(value) is list:
        return [_cpu(item) for item in value]
    if type(value) is tuple:
        return tuple(_cpu(item) for item in value)
    return value


def save_checkpoint(root, config, modules, optimizer, *, step, losses, grad_norms, sample_order_digest):
    """Checksum all state; restoring never falls back to a fresh optimizer."""
    import torch
    from safetensors.torch import save_file
    root = Path(root); root.mkdir(mode=0o700, parents=True, exist_ok=True)
    _require(not root.is_symlink(), 'CAMPAIGN_CHECKPOINT_SCOPE')
    path = root / f'step-{step:05d}'; temp = root / f'.step-{step:05d}.pending'
    _require(not path.exists() and not temp.exists(), 'CAMPAIGN_CHECKPOINT_EXISTS')
    temp.mkdir(mode=0o700)
    try:
        save_file(_cpu(engine.adapter_tensors(modules)), str(temp / 'weights.safetensors'))
        state = {'optimizer': _cpu(optimizer.state_dict()), 'cpu_rng': torch.get_rng_state(),
                 'cuda_rng': torch.cuda.get_rng_state(0).cpu() if torch.cuda.is_initialized() else None,
                 'step': step, 'losses': losses, 'grad_norms': grad_norms}
        torch.save(state, temp / 'state.pt')
        for name in ['weights.safetensors', 'state.pt']:
            (temp / name).chmod(0o600)
        files = {name: {'sha256': spec.file_sha(temp / name), 'size_bytes': (temp / name).stat().st_size}
                 for name in ['weights.safetensors', 'state.pt']}
        manifest = {'schema_version': 'ltx-kubric-checkpoint-v1', 'config_digest': config['config_digest'],
                    'recipe_digest': config['recipe_digest'], 'dataset_digest': config['dataset_digest'],
                    'records_digest': config['records_digest'], 'step': step,
                    'sample_order_digest': sample_order_digest, 'files': files,
                    'resume_qualification': False}
        _private_write(temp / 'manifest.json', spec.packed(manifest))
        os.rename(temp, path)
    except BaseException:
        shutil.rmtree(temp, ignore_errors=True)
        raise
    return {'path': path.name, 'manifest_sha256': spec.file_sha(path / 'manifest.json'),
            'step': step, 'files': files}


def checkpoint_manifest(path, config, sample_order_digest):
    path = Path(path)
    _require(path.is_absolute() and path.is_dir()
             and not any(part.is_symlink() for part in [path, *path.parents]), 'CAMPAIGN_CHECKPOINT_SCOPE')
    _require({item.name for item in path.iterdir()} == {'weights.safetensors', 'state.pt', 'manifest.json'},
             'CAMPAIGN_CHECKPOINT_FILES')
    manifest_file = path / 'manifest.json'
    _require(manifest_file.stat().st_size < 65536, 'CAMPAIGN_CHECKPOINT_MANIFEST')
    manifest = json.loads(manifest_file.read_bytes())
    _require(set(manifest) == {'schema_version', 'config_digest', 'recipe_digest', 'dataset_digest',
        'records_digest', 'step', 'sample_order_digest', 'files', 'resume_qualification'}
        and manifest['schema_version'] == 'ltx-kubric-checkpoint-v1'
        and all(manifest[key] == config[key] for key in ['config_digest', 'recipe_digest', 'dataset_digest', 'records_digest'])
        and manifest['sample_order_digest'] == sample_order_digest
        and type(manifest['step']) is int and 0 < manifest['step'] < config['steps']
        and manifest['resume_qualification'] is False, 'CAMPAIGN_CHECKPOINT_BINDING')
    _require(type(manifest['files']) is dict and set(manifest['files']) == {'weights.safetensors', 'state.pt'},
             'CAMPAIGN_CHECKPOINT_FILES')
    for name, row in manifest['files'].items():
        file = path / name
        _require(file.is_file() and not file.is_symlink() and type(row) is dict
                 and set(row) == {'sha256', 'size_bytes'} and type(row['size_bytes']) is int
                 and 0 < row['size_bytes'] <= config['max_output_bytes']
                 and file.stat().st_size == row['size_bytes']
                 and spec.file_sha(file) == row['sha256'], 'CAMPAIGN_CHECKPOINT_CORRUPT')
    return manifest


def restore_checkpoint(path, config, modules, optimizer, *, sample_order_digest):
    import torch
    from safetensors.torch import load_file
    manifest = checkpoint_manifest(path, config, sample_order_digest)
    weights = load_file(str(Path(path) / 'weights.safetensors'))
    parameters = engine.adapter_tensors(modules)
    _require(set(weights) == set(parameters) and all(weights[name].shape == tensor.shape
        and weights[name].dtype == tensor.dtype and bool(torch.isfinite(weights[name]).all())
        for name, tensor in parameters.items()), 'CAMPAIGN_CHECKPOINT_WEIGHTS')
    # Only tensor/primitive containers are accepted, never arbitrary Python objects.
    state = torch.load(Path(path) / 'state.pt', map_location='cpu', weights_only=True)
    _require(type(state) is dict and set(state) == {'optimizer', 'cpu_rng', 'cuda_rng', 'step', 'losses', 'grad_norms'}
        and state['step'] == manifest['step'] and len(state['losses']) == state['step']
        and len(state['grad_norms']) == state['step']
        and all(type(item) is float and math.isfinite(item) for item in state['losses'])
        and all(type(item) is float and math.isfinite(item) and item > 0 for item in state['grad_norms']),
        'CAMPAIGN_CHECKPOINT_STATE')
    optimizer.load_state_dict(state['optimizer'])
    with torch.no_grad():
        for name, tensor in parameters.items():
            tensor.copy_(weights[name])
    torch.set_rng_state(state['cpu_rng'])
    if torch.cuda.is_initialized():
        _require(state['cuda_rng'] is not None, 'CAMPAIGN_CHECKPOINT_CUDA_RNG')
        torch.cuda.set_rng_state(state['cuda_rng'], 0)
    return state


def _cache(base, output, records, value, guard, progress):
    import torch
    from safetensors.torch import save_file
    from ltx_trainer.model_loader import (load_video_vae_encoder, load_text_encoder,
        load_embeddings_processor, embedding_weight_paths)
    from ltx_core.text_encoders.gemma import convert_to_additive_mask
    root = output / 'cache'; root.mkdir(mode=0o700)
    latent_paths = {}; context_paths = {}; manifest = {}
    vae = load_video_vae_encoder(str(base / spec.base.COMPONENT_FILES['video_vae']),
                                device='cuda', dtype=torch.bfloat16).eval().requires_grad_(False)
    for index, (row, path) in enumerate(records):
        guard(); pixels = decode_clip(path, value)
        clip = torch.from_numpy(pixels).permute(3, 0, 1, 2).unsqueeze(0)
        with torch.inference_mode():
            latent = vae(clip.to(device='cuda', dtype=torch.bfloat16).div(127.5).sub(1))
        file = root / (row['sample_id'] + '-video.safetensors')
        save_file({'latents': latent.cpu().clone().contiguous()}, str(file)); file.chmod(0o600)
        latent_paths[row['sample_id']] = file
        manifest[file.name] = {'sha256': spec.file_sha(file), 'size_bytes': file.stat().st_size}
        del clip, latent, pixels; progress('cache-video', index + 1, len(records))
    del vae; engine._empty(torch)
    model_path = str(base / spec.base.COMPONENT_FILES['transformer'])
    text_path = str(base / spec.base.COMPONENT_FILES['text_encoder'])
    text = load_text_encoder(text_path, device='cuda', dtype=torch.bfloat16).eval().requires_grad_(False)
    processor = load_embeddings_processor(embedding_weight_paths(model_path, text_path), text_path,
        device='cuda', dtype=torch.bfloat16).eval().requires_grad_(False)
    captions = sorted({campaign.caption_text(row, value) for row, _ in records}
                      | ({''} if value['caption_dropout'] else set()))
    for index, caption in enumerate(captions):
        guard()
        with torch.inference_mode():
            encoded = text.encode([caption]); hidden, mask = encoded[0]
            vf, af = processor.feature_extractor(hidden, mask, 'left')
            vc, _ac, cm = processor.create_embeddings(vf, af, convert_to_additive_mask(mask, vf.dtype))
        file = root / (spec.digest({'caption': caption}) + '-context.safetensors')
        save_file({'context': vc.cpu().clone().contiguous(), 'context_mask': cm.cpu().clone().contiguous()}, str(file))
        file.chmod(0o600); context_paths[caption] = file
        manifest[file.name] = {'sha256': spec.file_sha(file), 'size_bytes': file.stat().st_size}
        progress('cache-text', index + 1, len(captions))
    del text, processor, encoded, hidden, mask, vf, af, vc, _ac, cm; engine._empty(torch)
    _private_write(root / 'manifest.json', spec.packed(manifest))
    return latent_paths, context_paths, manifest


def run(base, output, config, *, dataset_root, records, physical_uuid, physical_device=4,
        cancelled=lambda: False, progress=lambda *_: None, resume_checkpoint=None):
    """Execute real gradients; caller supplies signed custody and manifest scope.

    ``resume_checkpoint`` is for isolated qualification only. It must be signed
    into the enclosing native operation before this function is admitted.
    """
    campaign.validate_run(config, records)
    _require(type(physical_device) is int and physical_device in {0, 4}
             and config['physical_device'] == physical_device, 'CAMPAIGN_PHYSICAL_DEVICE')
    import torch
    from safetensors.torch import load_file, save_file
    from ltx_trainer.model_loader import load_transformer, read_video_scale_factors
    deterministic = config.get('deterministic_policy')
    deterministic_runtime = configure_determinism(deterministic) if deterministic is not None else None
    _require(torch.cuda.is_available() and torch.cuda.device_count() == 1
        and torch.cuda.get_device_capability(0) == (8, 0) and 'A100' in torch.cuda.get_device_name(0),
        'CAMPAIGN_GPU_NAMESPACE')
    observed_uuid = str(torch.cuda.get_device_properties(0).uuid)
    _require(type(physical_uuid) is str and observed_uuid.removeprefix('GPU-') == physical_uuid.removeprefix('GPU-'),
             'CAMPAIGN_GPU_UUID')
    base = Path(base); output = Path(output)
    _require(base.is_absolute() and base.is_dir() and not base.is_symlink()
             and output.is_absolute() and not output.exists()
             and not any(part.is_symlink() for part in [output, *output.parents]), 'CAMPAIGN_OUTPUT_SCOPE')
    output.mkdir(parents=True, mode=0o700)
    started = time.monotonic(); deadline = started + config['max_wall_seconds']
    def guard():
        if cancelled():
            raise InterruptedError('LTX campaign cancelled')
        _require(time.monotonic() < deadline, 'CAMPAIGN_DEADLINE')
        used = sum(item.stat().st_size for item in output.rglob('*') if item.is_file())
        _require(used <= config['max_output_bytes'], 'CAMPAIGN_STORAGE')
    guard(); value = config['recipe']; order = campaign.training_order(records, value, config['steps'])
    order_digest = spec.digest(order); by_id = {row['sample_id']: row for row in records}
    needed = sorted(set(order) | set(config['validation_ids']))
    source = [(by_id[ident], source_video(dataset_root, by_id[ident])) for ident in needed]
    torch.manual_seed(value['training_seed']); torch.cuda.reset_peak_memory_stats()
    cache_started = time.monotonic()
    latent_paths, context_paths, cache_manifest = _cache(base, output, source, value, guard, progress)
    cache_seconds = time.monotonic() - cache_started
    def cached(row, *, empty=False):
        video = latent_paths[row['sample_id']]
        context = context_paths['' if empty else campaign.caption_text(row, value)]
        for file in [video, context]:
            _require(spec.file_sha(file) == cache_manifest[file.name]['sha256'], 'CAMPAIGN_CACHE_CHANGED')
        return {**load_file(str(video)), **load_file(str(context))}
    scale = read_video_scale_factors(base / spec.base.COMPONENT_FILES['video_vae'])
    model = load_transformer(base / spec.base.COMPONENT_FILES['transformer'], device='cuda', dtype=torch.bfloat16)
    attention_runtime = pin_deterministic_attention(model) if deterministic is not None else None
    modules = attach_lora(model, value); parameters = engine.adapter_tensors(modules)
    initial = _cpu(parameters); model.set_gradient_checkpointing(True)
    optimizer_options = {'foreach': False, 'fused': False} if deterministic is not None else {}
    optimizer = torch.optim.AdamW(list(parameters.values()), lr=value['learning_rate'],
                                 weight_decay=value['weight_decay'], **optimizer_options)
    reference = value['conditioning'] == 'first_frame'; measurements = []
    def loss_for(row, seed, sigma, *, empty=False):
        batch = cached(row, empty=empty)
        modality, target, mask, _ = engine._modality(batch, seed, sigma, scale, reference=reference)
        prediction, _ = model(video=modality, audio=None, perturbations=None)
        return (prediction.float() - target.float()).square()[mask].mean()
    def evaluate(variant):
        model.eval()
        for ident in config['validation_ids']:
            for seed in config['validation_seeds']:
                guard(); torch.cuda.synchronize(); begin = time.perf_counter()
                with torch.no_grad():
                    loss = float(loss_for(by_id[ident], seed, .5))
                torch.cuda.synchronize(); _require(math.isfinite(loss), 'CAMPAIGN_VALIDATION_LOSS')
                measurements.append({'sample_id': ident, 'group_id': by_id[ident]['group_id'],
                    'variant': variant, 'seed': seed, 'metric': 'validation_velocity_mse_sigma0.5',
                    'value': loss, 'seconds': time.perf_counter() - begin,
                    'qualified_for_perceptual_release': False})
            progress('validation-' + variant, len({row['sample_id'] for row in measurements if row['variant'] == variant}),
                     len(config['validation_ids']))
    # Baseline is always the original base, including when resuming a candidate.
    evaluate('baseline')
    losses = []; grad_norms = []; start_step = 0; resumed = None
    if resume_checkpoint is not None:
        state = restore_checkpoint(Path(resume_checkpoint), config, modules, optimizer, sample_order_digest=order_digest)
        losses = list(state['losses']); grad_norms = list(state['grad_norms']); start_step = state['step']
        resumed = {'step': start_step, 'manifest_sha256': spec.file_sha(Path(resume_checkpoint) / 'manifest.json')}
    if deterministic is not None:
        _require(all(group.get('foreach') is False and group.get('fused') is False
                     for group in optimizer.param_groups), 'CAMPAIGN_OPTIMIZER_POLICY')
    torch.cuda.synchronize(); torch.cuda.reset_peak_memory_stats()
    model.train(); checkpoints = []; sigmas = []; selected_captions = []; train_started = time.monotonic()
    # Local deterministic caption decisions are reconstructable from frozen step/seed.
    for step in range(start_step, config['steps']):
        guard(); optimizer.zero_grad(set_to_none=True)
        for group in optimizer.param_groups:
            group['lr'] = campaign.learning_rate(value, step, config['steps'])
        row = by_id[order[step]]; cached_shape = load_file(str(latent_paths[row['sample_id']]))['latents'].shape
        sigma = sample_sigma(value, step, cached_shape[2] * cached_shape[3] * cached_shape[4], device='cuda')
        empty = random.Random(value['training_seed'] + step * 997).random() < value['caption_dropout']
        loss = loss_for(row, value['training_seed'] + step, sigma, empty=empty)
        _require(bool(torch.isfinite(loss)), 'CAMPAIGN_TRAIN_LOSS'); loss.backward()
        norm = float(torch.nn.utils.clip_grad_norm_(list(parameters.values()), 1.))
        _require(math.isfinite(norm) and norm > 0, 'CAMPAIGN_GRADIENT')
        optimizer.step(); torch.cuda.synchronize()
        losses.append(float(loss.detach())); grad_norms.append(norm); sigmas.append(sigma); selected_captions.append(not empty)
        progress('train', step + 1, config['steps'])
        if step + 1 == max(1, config['steps'] // 2) and step + 1 < config['steps']:
            checkpoints.append(save_checkpoint(output / 'checkpoints', config, modules, optimizer,
                step=step + 1, losses=losses, grad_norms=grad_norms, sample_order_digest=order_digest))
    train_seconds = time.monotonic() - train_started
    training_peak = torch.cuda.max_memory_allocated()
    final_checkpoint = None
    if deterministic is not None:
        final_checkpoint = save_checkpoint(output / 'checkpoints', config, modules, optimizer,
            step=config['steps'], losses=losses, grad_norms=grad_norms, sample_order_digest=order_digest)
    saved = _cpu(parameters)
    delta = math.sqrt(sum(float((saved[name] - initial[name]).double().square().sum()) for name in saved))
    _require(math.isfinite(delta) and delta > 0, 'CAMPAIGN_ADAPTER_UNCHANGED')
    adapter = output / 'adapter_model.safetensors'; save_file(saved, str(adapter)); adapter.chmod(0o600)
    optimizer.zero_grad(set_to_none=True); optimizer.state.clear(); del optimizer; loss = None
    gc.collect(); torch.cuda.synchronize(); evaluate('candidate')
    adapter_sha = spec.file_sha(adapter)
    adapter_manifest = {'schema_version': 'ltx-kubric-adapter-v1', 'base': spec.base.snapshot_manifest(),
        'config_digest': config['config_digest'], 'dataset_digest': config['dataset_digest'],
        'records_digest': config['records_digest'], 'recipe_digest': config['recipe_digest'],
        'adapter_sha256': adapter_sha, 'recipe': value, 'targets': sorted(modules),
        'format': 'upstream-Comfy-diffusion_model-lora_A-B-weight', 'alpha': value['rank'],
        'adapter_scale': 1., 'quality_qualified': False, 'public_release_approved': False}
    _private_write(output / 'adapter.json', spec.packed(adapter_manifest))
    result = {'schema_version': 'ltx-kubric-training-result-v1', 'state': 'completed',
        'dataset_id': campaign.DATASET_ID, 'dataset_digest': config['dataset_digest'],
        'matrix_digest': config['matrix_digest'], 'recipe_digest': config['recipe_digest'],
        'records_digest': config['records_digest'], 'config_digest': config['config_digest'],
        'trial_id': config['trial_id'], 'adapter_sha256': adapter_sha,
        'physical_device': physical_device, 'physical_uuid': physical_uuid, 'namespace_uuid': observed_uuid,
        'training': {'updates': len(losses), 'optimizer_steps': len(losses), 'new_updates': config['steps'] - start_step,
            'losses': losses, 'grad_norms': grad_norms, 'sigmas_for_new_updates': sigmas,
            'captions_retained_for_new_updates': selected_captions, 'adapter_delta_l2': delta,
            'trainable_parameters': sum(tensor.numel() for tensor in saved.values()),
            'sample_order_digest': order_digest, 'peak_vram_bytes': training_peak},
        'measurements': measurements, 'checkpoints': checkpoints, 'resumed_from': resumed,
        'timing': {'executor_wall_seconds': time.monotonic() - started, 'cache_seconds': cache_seconds,
            'training_seconds': train_seconds, 'actual_cost_usd': None},
        'validation_cohort_digest': spec.digest({'sample_ids': config['validation_ids'],
            'seeds': config['validation_seeds'], 'records_digest': config['records_digest']}),
        'native_qualified': False, 'quality_qualified': False, 'full_state_resume_qualified': False,
        'production_mp4_evaluation': False,
        'scope': 'Real external-data optimizer/validation engineering evidence; no camera or production-quality qualification.',
        'artifacts': [{'role': role, 'path': file.name, 'sha256': spec.file_sha(file), 'size_bytes': file.stat().st_size}
            for role, file in [('adapter', adapter), ('adapter-manifest', output / 'adapter.json')]]}
    if deterministic is not None:
        result['deterministic_policy'] = deterministic
        result['final_checkpoint'] = final_checkpoint
        result['deterministic_runtime'] = {**deterministic_runtime, 'attention': attention_runtime,
            'optimizer_foreach': False, 'optimizer_fused': False,
            'qualification_scope': 'Requested policy and executed flags; continuation qualification requires independent control comparison.'}
    _private_write(output / 'result.json', spec.packed(result)); guard()
    del parameters, modules, model; engine._empty(torch)
    return result
