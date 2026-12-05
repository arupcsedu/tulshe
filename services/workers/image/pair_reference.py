"""Distinct two-reference FLUX recipe; no server/feature activation occurs here.

The upstream model and exact installed pipeline support ordered image lists.
This recipe is separate from reference.py and never changes its one-reference
protocol, release or manifest. App admission and publication must additionally
recheck both trusted assets' current workspace/project rights and safety.
"""
from __future__ import annotations

from contextlib import ExitStack, contextmanager
from copy import deepcopy
from datetime import datetime
import hashlib
import inspect
import json
import os
from pathlib import Path
import stat
import time

from . import reference as single
from .pair_custody import gpu_serial
from .registry import MODELS
from .validation import ImageError, settings, validate_png

CAPABILITY = 'image-flux-klein-pair-edit'
RELEASE = 'flux2-klein-e7b7dc27-d037-pair-reference-v1'
TARGET = 'flux2-klein-pair-reference'
MAX_REFERENCE_IMAGES = 2
MAX_REFERENCE_BYTES = 10 * 1024**2
MAX_TOTAL_REFERENCE_BYTES = 20 * 1024**2
MAX_TOTAL_REFERENCE_PIXELS = 1024**2
PIPELINE_SHA256 = 'e625460449da51819ba940db2967306a554728b057275719fa4e6d67592f44c0'
BASE_CAPABILITY = 'image-flux-klein'
SOURCE_FILES = ('pair_reference.py', 'pair_client.py', 'pair_server.py', 'pair_custody.py', 'pair_loader.py', 'Dockerfile.pair')
SHARED_SOURCE_FILES = ('services/workers/media/native/video720_server.py',
                       'services/workers/media/native/validation.py', 'services/workers/isolated_entrypoint.py',
                       'services/__init__.py', 'services/workers/__init__.py', 'services/workers/image/__init__.py',
                       'services/workers/media/__init__.py', 'services/workers/media/native/__init__.py')
PORT = 18118
EXECUTION_SECONDS = 180


def require(value, code, message):
    if not value:
        raise ImageError(code, message)


def source_digest():
    here = Path(single.__file__).resolve().parent
    files = {name: hashlib.sha256((here / name).read_bytes()).hexdigest()
             for name in single.SOURCE_FILES}
    for name in SOURCE_FILES:
        files[name] = hashlib.sha256((Path(__file__).parent / name).read_bytes()).hexdigest()
    files['../gpu_device.py'] = hashlib.sha256((here.parent / 'gpu_device.py').read_bytes()).hexdigest()
    root = Path(single.__file__).resolve().parents[3]
    for name in SHARED_SOURCE_FILES:
        files[name] = hashlib.sha256((root / name).read_bytes()).hexdigest()
    return hashlib.sha256(json.dumps(files, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def strict_json(raw):
    def pairs(rows):
        result = {}
        for key, value in rows:
            require(key not in result, 'INVALID_INPUT', 'Duplicate JSON fields are unsupported.')
            result[key] = value
        return result
    return json.loads(raw, object_pairs_hook=pairs,
                      parse_constant=lambda _: (_ for _ in ()).throw(ImageError('INVALID_INPUT', 'Nonfinite JSON is unsupported.')))


def validate_refs(refs, workspace_id):
    require(type(refs) is dict and set(refs) == {'references'}
            and type(refs['references']) is list and len(refs['references']) == MAX_REFERENCE_IMAGES,
            'REFERENCE_REQUIRED', 'Exactly two ordered frozen reference images are required.')
    values = tuple(single.validate_refs({'reference': ref}, workspace_id) for ref in refs['references'])
    require(len({ref['asset_id'] for ref in values}) == MAX_REFERENCE_IMAGES
            and len({ref['sha256'] for ref in values}) == MAX_REFERENCE_IMAGES,
            'REFERENCE_DUPLICATE', 'Select two distinct original reference images.')
    require(len({ref['project_id'] for ref in values}) == 1,
            'REFERENCE_SCOPE', 'Both reference images must belong to the accepted project.')
    require(all(ref['size_bytes'] <= MAX_REFERENCE_BYTES for ref in values)
            and sum(ref['size_bytes'] for ref in values) <= MAX_TOTAL_REFERENCE_BYTES,
            'REFERENCE_LIMIT', 'The two references exceed their individual or combined byte limits.')
    require(sum(ref['width'] * ref['height'] for ref in values) <= MAX_TOTAL_REFERENCE_PIXELS,
            'REFERENCE_DIMENSIONS', 'The two references exceed their combined one-megapixel limit.')
    return values


def local_bytes(references, refs, workspace_id):
    values = validate_refs(refs, workspace_id)
    require(type(references) in {tuple, list} and len(references) == MAX_REFERENCE_IMAGES,
            'REFERENCE_SCOPE', 'Two ordered trusted local source handles are required.')
    return tuple(single.local_bytes(local, {'reference': ref}, workspace_id)
                 for local, ref in zip(references, values))


def decode_payload(encoded, refs, workspace_id):
    values = validate_refs(refs, workspace_id)
    require(type(encoded) is list and len(encoded) == MAX_REFERENCE_IMAGES
            and all(type(value) is str and len(value) <= MAX_REFERENCE_BYTES * 4 // 3 + 8 for value in encoded),
            'REFERENCE_LIMIT', 'The private transfer must contain exactly two bounded image encodings.')
    return tuple(single.decode_payload(value, {'reference': ref}, workspace_id)
                 for value, ref in zip(encoded, values))


@contextmanager
def pixels(references, refs, workspace_id, *, cancelled=lambda: False):
    values = validate_refs(refs, workspace_id)
    require(type(references) in {tuple, list} and len(references) == MAX_REFERENCE_IMAGES,
            'REFERENCE_SCOPE', 'Two ordered trusted local source handles are required.')
    images = []
    try:
        for local, ref in zip(references, values):
            if cancelled():
                raise InterruptedError('Pair edit cancelled before reference decoding')
            images.append(single.pixels(local, {'reference': ref}, workspace_id))
        if cancelled():
            raise InterruptedError('Pair edit cancelled after reference decoding')
        yield tuple(images)
    finally:
        for image in images:
            image.close()


def manifest(refs, workspace_id):
    values = validate_refs(refs, workspace_id)
    expires = min(values, key=lambda ref: datetime.fromisoformat(ref['expires_at'].replace('Z', '+00:00')))
    return {'capability_id': CAPABILITY, 'conditioning_target': TARGET,
            'conditioning_adapter_digest': source_digest(), 'reference_count': MAX_REFERENCE_IMAGES,
            'reference_processing': 'Ordered RGB conversion; no spatial resize or crop',
            'reference_expires_at': expires['expires_at'], 'input_training_included': False,
            'source_assets': [{'asset_id': ref['asset_id'], 'sha256': ref['sha256'],
                               'role': 'reference', 'position': index + 1} for index, ref in enumerate(values)],
            'reference_inputs': [{'asset_id': ref['asset_id'], 'sha256': ref['sha256'],
                                  'width': ref['width'], 'height': ref['height'],
                                  'expires_at': ref['expires_at'], 'position': index + 1}
                                 for index, ref in enumerate(values)]}


def live_manifest(value):
    """A retained pair result cannot be transferred past either source expiry."""
    require(type(value) is dict and value.get('capability_id') == CAPABILITY
            and type(value.get('reference_count')) is int and value['reference_count'] == MAX_REFERENCE_IMAGES
            and type(value.get('reference_inputs')) is list
            and len(value['reference_inputs']) == MAX_REFERENCE_IMAGES,
            'REFERENCE_SCOPE', 'The retained two-reference manifest is incomplete.')
    for index, ref in enumerate(value['reference_inputs']):
        require(type(ref) is dict and type(ref.get('position')) is int and ref['position'] == index + 1,
                'REFERENCE_SCOPE', 'The retained reference order changed.')
        single.live(ref)
    expected = min(value['reference_inputs'],
                   key=lambda ref: datetime.fromisoformat(ref['expires_at'].replace('Z', '+00:00')))
    require(value.get('reference_expires_at') == expected['expires_at'],
            'REFERENCE_SCOPE', 'The retained result no longer uses the earliest source expiry.')
    single.live({'expires_at': value.get('reference_expires_at')})


def verify_pipeline(pipeline):
    cls = pipeline if isinstance(pipeline, type) else type(pipeline)
    require(cls.__name__ == 'Flux2KleinPipeline'
            and cls.__module__ == 'diffusers.pipelines.flux2.pipeline_flux2_klein',
            'IMAGE_PROFILE', 'Only the reviewed FLUX Klein image-list pipeline is supported.')
    filename = inspect.getsourcefile(cls)
    require(type(filename) is str, 'RUNTIME_PIN_MISMATCH', 'The installed image-list pipeline source is unavailable.')
    path = Path(filename)
    require(path.is_file() and not path.is_symlink() and 0 < path.stat().st_size <= 128 * 1024
            and hashlib.sha256(path.read_bytes()).hexdigest() == PIPELINE_SHA256,
            'RUNTIME_PIN_MISMATCH', 'The installed image-list pipeline differs from the reviewed source.')


def profile(health):
    model = MODELS[BASE_CAPABILITY]
    require(type(health) is dict and health.get('ready') is True
            and health.get('capability_id') == BASE_CAPABILITY
            and all(health.get(key) == model[key] for key in ('model_id', 'release_id', 'checkpoint_digest'))
            and health.get('upstream_revision') == model['revision'],
            'IMAGE_PROFILE', 'The exact pinned FLUX base worker must be ready.')
    return {**{key: health[key] for key in ('model_id', 'upstream_revision', 'checkpoint_digest', 'runtime_image_digest')},
            'ready': True, 'capability_id': CAPABILITY, 'release_id': RELEASE, 'target': TARGET,
            'conditioning_adapter_digest': source_digest(), 'max_reference_images': MAX_REFERENCE_IMAGES,
            'max_reference_bytes': MAX_REFERENCE_BYTES, 'max_total_reference_bytes': MAX_TOTAL_REFERENCE_BYTES,
            'max_total_reference_pixels': MAX_TOTAL_REFERENCE_PIXELS, 'reference_dimension_multiple': 32,
            'reference_mime_types': ['image/png', 'image/jpeg'], 'supports_masks': False,
            'reference_processing': 'Ordered RGB conversion; no spatial resize or crop', 'qualified': False}


def _output(path):
    path = Path(path)
    require(path.is_absolute() and not path.is_symlink() and not path.exists()
            and path.parent.resolve() == path.parent and path.parent.is_dir(),
            'IMAGE_OUTPUT_SCOPE', 'Use a new output under an existing canonical private directory.')
    metadata = path.parent.stat()
    require(metadata.st_uid == os.getuid() and not stat.S_IMODE(metadata.st_mode) & 0o077,
            'IMAGE_OUTPUT_SCOPE', 'The output directory must be owner-private.')
    return path


def generate_pair(generator, prompt, parameters, output_path, *, references, conditioning_refs,
                  workspace_id, cancelled=lambda: False, _clock=time.monotonic, attempt_id=None):
    """One native image-list invocation; caller owns durable dispatch/publication.

    The accepted refs are checked before decoding, during denoising, after the
    model and before publication. Local byte checks cannot replace the API's
    current database rights/scanner/source-withdrawal checks.
    """
    accepted = profile(generator.health())
    verify_pipeline(generator.pipeline)
    require(generator.reference_edit_supported is True, 'IMAGE_PROFILE', 'The base pipeline accepts no reference input.')
    values = settings(parameters, MODELS[BASE_CAPABILITY])
    require(type(prompt) is str and prompt.strip() and len(prompt.encode()) <= 8000,
            'INVALID_IMAGE_PROMPT', 'Enter a bounded image prompt.')
    validate_refs(conditioning_refs, workspace_id)
    conditioning_refs = deepcopy(conditioning_refs)
    local_bytes(references, conditioning_refs, workspace_id)
    output = _output(output_path)
    if cancelled():
        raise InterruptedError('Pair edit cancelled before native admission')
    temporary = output.with_name(output.name + '.pair-quarantine.png')
    require(not temporary.exists() and not temporary.is_symlink(), 'IMAGE_OUTPUT_SCOPE', 'Unknown output quarantine already exists.')
    require(generator.lock.acquire(blocking=False), 'IMAGE_WORKER_BUSY', 'The worker already has an admitted generation.')
    started = _clock()
    deadline = started + EXECUTION_SECONDS
    def interrupted():
        return cancelled() or _clock() >= deadline
    def execution_guard():
        if cancelled():
            raise InterruptedError('Pair edit cancelled during its original execution')
        require(_clock() < deadline, 'IMAGE_DEADLINE', 'The original pair execution exceeded its admitted budget.')
    guard = ExitStack()
    temporary_identity = None
    try:
        sync = (lambda: generator.torch.cuda.synchronize(generator.device)) if generator.torch is not None else None
        try:
            guard.enter_context(gpu_serial(interrupted, synchronize=sync, custody=getattr(generator, 'pair_custody', None), attempt_id=attempt_id))
        except InterruptedError:
            execution_guard()
            raise
        execution_guard()
        if generator.torch is not None:
            generator.torch.cuda.reset_peak_memory_stats()
        with pixels(references, conditioning_refs, workspace_id, cancelled=cancelled) as sources:
            def callback(_pipe, _step, _timestep, values):
                execution_guard()
                validate_refs(conditioning_refs, workspace_id)
                return values
            kwargs = {'prompt': prompt, 'image': list(sources), 'width': values['width'], 'height': values['height'],
                      'num_inference_steps': values['num_inference_steps'], 'guidance_scale': 1.0,
                      'num_images_per_prompt': 1, 'callback_on_step_end': callback}
            if generator.torch is not None:
                kwargs['generator'] = generator.torch.Generator(device=generator.device).manual_seed(values['seed'])
            result = generator.pipeline(**kwargs)
            outputs = getattr(result, 'images', None)
            if type(outputs) is list:
                for image in outputs:
                    if callable(getattr(image, 'close', None)):
                        guard.callback(image.close)
            execution_guard()
            local_bytes(references, conditioning_refs, workspace_id)
            from PIL import Image
            require(type(outputs) is list and len(outputs) == 1 and isinstance(outputs[0], Image.Image),
                    'IMAGE_COUNT_MISMATCH', 'The accepted output is exactly one image.')
            descriptor = os.open(temporary, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
            created = os.fstat(descriptor)
            temporary_identity = (created.st_dev, created.st_ino)
            with os.fdopen(descriptor, 'wb') as stream, outputs[0].convert('RGB') as image:
                image.save(stream, format='PNG')
                stream.flush()
                os.fsync(stream.fileno())
            metadata = validate_png(temporary, expected_width=values['width'], expected_height=values['height'])
            local_bytes(references, conditioning_refs, workspace_id)
            execution_guard()
            bound_manifest = manifest(conditioning_refs, workspace_id)
        result = {**metadata, **bound_manifest,
                'model_id': accepted['model_id'], 'release_id': RELEASE, 'engine': 'native-diffusers-pair-reference',
                'upstream_revision': accepted['upstream_revision'], 'checkpoint_digest': accepted['checkpoint_digest'],
                'runtime_image_digest': accepted['runtime_image_digest'], 'runtime_versions': dict(generator.versions),
                'upstream_pipeline_sha256': PIPELINE_SHA256, 'num_inference_steps': values['num_inference_steps'],
                'seed': values['seed'], 'synthetic': False, 'environment_profile': 'gpu-staging',
                'qualified': False, 'human_reviewed': False, 'quality_qualified': False, 'generation_chains': 1,
                'generation_wall_seconds': _clock() - started, 'kernel_gpu_seconds': None,
                'peak_allocated_vram_bytes': generator.torch.cuda.max_memory_allocated() if generator.torch is not None else None,
                'license': MODELS[BASE_CAPABILITY]['license']}
        # The output identity is new. Never replace an unknown concurrent file.
        current = temporary.lstat()
        require((current.st_dev, current.st_ino) == temporary_identity and not temporary.is_symlink()
                and hashlib.sha256(temporary.read_bytes()).hexdigest() == metadata['sha256'],
                'IMAGE_OUTPUT_SCOPE', 'The validated output quarantine changed before publication.')
        execution_guard()
        os.link(temporary, output, follow_symlinks=False)
        directory = os.open(output.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
        return result
    finally:
        try:
            try:
                current = temporary.lstat()
                if temporary_identity == (current.st_dev, current.st_ino):
                    temporary.unlink()
            except FileNotFoundError:
                pass
        finally:
            try:
                guard.close()
            finally:
                generator.lock.release()
