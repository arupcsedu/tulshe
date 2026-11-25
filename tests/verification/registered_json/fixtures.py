"""Literal independent formats. No owner registry supplies expected values."""
from copy import deepcopy
import hashlib
import json


TEXT = 'Independent JSON · বাংলা e\u0301 🙂 <script>globalThis.__registeredJSONXss=1</script>'
ENTRIES = [
    {
        'label': 'Action items',
        'instruction': 'Extract the requested action items into the bounded document.',
        'schema': {
            'type': 'object',
            'properties': {
                'title': {'type': 'string', 'minLength': 1, 'maxLength': 160},
                'items': {'type': 'array', 'minItems': 1, 'maxItems': 4, 'items': {
                    'type': 'object',
                    'properties': {
                        'owner': {'type': 'string', 'minLength': 1, 'maxLength': 80},
                        'status': {'type': 'string', 'enum': ['open', 'done']},
                        'steps': {'type': 'array', 'minItems': 1, 'maxItems': 3,
                                  'items': {'type': 'string', 'minLength': 1, 'maxLength': 256}},
                    },
                    'required': ['owner', 'status', 'steps'], 'additionalProperties': False,
                }},
            },
            'required': ['title', 'items'], 'additionalProperties': False,
        },
        'fixture_value': {'title': 'Action items · বাংলা', 'items': [
            {'owner': 'Reviewer', 'status': 'open', 'steps': [TEXT, 'Check the captured source.']},
        ]},
    },
    {
        'label': 'Extraction and classification',
        'instruction': 'Classify the supplied text and extract its bounded people list.',
        'schema': {
            'type': 'object',
            'properties': {
                'category': {'type': 'string', 'enum': ['planning', 'support', 'other']},
                'priority': {'type': 'integer', 'minimum': 0, 'maximum': 5},
                'needs_review': {'type': 'boolean'},
                'people': {'type': 'array', 'minItems': 0, 'maxItems': 4,
                           'items': {'type': 'string', 'minLength': 1, 'maxLength': 160}},
            },
            'required': ['category', 'priority', 'needs_review', 'people'],
            'additionalProperties': False,
        },
        'fixture_value': {'category': 'planning', 'priority': 3,
                          'needs_review': True, 'people': [TEXT]},
    },
]


def packed(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'),
                      ensure_ascii=False, allow_nan=False)


def digest(value):
    return hashlib.sha256(packed(value).encode('utf-8')).hexdigest()


def definition(entry):
    return {'version': 1, **deepcopy(entry)}


def identities():
    result = {}
    for entry in ENTRIES:
        fingerprint = digest(definition(entry))
        ident = 'registered-json-' + fingerprint
        result[ident] = {'preset_id': ident, 'format_sha256': fingerprint,
                         'schema_sha256': digest(entry['schema']),
                         'schema_json': packed(entry['schema']), **deepcopy(entry)}
    return result


def registry_document():
    return {'version': 1, 'formats': deepcopy(ENTRIES)}


def instruction(ident):
    row = identities()[ident]
    return row['instruction'] + ' Return only one JSON object matching this exact public schema, without markdown or extra text: ' + json.dumps(row['schema'], sort_keys=True, separators=(',', ':'))


def policy(ident):
    row = identities()[ident]
    return {'version': 1, 'protocol': 'fixed-json-request-v1',
            'system_instruction': instruction(ident), 'schema_sha256': row['schema_sha256'],
            'template': 'exact-chat-template-with-generation-prompt',
            'response_format': 'grammar-metadata-only', 'reasoning': 'disabled'}


def messages(ident, prompt):
    return [{'role': 'system', 'content': instruction(ident)},
            {'role': 'user', 'content': prompt}]


def response_format(ident):
    row = identities()[ident]
    return {'type': 'json_schema', 'json_schema': {
        'name': 'schema_' + row['schema_sha256'][:16],
        'schema': deepcopy(row['schema']), 'strict': True}}


def runtime_settings(cfg):
    return {key: deepcopy(cfg[key]) for key in (
        'max_input_tokens', 'max_output_tokens', 'context_window',
        'reserved_context_tokens', 'concurrency', 'parser_settings', 'chat_template_kwargs')}


def configuration(engine='vllm', *, port=18461):
    """Synthetic private transport authority; never written to a live runtime."""
    # These literal v1 pins were independently verified before this feature.
    # They are deliberately inherited from independent legacy QA, not owner tests.
    from tests.verification.outline_json.fixtures import configuration as legacy
    from tests.verification.outline_json.fixtures import PIN_NAMES
    cfg = legacy(engine)
    cfg.update(base_url=f'http://127.0.0.1:{port}',
               tokenizer_base_url=f'http://127.0.0.1:{port}')
    parser = cfg['parser_profile']
    parser['json_schema_digests'].extend(row['schema_sha256'] for row in identities().values())
    for ident, row in identities().items():
        cfg['fixed_json_profiles'][ident] = {
            'version': 1, 'enabled': True, 'qualified': True, 'preset_id': ident,
            'pins': {key: cfg[key] for key in PIN_NAMES},
            'parser_profile_sha256': digest(parser),
            'runtime_settings_sha256': digest(runtime_settings(cfg)),
            'tokenizer_protocol': 'fixed-json-request-v1',
            'tokenizer_policy_sha256': digest(policy(ident)),
            'grammar_only_response_format': True, 'evidence_sha256': 'e' * 64,
        }
    # Changing parser identity also requires exact old preset attestations.
    cfg['fixed_json_profile']['parser_profile_sha256'] = digest(parser)
    cfg['fixed_json_profiles']['outline-json-v1']['parser_profile_sha256'] = digest(parser)
    if engine == 'sglang':
        keys = ('base_url', 'tokenizer_base_url', 'max_input_tokens', 'max_output_tokens',
                'context_window', 'reserved_context_tokens', 'concurrency', 'cache_mode',
                'cache_tiers', 'workspace_namespace', 'deployment_cell_id',
                'chat_template_kwargs', 'parser_settings', 'health_path', 'idle_timeout_seconds')
        cfg['public_text_profile']['runtime_settings_sha256'] = digest({key: cfg[key] for key in keys})
    return cfg


def native_profile(cfg, ident):
    from tests.verification.outline_json.fixtures import PIN_NAMES
    row = identities()[ident]
    return {'version': 2, 'synthetic': False, 'preset_id': ident,
            'schema_sha256': row['schema_sha256'], 'format_sha256': row['format_sha256'],
            'schema_json': row['schema_json'], 'parser_id': 'openai-chat-delta-json-v1',
            'parser_profile_id': cfg['parser_profile']['profile_id'],
            'parser_profile_sha256': digest(cfg['parser_profile']),
            'runtime_settings_sha256': digest(runtime_settings(cfg)),
            'tokenizer_protocol': 'fixed-json-request-v1',
            'tokenizer_policy_sha256': digest(policy(ident)),
            'tokenizer_evidence_sha256': 'e' * 64, **{key: cfg[key] for key in PIN_NAMES}}


def token_ids(body, override=None):
    # These are bounded synthetic transport units, not claimed model tokens.
    count = override if override is not None else 5 + len(packed(body).encode())
    return list(range(count))


def preset_for(body):
    fingerprint = digest(body['response_format']['json_schema']['schema'])
    return next(ident for ident, row in identities().items()
                if fingerprint == row['schema_sha256'])


def frames(body, *, mode='valid', text=None, override=None):
    ident = preset_for(body)
    value = deepcopy(identities()[ident]['fixture_value'])
    if mode == 'invalid':
        value['unauthorized_tool'] = {'name': 'forbidden'}
    text = text if text is not None else packed(value)
    split = max(1, len(text) // 2)
    count = len(token_ids(body, override))
    rows = [
        {'choices': [{'delta': {'content': text[:split]}, 'finish_reason': None}]},
        {'choices': [{'delta': {'content': text[split:]}, 'finish_reason': None}]},
        {'choices': [{'delta': {}, 'finish_reason': 'length' if mode == 'truncated' else 'stop'}]},
        {'choices': [], 'usage': {'prompt_tokens': count, 'completion_tokens': 20,
                                 'total_tokens': count + 20}},
    ]
    return [('data: ' + json.dumps(row, ensure_ascii=False) + '\n\n').encode()
            for row in rows] + [b'data: [DONE]\n\n']
