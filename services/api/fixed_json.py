"""Public binding for registered JSON presets; native qualification stays explicit."""
from copy import deepcopy
import json
import os

from services.workers import fixed_json as protocol
from services.workers import text_registry, json_presets
from services.workers.text_adapter import RuntimeConfig, TextAdapterError
from . import config

NATIVE_ROUTE = 'native-vllm-text'
FIXTURE_IDENTITY = ('text-standard', 'fixture-vllm', 'fixture-text-v1', 'cpu-dev')
PIN_FIELDS = {'model_id': 'model_id', 'release_id': 'release_id',
              'checkpoint_digest': 'checkpoint_digest', 'runtime_image_digest': 'image_digest',
              'tokenizer_digest': 'tokenizer_digest', 'template_digest': 'template_digest',
              'upstream_revision': 'upstream_revision'}


def selected(value):
    parameters = value.get('parameters', {})
    return (isinstance(parameters, dict) and 'output_preset' in parameters) or 'output_profile' in value


def fixture_enabled():
    return config.PROFILE == 'cpu-dev' and os.getenv('TULSHE_FIXED_JSON_FIXTURE_ENABLED') == '1'


def _fixture(value):
    return (value.get('capability_id', value.get('id')), value.get('route'),
            value.get('release_id'), value.get('environment_profile')) == FIXTURE_IDENTITY and value.get('model_id') == 'text-standard'


def _native_configuration(value):
    if value.get('route') == 'native-sglang-text':
        from services.workers.sglang_text import assert_current
        cfg = assert_current(value)
        return RuntimeConfig(**{key: part for key, part in cfg.items() if key in RuntimeConfig.__dataclass_fields__})
    if (value.get('route') != NATIVE_ROUTE or value.get('environment_profile') != 'gpu-staging'
            or os.getenv('TULSHE_TEXT_ENABLED') != '1'):
        raise protocol.FixedJSONError('OUTPUT_PROFILE_UNAVAILABLE')
    cfg = text_registry.configuration('interactive')
    for accepted_key, config_key in PIN_FIELDS.items():
        if not value.get(accepted_key) or value[accepted_key] != cfg.get(config_key):
            raise protocol.FixedJSONError('OUTPUT_PROFILE_MISMATCH')
    return RuntimeConfig(**{key: part for key, part in cfg.items() if key in RuntimeConfig.__dataclass_fields__})


def _preset(parameters):
    if not isinstance(parameters, dict) or not isinstance(parameters.get('output_preset'), str):
        raise protocol.FixedJSONError('OUTPUT_PRESET_UNSUPPORTED')
    preset_id = parameters['output_preset']
    try:json_presets.get_preset(preset_id)
    except (ValueError, TypeError):raise protocol.FixedJSONError('OUTPUT_PRESET_UNSUPPORTED') from None
    return preset_id


def resolve(value, *, preset_id=protocol.PRESET_ID):
    # Default answer calls retain their original helper contract and identity.
    _preset({'output_preset': preset_id})
    if _fixture(value):
        if not fixture_enabled():raise protocol.FixedJSONError('OUTPUT_PROFILE_UNAVAILABLE')
        return protocol.fixture_output_profile() if preset_id == protocol.PRESET_ID else protocol.fixture_output_profile(preset_id=preset_id)
    configuration = _native_configuration(value)
    return protocol.native_output_profile(configuration) if preset_id == protocol.PRESET_ID else protocol.native_output_profile(configuration, preset_id=preset_id)


def decorate(capability):
    """Publish only the small preset descriptor, never private operator profiles."""
    # The registry's health snapshot may be cached; metadata must also pass a
    # fresh binding before the public catalog can advertise this selection.
    capability = deepcopy(capability)
    capability.pop('output_presets', None)
    capability.setdefault('parameters', {}).pop('output_preset', None)
    if 'outputs' in capability:
        capability['outputs'] = [kind for kind in capability['outputs'] if kind != 'json']
    if capability.get('mode') != 'text' or capability.get('available') is not True:
        return capability
    descriptors = []
    for preset_id in json_presets.preset_ids():
        try:
            profile = resolve(capability, preset_id=preset_id)
            descriptor = protocol.preset_descriptor(preset_id=preset_id, synthetic=profile['synthetic'])
        except (ValueError, OSError, TypeError, KeyError):
            continue
        descriptors.append(descriptor)
    if not descriptors:
        return capability
    capability['output_presets'] = descriptors
    capability['outputs'] = [*capability.get('outputs', []), 'json']
    capability.setdefault('parameters', {})['output_preset'] = {
        'type': 'string', 'enum': [item['preset_id'] for item in descriptors], 'title': 'Response format'}
    return capability


def assert_current(value):
    parameters = value.get('parameters', {})
    preset_id = _preset(parameters)
    accepted = value.get('output_profile')
    preset = json_presets.get_preset(preset_id)
    # Reject cross-preset/schema substitution before loading configuration or tokenizing.
    if (not isinstance(accepted, dict) or accepted.get('preset_id') != preset_id
            or accepted.get('schema_sha256') != preset['schema_sha256']):
        raise protocol.FixedJSONError('OUTPUT_PROFILE_MISMATCH')
    current = resolve(value, preset_id=preset_id)
    if protocol.digest(accepted) != protocol.digest(current):
        raise protocol.FixedJSONError('OUTPUT_PROFILE_MISMATCH')
    return current


def preflight(value, prompt, parameters, *, workspace_id):
    """Native full-request tokenization; fixture counts only a synthetic byte envelope."""
    preset_id = _preset(parameters)
    profile = assert_current({**value, 'parameters': parameters})
    accepted = value.get('limits', {})
    input_limit = accepted.get('max_input_tokens')
    output_limit = accepted.get('max_output_tokens')
    requested_output = parameters.get('max_output_tokens', output_limit)
    if (type(input_limit) is not int or input_limit < 1
            or type(output_limit) is not int or output_limit < 1
            or type(requested_output) is not int or not 1 <= requested_output <= output_limit):
        raise protocol.FixedJSONError('TOKEN_LIMIT')
    limits = {'input_tokens': input_limit, 'output_tokens': requested_output}
    if profile['synthetic']:
        if not fixture_enabled() or not _fixture(value):
            raise protocol.FixedJSONError('OUTPUT_PROFILE_UNAVAILABLE')
        # This explicit fixture has no native tokenizer or token-usage claim.
        size = len(json.dumps(protocol.messages(prompt, preset_id=preset_id), ensure_ascii=False,
                              separators=(',', ':')).encode())
        if size > input_limit:
            raise protocol.FixedJSONError('TOKEN_LIMIT')
        return {'input_tokens': size, 'output_profile': deepcopy(profile),
                'scope': 'synthetic UTF-8 fixture envelope; no native tokenization'}
    from services.workers.text_client import preflight_fixed_json
    sglang = value.get('route') == 'native-sglang-text'
    return preflight_fixed_json(prompt, parameters, workspace_id=workspace_id,
                                output_profile=profile, runtime_profile='research' if sglang else 'interactive',
                                limits=limits, **({'text_profile_sha256': value['text_profile_sha256']} if sglang else {}))


def bind(capability, prompt, parameters, *, workspace_id):
    """Resolve and freeze server authority before any credit reservation."""
    preset_id = _preset(parameters)
    if set(parameters) - (set(capability.get('parameters', {})) | {'output_preset'}):
        raise protocol.FixedJSONError('OUTPUT_PRESET_UNSUPPORTED')
    value = deepcopy(capability)
    value['output_profile'] = resolve(value, preset_id=preset_id)
    preflight(value, prompt, parameters, workspace_id=workspace_id)
    # Tokenization can block; withdrawal during it cannot mint a fresh quote.
    assert_current({**value, 'parameters': parameters})
    value['cancel_terms'] = protocol.CANCEL_TERMS
    value['partial_terms'] = protocol.PARTIAL_TERMS
    return value


def fixture_result(accepted):
    assert_current(accepted)
    if accepted['output_profile']['synthetic'] is not True:
        raise protocol.FixedJSONError('OUTPUT_PROFILE_MISMATCH')
    preset_id = accepted['output_profile']['preset_id']
    preset = json_presets.get_preset(preset_id)
    value = deepcopy(preset['fixture_value']) if 'format_sha256' in preset else {'answer': 'Synthetic fixed JSON fixture answer.'}
    if preset_id == 'outline-json-v1':
        value.update(title='Synthetic outline', bullets=['An original synthetic fixture point.'])
    text = protocol.canonical_text(value, preset_id=preset_id)
    if len(text.encode()) > accepted['parameters'].get('max_output_tokens', accepted['limits']['max_output_tokens']):
        raise protocol.FixedJSONError('STRUCTURED_INCOMPLETE')
    return {'text': text, 'structured_output': {
        'value': value, 'output_profile': deepcopy(accepted['output_profile'])}}


def validate_publication(accepted, result):
    profile = assert_current(accepted)
    if not isinstance(result, dict) or set(result) - {
        'text', 'structured_output', 'provenance', 'usage', 'finish_reason',
        'time_to_first_token_seconds', 'completion_seconds'}:
        raise protocol.FixedJSONError('STRUCTURED_INVALID')
    value = protocol.validate_result(result.get('structured_output'), profile)
    text = protocol.canonical_text(value, preset_id=profile['preset_id'])
    if result.get('text') != text:raise protocol.FixedJSONError('STRUCTURED_INVALID')
    return value


JSON_ERRORS = (protocol.FixedJSONError, TextAdapterError, OSError, ValueError, TypeError, KeyError, AttributeError)
