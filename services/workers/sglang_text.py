"""Explicit public BF16 SGLang text profile; never self-qualifies a runtime.

The model constants mirror research.model.MODEL_PIN. Keeping this boundary free
of research imports lets text discovery work without retrieval/search services.
"""
from copy import deepcopy
from dataclasses import asdict
import hashlib
import json
import os
import re

import httpx

from . import text_registry
from .text_adapter import RuntimeConfig, TextAdapterError

ROUTE = 'native-sglang-text'
CAPABILITY_ID = 'text-qwen38-27b'
RUNTIME_PROFILE = 'research'
ENABLE_FLAG = 'TULSHE_SGLANG_TEXT_ENABLED'
LIMITS = {'max_input_tokens': 8000, 'max_output_tokens': 2000}
MODEL_PIN = {
    'model_id': 'Qwen/Qwen3.8-27B',
    'release_id': 'qwen38-27b-37561816-sglang-0519',
    'checkpoint_digest': '08178da8ece36df9cdc65e6de0535788cf6b205ed1a61020bde3b2910c607566',
    'upstream_revision': '37561816e66b5b9153b1b64c10968c18c1e6f4a0',
    'tokenizer_digest': '0997f410c57a1f4e53b09e4be8f4a172d90edd9564368fb0847030937229b9f3',
    'template_digest': 'af16f654968d47d09a6c604e00370b12dbc21f76456f59c9e98b82e84d9f6375',
    'runtime_image_digest': 'sha256:2e2a89d9ceaba3acea105e3d095fefa4eb175e780351dfb64f541b4e15a9840d',
}
PINS = {'engine': 'sglang', **{key: value for key, value in MODEL_PIN.items()
                            if key != 'runtime_image_digest'},
        'image_digest': MODEL_PIN['runtime_image_digest']}
TOKENIZER_POLICY = {
    'version': 1, 'protocol': 'plain-text-request-v1',
    'messages': 'one-authorized-user-message', 'add_generation_prompt': True,
    'add_special_tokens': False, 'chat_template_kwargs': {'enable_thinking': False},
}


def digest(value):
    try:
        raw = json.dumps(value, sort_keys=True, separators=(',', ':'),
                         ensure_ascii=False, allow_nan=False).encode()
        return hashlib.sha256(raw).hexdigest()
    except (ValueError, TypeError, RecursionError, UnicodeError):
        raise TextAdapterError('TEXT_PROFILE_UNAVAILABLE', 'The public text profile is invalid.') from None


TOKENIZER_POLICY_SHA256 = digest(TOKENIZER_POLICY)
_RECORD_FIELDS = {'version', 'enabled', 'qualified', 'route', 'capability_id',
                  'precision', 'pins', 'runtime_settings_sha256', 'limits',
                  'tokenizer_policy_sha256', 'tokenizer_evidence_sha256', 'evidence_sha256'}
_SETTING_FIELDS = ('base_url', 'tokenizer_base_url', 'max_input_tokens',
                   'max_output_tokens', 'context_window', 'reserved_context_tokens',
                   'concurrency', 'cache_mode', 'cache_tiers', 'workspace_namespace',
                   'deployment_cell_id', 'chat_template_kwargs', 'parser_settings',
                   'health_path', 'idle_timeout_seconds')


def _require(condition, code='TEXT_PROFILE_UNAVAILABLE'):
    if not condition:
        raise TextAdapterError(code, 'The exact public SGLang text profile is unavailable or changed.')


def runtime_settings(configuration):
    """Normalize the same defaults used by dispatch, without exposing endpoints."""
    runtime = configuration if isinstance(configuration, RuntimeConfig) else RuntimeConfig(
        **{key: value for key, value in configuration.items()
           if key in RuntimeConfig.__dataclass_fields__})
    value = asdict(runtime)
    for key in ('max_input_tokens', 'max_output_tokens', 'context_window', 'concurrency'):
        _require(type(value[key]) is int and value[key] > 0)
    _require(type(value['reserved_context_tokens']) is int
             and 0 <= value['reserved_context_tokens'] < value['context_window'])
    _require(type(value['idle_timeout_seconds']) in {int, float}
             and 0 < value['idle_timeout_seconds'] <= 180)
    _require(isinstance(value['parser_settings'], dict))
    return {key: deepcopy(value[key]) for key in _SETTING_FIELDS}


def _validated(configuration):
    _require(isinstance(configuration, dict) and configuration)
    cfg = deepcopy(configuration)
    _require(digest({key: cfg.get(key) for key in PINS}) == digest(PINS))
    cfg['base_url'] = text_registry.private_origin(cfg.get('base_url'))
    if cfg.get('tokenizer_base_url'):
        cfg['tokenizer_base_url'] = text_registry.private_origin(cfg['tokenizer_base_url'])
    settings = runtime_settings(cfg)
    _require(settings['max_input_tokens'] >= LIMITS['max_input_tokens']
             and settings['max_output_tokens'] >= LIMITS['max_output_tokens']
             and settings['context_window'] >= sum(LIMITS.values()) + settings['reserved_context_tokens'])
    _require(settings['chat_template_kwargs'] == {'enable_thinking': False}
             and settings['chat_template_kwargs'].get('enable_thinking') is False)
    _require(settings['cache_mode'] == 'disabled' and settings['workspace_namespace'] is None
             and settings['deployment_cell_id'] is None and settings['health_path'] == '/health')
    record = cfg.get('public_text_profile')
    _require(isinstance(record, dict) and set(record) == _RECORD_FIELDS)
    _require(type(record['version']) is int and record['version'] == 1
             and record['enabled'] is True and record['qualified'] is True
             and record['route'] == ROUTE and record['capability_id'] == CAPABILITY_ID
             and record['precision'] == 'bfloat16')
    _require(digest(record['pins']) == digest(PINS) and digest(record['limits']) == digest(LIMITS))
    _require(record['runtime_settings_sha256'] == digest(settings)
             and record['tokenizer_policy_sha256'] == TOKENIZER_POLICY_SHA256)
    for field in ('runtime_settings_sha256', 'tokenizer_policy_sha256',
                  'tokenizer_evidence_sha256', 'evidence_sha256'):
        _require(isinstance(record[field], str) and re.fullmatch('[a-f0-9]{64}', record[field]))
    cfg['text_profile_sha256'] = digest(record)
    return cfg


def configuration(expected_profile_sha256=None):
    """Read current operator authority; performs no health/model/network call."""
    try:
        _require(os.getenv(ENABLE_FLAG) == '1')
        cfg = _validated(text_registry.configuration(RUNTIME_PROFILE))
        if expected_profile_sha256 is not None:
            _require(isinstance(expected_profile_sha256, str)
                     and re.fullmatch('[a-f0-9]{64}', expected_profile_sha256)
                     and expected_profile_sha256 == cfg['text_profile_sha256'], 'TEXT_PROFILE_MISMATCH')
        return cfg
    except TextAdapterError:
        raise
    except (OSError, ValueError, TypeError, KeyError, AttributeError, RecursionError):
        raise TextAdapterError('TEXT_PROFILE_UNAVAILABLE', 'The public text profile is unavailable.') from None


def assert_current(value):
    """Revalidate the exact accepted public identity without relying on health."""
    _require(isinstance(value, dict), 'TEXT_PROFILE_MISMATCH')
    _require(value.get('route') == ROUTE
             and value.get('capability_id', value.get('id')) == CAPABILITY_ID,
             'TEXT_PROFILE_MISMATCH')
    cfg = configuration(expected_profile_sha256=value.get('text_profile_sha256'))
    _require(isinstance(value.get('text_profile_sha256'), str)
             and value['text_profile_sha256'] == cfg['text_profile_sha256'], 'TEXT_PROFILE_MISMATCH')
    _require(digest(value.get('limits')) == digest(LIMITS), 'TEXT_PROFILE_MISMATCH')
    _require(all(value.get(key) == expected for key, expected in MODEL_PIN.items()), 'TEXT_PROFILE_MISMATCH')
    return cfg


def _discovery_response(client, path, headers):
    data = bytearray()
    with client.stream('GET', path, headers=headers) as response:
        for block in response.iter_bytes(65536):
            data.extend(block)
            _require(len(data) <= 1048576)
        _require(response.status_code == 200)
    return bytes(data)


def capability(retention_days):
    """Discovery checks only the qualified SG service, not research/retrieval."""
    ready = False
    cfg = {}
    try:
        cfg = configuration()
        secret = text_registry.token(RUNTIME_PROFILE)
        _require(isinstance(secret, str) and 32 <= len(secret) <= 4096)
        headers = {'Authorization': 'Bearer ' + secret}
        with httpx.Client(base_url=cfg['base_url'],
                          timeout=httpx.Timeout(.35, read=3.0), trust_env=False,
                          follow_redirects=False) as client:
            _discovery_response(client, '/health', headers)
            data = json.loads(_discovery_response(client, '/v1/models', headers))
        _require(isinstance(data, dict) and isinstance(data.get('data'), list)
                 and 1 <= len(data['data']) <= 128
                 and all(isinstance(row, dict) and isinstance(row.get('id'), str)
                         and 1 <= len(row['id']) <= 512 for row in data['data'])
                 and any(row['id'] == MODEL_PIN['model_id'] for row in data['data']))
        configuration(expected_profile_sha256=cfg['text_profile_sha256'])
        ready = True
    except (TextAdapterError, httpx.HTTPError, OSError, ValueError, TypeError, AttributeError):
        cfg = {}
    return {
        'id': CAPABILITY_ID, 'name': 'Qwen3.8 27B · local SGLang',
        'label': 'Qwen3.8 27B · local SGLang', 'mode': 'text', 'route': ROUTE,
        **MODEL_PIN, **({'text_profile_sha256': cfg['text_profile_sha256']} if cfg else {}),
        'price_credits': 20, 'readiness': 'dev_ready' if ready else 'blocked',
        'available': ready, 'qualified': False, 'auto_eligible': False,
        'unavailable_code': None if ready else 'route_unavailable',
        'unavailable_reason': None if ready else 'The explicitly qualified SGLang text profile is unavailable.',
        'environment_profile': 'gpu-staging', 'languages': ['en'], 'inputs': ['text'],
        'outputs': ['text'], 'supports_reference_images': False, 'external': False,
        'paid_only': False, 'retention_days': retention_days, 'provider': None,
        'provider_details': {}, 'limits': deepcopy(LIMITS),
        'parameters': {'max_output_tokens': {'type': 'integer', 'minimum': 1,
                        'maximum': 2000, 'default': 512, 'title': 'Maximum output tokens'}},
    }


def profile_for_route(route):
    """Exact public profiles; never infer precision/context from a similar ID."""
    if route==ROUTE:
        from . import sglang_text
        return sglang_text
    if route=='native-sglang-text-64k-bf16':
        from . import sglang64k_text
        return sglang64k_text
    return None
