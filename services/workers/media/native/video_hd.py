"""Default-off native HD engineering candidates; exact geometry, no SR path."""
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
CHECKPOINT = '621637cdcb802269d61656707c06d5f7411dce73ee31fb3fbfb48daf165fc560'
CAPABILITY_720 = 'video-kandinsky-native720'
CAPABILITY_1080 = 'video-kandinsky-native1080-crop'
ROUTE = 'native-kandinsky-video-hd'
MAX_BYTES = 40 * 1024 ** 2
MAX_TORCH_BYTES = 64 * 1024 ** 3
MIN_FREE_BYTES = 8 * 1024 ** 3
VAE_TILING = {'tile_sample_min_height': 256, 'tile_sample_min_width': 256, 'tile_sample_min_num_frames': 16,
              'tile_sample_stride_height': 192, 'tile_sample_stride_width': 192, 'tile_sample_stride_num_frames': 12}
PROFILES = {
    CAPABILITY_720: {'width': 1280, 'height': 720, 'raw_height': 720, 'crop_top': 0, 'crop_bottom': 0,
        'release_id': 'kandinsky6-lite-native720-4c487e8b-v1', 'execution_seconds': 900,
        'price_credits': 225, 'port': 18115, 'name': 'Kandinsky6 · native 720p engineering video',
        'env': 'TULSHE_VIDEO_HD_720', 'directory': 'video-hd720-runtime'},
    CAPABILITY_1080: {'width': 1920, 'height': 1080, 'raw_height': 1088, 'crop_top': 4, 'crop_bottom': 4,
        'release_id': 'kandinsky6-lite-native1088-crop1080-4c487e8b-v1', 'execution_seconds': 1800,
        'price_credits': 500, 'port': 18116, 'name': 'Kandinsky6 · native 1088p cropped to 1080p engineering video',
        'env': 'TULSHE_VIDEO_HD_1080', 'directory': 'video-hd1080-runtime'},
}
SOURCE_FILES = ['services/workers/media/native/video_hd.py', 'services/workers/media/native/video_hd_engine.py',
                'services/workers/media/native/video_hd_client.py', 'services/workers/media/native/video_hd_server.py',
                'services/workers/media/native/pins.py', 'services/workers/media/native/validation.py',
                'services/workers/gpu_device.py', 'services/workers/isolated_entrypoint.py',
                'services/workers/media/native/video720_server.py']


def profile(capability_id=CAPABILITY_720):
    if not isinstance(capability_id, str) or capability_id not in PROFILES:
        raise MediaError('UNSUPPORTED_CAPABILITY', 'Select an exact native HD engineering profile.')
    return dict(PROFILES[capability_id])


def source_digest():
    entries = {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest() for name in SOURCE_FILES}
    return hashlib.sha256(json.dumps(entries, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def geometry(capability_id=CAPABILITY_720):
    p = profile(capability_id)
    return {'native_generation': True, 'native_720_generation': capability_id == CAPABILITY_720,
            'native_1080_generation': False, 'base_geometry': [p['width'], p['raw_height']],
            'raw_generated_geometry': [p['width'], p['raw_height']], 'final_geometry': [p['width'], p['height']],
            'crop_pixels': {'left': 0, 'right': 0, 'top': p['crop_top'], 'bottom': p['crop_bottom']},
            'spatial_resampling': False, 'sr_evaluations': 0, 'sr_tiles': 0, 'sr_steps_per_tile': 0,
            'frame_count': 121, 'frame_rate': 24.0}


def settings(prompt, parameters=None, *, capability_id=CAPABILITY_720):
    p = profile(capability_id)
    if not isinstance(prompt, str) or not prompt.strip() or len(prompt) > 384:
        raise MediaError('INVALID_INPUT', 'Enter an ASCII English video prompt of at most 384 bytes.')
    if not prompt.isascii() or any(ord(c) < 32 or ord(c) == 127 for c in prompt):
        raise MediaError('INVALID_INPUT', 'The video prompt contains unsupported characters.')
    fixed = {'width': p['width'], 'height': p['height'], 'duration_seconds': 5, 'num_inference_steps': 10, 'seed': 42}
    value = {} if parameters is None else parameters
    if not isinstance(value, dict) or set(value) - set(fixed):
        raise MediaError('UNSUPPORTED_OPTION', 'Only the declared fixed native HD controls are supported.')
    if any(type(value.get(key, default)) is not int or value.get(key, default) != default for key, default in fixed.items()):
        raise MediaError('UNSUPPORTED_PRESET', 'This engineering profile fixes geometry, 121 frames at 24 fps, 10 steps and seed 42.')
    return fixed


def _private_file(path, maximum):
    path = Path(path)
    if path.is_symlink() or not path.is_file() or path.stat().st_mode & 0o077 or path.stat().st_size > maximum:
        raise ValueError('Private regular profile and token files are required')
    return path


def configuration(capability_id=CAPABILITY_720):
    p = profile(capability_id)
    try:
        path = _private_file(os.getenv(p['env'] + '_RUNTIME_FILE', str(ROOT / '.data' / p['directory'] / 'runtime.json')), 65536)
        config = json.loads(path.read_text())
        required = {'schema_version', 'enabled', 'capability_id', 'base_url', 'token_file', 'model_id', 'upstream_revision',
            'release_id', 'checkpoint_digest', 'runtime_image_digest', 'adapter_digest', 'resource_pool_id', 'max_execution_seconds'}
        expected = {'capability_id': capability_id, 'model_id': MODEL, 'upstream_revision': REVISION,
            'release_id': p['release_id'], 'checkpoint_digest': CHECKPOINT, 'adapter_digest': source_digest(),
            'resource_pool_id': 'gpu-media', 'max_execution_seconds': p['execution_seconds']}
        if (not isinstance(config, dict) or set(config) != required or config['schema_version'] != '1.0.0' or
            config['enabled'] is not True or config['base_url'] != 'http://127.0.0.1:' + str(p['port']) or
            type(config['max_execution_seconds']) is not int or any(config[k] != v for k, v in expected.items()) or
            not re.fullmatch(r'sha256:[0-9a-f]{64}', str(config['runtime_image_digest']))):
            raise ValueError()
        token = _private_file(config['token_file'], 4096).read_text().strip()
        if not 32 <= len(token) <= 4096:
            raise ValueError()
        return config, token
    except (OSError, ValueError, TypeError, KeyError):
        raise MediaError('RUNTIME_UNAVAILABLE', 'The exact isolated native HD profile is not configured.') from None


def status(capability_id=CAPABILITY_720):
    try:
        p = profile(capability_id); config, token = configuration(capability_id)
        with httpx.Client(timeout=.5, trust_env=False, follow_redirects=False) as client:
            response = client.get(config['base_url'] + '/healthz', headers={'Authorization': 'Bearer ' + token})
        value = response.json()
        keys = ['model_id', 'upstream_revision', 'release_id', 'checkpoint_digest', 'runtime_image_digest', 'adapter_digest',
                'resource_pool_id', 'max_execution_seconds', 'capability_id']
        if (response.status_code != 200 or not isinstance(value, dict) or value.get('ready') is not True or
            value.get('qualified') is not False or value.get('resident_model_loads') != 0 or
            any(value.get(k) != config[k] for k in keys) or any(value.get(k) != v for k, v in geometry(capability_id).items())):
            return {}
        return value
    except (MediaError, httpx.HTTPError, ValueError, TypeError):
        return {}


def capabilities(plan, retention_days, *, health=None, include_disabled=False):
    result = []
    for ident, p in PROFILES.items():
        enabled = os.getenv(p['env'] + '_ENABLED') == '1'
        if not enabled and not include_disabled:
            continue
        info = ((health or {}).get(ident, {}) if health is not None else status(ident)) if enabled else {}
        ready = bool(info); entitled = plan in {'creator', 'pro', 'team', 'enterprise'}; available = ready and entitled
        fixed = settings('Metadata fixture', capability_id=ident)
        limitation = ('Generates 1280×720 directly without SR or spatial resizing.' if ident == CAPABILITY_720 else
                      'Generates 1920×1088 directly, then removes exactly four rows at the top and bottom to output 1920×1080; no SR or spatial resizing.')
        result.append({'id': ident, 'name': p['name'], 'label': p['name'], 'mode': 'video', 'model_id': MODEL,
            'route': ROUTE, 'release_id': p['release_id'], 'price_credits': p['price_credits'],
            'price_scope': 'Provisional local engineering credits; production pricing and quality unqualified.',
            'readiness': 'dev_ready' if ready else 'blocked', 'available': available, 'qualified': False, 'auto_eligible': False,
            'environment_profile': 'gpu-staging', 'unavailable_code': None if available else 'entitlement_required' if ready else 'route_unavailable',
            'unavailable_reason': None if available else 'Creator or higher is required.' if ready else 'The exact native HD profile has not completed qualification or is unavailable.',
            'inputs': ['text'], 'outputs': ['video', 'audio'], 'output_mime_types': ['video/mp4'],
            'supports_reference_images': False, 'supports_reference_audio': False, 'languages': ['en'],
            'parameters': {key: {'type': 'integer', 'enum': [v], 'minimum': v, 'maximum': v, 'default': v} for key, v in fixed.items()},
            'limits': {'max_input_characters': 384, 'max_input_bytes': 384, 'max_duration_seconds': 5,
                'max_execution_seconds': p['execution_seconds'], 'max_output_bytes': MAX_BYTES, 'width': p['width'], 'height': p['height'],
                **geometry(ident), 'max_torch_bytes': MAX_TORCH_BYTES, 'minimum_live_free_bytes': MIN_FREE_BYTES, 'vae_tiling': VAE_TILING},
            'external': False, 'provider': None, 'provider_details': {}, 'paid_only': False, 'retention_days': retention_days,
            'checkpoint_revision': REVISION, 'checkpoint_digest': CHECKPOINT, 'runtime_image_digest': info.get('runtime_image_digest'),
            'adapter_digest': source_digest(), 'runtime_version': 'BF16 base 10 forwards; CPU offload; tiled VAE decode; zero SR',
            'license': 'MIT; component licenses retained in the immutable base snapshot.',
            'limitation': limitation + ' 121 frames at 24 fps (about 5.042 seconds). Explicit engineering profile; visual quality, six-second output, production reliability and latency are unqualified. User prompts are excluded from training.'})
    return result


def validate_video(path, *, capability_id=CAPABILITY_720, expected=None):
    from services.asset_processing.client import probe, SandboxError
    p = profile(capability_id); path = Path(path)
    if not path.is_file() or path.is_symlink() or not 1024 <= path.stat().st_size <= MAX_BYTES:
        raise MediaError('INVALID_VIDEO', 'The video exceeds its admitted output bound.')
    try:
        value = probe(path, count_frames=True, timeout=45, max_duration_seconds=5.1, max_width=p['width'],
                      max_height=p['height'], max_tracks=2, max_frame_rate=24, max_frames=121)
        streams = value['streams']; videos = [v for v in streams if v['codec_type'] == 'video']; audios = [v for v in streams if v['codec_type'] == 'audio']
        if value.get('_sandbox', {}).get('full_decode') is not True or len(streams) != 2 or len(videos) != 1 or len(audios) != 1:
            raise ValueError()
        video, audio = videos[0], audios[0]
        if ((video['width'], video['height'], video['codec_name'], int(video['nb_read_frames'])) != (p['width'], p['height'], 'h264', 121) or
            video.get('r_frame_rate') != '24/1' or audio['codec_name'] != 'aac' or int(audio['sample_rate']) != 44100 or int(audio['channels']) != 2):
            raise ValueError()
        vd, ad = float(video['duration']), float(audio['duration'])
        if not 5 <= vd <= 5.1 or not 4.9 <= ad <= 5.1 or abs(vd - ad) > .1:
            raise ValueError()
    except (SandboxError, KeyError, TypeError, ValueError, OverflowError):
        raise MediaError('INVALID_VIDEO', 'The isolated full video/audio decode differs from the accepted native HD preset.') from None
    result = {'mime_type': 'video/mp4', 'codec': 'h264+aac', 'width': p['width'], 'height': p['height'],
              'frame_rate': 24.0, 'frame_count': 121, 'duration_ms': round(vd * 1000), 'audio_present': True,
              'sample_rate': 44100, 'channels': 2, 'size_bytes': path.stat().st_size,
              'sha256': hashlib.sha256(path.read_bytes()).hexdigest(), 'av_drift_ms': round(abs(vd - ad) * 1000),
              'decode_sandbox': value['_sandbox']}
    if expected and any(key in expected and expected[key] != result[key] for key in result if key != 'decode_sandbox'):
        raise MediaError('MANIFEST_MISMATCH', 'Decoded native HD bytes differ from the declared manifest.')
    return result
