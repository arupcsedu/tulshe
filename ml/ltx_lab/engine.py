"""Actual frozen LTX2.5 flow-matching updates with paired held-out measurements.

The upstream component loaders, patchifier, positions and transformer are used
directly. Only video attention LoRA tensors train; audio, full training, full
optimizer resume and production quality are deliberately unqualified.
"""
from pathlib import Path
import gc
import math
import time

from . import dataset, spec


def attach_lora(model, rank, seed=42):
    import torch
    torch.manual_seed(seed)
    model.requires_grad_(False)
    blocks = len(model.transformer_blocks)
    selected = sorted({0, 1, blocks - 2, blocks - 1})
    spec.require(blocks >= 4, 'LAB_TRANSFORMER_LAYOUT')
    targets = [f'transformer_blocks.{i}.{attention}.{projection}' for i in selected
               for attention in ['attn1', 'attn2'] for projection in ['to_q', 'to_v']]
    modules = {}

    class LoRALinear(torch.nn.Module):
        def __init__(self, base):
            super().__init__(); self.base = base; self.enabled = True
            self.lora_A = torch.nn.Parameter(torch.randn(rank, base.in_features,
                dtype=torch.float32, device=base.weight.device) * .01)
            self.lora_B = torch.nn.Parameter(torch.zeros(base.out_features, rank,
                dtype=torch.float32, device=base.weight.device))
        def forward(self, value):
            original = self.base(value)
            if not self.enabled: return original
            delta = torch.nn.functional.linear(torch.nn.functional.linear(value.float(), self.lora_A), self.lora_B)
            return original + delta.to(original.dtype)

    for name in targets:
        base = model.get_submodule(name)
        spec.require(type(base) is torch.nn.Linear, 'LAB_LORA_TARGET')
        wrapped = LoRALinear(base)
        parent, leaf = name.rsplit('.', 1)
        setattr(model.get_submodule(parent), leaf, wrapped); modules[name] = wrapped
    return modules


def adapter_tensors(modules):
    return {f'diffusion_model.{name}.lora_{letter}.weight': getattr(module, f'lora_{letter}')
            for name, module in modules.items() for letter in ['A', 'B']}


def _empty(torch):
    gc.collect(); torch.cuda.synchronize(); torch.cuda.empty_cache()


def _cache(base, root, guard, progress):
    import numpy as np
    import torch
    from safetensors.torch import save_file
    from ltx_trainer.model_loader import (load_video_vae_encoder, load_text_encoder,
        load_embeddings_processor, embedding_weight_paths)
    from ltx_core.text_encoders.gemma import convert_to_additive_mask

    root.mkdir(mode=0o700)
    scenes = dataset.dataset_manifest()['scenes']; rows = {}
    vae_path = str(base / spec.base.COMPONENT_FILES['video_vae'])
    model_path = str(base / spec.base.COMPONENT_FILES['transformer'])
    text_path = str(base / spec.base.COMPONENT_FILES['text_encoder'])
    encoder = load_video_vae_encoder(vae_path, device='cuda', dtype=torch.bfloat16).eval().requires_grad_(False)
    for index, scene in enumerate(scenes):
        guard(); frames, _ = dataset.render_frames(scene)
        clip = torch.from_numpy(np.stack([np.asarray(x) for x in frames])).permute(3, 0, 1, 2).unsqueeze(0)
        with torch.inference_mode():
            latent = encoder(clip.to(device='cuda', dtype=torch.bfloat16).div(127.5).sub(1))
        rows[scene['sample_id']] = {'latents': latent.cpu().contiguous()}
        progress('cache-video', index + 1, len(scenes))
    del encoder, latent, clip; _empty(torch)
    text = load_text_encoder(text_path, device='cuda', dtype=torch.bfloat16).eval().requires_grad_(False)
    processor = load_embeddings_processor(embedding_weight_paths(model_path, text_path), text_path,
        device='cuda', dtype=torch.bfloat16).eval().requires_grad_(False)
    for index, scene in enumerate(scenes):
        guard()
        with torch.inference_mode():
            encoded = text.encode([scene['prompt']]); hidden, mask = encoded[0]
            vf, af = processor.feature_extractor(hidden, mask, 'left')
            vc, _ac, cm = processor.create_embeddings(vf, af, convert_to_additive_mask(mask, vf.dtype))
        rows[scene['sample_id']].update(context=vc.cpu().contiguous(), context_mask=cm.cpu().contiguous())
        progress('cache-text', index + 1, len(scenes))
    del text, processor, encoded, hidden, mask, vf, af, vc, _ac, cm; _empty(torch)
    manifest = {}
    for ident, tensors in rows.items():
        # Cloning outside inference_mode avoids saved-tensor autograd restrictions.
        tensors = {key: value.clone().contiguous() for key, value in tensors.items()}
        path = root / (ident + '.safetensors'); save_file(tensors, str(path)); path.chmod(0o600)
        manifest[ident] = {'sha256': spec.file_sha(path), 'size_bytes': path.stat().st_size,
                          'shapes': {key: list(value.shape) for key, value in tensors.items()}}
    (root / 'manifest.json').write_bytes(spec.packed({'dataset_digest': dataset.dataset_manifest()['digest'],
        'base_checkpoint_digest': spec.base.CHECKPOINT_DIGEST, 'entries': manifest}))
    return manifest


def _modality(cached, seed, sigma, scale_factors, *, reference=False, latent_override=None):
    import torch
    from ltx_core.components.patchifiers import VideoLatentPatchifier, get_pixel_coords
    from ltx_core.model.transformer.modality import Modality, TokenTimesteps
    from ltx_core.types import VideoLatentShape
    patchifier = VideoLatentPatchifier(patch_size=1)
    latent = cached['latents'].to('cuda'); clean = patchifier.patchify(latent)
    _, channels, frames, height, width = latent.shape
    generator = torch.Generator(device='cuda').manual_seed(seed)
    noise = torch.randn(clean.shape, device='cuda', dtype=clean.dtype, generator=generator)
    sigmas = torch.full((1,), sigma, device='cuda', dtype=clean.dtype)
    value = (1 - sigma) * clean + sigma * noise if latent_override is None else latent_override
    timesteps = sigmas[:, None].expand(1, clean.shape[1]).clone()
    mask = torch.ones((1, clean.shape[1]), device='cuda', dtype=torch.bool)
    if reference:
        count = height * width; value = value.clone(); value[:, :count] = clean[:, :count]
        timesteps[:, :count] = 0; mask[:, :count] = False
    bounds = patchifier.get_patch_grid_bounds(VideoLatentShape(frames=frames, height=height,
        width=width, batch=1, channels=channels), device=torch.device('cuda'))
    positions = get_pixel_coords(bounds, scale_factors=scale_factors, causal_fix=True).float()
    positions[:, 0] *= 1 / spec.FPS
    keyframes = torch.zeros((*clean.shape[:2], 1), device='cuda'); keyframes[:, :height * width] = 1
    return Modality(latent=value, sigma=sigmas, timesteps=TokenTimesteps(timesteps), positions=positions,
        context=cached['context'].to('cuda'), context_mask=cached['context_mask'].to('cuda'),
        keyframes_mask=keyframes), noise - clean, mask, latent.shape


def _loss(model, cached, seed, scale_factors, reference):
    import torch
    modality, target, mask, _ = _modality(cached, seed, .5, scale_factors, reference=reference)
    predicted, _ = model(video=modality, audio=None, perturbations=None)
    error = (predicted.float() - target.float()).square()
    return error[mask].mean()


def preserve_reference_prefix(state, prefix):
    """Keep accepted clean reference tokens after every numerical sampler step."""
    if prefix is None:return state
    spec.require(state.ndim==prefix.ndim==3 and state.shape[0]==prefix.shape[0]
        and state.shape[2]==prefix.shape[2] and 0<prefix.shape[1]<=state.shape[1], 'LAB_REFERENCE_SHAPE')
    result=state.clone();result[:,:prefix.shape[1]]=prefix
    return result


def reference_latent_evidence(sample, clean, enabled):
    """Verify the decoded sampler latent against the admitted clean latent plane."""
    import torch
    if not enabled:return {'reference_prefix_exact':None,'reference_latent_planes':0,
        'reference_prefix_tokens':0,'reference_prefix_elements':0}
    spec.require(sample.ndim==clean.ndim==5 and sample.shape==clean.shape,'LAB_REFERENCE_SHAPE')
    spec.require(torch.equal(sample[:,:,0],clean[:,:,0]),'LAB_REFERENCE_PREFIX_CHANGED')
    return {'reference_prefix_exact':True,'reference_latent_planes':1,
        'reference_prefix_tokens':sample.shape[3]*sample.shape[4],
        'reference_prefix_elements':sample[:,:,0].numel()}


def _sample(model, cached, seed, scale_factors, reference, guard):
    import torch
    from ltx_core.components.patchifiers import VideoLatentPatchifier
    modality, _, _, shape = _modality(cached, seed, 1., scale_factors, reference=reference)
    state = modality.latent
    reference_prefix=state[:,:shape[3]*shape[4]].clone()if reference else None
    # Eight unguided Euler steps: a disclosed engineering sampler, not the public two-stage pipeline.
    with torch.no_grad():
        for index in range(8):
            guard(); sigma = 1 - index / 8
            modality, _, _, _ = _modality(cached, seed, sigma, scale_factors,
                reference=reference, latent_override=state)
            velocity, _ = model(video=modality, audio=None, perturbations=None)
            state = preserve_reference_prefix(modality.latent - velocity / 8, reference_prefix)
    if reference:
        spec.require(torch.equal(state[:,:reference_prefix.shape[1]],reference_prefix),'LAB_REFERENCE_PREFIX_CHANGED')
    from ltx_core.types import VideoLatentShape
    b, c, f, h, w = shape
    return VideoLatentPatchifier(patch_size=1).unpatchify(state,
        output_shape=VideoLatentShape(batch=b, channels=c, frames=f, height=h, width=w)).cpu().contiguous()


def run(base, output, config, *, cancelled=lambda: False, progress=lambda *_: None):
    import torch
    from safetensors.torch import load_file, save_file
    from ltx_trainer.model_loader import load_transformer, read_video_scale_factors, load_video_vae_decoder
    settings = spec.settings(config); base = Path(base); output = Path(output)
    spec.require(not output.exists() and not output.is_symlink(), 'LAB_OUTPUT_SCOPE')
    output.mkdir(parents=True, mode=0o700)
    started = time.monotonic(); gpu_started = started; deadline = started + settings['max_wall_seconds']
    def guard():
        if cancelled(): raise InterruptedError('LTX lab cancelled')
        spec.require(time.monotonic() < deadline, 'LAB_DEADLINE')
    guard(); torch.manual_seed(42); torch.cuda.reset_peak_memory_stats()
    cache_manifest = _cache(base, output / 'cache', guard, progress)
    observed_peaks=[torch.cuda.max_memory_allocated()]
    scale = read_video_scale_factors(base / spec.base.COMPONENT_FILES['video_vae'])
    model = load_transformer(base / spec.base.COMPONENT_FILES['transformer'], device='cuda', dtype=torch.bfloat16)
    modules = attach_lora(model, settings['rank']); params = adapter_tensors(modules)
    initial = {name: value.detach().cpu().clone() for name, value in params.items()}
    model.set_gradient_checkpointing(True)
    optimizer = torch.optim.AdamW(list(params.values()), lr=settings['learning_rate'], weight_decay=0.)
    manifest = dataset.dataset_manifest(); training = [x for x in manifest['scenes'] if x['split'] == 'train']
    heldout = [x for x in manifest['scenes'] if x['split'] == 'evaluation']
    reference = settings['mode'] == 'reference_lora'; measures = []; samples = []; grad_norms = []; losses = []; prefix_checks=[]
    evaluation_pairs = [(heldout[index % 2], settings['eval_seeds'][index // 2]
        if settings['sample_count'] == 4 else settings['eval_seeds'][index % 2])
        for index in range(settings['sample_count'])]
    cohort = [{'sample_id': scene['sample_id'], 'prompt_digest': scene['prompt_digest'], 'seed': seed}
              for scene, seed in evaluation_pairs]
    cohort_digest = spec.digest(cohort); settings_digest = spec.digest(settings)
    version_ids = {'baseline': spec.base.CHECKPOINT_DIGEST}
    def cached(scene):
        path = output / 'cache' / (scene['sample_id'] + '.safetensors')
        spec.require(spec.file_sha(path) == cache_manifest[scene['sample_id']]['sha256'], 'LAB_CACHE_CHANGED')
        return load_file(str(path))
    def evaluate(variant):
        model.eval()
        for scene, seed in evaluation_pairs:
            guard(); value = cached(scene)
            observed_peaks.append(torch.cuda.max_memory_allocated())
            # One identical warmup pass per sample/variant keeps first-call
            # kernel setup outside the measured loss + preview interval.
            with torch.no_grad():warm_loss=_loss(model,value,seed,scale,reference)
            if settings['generate_samples']:
                warm_sample=_sample(model,value,seed,scale,reference,guard)
                del warm_sample
            torch.cuda.synchronize();del warm_loss
            observed_peaks.append(torch.cuda.max_memory_allocated())
            torch.cuda.synchronize();torch.cuda.reset_peak_memory_stats();sample_started=time.perf_counter()
            with torch.no_grad(): loss = float(_loss(model, value, seed, scale, reference))
            spec.require(math.isfinite(loss), 'LAB_NONFINITE_LOSS')
            measures.append({'sample_id': scene['sample_id'], 'variant': variant,
                'metric_id': 'heldout_denoising_loss', 'value': loss, 'status': 'measured', 'reason': None,
                'cohort_digest': cohort_digest, 'prompt_digest': scene['prompt_digest'], 'seed': seed,
                'settings_digest': settings_digest, 'version_id': version_ids[variant],
                'method_id': 'ltx25-video-velocity-mse-sigma0.5-v1', 'qualified': False,
                'raw': {'sigma': .5, 'loss': loss}})
            # Retain the same bounded cohort for both variants, never evaluate training examples.
            if settings['generate_samples']:
                sample = _sample(model, value, seed, scale, reference, guard)
                prefix_evidence=reference_latent_evidence(sample,value['latents'],reference)
                if reference:prefix_checks.append({'sample_id':scene['sample_id'],'variant':variant,'seed':seed,**prefix_evidence})
            else:prefix_evidence={'reference_prefix_exact':None,'reference_latent_planes':0,
                'reference_prefix_tokens':0,'reference_prefix_elements':0}
            torch.cuda.synchronize();sample_seconds=time.perf_counter()-sample_started
            sample_peak=torch.cuda.max_memory_allocated();observed_peaks.append(sample_peak)
            for metric,value_measured,method in [
                ('synchronized_denoising_seconds',sample_seconds,'ltx25-warmed-loss-preview-cuda-synchronized-wall-v2'),
                ('peak_vram_bytes',sample_peak,'ltx25-warmed-loss-preview-peak-allocated-v2')]:
                measures.append({'sample_id':scene['sample_id'],'variant':variant,'metric_id':metric,
                    'value':value_measured,'status':'measured','reason':None,'cohort_digest':cohort_digest,
                    'prompt_digest':scene['prompt_digest'],'seed':seed,'settings_digest':settings_digest,
                    'version_id':version_ids[variant],'method_id':method,'qualified':False,
                    'raw':{'generation_steps':8 if settings['generate_samples']else 0,'loss_forward_passes':1,
                        'warmup_iterations':1,'reset_peak':True,**prefix_evidence}})
            if settings['generate_samples']:
                path = output / f'{variant}-{scene["sample_id"]}-{seed}.safetensors'
                save_file({'latent': sample}, str(path)); path.chmod(0o600)
                samples.append({'variant': variant, 'sample_id': scene['sample_id'], 'seed': seed,
                    'latent_path': path.name, 'latent_sha256': spec.file_sha(path)})
            progress('evaluate-' + variant, len([x for x in measures if x['variant'] == variant and x['metric_id']=='heldout_denoising_loss']), len(cohort))
    evaluate('baseline')
    observed_peaks.append(torch.cuda.max_memory_allocated())
    torch.cuda.synchronize();torch.cuda.reset_peak_memory_stats()
    model.train()
    for step in range(settings['steps']):
        guard(); optimizer.zero_grad(set_to_none=True)
        loss = _loss(model, cached(training[step % len(training)]), settings['seed'] + step, scale, reference)
        spec.require(bool(torch.isfinite(loss)), 'LAB_NONFINITE_LOSS'); loss.backward()
        norm = float(torch.nn.utils.clip_grad_norm_(list(params.values()), 1.))
        spec.require(math.isfinite(norm) and norm > 0, 'LAB_ZERO_OR_NONFINITE_GRADIENT')
        optimizer.step(); torch.cuda.synchronize(); grad_norms.append(norm); losses.append(float(loss.detach()))
        progress('train', step + 1, settings['steps'])
    training_peak=torch.cuda.max_memory_allocated();observed_peaks.append(training_peak)
    saved = {name: value.detach().cpu().contiguous() for name, value in params.items()}
    delta = math.sqrt(sum(float((saved[name] - initial[name]).double().square().sum()) for name in saved))
    spec.require(math.isfinite(delta) and delta > 0, 'LAB_ADAPTER_UNCHANGED')
    adapter = output / 'adapter_model.safetensors'; save_file(saved, str(adapter)); adapter.chmod(0o600)
    adapter_sha = spec.file_sha(adapter); version_ids['candidate'] = adapter_sha
    adapter_manifest=output/'adapter.json'
    adapter_manifest.write_bytes(spec.packed({'schema_version':'ltx-lab-adapter-v1',
        'model_id':spec.base.MODEL_ID,'base_revision':spec.base.UPSTREAM_REVISION,
        'native_source_revision':spec.base.NATIVE_SOURCE_REVISION,
        'base_checkpoint_digest':spec.base.CHECKPOINT_DIGEST,'dataset_digest':manifest['digest'],
        'adapter_sha256':adapter_sha,'rank':settings['rank'],'alpha':settings['rank'],
        'adapter_scale':1.,'targets':sorted(modules),'settings':settings,
        'format':'upstream-Comfy-diffusion_model-lora_A-B-weight',
        'purpose':'noncommercial-engineering','full_state_resume_supported':False,
        'quality_qualified':False,'license_scope':'Original fixture CC0; base LTX terms still apply. No commercial release grant.'}))
    adapter_manifest.chmod(0o600)
    observed_peaks.append(torch.cuda.max_memory_allocated())
    optimizer.zero_grad(set_to_none=True);optimizer.state.clear();del optimizer;loss=None
    gc.collect();torch.cuda.synchronize()
    evaluate('candidate'); peak = max(observed_peaks+[torch.cuda.max_memory_allocated()])
    del params, model, modules; _empty(torch)
    artifacts = [{'role': 'adapter', 'path': adapter.name, 'sha256': adapter_sha, 'size_bytes': adapter.stat().st_size}]
    artifacts.append({'role':'adapter-manifest','path':adapter_manifest.name,
        'sha256':spec.file_sha(adapter_manifest),'size_bytes':adapter_manifest.stat().st_size})
    if samples:
        from PIL import Image
        decoder = load_video_vae_decoder(base / spec.base.COMPONENT_FILES['video_vae'], device='cuda', dtype=torch.bfloat16)
        for item in samples:
            guard(); latent = load_file(str(output / item['latent_path']))['latent'].to('cuda')
            generator = torch.Generator(device='cuda').manual_seed(item['seed'])
            with torch.inference_mode(): frames = torch.cat(list(decoder.decode_video(latent, generator=generator)), dim=0)
            spec.require(tuple(frames.shape) == (spec.FRAMES, spec.HEIGHT, spec.WIDTH, 3)
                         and bool(torch.isfinite(frames).all()), 'LAB_DECODE_GEOMETRY')
            pixels = frames.clamp(0, 1).mul(255).round().to(torch.uint8).cpu().numpy()
            name = f'{item["variant"]}-{item["sample_id"]}-{item["seed"]}.gif'; path = output / name
            images = [Image.fromarray(x) for x in pixels]
            images[0].save(path, save_all=True, append_images=images[1:], duration=round(1000/spec.FPS), loop=0)
            with Image.open(path)as preview:encoded_frame_count=preview.n_frames
            path.chmod(0o600); artifacts.append({'role': 'engineering-preview', 'path': name,
                'sha256': spec.file_sha(path), 'size_bytes': path.stat().st_size,
                'sample_id': item['sample_id'], 'variant': item['variant'], 'seed': item['seed'],
                'native_decoded_frame_count':spec.FRAMES,'preview_encoded_frame_count':encoded_frame_count,
                'requested_frame_rate': spec.FPS,
                'preview_timing': 'GIF centisecond rounding; frame sequence is not exact-rate video.',
                'sampler': '8-step-unguided-video-only-Euler', 'quality_qualified': False})
            progress('decode', len(artifacts)-2, len(samples))
        peak = max(peak, torch.cuda.max_memory_allocated()); del decoder, frames, latent; _empty(torch)
    for sample in cohort:
        for variant in ['baseline', 'candidate']:
            for metric in ['identity_similarity', 'reference_similarity', 'camera_compliance']:
                measures.append({'sample_id': sample['sample_id'], 'variant': variant, 'metric_id': metric,
                    'value': None, 'status': 'unavailable', 'reason': 'No independently qualified perceptual judge or human review.',
                    'cohort_digest': cohort_digest, 'prompt_digest': sample['prompt_digest'], 'seed': sample['seed'],
                    'settings_digest': settings_digest, 'version_id': version_ids[variant],
                    'method_id': 'unqualified-no-score-v1', 'qualified': False, 'raw': {}})
    if reference and settings['generate_samples']:
        spec.require(len(prefix_checks)==2*len(cohort) and all(row['reference_prefix_exact']is True for row in prefix_checks),
            'LAB_REFERENCE_EVIDENCE_INCOMPLETE')
    result = {'schema_version': 'ltx-lab-measurement-v1', 'state': 'completed',
        'profile_id': spec.PROFILE_ID, 'base_checkpoint_digest': spec.base.CHECKPOINT_DIGEST,
        'dataset_digest': manifest['digest'], 'cohort_digest': cohort_digest,
        'settings': settings, 'settings_digest': settings_digest, 'adapter_sha256': adapter_sha,
        'measurements': measures, 'artifacts': artifacts,
        'training': {'updates': len(losses), 'losses': losses, 'grad_norms': grad_norms,
                     'adapter_delta_l2': delta, 'trainable_parameters': sum(x.numel() for x in saved.values()),
                     'peak_vram_bytes':training_peak},
        'timing': {'wall_seconds': time.monotonic()-started, 'gpu_allocated_seconds': time.monotonic()-gpu_started,
                   'peak_vram_bytes': peak, 'actual_operating_cost': None,
                   'cost_status': 'No independently validated allocation rate.'},
        'full_state_resume_supported': False, 'quality_qualified': False,
        'reference_conditioning':{'enabled':reference,'checked_samples':len(prefix_checks),
            'exact_samples':sum(row['reference_prefix_exact']is True for row in prefix_checks),
            'all_samples_exact':all(row['reference_prefix_exact']is True for row in prefix_checks)if prefix_checks else None,
            'checks':prefix_checks,'qualification_scope':'Exact first VAE latent frame only; no pixel, face identity or perceptual qualification.'},
        'performance_scope':{'sample_warmup_iterations':1,'sample_measured_iterations':1,
            'sample_interval':'Synchronized held-out loss forward plus eight Euler preview steps and any reference integrity check; excludes warmup, model/text loading, VAE decode and artifact writes.',
            'peak_method':'Reset allocated-memory peak after each sample warmup; training peak captured separately before candidate evaluation.',
            'candidate_optimizer_state_cleared':True},
        'scope': 'Original synthetic video-only targeted LoRA engineering pilot; loss is not perceptual quality.'}
    (output/'measurement.json').write_bytes(spec.packed(result)); (output/'measurement.json').chmod(0o600)
    return result
