"""Separate experimental profile; existing native training profiles stay closed."""
from pathlib import Path
import hashlib
import json
import math
import re

from services.workers.media.native import conditioned_ltx_profile as base
from ml.native.profiles import NativeError, require

PROFILE_ID = 'ltx25-original-shapes-lora-v1'
CELL = 'native-ltx-lab'
PORT = 18127
DEVICE = 4
WIDTH = HEIGHT = 320
FRAMES = 17
FPS = 24
MAX_SECONDS = 1800
MAX_BUNDLE_BYTES = 64 * 1024 * 1024
BASE_IMAGE = 'sha256:9cd4f8e6b28cf34fcdfb86b0717ae2335ad057654483fac60d5fb6c9673be906'
ROOT = Path(__file__).resolve().parents[2]


def packed(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()


def digest(value):
    return hashlib.sha256(packed(value)).hexdigest()


def file_sha(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def source_files():
    files = [str(path.relative_to(ROOT)) for path in sorted((ROOT / 'ml/ltx_lab').glob('*.py'))
             if not path.name.startswith('test_')]
    files += ['ml/__init__.py', 'ml/native/__init__.py', 'ml/native/custody.py',
              'ml/native/profiles.py', 'ml/native/protocol.py', 'ml/native/worker.py',
              'services/__init__.py', 'services/workers/__init__.py',
              'services/workers/media/__init__.py', 'services/workers/media/native/__init__.py',
              'services/workers/media/native/conditioned_ltx_profile.py']
    return sorted(set(files))


def source_digest():
    return digest({name: file_sha(ROOT / name) for name in source_files()})


def settings(value):
    require(type(value) is dict and set(value) <= {'mode', 'steps', 'rank', 'learning_rate',
            'seed', 'eval_seeds', 'sample_count', 'width', 'height', 'frame_count', 'frame_rate',
            'max_wall_seconds', 'generate_samples'}, 'LAB_SETTINGS_FIELDS')
    result = {'mode': 'lora', 'steps': 4, 'rank': 2, 'learning_rate': 1e-4, 'seed': 42,
              'eval_seeds': [42, 43], 'sample_count': 2, 'width': WIDTH, 'height': HEIGHT,
              'frame_count': FRAMES, 'frame_rate': FPS, 'max_wall_seconds': MAX_SECONDS,
              'generate_samples': True, **value}
    require(result['mode'] in {'lora', 'reference_lora'}, 'LAB_MODE')
    require(type(result['steps']) is int and 1 <= result['steps'] <= 4, 'LAB_STEPS')
    require(type(result['rank']) is int and result['rank'] in {2, 4}, 'LAB_RANK')
    require(type(result['learning_rate']) in {int, float} and
            math.isfinite(result['learning_rate']) and result['learning_rate'] in {5e-5, 1e-4}, 'LAB_RATE')
    require(type(result['seed']) is int and result['seed'] == 42 and result['eval_seeds'] == [42, 43]
            and all(type(x) is int for x in result['eval_seeds']), 'LAB_SEED')
    require(type(result['sample_count']) is int and result['sample_count'] in {2, 4}, 'LAB_SAMPLES')
    require(all(type(result[k]) is int and result[k] == v for k, v in
                [('width', WIDTH), ('height', HEIGHT), ('frame_count', FRAMES), ('frame_rate', FPS)]), 'LAB_BUCKET')
    require(type(result['max_wall_seconds']) is int and 60 <= result['max_wall_seconds'] <= MAX_SECONDS,
            'LAB_DEADLINE')
    require(type(result['generate_samples']) is bool, 'LAB_SAMPLE_SETTING')
    return result


def profile():
    return {'profile_id': PROFILE_ID, 'cell': CELL, 'port': PORT, 'physical_device': DEVICE,
            'base_model_id': base.MODEL_ID, 'upstream_revision': base.UPSTREAM_REVISION,
            'native_source_revision': base.NATIVE_SOURCE_REVISION,
            'base_checkpoint_digest': base.CHECKPOINT_DIGEST, 'components': base.snapshot_manifest(),
            'max_execution_seconds': MAX_SECONDS, 'max_steps': 4, 'ranks': [2, 4],
            'learning_rates': [5e-5, 1e-4], 'modes': ['lora', 'reference_lora'],
            'frame_bucket': [WIDTH, HEIGHT, FRAMES], 'frame_rate': FPS,
            'full_training_supported': False, 'full_state_resume_supported': False,
            'quality_qualified': False, 'purpose': 'noncommercial-engineering'}


def verify_base(path):
    root = Path(path)
    require(root.is_absolute() and root.is_dir() and not root.is_symlink(), 'LAB_BASE_SCOPE')
    manifest_path = root / 'snapshot-manifest.json'
    require(manifest_path.is_file() and not manifest_path.is_symlink(), 'LAB_BASE_MANIFEST')
    require(json.loads(manifest_path.read_bytes()) == base.snapshot_manifest(), 'LAB_BASE_PIN')
    for row in base.FILES:
        file = root / row['path']
        require(file.is_file() and not file.is_symlink() and file.resolve().is_relative_to(root.resolve())
                and file.stat().st_size == row['size_bytes'] and file_sha(file) == row['sha256'], 'LAB_BASE_CORRUPT')
    return base.snapshot_manifest()
