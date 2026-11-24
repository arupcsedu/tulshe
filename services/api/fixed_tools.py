"""Public authority for one bounded calculator workflow, never arbitrary tools."""
from copy import deepcopy
import os

from services.workers import fixed_tools as protocol
from services.workers import text_registry
from services.workers.text_adapter import RuntimeConfig, TextAdapterError
from . import config
from .fixed_json import PIN_FIELDS, _fixture


def selected(value):
    p = value.get('parameters', {})
    return (isinstance(p, dict) and 'tool_preset' in p) or 'tool_profile' in value or 'tool_profile_sha256' in value


def fixture_enabled():
    return config.PROFILE == 'cpu-dev' and os.getenv('TULSHE_CALCULATOR_FIXTURE_ENABLED') == '1'


def _selection(parameters):
    if (not isinstance(parameters, dict) or parameters.get('tool_preset') != protocol.PRESET_ID
            or 'output_preset' in parameters):
        raise protocol.FixedToolError('TOOL_PRESET_UNSUPPORTED')
    return protocol.PRESET_ID


def _configuration(value):
    if value.get('route') == 'native-sglang-text':
        from services.workers.sglang_text import assert_current
        cfg = assert_current(value)
    else:
        if (value.get('route') != 'native-vllm-text' or value.get('environment_profile') != 'gpu-staging'
                or os.getenv('TULSHE_TEXT_ENABLED') != '1'):
            raise protocol.FixedToolError('TOOL_PROFILE_UNAVAILABLE')
        cfg = text_registry.configuration('interactive')
        for accepted, private in PIN_FIELDS.items():
            if not value.get(accepted) or value[accepted] != cfg.get(private):
                raise protocol.FixedToolError('TOOL_PROFILE_MISMATCH')
    return RuntimeConfig(**{key: part for key, part in cfg.items() if key in RuntimeConfig.__dataclass_fields__})


def resolve(value):
    if _fixture(value):
        if not fixture_enabled():raise protocol.FixedToolError('TOOL_PROFILE_UNAVAILABLE')
        return protocol.fixture_tool_profile()
    if os.getenv('TULSHE_CALCULATOR_ENABLED')!='1':raise protocol.FixedToolError('TOOL_PROFILE_UNAVAILABLE')
    return protocol.native_tool_profile(_configuration(value))


def decorate(capability):
    value = deepcopy(capability)
    value.pop('tool_presets', None)
    value.setdefault('parameters', {}).pop('tool_preset', None)
    if value.get('mode') != 'text' or value.get('available') is not True:return value
    try:profile = resolve(value)
    except (ValueError, OSError, TypeError, KeyError):return value
    value['tool_presets'] = [protocol.tool_descriptor(profile)]
    value['parameters']['tool_preset'] = {'type': 'string', 'enum': [protocol.PRESET_ID], 'title': 'Calculator'}
    return value


def assert_current(value):
    _selection(value.get('parameters', {}))
    profile, accepted_hash = value.get('tool_profile'), value.get('tool_profile_sha256')
    if (not isinstance(profile, dict) or profile.get('preset_id') != protocol.PRESET_ID
            or profile.get('tool_schema_sha256') != protocol.TOOL_SCHEMA_SHA256
            or profile.get('final_schema_sha256') != protocol.FINAL_SCHEMA_SHA256
            or profile.get('budget_policy_sha256') != protocol.BUDGET_POLICY_SHA256
            or not isinstance(accepted_hash, str) or protocol.digest(profile) != accepted_hash):
        raise protocol.FixedToolError('TOOL_PROFILE_MISMATCH')
    current = resolve(value)
    if protocol.digest(current) != accepted_hash:
        raise protocol.FixedToolError('TOOL_PROFILE_MISMATCH')
    return current


def limits(value, parameters=None):
    p = value.get('parameters', {}) if parameters is None else parameters
    _selection(p)
    caps = value.get('limits', {})
    inp, out = caps.get('max_input_tokens'), caps.get('max_output_tokens')
    requested = p.get('max_output_tokens', protocol.BUDGET_POLICY['default_output_tokens'])
    if (type(inp) is not int or inp < protocol.BUDGET_POLICY['max_input_tokens']
            or type(out) is not int or type(requested) is not int
            or not protocol.BUDGET_POLICY['min_output_tokens'] <= requested <= min(out, protocol.BUDGET_POLICY['max_output_tokens'])):
        raise protocol.FixedToolError('TOKEN_LIMIT')
    return {'input_tokens': protocol.BUDGET_POLICY['max_input_tokens'], 'output_tokens': requested}


def preflight(value, prompt, parameters, *, workspace_id):
    _selection(parameters)
    profile = assert_current({**value, 'parameters': parameters})
    admitted = limits(value, parameters)
    protocol.parameters(parameters, limits=admitted)
    if profile['synthetic']:
        # Explicit fixture envelope counts, never native model usage.
        count = fixture_input_count(prompt, parameters=parameters, profile=profile)
        if count > protocol.BUDGET_POLICY['initial_input_tokens']:raise protocol.FixedToolError('TOKEN_LIMIT')
        return {'input_tokens': count, 'tool_profile': deepcopy(profile), 'scope': 'synthetic UTF-8 fixture envelope'}
    from services.workers.text_client import preflight_calculator
    sg = value.get('route') == 'native-sglang-text'
    return preflight_calculator(prompt, parameters, workspace_id=workspace_id, tool_profile=profile, tool_profile_sha256=value['tool_profile_sha256'],
        limits=admitted, runtime_profile='research' if sg else 'interactive',
        **({'text_profile_sha256': value['text_profile_sha256']} if sg else {}))


def bind(capability, prompt, parameters, *, workspace_id):
    _selection(parameters)
    if set(parameters) - (set(capability.get('parameters', {})) | {'tool_preset'}):
        raise protocol.FixedToolError('TOOL_PRESET_UNSUPPORTED')
    value = deepcopy(capability)
    value['tool_profile'] = resolve(value)
    value['tool_profile_sha256'] = protocol.digest(value['tool_profile'])
    preflight(value, prompt, parameters, workspace_id=workspace_id)
    assert_current({**value, 'parameters': parameters})
    value.update(cancel_terms=protocol.CANCEL_TERMS, partial_terms=protocol.PARTIAL_TERMS)
    return value


def fixture_body(stage, messages, phase_limits, *, profile, parameters):
    """Full synthetic request bytes, including tools/schema and template options."""
    return {'model': profile['model_id'], 'messages': messages, 'stream': True,
            'stream_options': {'include_usage': True}, 'max_tokens': phase_limits['output_tokens'],
            'temperature': parameters.get('temperature', 0.7), 'top_p': parameters.get('top_p', 0.8),
            'chat_template_kwargs': {'enable_thinking': False}, **protocol.parser_parameters(stage)}


def fixture_count(stage, messages, phase_limits, *, profile, parameters):
    import json
    return len(json.dumps(fixture_body(stage, messages, phase_limits, profile=profile, parameters=parameters),
                          ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode())


def fixture_input_count(prompt, *, parameters, profile):
    return fixture_count(protocol.CALL_STAGE, protocol.messages(protocol.CALL_STAGE, prompt),
        {'input_tokens': 3500, 'output_tokens': 256}, profile=profile, parameters=parameters)


def validate_publication(accepted, result):
    profile = assert_current(accepted)
    if (not isinstance(result, dict) or set(result) - {'text', 'tool_result', 'usage', 'provenance',
            'finish_reason', 'time_to_first_token_seconds', 'completion_seconds'}
            or not isinstance(result.get('text'), str) or not result['text'].strip() or len(result['text']) > 4096):
        raise protocol.FixedToolError('TOOL_RESULT_INVALID')
    result['text'].encode()
    protocol.validate_tool_result(result.get('tool_result'), profile)
    return result['tool_result']


TOOL_ERRORS = (protocol.FixedToolError, TextAdapterError, OSError, ValueError, TypeError, KeyError, AttributeError)


def fixture_dispatch(stage, messages, phase_limits, *, job):
    """Injected phase outputs only; shared engine orchestrator owns the workflow.

    These are engineering fixture-envelope counters, not native tokenizer/model
    usage. Their synthetic profile and public descriptor make that distinction.
    """
    import json
    profile = job['payload']['tool_profile']
    if stage == protocol.CALL_STAGE:
        value = {'tool_result': protocol.tool_result({'operation': 'add', 'left': 7, 'right': 5}, profile)}
        output = 64
    else:
        receipt = protocol.tool_result(json.loads(messages[2]['tool_calls'][0]['function']['arguments']), profile)
        value = {'answer': 'Synthetic calculator result: ' + receipt['result']['numerator'] +
                 ('/' + receipt['result']['denominator'] if receipt['result']['denominator'] != '1' else ''),
                 'tool_result_sha256': protocol.digest(receipt)}
        output = len(value['answer'].encode())
    count = fixture_count(stage, messages, phase_limits, profile=profile, parameters=job['payload']['parameters'])
    return {'value': value, 'usage': {'input_tokens': count, 'output_tokens': output,
                                     'cached_tokens': 0, 'authoritative': True}}


def generate(job, *, cancelled):
    from .calculator_checkpoints import open_session
    q = job['payload']; profile = assert_current(q); admitted = limits(q)
    deadline, intent, result = open_session(job)
    if profile['synthetic']:
        import json
        def prepare(stage, messages, phase_limits):
            # Shared exact fixture envelope, checked before stage intent.
            count = fixture_count(stage, messages, phase_limits, profile=profile, parameters=q['parameters'])
            if count > phase_limits['input_tokens']:raise protocol.FixedToolError('TOKEN_LIMIT')
            request_hash = protocol.digest({'stage': stage, 'messages': messages, 'limits': phase_limits,
                'profile': profile, 'job_id': job['id'], 'deadline_at': deadline.isoformat()})
            return request_hash, lambda: fixture_dispatch(stage, messages, phase_limits, job=job)
        return protocol.orchestrate_calculator(q['input']['prompt'], q['parameters'], tool_profile=profile,
            limits=admitted, deadline_at=deadline, model_intent=intent, model_result=result,
            prepare=prepare, cancelled=cancelled)
    from services.workers.text_client import generate_calculator
    sg = q['route'] == 'native-sglang-text'
    return generate_calculator(q['input']['prompt'], q['parameters'], job_id=job['id'],
        workspace_id=job['workspace_id'], tool_profile=profile, tool_profile_sha256=q['tool_profile_sha256'],
        limits=admitted, deadline_at=deadline, model_intent=intent, model_result=result, cancelled=cancelled,
        runtime_profile='research' if sg else 'interactive',
        **{key: q[key] for key in ('model_id', 'release_id', 'checkpoint_digest', 'runtime_image_digest',
           'tokenizer_digest', 'template_digest', 'upstream_revision') if key in q},
        **({'text_profile_sha256': q['text_profile_sha256']} if sg else {}))
