"""Default-off dispatch ownership for explicitly qualified native profiles.

This policy only assigns the job's existing queue to Temporal at admission. Model
eligibility, release pins, prices, safety and resource capacity remain authoritative
in their existing admission checks. It never upgrades a route's qualification.
"""
from dataclasses import dataclass
import json
import os

from .errors import fail

ENABLED_ENV = 'TULSHE_NATIVE_TEMPORAL_ENABLED'
PROFILES_ENV = 'TULSHE_NATIVE_TEMPORAL_PROFILES'
TEXT_PROFILE = 'qwen35-9b-plain-v1'
VIDEO_PROFILE = 'kandinsky-native720-v1'
PROFILE_QUEUES = {TEXT_PROFILE: 'interactive', VIDEO_PROFILE: 'long-media'}

# A route is wider than the tested dispatch scope. These closed profiles exclude
# schema/tool/reasoning/cache variants and the separate 1088-to-1080 video path.
_UNSCOPED_FIELDS = (
    'output_profile', 'tool_profile', 'tool_profile_sha256', 'text_profile_sha256',
    'cache_profile_id', 'cache_profile_digest', 'deployment_cell_id',
    'workspace_namespace', 'conditioning', 'conditioning_refs',
    'conditioning_adapter_digest', 'native_private_pins',
)
_VIDEO_PARAMETERS = {'width': 1280, 'height': 720, 'duration_seconds': 5,
                     'num_inference_steps': 10, 'seed': 42}
_VIDEO_LIMITS = {
    'max_input_characters': 384, 'max_input_bytes': 384, 'max_duration_seconds': 5,
    'max_execution_seconds': 900, 'max_output_bytes': 41943040,
    'width': 1280, 'height': 720, 'native_generation': True,
    'native_720_generation': True, 'native_1080_generation': False,
    'base_geometry': [1280, 720], 'raw_generated_geometry': [1280, 720],
    'final_geometry': [1280, 720],
    'crop_pixels': {'left': 0, 'right': 0, 'top': 0, 'bottom': 0},
    'spatial_resampling': False, 'sr_evaluations': 0, 'sr_tiles': 0,
    'sr_steps_per_tile': 0, 'frame_count': 121, 'frame_rate': 24.0,
    'max_torch_bytes': 68719476736, 'minimum_live_free_bytes': 8589934592,
    'vae_tiling': {'tile_sample_min_height': 256, 'tile_sample_min_width': 256,
                   'tile_sample_min_num_frames': 16, 'tile_sample_stride_height': 192,
                   'tile_sample_stride_width': 192, 'tile_sample_stride_num_frames': 12},
}


def _same(value, expected):
    """Compare policy values without treating booleans as integers."""
    if type(value) is not type(expected):
        return False
    if isinstance(expected, dict):
        return set(value) == set(expected) and all(_same(value[key], item) for key, item in expected.items())
    if isinstance(expected, list):
        return len(value) == len(expected) and all(_same(a, b) for a, b in zip(value, expected))
    return value == expected


def profile_for(payload):
    """Return only an exact dispatch profile; unfamiliar variants stay local."""
    if not isinstance(payload, dict) or payload.get('environment_profile') != 'gpu-staging':
        return None
    if any(payload.get(key) is not None for key in _UNSCOPED_FIELDS):
        return None
    inputs, parameters = payload.get('input'), payload.get('parameters')
    if (not isinstance(inputs, dict) or set(inputs) - {'prompt', 'asset_ids'}
            or not isinstance(inputs.get('prompt'), str) or not inputs['prompt'].strip()
            or ('asset_ids' in inputs and inputs['asset_ids'] != [])
            or not isinstance(parameters, dict)):
        return None
    identity = tuple(payload.get(key) for key in ('capability_id', 'route', 'mode', 'model_id', 'release_id'))
    if identity == ('text-qwen35-9b', 'native-vllm-text', 'text', 'Qwen/Qwen3.5-9B',
                    'qwen35-9b-c2022362-vllm-0191'):
        if (payload.get('checkpoint_revision') != 'c202236235762e1c871ad0ccb60c8ee5ba337b9a'
                or payload.get('runtime_version') != 'vllm0.19.1.dev6+g6d4a8e6d2.cu130'
                or not _same(payload.get('limits'), {'max_input_tokens': 8000, 'max_output_tokens': 2000})
                or set(parameters) - {'max_output_tokens'}):
            return None
        maximum = parameters.get('max_output_tokens', 512)
        return TEXT_PROFILE if type(maximum) is int and 1 <= maximum <= 2000 else None
    if identity == ('video-kandinsky-native720', 'native-kandinsky-video-hd', 'video',
                    'kandinskylab/Kandinsky-6.0-Lite-distill-5s-Diffusers',
                    'kandinsky6-lite-native720-4c487e8b-v1'):
        if (payload.get('checkpoint_revision') != '4c487e8b4aeeb9059e5a77905aa2ddb59ec28f81'
                or not _same(payload.get('limits'), _VIDEO_LIMITS)
                or set(parameters) - set(_VIDEO_PARAMETERS)
                or any(not _same(value, _VIDEO_PARAMETERS[key]) for key, value in parameters.items())
                or len(inputs['prompt']) > 384 or not inputs['prompt'].isascii()
                or any(ord(c) < 32 or ord(c) == 127 for c in inputs['prompt'])):
            return None
        return VIDEO_PROFILE
    return None


@dataclass(frozen=True)
class Selection:
    profile_id: str
    enabled_profiles: tuple[str, ...]


def _unavailable():
    fail(503, 'native_temporal_unavailable',
         'The selected native dispatch policy is unavailable or changed. Retry shortly. No credits were reserved.')


def admission(payload):
    """Snapshot dispatch for a new admission; accepted outboxes need no flag."""
    profile = profile_for(payload)
    if profile is None:
        return None
    enabled = os.getenv(ENABLED_ENV, '0')
    if enabled == '0':
        return None
    if enabled != '1':
        _unavailable()
    raw = os.getenv(PROFILES_ENV, '')
    if len(raw) > 1024:
        _unavailable()
    try:
        profiles = json.loads(raw)
    except (ValueError, TypeError):
        _unavailable()
    if (not isinstance(profiles, list)
            or any(not isinstance(item, str) or item not in PROFILE_QUEUES for item in profiles)
            or len(profiles) != len(set(profiles))):
        _unavailable()
    return Selection(profile, tuple(sorted(profiles))) if profile in profiles else None


def recheck(payload, previous, queue):
    """Revalidate immediately before job/reservation/outbox writes."""
    current = admission(payload)
    if current != previous or (current is not None and PROFILE_QUEUES[current.profile_id] != queue):
        _unavailable()
    return current


def workflow_id(job_id, selection):
    return None if selection is None else 'tulshe-' + job_id
