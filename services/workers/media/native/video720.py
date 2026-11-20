"""Explicit default-off audiovisual SR profile; separate from the SD route."""
import hashlib
import json
import os
import re
from pathlib import Path
import httpx
from .validation import MediaError

ROOT = Path(__file__).resolve().parents[4]
MODEL = 'kandinskylab/Kandinsky-6.0-Lite-distill-5s-Diffusers'
REVISION = '4c487e8b4aeeb9059e5a77905aa2ddb59ec28f81'
BASE_CHECKPOINT = '621637cdcb802269d61656707c06d5f7411dce73ee31fb3fbfb48daf165fc560'
SR_MODEL = 'kandinskylab/Kandinsky-6.0-VSR-distilled2steps-5s-Diffusers'
SR_REVISION = '3d6672923a4dfcd387961864654e123dd53b8ee4'
SR_CHECKPOINT = 'b0832608205fd60fd7bda7811cc5a4aae47c83c262fcfb3114fe091a073c11c4'
COMPONENT_PINS = {'base': {'model_id': MODEL, 'revision': REVISION, 'checkpoint_digest': BASE_CHECKPOINT},
                  'sr': {'model_id': SR_MODEL, 'revision': SR_REVISION, 'checkpoint_digest': SR_CHECKPOINT}}
CHECKPOINT = hashlib.sha256(json.dumps(COMPONENT_PINS, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
CAPABILITY = 'video-kandinsky720'
ROUTE = 'native-kandinsky-video-720'
RELEASE = 'kandinsky6-lite-sr-4c487e8b-3d667292-upscaled720-v1'
MAX_BYTES = 20 * 1024 ** 2
EXECUTION_SECONDS = 900
MAX_TORCH_BYTES = 28 * 1024 ** 3
MIN_FREE_BYTES = 2 * 1024 ** 3
SOURCE_FILES = ['services/workers/media/native/video720.py', 'services/workers/media/native/video720_engine.py',
                'services/workers/media/native/video720_client.py', 'services/workers/media/native/video720_server.py',
                'services/workers/media/native/pins.py', 'services/workers/media/native/validation.py',
                'services/workers/gpu_device.py', 'services/workers/isolated_entrypoint.py']


def source_digest():
    entries = {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest() for name in SOURCE_FILES}
    return hashlib.sha256(json.dumps(entries, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def settings(prompt, parameters=None):
    if not isinstance(prompt, str) or not prompt.strip() or len(prompt) > 384:
        raise MediaError('INVALID_INPUT', 'Enter an ASCII English video prompt of at most384 bytes.')
    try:
        encoded = prompt.encode('utf-8', errors='strict')
    except UnicodeError:
        raise MediaError('INVALID_INPUT', 'A valid UTF-8 video prompt is required.') from None
    if len(encoded) > 384 or not prompt.isascii() or any(ord(c) < 32 or ord(c) == 127 for c in prompt):
        raise MediaError('INVALID_INPUT', 'The video prompt contains unsupported control characters.')
    p = {} if parameters is None else parameters
    fixed = {'width': 1280, 'height': 720, 'duration_seconds': 5, 'num_inference_steps': 10, 'sr_steps': 2, 'seed': 42}
    if not isinstance(p, dict) or set(p) - set(fixed):
        raise MediaError('UNSUPPORTED_OPTION', 'Only the declared fixed upscaled720 controls are supported.')
    if any(type(p.get(key, value)) is not int or p.get(key, value) != value for key, value in fixed.items()):
        raise MediaError('UNSUPPORTED_PRESET', 'This engineering profile fixes5 seconds,121 frames, base10 steps, SR2 steps and seed42.')
    return fixed


def _private_file(path, maximum):
    path = Path(path)
    if path.is_symlink() or not path.is_file() or path.stat().st_mode & 0o077 or path.stat().st_size > maximum:
        raise ValueError('Private regular profile and token files are required')
    return path


def configuration():
    try:
        path = _private_file(os.getenv('TULSHE_VIDEO_720_RUNTIME_FILE', str(ROOT / '.data/video720-runtime/runtime.json')), 65536)
        config = json.loads(path.read_text())
        required = {'schema_version', 'enabled', 'base_url', 'token_file', 'model_id', 'upstream_revision', 'release_id',
                    'checkpoint_digest', 'runtime_image_digest', 'adapter_digest', 'resource_pool_id', 'max_execution_seconds'}
        expected = {'model_id': MODEL, 'upstream_revision': REVISION, 'release_id': RELEASE, 'checkpoint_digest': CHECKPOINT,
                    'adapter_digest': source_digest(), 'resource_pool_id': 'gpu-media', 'max_execution_seconds': EXECUTION_SECONDS}
        if (not isinstance(config, dict) or set(config) != required or config['schema_version'] != '1.0.0' or
            config['enabled'] is not True or config['base_url'] != 'http://127.0.0.1:18112' or
            type(config['max_execution_seconds']) is not int or any(config[k] != v for k, v in expected.items()) or
            not re.fullmatch(r'sha256:[0-9a-f]{64}', str(config['runtime_image_digest']))):
            raise ValueError()
        token = _private_file(config['token_file'], 4096).read_text().strip()
        if not 32 <= len(token) <= 4096:
            raise ValueError()
        return config, token
    except (OSError, ValueError, TypeError, KeyError):
        raise MediaError('RUNTIME_UNAVAILABLE', 'The exact isolated upscaled720 profile is not configured.') from None


def status():
    try:
        config, token = configuration()
        with httpx.Client(timeout=.5, trust_env=False, follow_redirects=False) as client:
            response = client.get(config['base_url'] + '/healthz', headers={'Authorization': 'Bearer ' + token})
        value = response.json()
        keys = ['model_id', 'upstream_revision', 'release_id', 'checkpoint_digest', 'runtime_image_digest', 'adapter_digest',
                'resource_pool_id', 'max_execution_seconds']
        if (response.status_code != 200 or not isinstance(value, dict) or value.get('ready') is not True or
            value.get('capability_id') != CAPABILITY or value.get('qualified') is not False or
            value.get('native_720_generation') is not False or any(value.get(k) != config[k] for k in keys)):
            return {}
        return value
    except (MediaError, httpx.HTTPError, ValueError, TypeError):
        return {}


def capabilities(plan, retention_days, *, health=None, include_disabled=False):
    enabled = os.getenv('TULSHE_VIDEO_720_ENABLED') == '1'
    if not enabled and not include_disabled:
        return []
    health = (status() if health is None else health) if enabled else {}
    ready = bool(health); entitled = plan in {'creator', 'pro', 'team', 'enterprise'}; available = ready and entitled
    fixed = settings('Metadata fixture')
    return [{'id': CAPABILITY, 'name': 'Kandinsky6 · upscaled 720p engineering video', 'label': 'Kandinsky6 · upscaled 720p engineering video',
        'mode': 'video', 'model_id': MODEL, 'route': ROUTE, 'release_id': RELEASE, 'price_credits': 225,
        'price_scope': 'Provisional local engineering credits; production pricing and quality unqualified.',
        'readiness': 'dev_ready' if ready else 'blocked', 'available': available, 'qualified': False, 'auto_eligible': False,
        'environment_profile': 'gpu-staging', 'unavailable_code': None if available else 'entitlement_required' if ready and not entitled else 'route_unavailable',
        'unavailable_reason': None if available else 'Creator or higher is required.' if ready and not entitled else 'The exact isolated upscaled720 worker is not enabled or healthy.',
        'inputs': ['text'], 'outputs': ['video', 'audio'], 'output_mime_types': ['video/mp4'], 'supports_reference_images': False,
        'supports_reference_audio': False, 'languages': ['en'], 'parameters': {key: {'type': 'integer', 'enum': [value], 'minimum': value, 'maximum': value, 'default': value} for key, value in fixed.items()},
        'limits': {'max_input_characters': 384, 'max_input_bytes': 384, 'max_duration_seconds': 5, 'max_execution_seconds': EXECUTION_SECONDS,
                   'max_output_bytes': MAX_BYTES, 'width': 1280, 'height': 720, 'frame_count': 121, 'frame_rate': 24,
                   'native_720_generation': False, 'base_geometry': [768, 432], 'raw_sr_geometry': [1536, 864],
                   'sr_steps_per_tile': 2, 'sr_tiles': 6, 'component_pins': COMPONENT_PINS, 'max_torch_bytes': MAX_TORCH_BYTES},
        'external': False, 'provider': None, 'provider_details': {}, 'paid_only': False, 'retention_days': retention_days,
        'checkpoint_revision': REVISION, 'checkpoint_digest': CHECKPOINT, 'runtime_image_digest': health.get('runtime_image_digest'),
        'adapter_digest': source_digest(), 'runtime_version': 'BF16 base10 → compiled Flex SR2×6 tiles → CPU Lanczos720; native expandable allocator',
        'license': 'MIT; base and SR component licenses retained in immutable snapshots.',
        'limitation': 'Explicit engineering profile. Generates 768×432 with audio, applies 2× SR, then CPU downsampling to 1280×720. Native 720p generation, visual quality, production reliability and latency are unqualified. User prompts are excluded from training.'}]


def validate_video(path, *, expected=None):
    from services.asset_processing.client import probe, SandboxError
    path = Path(path)
    if not path.is_file() or path.is_symlink() or not 1024 <= path.stat().st_size <= MAX_BYTES:
        raise MediaError('INVALID_VIDEO', 'The video exceeds its admitted output bound.')
    try:
        value = probe(path, count_frames=True, timeout=30, max_duration_seconds=5.1, max_width=1280,
                      max_height=720, max_tracks=2, max_frame_rate=24, max_frames=121)
        streams = value['streams']; videos = [v for v in streams if v['codec_type'] == 'video']; audios = [v for v in streams if v['codec_type'] == 'audio']
        if value.get('_sandbox', {}).get('full_decode') is not True or len(streams) != 2 or len(videos) != 1 or len(audios) != 1:
            raise ValueError()
        video, audio = videos[0], audios[0]
        if ((video['width'], video['height'], video['codec_name'], int(video['nb_read_frames'])) != (1280, 720, 'h264', 121) or
            video.get('r_frame_rate') != '24/1' or audio['codec_name'] != 'aac' or int(audio['sample_rate']) != 44100 or int(audio['channels']) != 2):
            raise ValueError()
        vd, ad = float(video['duration']), float(audio['duration'])
        if not 5 <= vd <= 5.1 or not 4.9 <= ad <= 5.1 or abs(vd - ad) > .1:
            raise ValueError()
    except (SandboxError, KeyError, TypeError, ValueError, OverflowError):
        raise MediaError('INVALID_VIDEO', 'The isolated full video/audio decode differs from the accepted preset.') from None
    result = {'mime_type': 'video/mp4', 'codec': 'h264+aac', 'width': 1280, 'height': 720,
              'frame_rate': 24.0, 'frame_count': 121, 'duration_ms': round(vd * 1000), 'audio_present': True,
              'sample_rate': 44100, 'channels': 2, 'size_bytes': path.stat().st_size,
              'sha256': hashlib.sha256(path.read_bytes()).hexdigest(), 'av_drift_ms': round(abs(vd - ad) * 1000),
              'decode_sandbox': value['_sandbox']}
    if expected and any(key in expected and expected[key] != result[key] for key in result if key != 'decode_sandbox'):
        raise MediaError('MANIFEST_MISMATCH', 'Decoded upscaled720 bytes differ from the declared manifest.')
    return result
