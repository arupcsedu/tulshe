"""Native FLUX.2 Klein 4B caption/image LoRA mechanics on original CC0 art.

Loss, latent normalization and target projections follow the official Diffusers
0.37 Klein DreamBooth example. This is unpaired image training; reference editing
and inpainting training are not enabled or implied. GPU custody belongs to caller.
"""
import importlib.metadata
import os
from pathlib import Path
import re
import time
from . import ace as core

MODEL = 'black-forest-labs/FLUX.2-klein-4B'
REVISION = 'e7b7dc27f91deacad38e78976d1f2b499d76a294'
BASE_DIGEST = 'd84b269db35a50f33bfd2abeedd6c2beebef7f84f04420a98940eafc2d2cf3f6'
SOURCE = 'diffusers-v0.37.0/examples/dreambooth/train_dreambooth_lora_flux2_klein.py'
SPEC = {'id': 'flux2-klein4b-lora', 'model_id': MODEL, 'revision': REVISION,
        'base_checkpoint_digest': BASE_DIGEST, 'source_revision': SOURCE, 'kind': 'flux'}
SIZE = 256
TARGETS = ('to_k', 'to_q', 'to_v', 'to_out.0')


def make_fixture(root):
    from PIL import Image, ImageDraw
    root = Path(root); root.mkdir(parents=True, exist_ok=True, mode=0o700); root.chmod(0o700)
    rows = []
    for ident, split, color, shape in [('train_a', 'train', '#d54530', 'square'),
            ('train_b', 'train', '#335fd0', 'circle'), ('eval_c', 'eval', '#328950', 'triangle')]:
        image = Image.new('RGB', (SIZE, SIZE), '#e9e6db'); draw = ImageDraw.Draw(image)
        if shape == 'square': draw.rectangle((64, 64, 192, 192), fill=color)
        elif shape == 'circle': draw.ellipse((64, 64, 192, 192), fill=color)
        else: draw.polygon([(128, 48), (48, 208), (208, 208)], fill=color)
        path = root / (ident + '.png'); image.save(path, format='PNG'); path.chmod(0o600)
        rows.append({'id': ident, 'split': split, 'path': path.name, 'sha256': core.sha(path),
            'caption': 'An original flat ' + shape + ' on a plain cream background.', 'width': SIZE, 'height': SIZE,
            'license': 'CC0-1.0', 'synthetic': True, 'consent_required': False, 'purpose': 'adapter-training-mechanics',
            'region': 'local', 'retention': 'delete-after-experiment'})
    value = {'schema_version': '1.0.0', 'dataset_id': 'flux-original-cc0-shapes-v1', 'production_data': False,
        'license': 'CC0-1.0', 'rights_approved': True, 'purpose': 'training', 'root': str(root.resolve()), 'rows': rows}
    core.write_json(root / 'manifest.json', core.canonical_dataset(value))
    return value


def _bundle(base_path, work, dataset=None, *, rank=2, seed=42, guard=lambda: None):
    import torch
    import numpy as np
    from PIL import Image
    from peft import LoraConfig
    from diffusers import Flux2KleinPipeline
    from diffusers.training_utils import compute_density_for_timestep_sampling, compute_loss_weighting_for_sd3
    core.require(importlib.metadata.version('diffusers') == '0.37.0', 'DIFFUSERS_VERSION')
    core.verify_base(base_path, SPEC); guard()
    pipe = Flux2KleinPipeline.from_pretrained(str(base_path), torch_dtype=torch.bfloat16,
        local_files_only=True, use_safetensors=True).to('cuda:0')
    pipe.set_progress_bar_config(disable=True)
    transformer = pipe.transformer
    for model in (transformer, pipe.vae, pipe.text_encoder):
        model.requires_grad_(False); model.eval()
    transformer.add_adapter(LoraConfig(r=rank, lora_alpha=rank * 2, lora_dropout=0.,
        init_lora_weights='gaussian', target_modules=list(TARGETS)))
    adapters = {}
    for name, parameter in transformer.named_parameters():
        allowed = 'lora_' in name
        if allowed:
            core.require(re.search(r'\.(?:to_k|to_q|to_v|to_out\.0)\.lora_[AB]\.default\.weight$', name), 'UNREVIEWED_LORA_TARGET')
        parameter.requires_grad_(allowed)
        if allowed:
            parameter.data = parameter.data.float(); adapters[name] = parameter
    core.require(adapters, 'LORA_MISSING')
    transformer.enable_gradient_checkpointing()
    batches = {'train': [], 'eval': []}
    if dataset is not None:
        mean = pipe.vae.bn.running_mean.view(1, -1, 1, 1).to('cuda:0')
        std = torch.sqrt(pipe.vae.bn.running_var.view(1, -1, 1, 1) + pipe.vae.config.batch_norm_eps).to('cuda:0')
        with torch.no_grad():
            for row in dataset['rows']:
                guard()
                with Image.open(Path(dataset['root']) / row['path']) as image:
                    core.require(image.mode == 'RGB' and image.size == (SIZE, SIZE), 'FIXTURE_GEOMETRY')
                    pixels = torch.from_numpy(np.asarray(image).copy()).permute(2, 0, 1)[None].to('cuda:0', dtype=torch.bfloat16) / 127.5 - 1.
                latent = pipe.vae.encode(pixels).latent_dist.mode()
                latent = (Flux2KleinPipeline._patchify_latents(latent) - mean) / std
                embeds, ids = pipe.encode_prompt(prompt=row['caption'], device=torch.device('cuda:0'),
                    num_images_per_prompt=1, max_sequence_length=128)
                batches[row['split']].append({'latents': latent.detach(), 'prompt_embeds': embeds.detach(), 'text_ids': ids.detach()})
        pipe.vae.to('cpu'); pipe.text_encoder.to('cpu'); torch.cuda.empty_cache()
    scheduler = pipe.scheduler
    def loss(batch):
        guard(); latent = batch['latents']; size = latent.shape[0]
        ids = Flux2KleinPipeline._prepare_latent_ids(latent).to(device=latent.device)
        noise = torch.randn_like(latent)
        u = compute_density_for_timestep_sampling(weighting_scheme='none', batch_size=size,
            logit_mean=0., logit_std=1., mode_scale=1.29)
        indices = (u * scheduler.config.num_train_timesteps).long()
        timesteps = scheduler.timesteps[indices].to(latent.device)
        sigma = scheduler.sigmas[indices].to(device=latent.device, dtype=latent.dtype)
        while sigma.ndim < latent.ndim: sigma = sigma.unsqueeze(-1)
        noisy = (1. - sigma) * latent + sigma * noise
        packed = Flux2KleinPipeline._pack_latents(noisy)
        guidance = torch.ones(size, device=latent.device) if transformer.config.guidance_embeds else None
        with torch.autocast(device_type='cuda', dtype=torch.bfloat16):
            prediction = transformer(hidden_states=packed, timestep=timesteps / 1000, guidance=guidance,
                encoder_hidden_states=batch['prompt_embeds'], txt_ids=batch['text_ids'], img_ids=ids, return_dict=False)[0]
        prediction = Flux2KleinPipeline._unpack_latents_with_ids(prediction[:, :packed.shape[1]], ids)
        weighting = compute_loss_weighting_for_sd3(weighting_scheme='none', sigmas=sigma)
        return (weighting.float() * (prediction.float() - (noise - latent).float()).square()).reshape(size, -1).mean(1).mean()
    return {'model': transformer, 'adapters': adapters, 'batches': batches, 'loss': loss, 'pipe': pipe}


def train(base_path, work_path, *, dataset, steps=4, resume_path=None, rank=2, seed=42, max_wall_seconds=300, cancelled=lambda: False):
    return core.train_loop(SPEC, _bundle, base_path, work_path, dataset=dataset, steps=steps, resume_path=resume_path,
        rank=rank, seed=seed, max_wall_seconds=max_wall_seconds, cancelled=cancelled)


def read_adapter(adapter_path):
    return core.read_adapter(adapter_path, SPEC)


def evaluate(base_path, adapter_path, dataset, *, work_path=None, seed=42, max_wall_seconds=300, cancelled=lambda: False):
    core.budget(0, 2, seed, max_wall_seconds); core.validate_dataset(dataset, 'flux'); core.read_adapter(adapter_path, SPEC)
    started = time.monotonic()
    def guard():
        if cancelled() or time.monotonic() - started >= max_wall_seconds: raise InterruptedError('Native image evaluation stopped')
    guard(); core.runtime_digest(); core.seed_runtime(seed)
    work = Path(work_path or Path(adapter_path).parent / 'independent-eval')
    bundle = _bundle(base_path, work, dataset, seed=seed, guard=guard)
    before = core.heldout(bundle); manifest = core.apply_adapter(bundle, adapter_path, SPEC); after = core.heldout(bundle)
    core.require(manifest['config']['dataset_digest'] == core.dataset_digest(dataset), 'EVALUATION_DATASET_CHANGED'); guard()
    return {**SPEC, 'before': before, 'after': after, 'adapter_sha256': manifest['adapter_sha256'],
        'dataset_digest': core.dataset_digest(dataset), 'independently_recomputed': True, 'quality_qualified': False}


def infer(base_path, adapter_path, prompt, parameters, output_path, *, cancelled=lambda: False, max_wall_seconds=300):
    core.budget(0, 2, 42, max_wall_seconds)
    core.require(isinstance(prompt, str) and 0 < len(prompt.strip()) <= 500 and '\x00' not in prompt, 'PROMPT_LIMIT')
    fixed = {'width': SIZE, 'height': SIZE, 'num_inference_steps': 4, 'seed': 42}
    core.require(isinstance(parameters, dict) and not set(parameters) - set(fixed) and
        all(type(parameters.get(key, value)) is int and parameters.get(key, value) == value for key, value in fixed.items()), 'INFERENCE_PRESET')
    core.require(os.getenv('TULSHE_DECODE_MODE') == 'broker', 'DECODE_BROKER_REQUIRED')
    core.read_adapter(adapter_path, SPEC); started = time.monotonic()
    def guard():
        if cancelled() or time.monotonic() - started >= max_wall_seconds: raise InterruptedError('Native private image stopped')
    guard(); core.seed_runtime(42)
    output = Path(output_path); output.parent.mkdir(parents=True, exist_ok=True)
    bundle = _bundle(base_path, output.parent / 'flux-load', guard=guard)
    manifest = core.apply_adapter(bundle, adapter_path, SPEC); bundle['model'].eval(); bundle['model'].requires_grad_(False)
    import torch
    def step(_pipe, _index, _timestep, values):
        guard(); return values
    with core.adapter_witness(bundle['model'], guard) as witness:
        result = bundle['pipe'](prompt=prompt, width=SIZE, height=SIZE, num_inference_steps=4, guidance_scale=1.,
        num_images_per_prompt=1, max_sequence_length=128, generator=torch.Generator(device='cuda').manual_seed(42),
        callback_on_step_end=step)
    guard(); core.require(witness['count'] > 0, 'ADAPTER_NOT_APPLIED'); core.require(len(result.images) == 1, 'IMAGE_COUNT')
    result.images[0].convert('RGB').save(output, format='PNG'); output.chmod(0o600)
    from services.workers.image.validation import validate_png
    from services.asset_processing.client import validate_content
    metadata = validate_png(output, expected_width=SIZE, expected_height=SIZE)
    decoded = validate_content({'mime_type': 'image/png', 'size_bytes': metadata['size_bytes'], 'checksum': metadata['sha256']},
        output, cancelled=cancelled)
    core.require(decoded.get('_sandbox', {}).get('full_decode') is True, 'DECODE_INCOMPLETE'); guard()
    return {**metadata, **SPEC, 'adapter_sha256': manifest['adapter_sha256'], 'dataset_digest': manifest['config']['dataset_digest'],
        'engine': 'native-private-flux2-lora', 'adapter_forward_calls': witness['count'], 'num_inference_steps': 4, 'seed': 42, 'decode_sandbox': decoded['_sandbox'],
        'synthetic': False, 'quality_qualified': False, 'production_eligible': False, 'wall_seconds': time.monotonic() - started}
