"""Explicit, default-off Bengali named-voice candidate; no automatic assets."""
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import shutil

from .validation import MediaError, validate_wav

ROOT = Path(__file__).resolve().parents[4]
MODEL = 'maya-research/maya2-native'
REVISION = '87a83efdd6551e038246b6b37836a6264713eec3'
CODE_REVISION = 'c6b376868e268551d065c4206193e96257bef4a1'
PACKAGE_IMAGE = 'sha256:38a8323e0ff493271cbbbe831a4a61e229a46ac261c42ae8c60f1a6d602b9898'
WHEEL_SHA256 = 'e0d28ea7fd89898d863151dde4f5db83401531eb8d8d96451d54107182d6ea19'
SYSTEM_MANIFEST_SHA256 = '00245bcedaba0d5304a85d69bb966f1692ecfd0eaa21961367ec8cb3cc457009'
MIMI = 'kyutai/mimi'
MIMI_REVISION = '89091b3e466eb6a9d11e537bf26b144f194978f7'
CAPABILITY = 'speech-maya-bn'
ROUTE = 'native-maya-tts'
RELEASE = 'maya2-bn-87a83efd-c6b37686-v1'
PORT = 18117
ENV = 'TULSHE_MAYA_BN'
VOICES = ('Ahana', 'Anirban')
EXECUTION_SECONDS = 900
MAX_BYTES = 44 + 24000 * 2 * 30
MAX_TORCH_BYTES = 32 * 1024**3
MIN_FREE_BYTES = 8 * 1024**3
TENSORS = {
    'a6f3488abb925ec758a3e6908ffa105f4b2db93662e1471be6819111196c7f8c': 5000017272,
    '5e3bfab00767a3035a93f527c6021e7ab01988d63ddf137ccbf1edb13e4d75d2': 4862496,
}
MIMI_TENSOR = ('bac7e85083dcded655d24eaadde7e6eea34c0da1b35fa2d284e641bd2b942a5e', 384649828)
SOURCE_FILES = [
    'services/workers/media/native/' + name for name in
    ('maya.py', 'maya_engine.py', 'maya_profiling.py', 'maya_server.py', 'maya_client.py', 'maya_custody.py',
     'validation.py', 'video720_server.py', 'maya_assets.json', 'Dockerfile.maya', 'Dockerfile.maya-packages', 'Dockerfile.maya-toolchain')]
SOURCE_FILES += ['services/workers/gpu_device.py', 'services/workers/isolated_entrypoint.py',
                 'services/asset_processing/client.py', 'services/asset_processing/recipes.py',
                 'services/__init__.py', 'services/workers/__init__.py',
                 'services/workers/media/__init__.py', 'services/workers/media/native/__init__.py',
                 'services/asset_processing/__init__.py']
SOURCE_FILES += ['infra/__init__.py', 'infra/gpu/attribution.py', 'infra/gpu/kernel_extract.py',
                 'infra/gpu/request_kernel.py', 'infra/gpu/request_profiler.py']


def need(value, code='MAYA_CONFIGURATION_INVALID'):
    if not value:
        raise MediaError(code, 'The exact Bengali stock-voice candidate is unavailable or invalid.')


def packed(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False).encode()


def digest(value):
    return hashlib.sha256(packed(value)).hexdigest()


def sha(value):
    return type(value) is str and re.fullmatch('[a-f0-9]{64}', value) is not None and value != '0' * 64


def source_digest():
    return digest({name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest() for name in SOURCE_FILES})


def read_private(path, maximum=262144):
    path = Path(path)
    need(path.is_absolute(), 'PRIVATE_FILE_REQUIRED')
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, 'rb') as stream:
        info = os.fstat(stream.fileno())
        need(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid() and not info.st_mode & 0o077
             and 0 < info.st_size <= maximum, 'PRIVATE_FILE_REQUIRED')
        raw = stream.read(maximum + 1)
        need(len(raw) == info.st_size and len(raw) <= maximum, 'PRIVATE_FILE_REQUIRED')
    return raw


def strict_json(raw):
    def pairs(rows):
        result = {}
        for key, value in rows:
            need(key not in result)
            result[key] = value
        return result
    return json.loads(raw, object_pairs_hook=pairs,
                      parse_constant=lambda _: (_ for _ in ()).throw(ValueError('Nonfinite JSON')))


def runtime_toolchain(manifest_path='/opt/maya-system-packages.json'):
    """CPU-only immutable prerequisite check; never compile or import CUDA."""
    try:
        descriptor = os.open(manifest_path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(descriptor, 'rb') as stream:
            info = os.fstat(stream.fileno())
            need(stat.S_ISREG(info.st_mode) and 0 < info.st_size <= 1024**2, 'RUNTIME_TOOLCHAIN_UNAVAILABLE')
            raw = stream.read(1024**2 + 1)
        need(len(raw) == info.st_size and hashlib.sha256(raw).hexdigest() == SYSTEM_MANIFEST_SHA256,
             'RUNTIME_TOOLCHAIN_UNAVAILABLE')
        rows = strict_json(raw)
        need(type(rows) is list and 2 <= len(rows) <= 4096 and all(type(row) is str for row in rows)
             and rows == sorted(rows), 'RUNTIME_TOOLCHAIN_UNAVAILABLE')
        packages = {}
        for row in rows:
            fields = row.split('\t')
            need(len(fields) == 3, 'RUNTIME_TOOLCHAIN_UNAVAILABLE')
            name, version, architecture = fields
            need(re.fullmatch(r'[a-z0-9][a-z0-9+.:_-]{0,159}', name) and name not in packages
                 and 0 < len(version) <= 160 and all(33 <= ord(c) <= 126 for c in version)
                 and architecture in {'amd64', 'all'}, 'RUNTIME_TOOLCHAIN_UNAVAILABLE')
            packages[name] = version
        need({'gcc', 'libc6-dev'} <= set(packages), 'RUNTIME_TOOLCHAIN_UNAVAILABLE')
        gcc = shutil.which('gcc')
        need(type(gcc) is str and Path(gcc).is_absolute(), 'RUNTIME_TOOLCHAIN_UNAVAILABLE')
        compiler = Path(gcc).resolve(strict=True)
        configured = os.getenv('CC')
        need(configured is None or configured in {gcc, str(compiler)}, 'RUNTIME_TOOLCHAIN_UNAVAILABLE')
        descriptor = os.open(compiler, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(descriptor, 'rb') as stream:
            info = os.fstat(stream.fileno())
            need(stat.S_ISREG(info.st_mode) and 0 < info.st_size <= 16 * 1024**2
                 and info.st_mode & 0o111 and not info.st_mode & 0o022 and os.access(compiler, os.X_OK),
                 'RUNTIME_TOOLCHAIN_UNAVAILABLE')
            compiler_sha = hashlib.file_digest(stream, 'sha256').hexdigest()
        return {'system_manifest_sha256': SYSTEM_MANIFEST_SHA256, 'system_package_count': len(packages),
                'compiler_path': str(compiler), 'compiler_sha256': compiler_sha}
    except (OSError, ValueError, TypeError, KeyError, UnicodeError):
        raise MediaError('RUNTIME_TOOLCHAIN_UNAVAILABLE',
                         'The exact offline compiler dependency layer is unavailable.') from None


def settings(prompt, parameters=None):
    need(type(prompt) is str and bool(prompt.strip()) and len(prompt) <= 256
         and not any(ord(c) < 32 or ord(c) == 127 or 0xD800 <= ord(c) <= 0xDFFF for c in prompt)
         and '<|' not in prompt and '|>' not in prompt and len(prompt.encode('utf-8')) <= 1536, 'INVALID_INPUT')
    value = {} if parameters is None else parameters
    need(type(value) is dict and not set(value) - {'voice', 'language', 'duration_seconds', 'seed'}, 'UNSUPPORTED_OPTION')
    voice, language = value.get('voice', 'Ahana'), value.get('language', 'bn')
    duration, seed = value.get('duration_seconds', 15), value.get('seed', 42)
    need(type(voice) is str and voice in VOICES and language == 'bn', 'UNSUPPORTED_VOICE')
    need(type(duration) is int and 1 <= duration <= 30 and type(seed) is int and 0 <= seed <= 2147483647, 'INVALID_LIMIT')
    return {'voice': voice, 'language': language, 'duration_seconds': duration, 'seed': seed}


def _records(component):
    need(type(component) is dict and set(component) == {'id', 'revision', 'license', 'files', 'digest'})
    rows = component['files']
    need(type(rows) is list and 0 < len(rows) <= 3000 and component['digest'] == digest(rows))
    names = set()
    for row in rows:
        need(type(row) is dict and set(row) == {'path', 'size_bytes', 'sha256'})
        name = row['path']
        need(type(name) is str and name and name not in names and not Path(name).is_absolute()
             and '..' not in Path(name).parts and '\\' not in name and len(name) <= 512)
        need(type(row['size_bytes']) is int and 0 <= row['size_bytes'] <= 6 * 1024**3 and sha(row['sha256']))
        need(not name.endswith(('.pt', '.pth', '.ckpt', '.bin', '.pkl', '.pickle', '.distcp', '.npy', '.npz')))
        names.add(name)
    need(rows == sorted(rows, key=lambda row: row['path']))
    return {row['path']: row for row in rows}


def approved_assets(value):
    """Operator approval binds all metadata too; absent hashes never become pins.

    It is supplied only after root verifies the fixed upstream revisions. This
    function neither downloads metadata nor manufactures that approval.
    """
    need(type(value) is dict and set(value) == {'schema_version', 'approved', 'model', 'mimi', 'code',
                                             'tokenizer_digest', 'template_digest'})
    need(value['schema_version'] == 'maya-assets-v1' and value['approved'] is True)
    expected = {'model': (MODEL, REVISION, 'Apache-2.0'), 'mimi': (MIMI, MIMI_REVISION, 'CC-BY-4.0'),
                'code': ('MayaResearch/maya2-native', CODE_REVISION, 'Apache-2.0')}
    expected_digests = {'model': '55e8a5416b606b9eef99db8073fb8bcd923bcae7ede2523dc6b2956ca3979ba4', 'mimi': '75adba8a9c3a6ef9730c21521dbeae13fae8e7295a35ada6c85c027851f0eef7', 'code': '5e3a111c1314986b37f1ce3c8b23de19555de9da3a8cfeab385b2e6eb9f96124'}
    maps = {}
    for key, (ident, revision, license_name) in expected.items():
        component = value[key]
        maps[key] = _records(component)
        need(component['digest'] == expected_digests[key])
        need((component['id'], component['revision'], component['license']) == (ident, revision, license_name))
    model = maps['model']
    need({'model.safetensors.index.json', 'maya3_config.json', 'backbone/config.json',
          'backbone/tokenizer.json', 'backbone/tokenizer_config.json', 'voices/voices.json'} <= set(model))
    tensors = [row for name, row in model.items() if name.endswith('.safetensors')]
    need(len(tensors) == 2 and {row['sha256']: row['size_bytes'] for row in tensors} == TENSORS)
    need({'model.safetensors', 'config.json'} <= set(maps['mimi']))
    need((maps['mimi']['model.safetensors']['sha256'], maps['mimi']['model.safetensors']['size_bytes']) == MIMI_TENSOR)
    need([name for name in maps['mimi'] if name.endswith('.safetensors')] == ['model.safetensors'])
    code = maps['code']
    need({'maya3/api.py', 'maya3/engine.py', 'maya3/prompt.py', 'tts/data/packing_v2.py',
          'tts/model/load_s3.py', 'configs/s3_fresh_v1.yaml', 'configs/text_frames_prior.json',
          'pyproject.toml', 'LICENSE'} <= set(code))
    tokenizer = {name: row['sha256'] for name, row in model.items() if name.startswith('backbone/') and 'token' in name}
    template = {'voices': model['voices/voices.json']['sha256'],
                'prompt': code['maya3/prompt.py']['sha256'], 'packing': code['tts/data/packing_v2.py']['sha256'],
                'model_config': model['maya3_config.json']['sha256']}
    need(value['tokenizer_digest'] == digest(tokenizer) and value['template_digest'] == digest(template)
         )
    return value


def asset_pins(assets):
    approved_assets(assets)
    return {'checkpoint_digest': digest({key: assets[key]['digest'] for key in ('model', 'mimi', 'code')}),
            'tokenizer_digest': assets['tokenizer_digest'], 'template_digest': assets['template_digest'],
            'asset_approval_digest': digest(assets)}


def stock_voice_records(value):
    need(type(value) is dict and value.get('schema') == 'maya3_voices_v1'
         and value.get('prompt_format') == '{Name}: <text>' and type(value.get('voices')) is list
         and len(value['voices']) <= 64, 'STOCK_VOICE_METADATA')
    result = {}
    for row in value['voices']:
        if not isinstance(row, dict) or row.get('name') not in VOICES:
            continue
        name = row['name']
        need(name not in result and row.get('mode') == 'named' and row.get('prompt_prefix') == '{' + name + '}: '
             and type(row.get('langs')) is list and 'bn' in row['langs']
             and not any(row.get(k) for k in ('ecapa', 'centroid', 'ref_clips')), 'STOCK_VOICE_ONLY')
        result[name] = row
    need(set(result) == set(VOICES), 'STOCK_VOICE_METADATA')
    return result


def verify_assets(assets, roots):
    approved_assets(assets)
    need(set(roots) == {'model', 'mimi', 'code'})
    for key, directory in roots.items():
        directory = Path(directory)
        need(directory.is_absolute() and directory.is_dir() and not directory.is_symlink(), 'CHECKPOINT_MISMATCH')
        rows = _records(assets[key])
        actual = set()
        for file in directory.rglob('*'):
            need(not file.is_symlink(), 'CHECKPOINT_MISMATCH')
            if file.is_file():
                actual.add(str(file.relative_to(directory)))
        need(actual == set(rows), 'CHECKPOINT_MISMATCH')
        for name, row in rows.items():
            file = directory / name
            need(file.stat().st_size == row['size_bytes'], 'CHECKPOINT_MISMATCH')
            with file.open('rb') as stream:
                need(hashlib.file_digest(stream, 'sha256').hexdigest() == row['sha256'], 'CHECKPOINT_MISMATCH')
    return asset_pins(assets)


def configuration(*, cleanup=False):
    try:
        value = strict_json(read_private(os.getenv(ENV + '_RUNTIME_FILE', str(ROOT / '.data/maya-bn/runtime.json'))))
        fields = {'schema_version', 'enabled', 'base_url', 'token_file', 'capability_id', 'model_id', 'release_id',
                  'upstream_revision', 'runtime_image_digest', 'adapter_digest', 'resource_pool_id', 'max_execution_seconds',
                  'assets_file', 'wheel_manifest_sha256', 'checkpoint_digest', 'tokenizer_digest', 'template_digest', 'asset_approval_digest'}
        need(type(value) is dict and set(value) == fields and value['schema_version'] == '1.0.0')
        need(type(value['enabled']) is bool and (cleanup or value['enabled']))
        expected = {'base_url': 'http://127.0.0.1:' + str(PORT), 'capability_id': CAPABILITY, 'model_id': MODEL,
                    'release_id': RELEASE, 'upstream_revision': REVISION, 'resource_pool_id': 'gpu-media',
                    'max_execution_seconds': EXECUTION_SECONDS}
        need(all(type(value[k]) is type(v) and value[k] == v for k, v in expected.items()))
        need(type(value['runtime_image_digest']) is str and value['runtime_image_digest'].startswith('sha256:')
             and sha(value['runtime_image_digest'][7:]) and sha(value['adapter_digest'])
             and value['wheel_manifest_sha256'] == WHEEL_SHA256)
        if not cleanup:
            need(value['adapter_digest'] == source_digest())
            assets = strict_json(read_private(value['assets_file'], 2 * 1024**2))
            need(all(value[k] == v for k, v in asset_pins(assets).items()))
        token = read_private(value['token_file'], 4096).decode().strip()
        need(32 <= len(token) <= 4096)
        return value, token
    except (OSError, ValueError, TypeError, KeyError, UnicodeError):
        raise MediaError('RUNTIME_UNAVAILABLE', 'The pinned Bengali stock-voice runtime is unavailable.') from None


def validate_audio(path, *, duration_seconds, expected=None, cancelled=lambda: False, timeout=45):
    from services.asset_processing.client import probe
    path = Path(path)
    need(not path.is_symlink() and path.is_file() and 44 < path.stat().st_size <= MAX_BYTES, 'INVALID_AUDIO')
    value = validate_wav(path.read_bytes(), duration_seconds=duration_seconds, expected=expected)
    need(type(timeout) in (int, float) and 0 < timeout <= 45, 'ATTEMPT_UNKNOWN')
    observed = probe(path, cancelled=cancelled, timeout=timeout, max_duration_seconds=duration_seconds, max_tracks=1)
    streams = observed.get('streams', [])
    need(observed.get('_sandbox', {}).get('full_decode') is True and len(streams) == 1, 'INVALID_AUDIO')
    track = streams[0]
    need(track.get('codec_type') == 'audio' and track.get('codec_name') == 'pcm_s16le'
         and int(track.get('sample_rate', 0)) == 24000 and int(track.get('channels', 0)) == 1, 'INVALID_AUDIO')
    value['decode_sandbox'] = observed['_sandbox']
    return value
