"""Physical GPU placement policy; importing this module never opens a device.

The normal deployment is restricted to two A100s. Logical admission pools remain
separate accounting/fairness policies; they are not independent physical GPUs.
An explicit legacy profile exists for historical four-device verification only.
"""
from collections.abc import Mapping
import os
import re

DEFAULT_PROFILE = 'two-a100'
LEGACY_PROFILE = 'legacy-four-a100'
PROFILES = {DEFAULT_PROFILE: (0, 4), LEGACY_PROFILE: (0, 1, 2, 4)}
TEXT_ROUTES = frozenset({'native-vllm-text', 'native-dedicated-text'})
MEDIA_ROUTES = frozenset({'native-maya-tts','native-qwen3-tts', 'native-acestep-music',
                          'native-acestep-music-120', 'native-kandinsky6-video',
                          'native-kandinsky-video-720', 'native-kandinsky-video-hd', 'native-moss-effects'})


class GPUProfileError(ValueError):
    """A route/device cannot be served under the selected physical policy."""


def profile_name(profile=None):
    value = os.getenv('TULSHE_GPU_PROFILE', DEFAULT_PROFILE) if profile is None else profile
    if not isinstance(value, str) or value not in PROFILES:
        raise GPUProfileError('Unsupported physical GPU deployment profile.')
    return value


def allowed_devices(profile=None):
    return PROFILES[profile_name(profile)]


def require_device(device, profile=None):
    if type(device) is not int or device not in allowed_devices(profile):
        raise GPUProfileError('The physical GPU is outside this deployment allowlist.')
    return device


def physical_device(payload, profile=None):
    """Return the physical index for an immutable accepted job, or None for CPU.

    The route is authoritative. A previously accepted conditioned job can retain
    its logical gpu-image pool while moving to the media device in the two-GPU
    deployment. Unrecognized GPU envelopes are never treated as CPU work.
    """
    if not isinstance(payload, Mapping):
        raise GPUProfileError('An immutable job envelope is required.')
    route = payload.get('route')
    if route in TEXT_ROUTES:
        device = 0
    elif route=='native-sglang-text-64k-bf16':
        device=0
    elif route in {'wikipedia-qwen38-research', 'approved-web-qwen38-research', 'original-corpus-qwen38-reasoning', 'native-sglang-text'}:
        device = 0 if profile_name(profile) == DEFAULT_PROFILE else 2
    elif route == 'native-diffusers-pair-image':
        device = 0
    elif route == 'native-diffusers-image':
        device = 0 if profile_name(profile) == DEFAULT_PROFILE else 1
    elif route == 'native-private-adapter':
        pool=payload.get('resource_pool_id')
        if pool not in {'gpu-text','gpu-image','gpu-media'}:
            raise GPUProfileError('The private native profile requires an exact admitted device pool.')
        device=4 if pool=='gpu-media' else 0
    elif route=='native-story-video':
        if profile_name(profile)!=DEFAULT_PROFILE:
            raise GPUProfileError('Prompt video requires the two-A100 deployment.')
        pool=payload.get('resource_pool_id');context=payload.get('model_lab_production_context')
        if pool=='gpu-image' and payload.get('internal_purpose')=='model_lab_production':
            # This server-only context is verified against the approved pair,
            # active parent lease and native action by API admission/worker.
            # Public request bodies cannot establish internal_purpose/context.
            fields={'experiment_id','config_sha256','campaign_id','head_epoch','pair_digest','variant',
                    'native_action_id','native_attempt_id','parent_lease_token','parent_worker_id','physical_device'}
            if (not isinstance(context,Mapping)or set(context)!=fields
                    or type(context['physical_device'])is not int or context['physical_device']!=0
                    or type(context['head_epoch'])is not int or context['head_epoch']<1
                    or context['variant']not in{'baseline','candidate'}
                    or any(not isinstance(context[key],str)or not re.fullmatch(r'[0-9a-f]{64}',context[key])
                           for key in('config_sha256','pair_digest'))
                    or any(not isinstance(context[key],str)or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.:-]{0,159}',context[key])
                           for key in('experiment_id','campaign_id','native_action_id','native_attempt_id','parent_lease_token','parent_worker_id'))):
                raise GPUProfileError('Private GPU0 video requires its complete trusted parent context.')
            device=0
        elif pool=='gpu-media':
            if isinstance(context,Mapping)and context.get('physical_device',4)!=4:
                raise GPUProfileError('The private video context differs from its admitted pool.')
            device=4
        else:
            raise GPUProfileError('Public prompt video requires the physical4 media pool.')
    elif route in MEDIA_ROUTES:
        device = 4
    elif route == 'native-conditioned-video':
        device = 4 if profile_name(profile) == DEFAULT_PROFILE else (
            1 if payload.get('resource_pool_id') == 'gpu-image' else 4)
    elif (payload.get('environment_profile') in {'gpu-staging', 'research-staging', 'research-original-staging', 'gpu-dedicated-cache'}
          or isinstance(route, str) and route.startswith('native-') and route != 'native-codec-fixture'):
        raise GPUProfileError('No physical GPU placement is defined for this route.')
    else:
        return None
    return require_device(device, profile)
