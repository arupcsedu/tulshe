"""Private, content-addressed LTX adapters and matched production commands.

Only an operator-controlled runner may call these functions. There are no HTTP
routes, model admissions, GPU calls or public activation in this module. A valid
command/adapter is not evidence of a completed video or a quality improvement.
"""
from copy import deepcopy
import hashlib
import json
import math
import os
from pathlib import Path
import re
import secrets
import shutil
import stat
import struct

from services.workers.media.native import conditioned_ltx_profile as pins
from services.workers.media.native import story_ltx_binding as binding
from services.workers.media.native import story_video_spec as video_spec

SCHEMA = 'ltx-private-production-v1'
SHA = re.compile(r'^[0-9a-f]{64}$')
IDENT = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_.:-]{0,99}$')
MAX_ADAPTER_BYTES = 512 * 1024**2
MAX_JSON_BYTES = 4 * 1024**2


def _require(value, code):
    if not value: raise ValueError(code)


def packed(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False).encode()


def digest(value):
    return hashlib.sha256(packed(value)).hexdigest()


def _recipe(value):
    # The ordinary API can import this module without loading the campaign
    # executor or extending an existing native image's source closure.
    from ml.ltx_lab.campaign import recipe
    return recipe(value)


def _directory(path, *, create=False):
    path = Path(path).absolute()
    if create: path.mkdir(parents=True, mode=0o700, exist_ok=True)
    _require(path.resolve() == path and path.is_dir(), 'PRODUCTION_PRIVATE_DIRECTORY')
    info = path.stat()
    _require(info.st_uid == os.getuid() and not info.st_mode & 0o077, 'PRODUCTION_PRIVATE_DIRECTORY')
    return path


def _file(path, *, limit):
    path = Path(path).absolute()
    _require(path.resolve() == path, 'PRODUCTION_PRIVATE_FILE')
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        info = os.fstat(descriptor)
        _require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid()
                 and not info.st_mode & 0o077 and info.st_nlink == 1
                 and 0 < info.st_size <= limit, 'PRODUCTION_PRIVATE_FILE')
        with os.fdopen(descriptor, 'rb', closefd=False) as stream:
            checksum = hashlib.file_digest(stream, 'sha256').hexdigest()
        after = os.fstat(descriptor)
        _require((info.st_size, info.st_mtime_ns) == (after.st_size, after.st_mtime_ns), 'PRODUCTION_FILE_CHANGED')
        return path, checksum, info.st_size
    finally:
        os.close(descriptor)


def _json(path):
    path, checksum, size = _file(path, limit=MAX_JSON_BYTES)
    raw = path.read_bytes()
    _require(len(raw) == size and hashlib.sha256(raw).hexdigest() == checksum, 'PRODUCTION_FILE_CHANGED')
    value = json.loads(raw)
    _require(type(value) is dict, 'PRODUCTION_RECORD_SCHEMA')
    return value, checksum


def _write(path, raw):
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(descriptor, 'wb') as stream:
        stream.write(raw); stream.flush(); os.fsync(stream.fileno())


def _scope(store, workspace_id, campaign_id, *, create=False):
    _require(all(type(item) is str and IDENT.fullmatch(item) for item in [workspace_id, campaign_id]), 'PRODUCTION_SCOPE')
    root = _directory(store, create=create)
    for part in ['workspaces', workspace_id, 'campaigns', campaign_id]:
        root = _directory(root / part, create=create)
    return root


def source_digest():
    """Bind the private wrapper and complete existing production source closure."""
    return digest({'production.py': hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                   'story_source_digest': video_spec.source_digest()})


def runtime_device(value):
    """Resolve only a complete trusted private-runtime identity; legacy is GPU4."""
    legacy={'runtime_image_digest','executor_digest','source_digest'}
    _require(type(value)is dict and set(value)in(legacy,legacy|{'physical_device','gpu_uuid'}),
             'PRODUCTION_RUNTIME_DEVICE')
    _require(type(value.get('runtime_image_digest'))is str
             and re.fullmatch(r'sha256:[0-9a-f]{64}',value['runtime_image_digest'])
             and all(type(value.get(key))is str and SHA.fullmatch(value[key])
                     for key in ['executor_digest','source_digest']),'PRODUCTION_RUNTIME_DEVICE')
    if set(value)==legacy:return 4
    _require(type(value.get('physical_device'))is int and value['physical_device']in{0,4}
             and type(value.get('gpu_uuid'))is str
             and re.fullmatch(r'GPU-[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}',value['gpu_uuid']),
             'PRODUCTION_RUNTIME_DEVICE')
    return value['physical_device']


def inspect_adapter(path, manifest):
    """Parse the bounded safetensors header, without Torch or pickle loading."""
    _require(type(manifest) is dict and type(manifest.get('recipe')) is dict, 'PRODUCTION_ADAPTER_FORMAT')
    path, checksum, size = _file(path, limit=MAX_ADAPTER_BYTES)
    with path.open('rb') as stream:
        prefix = stream.read(8)
        _require(len(prefix) == 8, 'PRODUCTION_ADAPTER_HEADER')
        header_size = struct.unpack('<Q', prefix)[0]
        _require(0 < header_size <= MAX_JSON_BYTES and 8 + header_size < size, 'PRODUCTION_ADAPTER_HEADER')
        header = json.loads(stream.read(header_size))
    recipe = _recipe(manifest.get('recipe'))
    _require(manifest.get('alpha') == recipe['rank'] and manifest.get('adapter_scale') == 1.
             and type(manifest.get('adapter_scale')) is float
             and manifest.get('format') == 'upstream-Comfy-diffusion_model-lora_A-B-weight', 'PRODUCTION_ADAPTER_FORMAT')
    targets = manifest.get('targets')
    _require(type(targets) is list and 1 <= len(targets) <= 2048 and all(type(target) is str for target in targets)
             and len(targets) == len(set(targets))
             and all(type(target) is str and re.fullmatch(
                 r'transformer_blocks\.\d{1,3}\.attn[12]\.to_(?:q|k|v|out\.0)', target) for target in targets), 'PRODUCTION_ADAPTER_TARGETS')
    names = {f'diffusion_model.{target}.lora_{letter}.weight' for target in targets for letter in ['A', 'B']}
    _require(type(header) is dict and set(header) - {'__metadata__'} == names, 'PRODUCTION_ADAPTER_TENSORS')
    end = size - 8 - header_size; spans = []
    for target in targets:
        shapes = {}
        for letter in ['A', 'B']:
            tensor = header[f'diffusion_model.{target}.lora_{letter}.weight']
            _require(type(tensor) is dict and tensor.get('dtype') == 'F32', 'PRODUCTION_ADAPTER_DTYPE')
            shape, offsets = tensor.get('shape'), tensor.get('data_offsets')
            _require(type(shape) is list and len(shape) == 2 and all(type(n) is int and 0 < n <= 65536 for n in shape)
                     and type(offsets) is list and len(offsets) == 2 and all(type(n) is int for n in offsets)
                     and 0 <= offsets[0] < offsets[1] <= end
                     and offsets[1] - offsets[0] == math.prod(shape) * 4, 'PRODUCTION_ADAPTER_SHAPE')
            _require(shape[0 if letter == 'A' else 1] == recipe['rank'], 'PRODUCTION_ADAPTER_RANK')
            shapes[letter] = shape; spans.append(offsets)
        _require(shapes['A'][1] > 0 and shapes['B'][0] > 0, 'PRODUCTION_ADAPTER_SHAPE')
    spans.sort()
    _require(spans[0][0] == 0 and spans[-1][1] == end
             and all(a[1] == b[0] for a, b in zip(spans, spans[1:])), 'PRODUCTION_ADAPTER_OFFSETS')
    _require(checksum == manifest.get('adapter_sha256'), 'PRODUCTION_ADAPTER_CHANGED')
    return {'sha256': checksum, 'size_bytes': size, 'tensor_count': len(names), 'rank': recipe['rank']}


def approve_private_adapter(store, training_dir, intent_path, receipt_path, *, workspace_id,
                            campaign_id, dataset_digest, config_digest, runtime_image_digest):
    """Copy an actual trained adapter into a server-controlled private registry.

    Inputs are operator paths, never HTTP fields. Approval permits bounded
    private evaluation only; it does not declare serving/quality/release ready.
    """
    _require(SHA.fullmatch(str(dataset_digest)) and SHA.fullmatch(str(config_digest))
             and re.fullmatch(r'sha256:[0-9a-f]{64}', str(runtime_image_digest)), 'PRODUCTION_PINS')
    training_dir = _directory(training_dir)
    adapter, adapter_manifest_sha = _json(training_dir / 'adapter.json')
    result, result_sha = _json(training_dir / 'result.json')
    intent, intent_sha = _json(intent_path); receipt, receipt_sha = _json(receipt_path)
    _require(type(result.get('training')) is dict and type(receipt.get('custody')) is dict
             and type(receipt.get('qualification')) is dict and type(result.get('artifacts')) is list
             and all(type(item) is dict for item in result['artifacts']), 'PRODUCTION_TRAINING_RECORD')
    _require(adapter.get('schema_version') == 'ltx-kubric-adapter-v1'
             and adapter.get('base') == pins.snapshot_manifest()
             and result.get('schema_version') == 'ltx-kubric-training-result-v1'
             and result.get('state') == 'completed', 'PRODUCTION_TRAINING_RECORD')
    _require(intent.get('schema_version') == 'tulshe-ltx-campaign-probe-intent-v1'
             and receipt.get('schema_version') == 'tulshe-ltx-campaign-probe-receipt-v1'
             and receipt.get('status') == 'completed' and receipt.get('intent_sha256') == intent_sha
             and receipt.get('result_sha256') == result_sha
             and intent.get('base_revision') == pins.UPSTREAM_REVISION
             and type(intent.get('device')) is int and intent['device'] in {0,4}
             and type(result.get('physical_device'))is int and result['physical_device']==intent['device']
             and result.get('physical_uuid') == intent.get('gpu_uuid'), 'PRODUCTION_NATIVE_RECEIPT')
    for key in ['native_action_id', 'dataset_digest', 'config_digest', 'image_digest', 'executor_digest', 'engine_digest', 'base_revision', 'device', 'gpu_uuid']:
        _require(key in intent and intent[key] == receipt.get(key), 'PRODUCTION_NATIVE_RECEIPT')
    _require(IDENT.fullmatch(str(intent['native_action_id']))
             and re.fullmatch(r'sha256:[0-9a-f]{64}', str(intent['image_digest']))
             and all(SHA.fullmatch(str(intent[key])) for key in ['executor_digest','engine_digest'])
             and re.fullmatch(r'GPU-[0-9a-f-]{36}', str(intent['gpu_uuid']))
             and result.get('dataset_id') == 'kubric5d-tiny-v1', 'PRODUCTION_NATIVE_RECEIPT')
    _require(all(receipt.get('custody', {}).get(key) is True for key in
                 ['mutex_held_through_cuda_drain', 'drain_confirmed', 'prior_profile_restored']), 'PRODUCTION_NATIVE_DRAIN')
    for key, expected in [('dataset_digest', dataset_digest), ('config_digest', config_digest)]:
        _require(all(value.get(key) == expected for value in [adapter, result, intent, receipt]), 'PRODUCTION_TRAINING_BINDING')
    for key in ['records_digest', 'recipe_digest']:
        _require(SHA.fullmatch(str(adapter.get(key))) and adapter[key] == result.get(key), 'PRODUCTION_TRAINING_BINDING')
    _require(digest(_recipe(adapter['recipe'])) == adapter['recipe_digest'], 'PRODUCTION_TRAINING_BINDING')
    inspected = inspect_adapter(training_dir / 'adapter_model.safetensors', adapter)
    _require(result.get('adapter_sha256') == inspected['sha256']
             and receipt.get('qualification', {}).get('adapter_sha256') == inspected['sha256'], 'PRODUCTION_ADAPTER_CHANGED')
    artifacts = result.get('artifacts', [])
    for role, filename, checksum in [('adapter', 'adapter_model.safetensors', inspected['sha256']),
                                     ('adapter-manifest', 'adapter.json', adapter_manifest_sha)]:
        _require(any(item.get('role') == role and item.get('path') == filename and item.get('sha256') == checksum
                     and item.get('size_bytes') == (training_dir / filename).stat().st_size for item in artifacts), 'PRODUCTION_ARTIFACT_RECEIPT')
    updates = result.get('training', {}).get('updates')
    _require(type(updates) is int and updates > 0 and updates == result['training'].get('optimizer_steps')
             and updates == receipt.get('qualification', {}).get('updates')
             and receipt['qualification'].get('all_finite') is True, 'PRODUCTION_TRAINING_UPDATES')
    gradients = result['training'].get('grad_norms')
    positive = lambda value: type(value) in {int,float} and math.isfinite(value) and value > 0
    _require(type(gradients) is list and len(gradients) == updates and all(positive(x) for x in gradients)
             and gradients == receipt['qualification'].get('grad_norms')
             and positive(result['training'].get('adapter_delta_l2'))
             and result['training']['adapter_delta_l2'] == receipt['qualification'].get('adapter_delta_l2'), 'PRODUCTION_TRAINING_UPDATES')
    record = {'schema_version': SCHEMA + '-adapter', 'workspace_id': workspace_id, 'campaign_id': campaign_id,
        'adapter': inspected, 'base': pins.snapshot_manifest(), 'dataset_digest': dataset_digest,
        'config_digest': config_digest, 'records_digest': adapter['records_digest'], 'recipe_digest': adapter['recipe_digest'],
        'training_result_sha256': result_sha, 'native_intent_sha256': intent_sha, 'native_receipt_sha256': receipt_sha,
        'adapter_manifest_sha256': adapter_manifest_sha, 'runtime_image_digest': runtime_image_digest,
        'training_image_digest': intent['image_digest'], 'training_executor_digest': intent['executor_digest'],
        'training_engine_digest': intent['engine_digest'], 'binding_source_digest': source_digest(),
        'adapter_strength': 1., 'application': 'additional-LoRA-in-both-stages',
        'private_evaluation_only': True, 'native_serving_qualified': False,
        'quality_qualified': False, 'public_release_approved': False}
    root = _scope(store, workspace_id, campaign_id, create=True); parent = _directory(root / 'adapters', create=True)
    destination = parent / inspected['sha256']
    record['digest'] = digest(record)
    if destination.exists():
        existing, _ = _json(destination / 'approval.json')
        _require(existing == record, 'PRODUCTION_APPROVAL_CONFLICT')
        resolve_private_adapter(store, inspected['sha256'], workspace_id=workspace_id, campaign_id=campaign_id)
        return record
    staging = _directory(parent / ('.new-' + secrets.token_hex(12)), create=True)
    try:
        shutil.copyfile(training_dir / 'adapter_model.safetensors', staging / 'adapter.safetensors')
        (staging / 'adapter.safetensors').chmod(0o600)
        shutil.copyfile(training_dir / 'adapter.json', staging / 'adapter.json'); (staging / 'adapter.json').chmod(0o600)
        _write(staging / 'approval.json', packed(record))
        _require(_file(staging / 'adapter.safetensors', limit=MAX_ADAPTER_BYTES)[1] == inspected['sha256'], 'PRODUCTION_ADAPTER_CHANGED')
        _require(_json(staging / 'adapter.json')[1] == adapter_manifest_sha, 'PRODUCTION_FILE_CHANGED')
        _require(_json(receipt_path)[1] == receipt_sha and _json(intent_path)[1] == intent_sha
                 and _json(training_dir / 'result.json')[1] == result_sha, 'PRODUCTION_FILE_CHANGED')
        staging.rename(destination)
    except BaseException:
        shutil.rmtree(staging); raise
    return record


def resolve_private_adapter(store, adapter_sha256, *, workspace_id, campaign_id):
    _require(type(adapter_sha256) is str and SHA.fullmatch(adapter_sha256), 'PRODUCTION_ADAPTER_ID')
    root = _scope(store, workspace_id, campaign_id) / 'adapters' / adapter_sha256
    _directory(root)
    record, _ = _json(root / 'approval.json'); original = deepcopy(record); declared = original.pop('digest', None)
    _require(record.get('schema_version') == SCHEMA + '-adapter' and digest(original) == declared
             and record.get('workspace_id') == workspace_id and record.get('campaign_id') == campaign_id
             and record.get('base') == pins.snapshot_manifest() and record.get('binding_source_digest') == source_digest()
             and record.get('private_evaluation_only') is True and record.get('public_release_approved') is False,
             'PRODUCTION_APPROVAL_CHANGED')
    adapter_manifest, manifest_sha = _json(root / 'adapter.json')
    _require(manifest_sha == record['adapter_manifest_sha256'], 'PRODUCTION_APPROVAL_CHANGED')
    inspected = inspect_adapter(root / 'adapter.safetensors', adapter_manifest)
    _require(inspected == record['adapter'] and inspected['sha256'] == adapter_sha256, 'PRODUCTION_ADAPTER_CHANGED')
    return root / 'adapter.safetensors', record


class PrivateAdapterBinding(binding.NativeLTXStoryBinding):
    """Production implementation with one private additional LoRA, never a path field."""
    def __init__(self, profile, *, store, adapter_sha256, workspace_id, campaign_id, output_root, variant='candidate', runner=None):
        super().__init__(profile, runner=runner)
        self.private_profile = deepcopy(profile)
        _require(variant in {'baseline','candidate'}, 'PRODUCTION_VARIANT')
        self.variant = variant
        self.store = store; self.adapter_sha256 = adapter_sha256
        self.workspace_id = workspace_id; self.campaign_id = campaign_id
        self.output_root = _directory(output_root)
        self.runtime_image_digest = profile.get('runtime_image_digest')
        _require(profile.get('capability_id') == 'video-ltx25', 'PRODUCTION_PROFILE')

    def command(self, prompt, parameters, output, *, reference_path=None, master_path=None, master_offset_ms=0):
        _require(master_path is None and master_offset_ms == 0, 'PRODUCTION_VIDEO_ONLY_CONDITIONING')
        output = Path(output).absolute()
        _require(output.resolve() == output and output.is_relative_to(self.output_root)
                 and not output.exists(), 'PRODUCTION_OUTPUT_SCOPE')
        _directory(output.parent)
        adapter_path, approval = resolve_private_adapter(self.store, self.adapter_sha256,
            workspace_id=self.workspace_id, campaign_id=self.campaign_id)
        _require(approval['runtime_image_digest'] == self.runtime_image_digest, 'PRODUCTION_RUNTIME_CHANGED')
        command = super().command(prompt, parameters, output, reference_path=reference_path)
        worker = self.private_profile.get('private_evaluation_worker')
        if worker is not None:
            _require(worker == 'services.workers.media.native.private_ltx_worker'
                     and command[:3] == ['/opt/ltx/bin/python', '-m',
                                         'services.workers.media.native.story_ltx_worker'],
                     'PRODUCTION_PRIVATE_WORKER')
            command[2] = worker
        if self.variant == 'candidate': command.extend(['--lora', str(adapter_path), '1.0'])
        return command

    def generate(self, *args, **kwargs):
        # Standalone private evaluation must retain the same complete base and
        # clean upstream source verification performed by StoryVideoGenerator.
        from services.workers.media.native.story_video_runtime import verify_snapshot
        verify_snapshot(self.private_profile)
        return super().generate(*args, **kwargs)


def normalized_command_digest(command):
    _require(type(command) is list and 1 <= len(command) <= 128
             and all(type(item) is str and 0 < len(item) <= 16000 for item in command), 'PRODUCTION_COMMAND')
    value = list(command)
    _require(value.count('--output-path') == 1, 'PRODUCTION_COMMAND_OUTPUT')
    value[value.index('--output-path') + 1] = '<native-output.mp4>'
    return digest(value)


def normalized_command_digest_v2(command, *, variant, model_path, approved_adapter_path,
                                 adapter_sha256, reference_path=None, reference_sha256=None):
    """Normalize exact verified inputs while retaining every generation setting.

    Callers verify the full base snapshot before construction/execution; this
    binds its named files without hashing the entire snapshot again per digest.
    """
    _require(type(command) is list and 1 <= len(command) <= 128
             and all(type(item) is str and item and '\0' not in item for item in command)
             and variant in {'baseline','candidate'}, 'PRODUCTION_COMMAND')
    from services.workers.media.native.ltx_timeline import FLAG
    _require(all(len(item) <= 16000 or item.startswith(FLAG) for item in command), 'PRODUCTION_COMMAND')
    if any(item.startswith(FLAG) for item in command):
        from services.workers.media.native.ltx_timeline_conditioning import parse_argv
        cleaned, prompts = parse_argv(command)
        _require(prompts is not None and len(cleaned) == len(command)-1
                 and cleaned[:3] == ['/opt/ltx/bin/python','-m','services.workers.media.native.private_ltx_worker'],
                 'PRODUCTION_TIMELINE_COMMAND')
    value = list(command); root = Path(model_path).absolute()
    _require(root.resolve() == root and root.is_dir(), 'PRODUCTION_COMMAND_MODEL_SCOPE')
    adapter, observed, _ = _file(approved_adapter_path, limit=MAX_ADAPTER_BYTES)
    _require(SHA.fullmatch(str(adapter_sha256)) and observed == adapter_sha256, 'PRODUCTION_ADAPTER_CHANGED')
    component_pins = {item['path']: item['sha256'] for item in pins.FILES}
    flags = {'transformer':'--transformer-path','text_encoder':'--text-encoder-path',
             'video_vae':'--video-vae-path','audio_vae':'--audio-vae-path',
             'spatial_upsampler':'--spatial-upsampler-path','distilled_lora':'--distilled-lora'}
    for role, flag in flags.items():
        _require(value.count(flag) == 1, 'PRODUCTION_COMMAND_COMPONENT')
        index = value.index(flag) + 1; expected = root / pins.COMPONENT_FILES[role]
        _require(index < len(value) and value[index] == str(expected)
                 and expected.resolve() == expected, 'PRODUCTION_COMMAND_COMPONENT')
        value[index] = '<base:' + role + ':' + component_pins[pins.COMPONENT_FILES[role]] + '>'
    _require(value.count('--output-path') == 1, 'PRODUCTION_COMMAND_OUTPUT')
    index = value.index('--output-path') + 1
    _require(index < len(value) and Path(value[index]).is_absolute(), 'PRODUCTION_COMMAND_OUTPUT')
    value[index] = '<native-output.mp4>'
    _require(value.count('--lora') == (1 if variant == 'candidate' else 0), 'PRODUCTION_COMMAND_ADAPTER')
    if variant == 'candidate':
        index = value.index('--lora') + 1
        _require(index + 1 < len(value) and value[index] == str(adapter)
                 and value[index + 1] == '1.0', 'PRODUCTION_COMMAND_ADAPTER')
        value[index] = '<private-adapter:' + adapter_sha256 + '>'
    if reference_path is None:
        _require(reference_sha256 is None and '--image' not in value, 'PRODUCTION_COMMAND_REFERENCE')
    else:
        reference, observed, _ = _file(reference_path, limit=video_spec.MAX_SOURCE_BYTES)
        _require(SHA.fullmatch(str(reference_sha256)) and observed == reference_sha256
                 and value.count('--image') == 1, 'PRODUCTION_REFERENCE_CHANGED')
        index = value.index('--image') + 1
        _require(index + 2 < len(value) and value[index:index+3] == [str(reference),'0','1.0'],
                 'PRODUCTION_COMMAND_REFERENCE')
        value[index] = '<accepted-reference:' + reference_sha256 + '>'
    return digest({'schema_version':'ltx-production-command-v2','variant':variant,
                   'components_digest':pins.CHECKPOINT_DIGEST,'argv':value})


def build_pair(store, adapter_sha256, *, workspace_id, campaign_id, profile, prompt, parameters,
               output_root, reference_path=None, reference_sha256=None, command_schema_version=1,
               approved_pair_id=None, head_epoch=None, campaign_dataset_digest=None,
               source_adapter_campaign_id=None,campaign_scope=None):
    """Prepare matched real production argv; does not execute or admit either job.

    Optional reference_path is supplied by the trusted asset resolver, never an
    HTTP field. Its accepted hash is mandatory, rechecked and frozen in the pair.
    """
    video_spec.require_format(parameters)
    values = video_spec.settings('video-ltx25', prompt, parameters)
    if campaign_scope is not None:
        from services.workers.media.native import private_ltx_profile as private_profile
        _require(command_schema_version==2,'PRODUCTION_COMMAND_SCHEMA')
        private_profile.campaign_scope(campaign_scope,seed=values['seed'])
    geometry = video_spec.geometry('video-ltx25', values)
    output_root = _directory(output_root)
    _require(profile.get('capability_id') == 'video-ltx25', 'PRODUCTION_PROFILE')
    _require(type(command_schema_version) is int and command_schema_version in {1,2}, 'PRODUCTION_COMMAND_SCHEMA')
    if command_schema_version == 1:
        _require(all(item is None for item in [approved_pair_id,head_epoch,campaign_dataset_digest,source_adapter_campaign_id]),
                 'PRODUCTION_COMMAND_SCHEMA')
        _require('private_evaluation_worker' not in profile, 'PRODUCTION_PRIVATE_WORKER')
    else:
        _require(type(approved_pair_id) is str and IDENT.fullmatch(approved_pair_id)
                 and type(campaign_id) is str and IDENT.fullmatch(campaign_id)
                 and type(head_epoch) is int and head_epoch > 0
                 and SHA.fullmatch(str(campaign_dataset_digest))
                 and (source_adapter_campaign_id is None or type(source_adapter_campaign_id) is str)
                 and IDENT.fullmatch(source_adapter_campaign_id or campaign_id), 'PRODUCTION_PAIR_LINEAGE')
        profile = deepcopy(profile)
        _require(profile.get('private_evaluation_worker', 'services.workers.media.native.private_ltx_worker')
                 == 'services.workers.media.native.private_ltx_worker', 'PRODUCTION_PRIVATE_WORKER')
        profile['private_evaluation_worker'] = 'services.workers.media.native.private_ltx_worker'
    source_campaign = source_adapter_campaign_id or campaign_id
    adapter_path, approval = resolve_private_adapter(store, adapter_sha256, workspace_id=workspace_id, campaign_id=source_campaign)
    _require(profile.get('runtime_image_digest') == approval['runtime_image_digest'], 'PRODUCTION_RUNTIME_CHANGED')
    from services.workers.media.native.story_video_runtime import verify_snapshot
    verify_snapshot(profile)
    if reference_path is not None:
        reference_path, observed, _ = _file(reference_path, limit=video_spec.MAX_SOURCE_BYTES)
        _require(SHA.fullmatch(str(reference_sha256)) and observed == reference_sha256, 'PRODUCTION_REFERENCE_CHANGED')
        from services.workers.media.native.story_video_runtime import validate_local_source
        validate_local_source(reference_path,'reference',values['duration_seconds'],0)
    else:
        _require(reference_sha256 is None, 'PRODUCTION_REFERENCE_CHANGED')
    identity = {'workspace_id': workspace_id, 'campaign_id': campaign_id, 'adapter_sha256': adapter_sha256,
        'approval_digest': approval['digest'], 'prompt_digest': hashlib.sha256(prompt.encode()).hexdigest(),
        'reference_digest': reference_sha256, 'parameters': values, 'runtime_image_digest': approval['runtime_image_digest'],
        'binding_source_digest': source_digest()}
    if command_schema_version == 2:
        identity.update(command_schema_version=2,approved_pair_id=approved_pair_id,head_epoch=head_epoch,
            campaign_dataset_digest=campaign_dataset_digest,source_adapter_campaign_id=source_campaign,
            source_adapter_dataset_digest=approval['dataset_digest'])
        if 'private_physical_device'in profile:
            selected=profile['private_physical_device']
            _require(type(selected)is int and selected in{0,4}
                     and re.fullmatch(r'GPU-[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}',str(profile.get('private_gpu_uuid'))),
                     'PRODUCTION_RUNTIME_DEVICE')
            identity.update(physical_device=selected,gpu_uuid=profile['private_gpu_uuid'])
        if campaign_scope is not None:identity['campaign_scope']=deepcopy(campaign_scope)
    variants=('baseline',)if campaign_scope is not None and campaign_scope['control_kind']=='base-only'else('baseline','candidate')
    pair_id = digest(identity); folder = _directory(output_root / pair_id, create=True)
    _require(not any((folder / (variant + suffix)).exists() for variant in variants
                     for suffix in ['.mp4','.native.mp4']), 'PRODUCTION_EXISTING_OUTPUT')
    # Both variants take identical private approval/snapshot/control paths;
    # candidate-only validation overhead must not bias performance comparisons.
    baseline = PrivateAdapterBinding(profile, store=store, adapter_sha256=adapter_sha256,
        workspace_id=workspace_id, campaign_id=source_campaign, output_root=folder, variant='baseline')
    candidate = PrivateAdapterBinding(profile, store=store, adapter_sha256=adapter_sha256,
        workspace_id=workspace_id, campaign_id=source_campaign, output_root=folder)
    commands = {'baseline': baseline.command(prompt, values, folder / 'baseline.native.mp4', reference_path=reference_path)}
    if 'candidate'in variants:commands['candidate']=candidate.command(prompt, values, folder / 'candidate.native.mp4', reference_path=reference_path)
    settings = {'pipeline': 'ltx_pipelines.ti2vid_two_stages', 'stage_1_steps': 30,
        'stage_2': 'pinned-distilled-video-refinement-with-stage1-audio-preserved',
        'refine_audio': False, 'precision': 'bfloat16', 'parameters': values, 'geometry': geometry,
        'native_frames': values['duration_seconds'] * 24 + 1, 'output_frames': values['duration_seconds'] * 24,
        'frame_rate': 24, 'chunk_pixel_frames': 121, 'chunk_carry_frames': 25, 'chunk_blend_frames': 25,
        'components_digest': digest(pins.snapshot_manifest()), 'base_checkpoint_digest': pins.CHECKPOINT_DIGEST,
        'base_revision': pins.UPSTREAM_REVISION, 'native_source_revision': pins.NATIVE_SOURCE_REVISION,
        'prompt_enhancement': False, 'quantization': None,
        'postprocessing': 'story_ltx_binding.generate: native64-grid-center-crop-no-rescale; exact-duration h264+aac'}
    if command_schema_version == 2:
        settings.update(stage_1='joint-av',stage_2='video-refine-preserve-stage1-audio',adapter_strength=1.0)
    command_digests = {key: normalized_command_digest(value) for key,value in commands.items()}
    if command_schema_version == 2:
        command_digests = {variant:normalized_command_digest_v2(command,variant=variant,
            model_path=profile['model_path'],approved_adapter_path=adapter_path,adapter_sha256=adapter_sha256,
            reference_path=reference_path,reference_sha256=reference_sha256) for variant,command in commands.items()}
    pair = {'schema_version': SCHEMA + ('-pair-v2' if command_schema_version == 2 else '-pair'), 'pair_id': pair_id, **identity,
        'settings': settings, 'settings_digest': digest(settings), 'commands': commands,
        'command_digests': command_digests,
        'outputs': {variant: str(folder / (variant + '.mp4')) for variant in variants},
        'canonical_browser_endpoint': '/v1/model-lab/production-evaluations',
        'native_execution_verified': False, 'browser_verified': False,
        'quality_qualified': False, 'release_qualified': False}
    pair['digest'] = digest(pair)
    path = folder / 'pair.json'
    if path.exists(): _require(_json(path)[0] == pair, 'PRODUCTION_PAIR_CONFLICT')
    else: _write(path, packed(pair))
    return pair


def validate_completed_pair(pair_path, proof_paths, *, canonical_job_lookup, output_validator=None):
    """Check real private MP4 bytes and trusted canonical browser/job receipts.

    canonical_job_lookup(workspace_id, job_id) must query the authenticated
    server's durable receipt, including verified native-worker metadata. It is
    not a browser-supplied mapping. The private browser recorder must create
    baseline.browser.json/candidate.browser.json beside pair.json, without
    credentials. The prospective private endpoint is deliberately not enabled.
    """
    pair, _ = _json(pair_path); unsigned = deepcopy(pair); declared = unsigned.pop('digest', None)
    _require(pair.get('schema_version') == SCHEMA + '-pair' and digest(unsigned) == declared
             and pair.get('binding_source_digest') == source_digest()
             and digest(pair.get('settings')) == pair.get('settings_digest')
             and type(proof_paths) is dict and set(proof_paths) == {'baseline','candidate'}, 'PRODUCTION_PAIR_CHANGED')
    folder = _directory(Path(pair_path).absolute().parent)
    if output_validator is None:
        from services.workers.media.native.story_video_runtime import validate_output
        output_validator = validate_output
    outputs = []
    for variant in ['baseline','candidate']:
        proof, proof_sha = _json(proof_paths[variant])
        capture, capture_sha = _json(folder / (variant + '.browser.json'))
        expected_adapter = pair['adapter_sha256'] if variant == 'candidate' else None
        expected_body = {'request_id': proof.get('browser_request_id'), 'pair_digest': declared, 'variant': variant}
        _require(proof.get('schema_version') == SCHEMA + '-execution' and proof.get('state') == 'completed'
                 and capture.get('method') == 'POST' and capture.get('url_path') == pair['canonical_browser_endpoint']
                 and capture.get('body') == expected_body and IDENT.fullmatch(str(proof.get('browser_request_id')))
                 and proof.get('browser_capture_sha256') == capture_sha
                 and proof.get('request_body_digest') == digest(expected_body), 'PRODUCTION_BROWSER_RECEIPT')
        checks = {'pair_digest': declared, 'variant': variant, 'settings_digest': pair['settings_digest'],
            'prompt_digest': pair['prompt_digest'], 'reference_digest': pair['reference_digest'],
            'adapter_sha256': expected_adapter, 'runtime_image_digest': pair['runtime_image_digest'],
            'binding_source_digest': pair['binding_source_digest']}
        _require(all(key in proof and proof[key] == value for key,value in checks.items())
                 and proof.get('native_execution_verified') is True and proof.get('native_process_drained') is True
                 and normalized_command_digest(proof.get('argv')) == pair['command_digests'][variant], 'PRODUCTION_EXECUTION_RECEIPT')
        job_id = proof.get('canonical_job_id')
        _require(type(job_id) is str and IDENT.fullmatch(job_id), 'PRODUCTION_CANONICAL_JOB')
        canonical = canonical_job_lookup(pair['workspace_id'], job_id)
        _require(type(canonical) is dict and canonical.get('id') == job_id
                 and canonical.get('workspace_id') == pair['workspace_id']
                 and canonical.get('state') == 'completed' and canonical.get('internal_purpose') == 'model_lab_production'
                 and canonical.get('request_id') == expected_body['request_id']
                 and canonical.get('request_body_digest') == proof['request_body_digest']
                 and canonical.get('native_execution_verified') is True and canonical.get('native_process_drained') is True
                 and all(key in canonical and canonical[key] == value for key,value in checks.items()), 'PRODUCTION_CANONICAL_JOB')
        output = folder / (variant + '.mp4')
        _require(pair['outputs'][variant] == str(output), 'PRODUCTION_OUTPUT_SCOPE')
        _, observed_sha, size = _file(output, limit=video_spec.MAX_BYTES)
        _require(size >= 1024 and observed_sha == proof.get('output_sha256') == canonical.get('output_sha256')
                 and proof.get('output_size_bytes') == size, 'PRODUCTION_OUTPUT_CHANGED')
        decoded = output_validator(output, 'video-ltx25', pair['settings']['parameters'], has_master=False)
        _require(decoded.get('sha256') == observed_sha and decoded.get('codec') == 'h264+aac'
                 and decoded.get('frame_count') == pair['settings']['output_frames']
                 and decoded.get('decode_sandbox',{}).get('full_decode') is True, 'PRODUCTION_MP4_DECODE')
        outputs.append({'variant': variant, 'sha256': observed_sha, 'size_bytes': size,
            'canonical_job_id': job_id, 'proof_sha256': proof_sha, 'browser_capture_sha256': capture_sha})
    return {'schema_version': SCHEMA + '-completed-pair', 'pair_digest': declared,
        'settings_digest': pair['settings_digest'], 'outputs': outputs,
        'native_execution_verified': True, 'browser_verified': True,
        'quality_qualified': False, 'release_qualified': False}


def validate_completed_pair_v2(pair_path, proof_paths, *, canonical_job_lookup,
                               canonical_parent_lookup, browser_capture_path,
                               receipt_public_key_file, receipt_public_key_sha256,
                               output_validator=None):
    """Verify one actual dashboard admission and its two signed native results.

    Lookup callbacks read trusted retained server receipts, never browser input.
    Each proof entry supplies the native ``result`` and host ``custody`` files.
    This is an operator-side post-run audit, not an HTTP admission or permission
    to train, select a winning model, complete a technique or release weights.
    """
    from services.workers.media.native import private_ltx_profile as native_profile
    from services.workers.media.native.private_ltx_adapter import validate_application

    def matches(value, expected):
        return type(value) is dict and all(key in value and type(value[key]) is type(item)
                                          and value[key] == item for key, item in expected.items())

    pair, _ = _json(pair_path)
    unsigned = deepcopy(pair); declared = unsigned.pop('digest', None)
    _require(pair.get('schema_version') == SCHEMA + '-pair-v2'
             and pair.get('command_schema_version') == 2 and digest(unsigned) == declared
             and pair.get('binding_source_digest') == source_digest()
             and digest(pair.get('settings')) == pair.get('settings_digest')
             and type(proof_paths) is dict and set(proof_paths) == {'baseline', 'candidate'},
             'PRODUCTION_PAIR_CHANGED')
    scope=pair.get('campaign_scope')
    if scope is not None:native_profile.campaign_scope(scope,variant='candidate')
    _require(pair['settings']['parameters'] == video_spec.settings('video-ltx25', 'Fixed approved prompt.', {
        'duration_seconds': 5, 'resolution': '480p', 'aspect_ratio': '16:9', 'seed': scope['seed'] if scope else 42})
             and pair['settings']['output_frames'] == 120, 'PRODUCTION_PAIR_CHANGED')
    key_path, key_sha, _ = _file(receipt_public_key_file, limit=16384)
    _require(SHA.fullmatch(str(receipt_public_key_sha256)) and key_sha == receipt_public_key_sha256,
             'PRODUCTION_RECEIPT_KEY_CHANGED')
    key = native_profile.public_key(key_path.read_bytes())
    capture, capture_sha = _json(browser_capture_path)
    body = capture.get('body')
    _require(type(body) is dict and set(body) == {'request_id', 'approved_pair_id', 'expected_head_epoch'}
             and type(body['request_id']) is str and IDENT.fullmatch(body['request_id'])
             and type(body['expected_head_epoch']) is int
             and body['approved_pair_id'] == pair['approved_pair_id']
             and body['expected_head_epoch'] == pair['head_epoch']
             and capture.get('method') == 'POST' and capture.get('url_path') == pair['canonical_browser_endpoint']
             and capture.get('response_status') == 201, 'PRODUCTION_BROWSER_RECEIPT')
    response = capture.get('response', {})
    parent_id = response.get('id')
    _require(type(parent_id) is str and IDENT.fullmatch(parent_id), 'PRODUCTION_BROWSER_RECEIPT')
    parent = canonical_parent_lookup(pair['workspace_id'], parent_id)
    _require(type(parent)is dict,'PRODUCTION_CANONICAL_PARENT')
    if scope is not None:_require(parent.get('campaign_scope')==scope,'PRODUCTION_CANONICAL_PARENT')
    selected_device=pair.get('physical_device',4)
    _require(type(selected_device)is int and selected_device in{0,4},'PRODUCTION_RUNTIME_DEVICE')
    if selected_device==0 or 'runtime'in parent:
        runtime=parent.get('runtime')
        _require(runtime_device(runtime)==selected_device,'PRODUCTION_RUNTIME_DEVICE')
        if selected_device==0:
            _require(runtime.get('gpu_uuid')==pair.get('gpu_uuid'),'PRODUCTION_RUNTIME_DEVICE')
    parent_expected = {'id': parent_id, 'workspace_id': pair['workspace_id'], 'state': 'completed',
        'operation': 'production_evaluation', 'request_id': body['request_id'], 'request_body_digest': digest(body),
        'approved_pair_id': pair['approved_pair_id'], 'campaign_id': pair['campaign_id'],
        'head_epoch': pair['head_epoch'], 'pair_digest': declared,
        'runtime_image_digest': pair['runtime_image_digest'], 'quality_qualified': False, 'release_qualified': False,
        **{name: pair[name] for name in ['source_adapter_campaign_id', 'source_adapter_dataset_digest',
                                       'adapter_sha256', 'approval_digest', 'prompt_digest',
                                       'reference_digest', 'settings_digest']}}
    roles = {'data_developer', 'training_developer', 'evaluation_developer',
             'data_verifier', 'training_verifier', 'evaluation_verifier', 'master'}
    _require(matches(parent, parent_expected) and parent.get('all_agent_jobs_completed') is True
             and type(parent.get('agent_roles_complete')) is list
             and len(parent['agent_roles_complete']) == 7 and set(parent['agent_roles_complete']) == roles
             and type(parent.get('canonical_agent_job_ids')) is list
             and len(parent['canonical_agent_job_ids']) == len(set(parent['canonical_agent_job_ids'])) == 9
             and all(type(item) is str and IDENT.fullmatch(item) for item in parent['canonical_agent_job_ids'])
             and all(SHA.fullmatch(str(parent.get(name))) for name in ['config_sha256', 'authority_sha256',
                                                                      'executor_digest', 'source_digest']),
             'PRODUCTION_CANONICAL_PARENT')
    folder = _directory(Path(pair_path).absolute().parent)
    if output_validator is None:
        from services.workers.media.native.story_video_runtime import validate_output
        output_validator = validate_output
    outputs = []; seen_jobs = set(); seen_attempts = set(); seen_actions = set()
    for variant in ['baseline', 'candidate']:
        entry = proof_paths[variant]
        _require(type(entry) is dict and set(entry) == {'result', 'custody'}, 'PRODUCTION_EXECUTION_RECEIPT')
        result, result_sha = _json(entry['result']); custody, custody_sha = _json(entry['custody'])
        signed = result.get('metadata')
        _require(result.get('state') == 'completed', 'PRODUCTION_EXECUTION_RECEIPT')
        proof = native_profile.verify(signed, key)
        if scope is not None:
            native_profile.campaign_scope(scope,seed=pair['settings']['parameters']['seed'],variant=variant)
            _require(proof.get('campaign_scope')==scope,'PRODUCTION_NATIVE_CUSTODY')
        job_id = proof.get('canonical_job_id')
        _require(type(job_id) is str and IDENT.fullmatch(job_id) and job_id not in seen_jobs,
                 'PRODUCTION_CANONICAL_JOB')
        canonical = canonical_job_lookup(pair['workspace_id'], job_id)
        shared = {'pair_digest': declared, 'variant': variant, 'settings_digest': pair['settings_digest'],
            'prompt_digest': pair['prompt_digest'], 'reference_digest': pair['reference_digest'],
            'adapter_sha256': pair['adapter_sha256'] if variant == 'candidate' else None,
            'runtime_image_digest': pair['runtime_image_digest'], 'executor_digest': parent['executor_digest'],
            'binding_source_digest': pair['binding_source_digest'],
            'command_digest': pair['command_digests'][variant],
            'native_execution_verified': True, 'native_process_drained': True}
        _require(matches(proof, shared) and matches(canonical, {**shared,
            'id': job_id, 'workspace_id': pair['workspace_id'], 'state': 'completed',
            'internal_purpose': 'model_lab_production', 'prior_profile_restored': True,
            'experiment_id': parent_id, 'experiment_config_sha256': parent['config_sha256'],
            'parent_request_id': body['request_id'], 'parent_request_body_digest': digest(body),
            'source_digest': parent['source_digest'], 'command_schema_version': 2,
            'native_receipt_sha256': native_profile.digest(signed),
            'custody_receipt_sha256': native_profile.digest(custody)}), 'PRODUCTION_CANONICAL_JOB')
        if selected_device==0:
            _require(matches(canonical,{'physical_device':0,'physical_uuid':pair['gpu_uuid']}),
                     'PRODUCTION_CANONICAL_JOB')
        if scope is not None:_require(canonical.get('campaign_scope')==scope,'PRODUCTION_CANONICAL_JOB')
        context = proof.get('context')
        native_profile.context(context)
        _require(matches(context, {'experiment_id': parent_id, 'config_sha256': parent['config_sha256'],
            'campaign_id': pair['campaign_id'], 'head_epoch': pair['head_epoch'], 'pair_digest': declared,
            'variant': variant, 'native_action_id': canonical.get('native_action_id'),
            'native_attempt_id': canonical.get('native_attempt_id')})
            and proof.get('request_id') == canonical.get('request_id') == context['native_attempt_id']
            and context['native_attempt_id'] not in seen_attempts and context['native_action_id'] not in seen_actions
            and matches(proof, {'schema_version': native_profile.SCHEMA, 'workspace_id': pair['workspace_id'],
                'campaign_id': pair['campaign_id'], 'head_epoch': pair['head_epoch'],
                'approved_adapter_sha256': pair['adapter_sha256'], 'source_adapter_campaign_id': pair['source_adapter_campaign_id'],
                'approval_digest': pair['approval_digest'], 'command_schema_version': 2,
                'physical_device': selected_device, 'base_revision': pins.UPSTREAM_REVISION,
                'checkpoint_digest': pins.CHECKPOINT_DIGEST, 'original_sources_unchanged': True,
                'private_evaluation_only': True, 'qualified': False, 'quality_qualified': False,
                'release_qualified': False, 'synthetic': False})
            and native_profile.UUID.fullmatch(str(proof.get('physical_uuid')))
            and (selected_device==4 and 'gpu_uuid'not in pair or proof.get('physical_uuid')==pair.get('gpu_uuid'))
            and native_profile.device(context)==selected_device
            and matches(custody, {'schema_version': native_profile.SCHEMA, 'context': context, 'job_id': job_id,
                                 'native_confirmed': True, 'restored': True}), 'PRODUCTION_NATIVE_CUSTODY')
        application = validate_application(proof.get('adapter_application'), variant=variant,
                                           adapter_sha256=pair['adapter_sha256'])
        output = folder / (variant + '.mp4')
        _require(pair['outputs'][variant] == str(output), 'PRODUCTION_OUTPUT_SCOPE')
        _, observed_sha, size = _file(output, limit=video_spec.MAX_BYTES)
        _require(size >= 1024 and observed_sha == proof.get('sha256') == canonical.get('output_sha256')
                 and proof.get('size_bytes') == canonical.get('output_size_bytes') == size,
                 'PRODUCTION_OUTPUT_CHANGED')
        decoded = output_validator(output, 'video-ltx25', pair['settings']['parameters'], has_master=False)
        _require(matches(decoded, {'sha256': observed_sha, 'codec': 'h264+aac', 'frame_count': 120})
                 and decoded.get('decode_sandbox', {}).get('full_decode') is True, 'PRODUCTION_MP4_DECODE')
        seen_jobs.add(job_id); seen_attempts.add(context['native_attempt_id']); seen_actions.add(context['native_action_id'])
        outputs.append({'variant': variant, 'sha256': observed_sha, 'size_bytes': size,
            'canonical_job_id': job_id, 'result_file_sha256': result_sha,
            'native_receipt_sha256': native_profile.digest(signed), 'custody_file_sha256': custody_sha,
            'adapter_application_digest': native_profile.digest(application)})
    return {'schema_version': SCHEMA + '-completed-pair-v2', 'pair_digest': declared,
        'settings_digest': pair['settings_digest'], 'canonical_experiment_id': parent_id,
        'browser_capture_sha256': capture_sha, 'receipt_public_key_sha256': key_sha,
        'canonical_agent_job_ids': parent['canonical_agent_job_ids'], 'agent_roles_complete': sorted(roles),
        'outputs': outputs, 'native_execution_verified': True, 'browser_verified': True,
        'quality_qualified': False, 'release_qualified': False}
