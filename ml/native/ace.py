"""Bounded native ACE Turbo LoRA training, exact resume and adapter-only loading.

The caller owns physical GPU custody and process deadlines. This module never
launches containers, acquires a second GPU lock, downloads weights or reads app
content. Only the original procedural CC0 fixture is admitted by this profile.
"""
from contextlib import contextmanager
import hashlib
import json
import math
import os
from pathlib import Path
import random
import re
import struct
import tempfile
import time

MODEL = 'ACE-Step/Ace-Step1.5'
REVISION = '19671f406d603126926c1b7e2adc169acbcade22'
BASE_DIGEST = '70e07c353fbbfe2bc5b62743c8cee48a11c530d55765e52d746dbf9dba17c106'
SOURCE = 'ca1e85fe9430179831e6bc6be790c332190a3866'
SPEC = {'id': 'ace15-turbo-lora', 'model_id': MODEL, 'revision': REVISION,
        'base_checkpoint_digest': BASE_DIGEST, 'source_revision': SOURCE, 'kind': 'ace'}
MAX_ADAPTER = 64 * 1024**2


class NativeTrainingError(ValueError):
    def __init__(self, code):
        self.code = code
        super().__init__('The bounded native adapter profile rejected this operation: ' + code)


def require(value, code):
    if not value:
        raise NativeTrainingError(code)


def packed(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()


def sha(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def write_json(path, value):
    path = Path(path); path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    temporary = path.with_name(path.name + '.tmp')
    with temporary.open('wb') as stream:
        stream.write(packed(value) + b'\n'); stream.flush(); os.fsync(stream.fileno())
    temporary.chmod(0o600); os.replace(temporary, path)


def canonical_dataset(dataset):
    require(isinstance(dataset, dict), 'DATASET_SCHEMA')
    return {key: value for key, value in dataset.items() if key not in {'root', 'dataset_digest', 'objects'}}


def dataset_digest(dataset):
    return hashlib.sha256(packed(canonical_dataset(dataset))).hexdigest()


def make_fixture(root):
    from services.workers.media.native.train_ace import make_fixture as original
    root = Path(root); root.mkdir(parents=True, exist_ok=True, mode=0o700); root.chmod(0o700)
    value = original(root)
    for row in value['rows']:
        (root / row['path']).chmod(0o600)
    value.update(root=str(root.resolve()), license='CC0-1.0', rights_approved=True, purpose='training')
    write_json(root / 'manifest.json', canonical_dataset(value))
    return value


def validate_dataset(dataset, kind):
    require(isinstance(dataset, dict) and dataset.get('schema_version') == '1.0.0' and
        dataset.get('production_data') is False and dataset.get('rights_approved') is True and
        dataset.get('license') == 'CC0-1.0' and dataset.get('purpose') == 'training', 'DATASET_RIGHTS')
    require(re.fullmatch(r'[A-Za-z0-9_.:-]{1,160}', str(dataset.get('dataset_id'))), 'DATASET_ID')
    root = Path(dataset.get('root', ''))
    require(root.is_absolute() and root.is_dir() and not root.is_symlink(), 'DATASET_ROOT')
    rows = dataset.get('rows'); require(isinstance(rows, list) and len(rows) == 3, 'DATASET_SPLITS')
    seen = set(); counts = {'train': 0, 'eval': 0}
    for row in rows:
        require(isinstance(row, dict) and row.get('license') == 'CC0-1.0' and row.get('synthetic') is True and
            row.get('consent_required') is False and row.get('split') in counts and isinstance(row.get('caption'), str) and
            0 < len(row['caption']) <= 500 and '\x00' not in row['caption'], 'DATASET_OBJECT_RIGHTS')
        name = row.get('path'); require(isinstance(name, str) and len(name) <= 160 and
            not Path(name).is_absolute() and '..' not in Path(name).parts, 'DATASET_PATH')
        path = root / name
        require(not path.is_symlink() and path.is_file() and path.resolve().is_relative_to(root.resolve()) and
            path.stat().st_size <= 4 * 1024**2 and re.fullmatch(r'[a-f0-9]{64}', str(row.get('sha256'))) and
            row['sha256'] == sha(path) and row['sha256'] not in seen, 'DATASET_INTEGRITY')
        require(path.suffix == ('.wav' if kind == 'ace' else '.png'), 'DATASET_MODALITY')
        seen.add(row['sha256']); counts[row['split']] += 1
    require(counts == {'train': 2, 'eval': 1}, 'DATASET_SPLITS')
    return rows


def budget(steps, rank, seed, maximum):
    require(type(steps) is int and 0 <= steps <= 4 and type(rank) is int and rank == 2 and
        type(seed) is int and 0 <= seed <= 2147483647 and type(maximum) in (int, float) and
        0 < maximum <= 600, 'TRAINING_BUDGET')


def runtime_digest():
    value = os.getenv('TULSHE_NATIVE_RUNTIME_IMAGE_DIGEST', os.getenv('TULSHE_RUNTIME_IMAGE_DIGEST', ''))
    require(re.fullmatch(r'sha256:[a-f0-9]{64}', value), 'RUNTIME_PIN')
    return value


def verify_base(base_path, spec):
    root = Path(base_path); require(root.is_dir() and not root.is_symlink(), 'BASE_PATH')
    image = spec['kind'] == 'flux'
    manifest = json.loads((root / ('tulshe-snapshot.json' if image else 'snapshot-manifest.json')).read_text())
    require(manifest.get('model_id') == spec['model_id'] and manifest.get('upstream_revision') == spec['revision'] and
        manifest.get('gated') is False and manifest.get('checkpoint_digest') == spec['base_checkpoint_digest'] and
        hashlib.sha256(packed(manifest['files'])).hexdigest() == spec['base_checkpoint_digest'], 'BASE_INTEGRITY')
    for row in manifest['files']:
        relative = row['file' if image else 'path']; path = root / relative
        require(not Path(relative).is_absolute() and '..' not in Path(relative).parts and not path.is_symlink() and
            path.is_file() and path.resolve().is_relative_to(root.resolve()) and path.stat().st_size == row['size_bytes'] and
            sha(path) == row['sha256'], 'BASE_INTEGRITY')
    return manifest


def seed_runtime(seed):
    os.environ.setdefault('CUBLAS_WORKSPACE_CONFIG', ':4096:8')
    import numpy as np
    import torch
    require(torch.cuda.device_count() == 1 and 'A100' in torch.cuda.get_device_name(0), 'ONE_A100_REQUIRED')
    torch.use_deterministic_algorithms(True)
    torch.backends.cuda.matmul.allow_tf32 = False; torch.backends.cudnn.benchmark = False
    random.seed(seed); np.random.seed(seed); torch.manual_seed(seed); torch.cuda.manual_seed_all(seed)
    return torch


@contextmanager
def evaluation_rng(seed=98765):
    import numpy as np
    import torch
    python = random.getstate(); numpy = np.random.get_state()
    try:
        with torch.random.fork_rng(devices=[0]):
            random.seed(seed); np.random.seed(seed); torch.manual_seed(seed); torch.cuda.manual_seed_all(seed)
            yield
    finally:
        random.setstate(python); np.random.set_state(numpy)


def heldout(bundle):
    import torch
    training = bundle['model'].training
    try:
        bundle['model'].eval()
        with evaluation_rng(), torch.no_grad():
            losses = [float(bundle['loss'](batch).detach().float().item()) for batch in bundle['batches']['eval']]
        require(losses and all(math.isfinite(value) for value in losses), 'NONFINITE_EVALUATION')
        return {'loss': sum(losses) / len(losses), 'sequences': len(losses)}
    finally:
        bundle['model'].train(training)


def tensor_digest(batches):
    """Bind actual preprocessed tensor values, excluding pickle/zip timestamps."""
    import torch
    entries = {}
    for split, values in batches.items():
        for index, batch in enumerate(values):
            for name, tensor in batch.items():
                if isinstance(tensor, torch.Tensor):
                    raw = tensor.detach().cpu().contiguous().view(torch.uint8).numpy().tobytes()
                    entries[f'{split}.{index}.{name}'] = {'sha256': hashlib.sha256(raw).hexdigest(),
                        'shape': list(tensor.shape), 'dtype': str(tensor.dtype)}
    require(entries, 'PREPROCESS_EMPTY')
    return hashlib.sha256(packed(entries)).hexdigest()


def export_adapter(work, bundle, config, checkpoint):
    from safetensors.torch import save_file
    folder = Path(work) / 'adapter'; folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    tensors = {name: parameter.detach().float().cpu().contiguous() for name, parameter in bundle['adapters'].items()}
    target = folder / 'adapter_model.safetensors'; temporary = folder / 'adapter.tmp'
    save_file(tensors, str(temporary)); temporary.chmod(0o600); os.replace(temporary, target)
    require(target.stat().st_size <= MAX_ADAPTER, 'ADAPTER_LIMIT')
    manifest = {'schema_version': '1.0.0', 'format': 'named-lora-parameters-v1', 'config': config,
        'adapter_file': target.name, 'adapter_sha256': sha(target), 'checkpoint_digest': checkpoint['checkpoint_digest'],
        'tensors': {name: {'shape': list(tensor.shape), 'dtype': 'F32'} for name, tensor in tensors.items()},
        'quality_qualified': False, 'production_eligible': False}
    write_json(folder / 'adapter.json', manifest)
    return folder, manifest


def _unique_json(items):
    value = {}
    for key, item in items:
        require(key not in value, 'ADAPTER_DUPLICATE_KEY'); value[key] = item
    return value


def read_adapter(adapter_path, spec=SPEC):
    path = Path(adapter_path); path = path / 'adapter.json' if path.is_dir() else path
    require(path.name == 'adapter.json' and path.is_file() and not path.is_symlink() and path.stat().st_size <= 1024**2, 'ADAPTER_MANIFEST')
    manifest = json.loads(path.read_text(), object_pairs_hook=_unique_json); config = manifest.get('config', {})
    require(manifest.get('schema_version') == '1.0.0' and manifest.get('format') == 'named-lora-parameters-v1' and
        all(config.get(key) == value for key, value in spec.items()) and config.get('rank') == 2 and
        manifest.get('adapter_file') == 'adapter_model.safetensors', 'ADAPTER_BASE_MISMATCH')
    from . import checkpoint as checkpoints
    checkpoints.validate_config(config)
    require(re.fullmatch(r'[a-f0-9]{64}', str(manifest.get('checkpoint_digest'))), 'ADAPTER_CHECKPOINT')
    file = path.parent / manifest['adapter_file']
    require(file.is_file() and not file.is_symlink() and 8 < file.stat().st_size <= MAX_ADAPTER and
        sha(file) == manifest.get('adapter_sha256'), 'ADAPTER_INTEGRITY')
    with file.open('rb') as stream:
        length = struct.unpack('<Q', stream.read(8))[0]
        require(2 <= length <= min(1024**2, file.stat().st_size - 8), 'ADAPTER_HEADER')
        header = json.loads(stream.read(length), object_pairs_hook=_unique_json)
    require(isinstance(header, dict) and 0 < len(header) <= 2049, 'ADAPTER_HEADER')
    ranges = []
    for name, value in header.items():
        if name == '__metadata__':
            require(isinstance(value, dict) and len(packed(value)) <= 4096, 'ADAPTER_HEADER'); continue
        require(isinstance(name, str) and re.fullmatch(r'[A-Za-z0-9_.:-]{1,256}', name) and
            isinstance(value, dict) and set(value) == {'shape', 'dtype', 'data_offsets'} and value['dtype'] == 'F32', 'ADAPTER_HEADER')
        shape, offsets = value['shape'], value['data_offsets']
        require(isinstance(shape, list) and len(shape) == 2 and all(type(v) is int and 0 < v <= 16384 for v in shape) and
            isinstance(offsets, list) and len(offsets) == 2 and all(type(v) is int for v in offsets) and
            0 <= offsets[0] < offsets[1] <= file.stat().st_size - 8 - length and offsets[1] - offsets[0] == math.prod(shape) * 4, 'ADAPTER_OFFSETS')
        ranges.append(tuple(offsets))
    cursor = 0
    for start, end in sorted(ranges):
        require(start == cursor, 'ADAPTER_OFFSETS'); cursor = end
    require(cursor == file.stat().st_size - 8 - length, 'ADAPTER_OFFSETS')
    declared = manifest.get('tensors')
    actual = {name: {'shape': value['shape'], 'dtype': value['dtype']} for name, value in header.items() if name != '__metadata__'}
    require(isinstance(declared, dict) and declared and declared == actual and all(value['dtype'] == 'F32' for value in actual.values()), 'ADAPTER_TENSORS')
    return manifest, file


def apply_adapter(bundle, adapter_path, spec):
    from safetensors.torch import load_file
    import torch
    manifest, file = read_adapter(adapter_path, spec); values = load_file(str(file), device='cpu')
    expected = bundle['adapters']
    require(set(values) == set(expected) and all(list(values[name].shape) == list(parameter.shape) and
        values[name].dtype == torch.float32 and bool(torch.isfinite(values[name]).all()) for name, parameter in expected.items()), 'ADAPTER_TENSORS')
    with torch.no_grad():
        for name, parameter in expected.items():
            parameter.copy_(values[name].to(device=parameter.device, dtype=parameter.dtype))
    return manifest


@contextmanager
def adapter_witness(model, guard):
    calls = {'count': 0}; hooks = []
    def observed(*_):
        guard(); calls['count'] += 1
    for name, module in model.named_modules():
        if name.endswith('.lora_B.default'):
            hooks.append(module.register_forward_pre_hook(observed))
    require(hooks, 'ADAPTER_FORWARD_WITNESS_MISSING')
    try:
        yield calls
    finally:
        for hook in hooks: hook.remove()


def train_loop(spec, loader, base_path, work_path, *, dataset, steps=4, resume_path=None, rank=2,
               seed=42, max_wall_seconds=300, cancelled=lambda: False):
    budget(steps, rank, seed, max_wall_seconds); require(steps > 0, 'TRAINING_BUDGET')
    validate_dataset(dataset, spec['kind']); image = runtime_digest()
    started = time.monotonic(); work = Path(work_path).resolve(); work.mkdir(parents=True, exist_ok=True, mode=0o700)
    def guard():
        if cancelled() or time.monotonic() - started >= max_wall_seconds:
            raise InterruptedError('Native adapter execution stopped at its admitted boundary')
    guard(); torch = seed_runtime(seed)
    bundle = loader(base_path, work, dataset, rank=rank, seed=seed, guard=guard)
    require(bundle['adapters'] and all(parameter.requires_grad for parameter in bundle['adapters'].values()) and
        all(not parameter.requires_grad or name in bundle['adapters'] for name, parameter in bundle['model'].named_parameters()), 'BASE_NOT_FROZEN')
    optimizer = torch.optim.AdamW(list(bundle['adapters'].values()), lr=1e-4, weight_decay=0)
    scheduler = torch.optim.lr_scheduler.LambdaLR(optimizer, lr_lambda=lambda _: 1.0)
    generator = torch.Generator(device='cpu').manual_seed(seed)
    state = {'permutation': torch.randperm(len(bundle['batches']['train']), generator=generator).tolist(),
        'cursor': 0, 'epoch': 0, 'global_step': 0, 'accumulation_steps': 0}
    code = [Path(__file__), Path(__file__).with_name('checkpoint.py')]
    if spec['kind'] == 'flux': code.append(Path(__file__).with_name('flux.py'))
    kernel = hashlib.sha256(packed({'files': {path.name: sha(path) for path in code},
        'deterministic_algorithms': True, 'tf32': False, 'precision': 'BF16-base-F32-LoRA', 'accumulation': 1})).hexdigest()
    template = hashlib.sha256(packed({'profile': spec['id'], 'source': spec['source_revision'],
        'recipe': 'original-cc0-native-preprocess-v1', 'batch_size': 1, 'eval_seed': 98765})).hexdigest()
    config = {**spec, 'rank': rank, 'alpha': rank * 2, 'seed': seed, 'learning_rate': 1e-4, 'weight_decay': 0,
        'optimizer': 'AdamW', 'scheduler': 'constant-lambda-v1', 'batch_size': 1, 'gradient_accumulation_steps': 1,
        'total_steps_cap': 4, 'tokenizer_digest': spec['base_checkpoint_digest'],
        'template_digest': template, 'kernel_profile_digest': kernel, 'dataset_digest': dataset_digest(dataset), 'preprocessing_digest': tensor_digest(bundle['batches']),
        'runtime_image_digest': image, 'workspace_namespace': dataset.get('workspace_namespace', 'public-synthetic')}
    before = heldout(bundle)
    from . import checkpoint as checkpoints
    if resume_path is not None:
        state = checkpoints.restore(resume_path, adapter_params=bundle['adapters'], optimizer=optimizer,
            scheduler=scheduler, config=config, extra_rng_generators={'sampler': generator})
    require(state['global_step'] <= steps and len(state['permutation']) == len(bundle['batches']['train']), 'RESUME_CURSOR')
    initial = state['global_step']; history = []; status = 'completed'; stop_reason = None
    starting = {name: parameter.detach().float().cpu().clone() for name, parameter in bundle['adapters'].items()}
    def save():
        return checkpoints.save(work / 'checkpoints' / ('step-' + str(state['global_step'])), adapter_params=bundle['adapters'],
            optimizer=optimizer, scheduler=scheduler, sampler_state=state, config=config, extra_rng_generators={'sampler': generator})
    checkpoint = save()
    try:
        bundle['model'].train()
        while state['global_step'] < steps:
            guard(); index = state['permutation'][state['cursor']]
            optimizer.zero_grad(set_to_none=True)
            loss = bundle['loss'](bundle['batches']['train'][index]); require(bool(torch.isfinite(loss).all()), 'NONFINITE_TRAINING')
            loss.backward(); guard(); torch.nn.utils.clip_grad_norm_(list(bundle['adapters'].values()), 1.0)
            optimizer.step(); scheduler.step(); optimizer.zero_grad(set_to_none=True)
            state['global_step'] += 1; state['cursor'] += 1
            if state['cursor'] == len(state['permutation']):
                state.update(cursor=0, epoch=state['epoch'] + 1,
                    permutation=torch.randperm(len(state['permutation']), generator=generator).tolist())
            checkpoint = save()
            history.append({'step': state['global_step'], 'sample_index': index, 'loss': float(loss.detach().float().item())})
    except InterruptedError:
        status = 'cancelled'; stop_reason = 'cancelled' if cancelled() else 'wall_limit'
        optimizer.zero_grad(set_to_none=True)
        # The last complete optimizer boundary is the sole resumable commit.
        state = checkpoints.restore(checkpoint['checkpoint_path'], adapter_params=bundle['adapters'], optimizer=optimizer,
            scheduler=scheduler, config=config, extra_rng_generators={'sampler': generator})
    delta = sum(float((parameter.detach().float().cpu() - starting[name]).square().sum().item()) for name, parameter in bundle['adapters'].items())
    require(math.isfinite(delta) and (status != 'completed' or state['global_step'] == initial or delta > 0), 'NO_ADAPTER_UPDATE')
    after = None
    if status == 'completed':
        try:
            guard(); after = heldout(bundle); guard()
        except InterruptedError:
            status = 'cancelled'; stop_reason = 'cancelled' if cancelled() else 'wall_limit'
    folder, adapter = export_adapter(work, bundle, config, checkpoint)
    result = {'schema_version': '1.0.0', **spec, 'state': status, 'steps': state['global_step'] - initial,
        'total_steps': state['global_step'], 'history': history, 'before': before, 'after': after,
        'heldout_loss_before': before['loss'], 'heldout_loss_after': after['loss'] if after is not None else None,
        'evaluation_skipped': after is None, 'stop_reason': stop_reason, 'dataset_digest': config['dataset_digest'],
        'adapter_sha256': adapter['adapter_sha256'], 'checkpoint_digest': checkpoint['checkpoint_digest'],
        'tensor_sha256': checkpoint['tensor_sha256'], 'global_step': state['global_step'],
        'trainable_parameters': sum(parameter.numel() for parameter in bundle['adapters'].values()),
        'adapter_delta_squared': delta, 'full_state_resume_supported': True, 'wall_seconds': time.monotonic() - started,
        'runtime_image_digest': image, 'quality_qualified': False, 'production_eligible': False,
        'peak_allocated_bytes': torch.cuda.max_memory_allocated(), 'preprocessing_digest': config['preprocessing_digest']}
    write_json(work / 'metrics.json', result)
    return {'metrics': result, 'checkpoint_path': checkpoint['manifest_path'], 'adapter_path': str(folder),
        'state': status, 'total_steps': state['global_step']}


def cached_batches(directory, paths, *, expected_count, guard=lambda: None):
    """Load only this owned split through the pinned upstream path sanitizer."""
    directory = Path(directory)
    require(directory.is_absolute() and directory.resolve() == directory and directory.is_dir() and
        not directory.is_symlink() and directory.stat().st_uid == os.getuid(), 'PREPROCESS_SCOPE')
    require(type(expected_count) is int and expected_count in (1, 2) and isinstance(paths, list) and
        len(paths) == expected_count, 'PREPROCESS_FAILED')
    files = [Path(value) for value in paths]
    require(len(set(files)) == expected_count and all(file.parent == directory and file.suffix == '.pt' and
        file.is_file() and not file.is_symlink() and file.resolve() == file and file.stat().st_nlink == 1 and
        file.stat().st_uid == os.getuid() for file in files), 'PREPROCESS_SCOPE')
    manifest = directory / 'manifest.json'
    require(manifest.is_file() and not manifest.is_symlink() and manifest.stat().st_nlink == 1 and
        manifest.stat().st_uid == os.getuid() and manifest.stat().st_size <= 1024**2 and
        {file.name for file in directory.iterdir()} == {file.name for file in files} | {'manifest.json'}, 'PREPROCESS_SCOPE')
    value = json.loads(manifest.read_text(), object_pairs_hook=_unique_json)
    require(type(value) is dict and value.get('samples') == [file.name for file in files] and
        type(value.get('num_samples')) is int and value['num_samples'] == expected_count, 'PREPROCESS_FAILED')
    from acestep.training.data_module import PreprocessedTensorDataset, collate_preprocessed_batch
    from acestep.training.path_safety import get_safe_root, set_safe_root
    previous = get_safe_root()
    try:
        set_safe_root(str(directory)); guard()
        cached = PreprocessedTensorDataset(str(directory))
        require(len(cached) == expected_count and cached.valid_paths == [str(file) for file in files], 'PREPROCESS_FAILED')
        result = []
        for index in range(expected_count):
            guard(); result.append(collate_preprocessed_batch([cached[index]]))
        return result
    finally:
        set_safe_root(previous)


def _bundle(base_path, work, dataset=None, *, rank=2, seed=42, guard=lambda: None):
    import torch
    from services.workers.media.native.music import NativeMusicGenerator
    from acestep.training.configs import LoRAConfig, TrainingConfig
    from acestep.training.trainer import PreprocessedLoRAModule
    verify_base(base_path, SPEC); guard()
    native = NativeMusicGenerator(str(base_path), runtime_digest(), Path(work) / 'overlay'); handler = native.handler
    batches = {'train': [], 'eval': []}
    if dataset is not None:
        from acestep.training.dataset_builder import DatasetBuilder, AudioSample
        from services.workers.media.native.train_ace import load_pcm_fixture
        import acestep.training.dataset_builder_modules.preprocess as preprocessing
        original = preprocessing.load_audio_stereo; preprocessing.load_audio_stereo = load_pcm_fixture
        try:
            for split in batches:
                builder = DatasetBuilder()
                builder.samples = [AudioSample(id=row['id'], audio_path=str(Path(dataset['root']) / row['path']), filename=row['path'],
                    caption=row['caption'], lyrics='[Instrumental]', duration=5, language='en', is_instrumental=True,
                    labeled=True, bpm=120) for row in dataset['rows'] if row['split'] == split]
                directory = Path(work) / 'tensors' / split
                paths, _ = builder.preprocess_to_tensors(handler, str(directory), max_duration=5, preprocess_mode='lora')
                require(len(paths) == (2 if split == 'train' else 1), 'PREPROCESS_FAILED'); guard()
                batches[split] = cached_batches(directory, paths, expected_count=2 if split == 'train' else 1, guard=guard)
        finally:
            preprocessing.load_audio_stereo = original
    if dataset is not None:
        handler.vae.to('cpu'); handler.text_encoder.to('cpu'); torch.cuda.empty_cache()
    module = PreprocessedLoRAModule(handler.model, LoRAConfig(r=rank, alpha=rank * 2, dropout=0.),
        TrainingConfig(batch_size=1, gradient_accumulation_steps=1, gradient_checkpointing=False, seed=seed),
        device=handler.device, dtype=handler.dtype)
    adapters = {}
    for name, parameter in module.model.named_parameters():
        allowed = 'lora_' in name
        if allowed:
            require(re.search(r'layers\.(?:[0-9]|1[0-9]|2[0-3])\.(?:self_attn|cross_attn)\.(?:q_proj|k_proj|v_proj|o_proj)\.lora_[AB]\.default\.weight$', name), 'UNREVIEWED_LORA_TARGET')
        parameter.requires_grad_(allowed)
        if allowed:
            parameter.data = parameter.data.float(); adapters[name] = parameter
    require(len(adapters) == 384, 'ACE_ADAPTER_GEOMETRY')
    def loss(batch):
        guard()
        with torch.autocast(device_type='cuda', dtype=torch.bfloat16):
            return module.training_step(batch)
    return {'model': module.model, 'adapters': adapters, 'batches': batches, 'loss': loss, 'handler': handler}


def train(base_path, work_path, *, dataset, steps=4, resume_path=None, rank=2, seed=42, max_wall_seconds=300, cancelled=lambda: False):
    return train_loop(SPEC, _bundle, base_path, work_path, dataset=dataset, steps=steps, resume_path=resume_path,
        rank=rank, seed=seed, max_wall_seconds=max_wall_seconds, cancelled=cancelled)


def evaluate(base_path, adapter_path, dataset, *, work_path=None, seed=42, max_wall_seconds=300, cancelled=lambda: False):
    budget(0, 2, seed, max_wall_seconds); validate_dataset(dataset, 'ace'); read_adapter(adapter_path, SPEC)
    started = time.monotonic()
    def guard():
        if cancelled() or time.monotonic() - started >= max_wall_seconds: raise InterruptedError('Native audio evaluation stopped')
    guard(); runtime_digest(); seed_runtime(seed)
    work = Path(work_path or Path(adapter_path).parent / 'independent-eval')
    bundle = _bundle(base_path, work, dataset, seed=seed, guard=guard)
    before = heldout(bundle); manifest = apply_adapter(bundle, adapter_path, SPEC); after = heldout(bundle)
    require(manifest['config']['dataset_digest'] == dataset_digest(dataset), 'EVALUATION_DATASET_CHANGED'); guard()
    return {**SPEC, 'before': before, 'after': after, 'adapter_sha256': manifest['adapter_sha256'],
        'dataset_digest': dataset_digest(dataset), 'independently_recomputed': True, 'quality_qualified': False}


def infer(base_path, adapter_path, prompt, parameters, output_path, *, cancelled=lambda: False, max_wall_seconds=300):
    budget(0, 2, 42, max_wall_seconds)
    require(isinstance(prompt, str) and 0 < len(prompt.strip()) <= 500 and '\x00' not in prompt, 'PROMPT_LIMIT')
    require(isinstance(parameters, dict) and not set(parameters) - {'duration_seconds', 'seed', 'num_inference_steps'} and
        all(type(parameters.get(key, value)) is int and parameters.get(key, value) == value for key, value in
            {'duration_seconds': 10, 'seed': 42, 'num_inference_steps': 8}.items()), 'INFERENCE_PRESET')
    require(os.getenv('TULSHE_DECODE_MODE') == 'broker', 'DECODE_BROKER_REQUIRED')
    read_adapter(adapter_path, SPEC); started = time.monotonic()
    def guard():
        if cancelled() or time.monotonic() - started >= max_wall_seconds: raise InterruptedError('Native private music stopped')
    guard(); seed_runtime(42); output = Path(output_path); output.parent.mkdir(parents=True, exist_ok=True)
    require(not output.exists() and not output.is_symlink(), 'OUTPUT_SCOPE')
    # The worker exports a closed output.wav bundle. Model overlays and upstream
    # generation sidecars belong to sibling scratch, never to that export tree.
    with tempfile.TemporaryDirectory(prefix='ace-infer-', dir=output.parent.parent) as temporary:
        scratch = Path(temporary); scratch.chmod(0o700); raw = scratch / 'raw'
        bundle = _bundle(base_path, scratch / 'load', guard=guard); manifest = apply_adapter(bundle, adapter_path, SPEC)
        from acestep.inference import GenerationParams, GenerationConfig, generate_music
        from services.workers.media.native.music import validate_music
        from services.asset_processing.client import probe
        handler = bundle['handler']; handler.model.eval(); handler.model.requires_grad_(False)
        handler.model.decoder.set_adapter('default'); handler.model.decoder.enable_adapter_layers()
        handler.lora_loaded = True; handler.use_lora = True; handler.lora_scale = 1.0
        handler._active_loras = {'default': 1.0}; handler._lora_active_adapter = 'default'
        hook = handler.model.decoder.register_forward_pre_hook(lambda *_: guard())
        try:
            with adapter_witness(handler.model, guard) as witness:
                result = generate_music(handler, None, GenerationParams(caption=prompt, lyrics='[Instrumental]', instrumental=True,
                duration=10, bpm=120, vocal_language='en', inference_steps=8, guidance_scale=1., seed=42,
                thinking=False, use_cot_metas=False, use_cot_caption=False, use_cot_language=False),
                GenerationConfig(batch_size=1, seeds=[42], use_random_seed=False, audio_format='wav'), save_dir=str(raw))
        finally:
            hook.remove()
        guard(); require(witness['count'] > 0, 'ADAPTER_NOT_APPLIED'); require(result.success and len(result.audios) == 1, 'NATIVE_GENERATION_FAILED')
        source = Path(result.audios[0]['path'])
        require(source.is_file() and not source.is_symlink() and source.resolve().is_relative_to(raw.resolve()) and
            source.stat().st_nlink == 1 and source.stat().st_size <= 44 + 48000 * 4 * 10, 'OUTPUT_SCOPE')
        data = source.read_bytes(); metadata = validate_music(data, duration_seconds=10)
        decoded = probe(source, cancelled=cancelled, timeout=45, max_duration_seconds=10.1, max_tracks=1)
        require(decoded.get('_sandbox', {}).get('full_decode') is True and sha(source) == metadata['sha256'], 'DECODE_INCOMPLETE'); guard()
        descriptor = os.open(output, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        try:
            with os.fdopen(descriptor, 'wb') as stream: stream.write(data); stream.flush(); os.fsync(stream.fileno())
        except BaseException:
            output.unlink(missing_ok=True)
            raise
        return {**metadata, **SPEC, 'adapter_sha256': manifest['adapter_sha256'], 'dataset_digest': manifest['config']['dataset_digest'],
            'engine': 'native-private-ace-lora', 'adapter_forward_calls': witness['count'], 'num_inference_steps': 8, 'seed': 42, 'decode_sandbox': decoded['_sandbox'],
            'synthetic': False, 'quality_qualified': False, 'production_eligible': False, 'wall_seconds': time.monotonic() - started}
