"""Independent declarative-format identity and fail-closed controls, no runtime."""
from copy import deepcopy
import json
import os

import pytest

from .fixtures import (ENTRIES, configuration, definition, digest, identities,
                       native_profile, packed, registry_document)


@pytest.fixture
def approved(tmp_path, monkeypatch):
    path = tmp_path / 'formats.json'
    path.write_text(packed(registry_document()))
    path.chmod(0o600)
    monkeypatch.setenv('TULSHE_JSON_FORMAT_REGISTRY_FILE', str(path))
    return path


def test_two_distinct_shapes_derive_exact_content_ids_without_answer_assumptions(approved):
    from services.workers import fixed_json, json_presets
    assert json_presets.PRESET_IDS == ('answer-json-v1', 'outline-json-v1')
    assert json_presets.preset_ids() == (*json_presets.PRESET_IDS, *identities())
    for ident, expected in identities().items():
        actual = json_presets.get_preset(ident)
        assert actual['preset_id'] == ident == 'registered-json-' + digest(definition(expected_entry(expected)))
        for key in ('label', 'schema', 'schema_sha256', 'format_sha256', 'schema_json', 'fixture_value'):
            assert actual[key] == expected[key]
        assert json.loads(actual['schema_json']) == expected['schema']
        assert 'answer' not in expected['fixture_value']
        assert fixed_json.validate_value(expected['fixture_value'], preset_id=ident) == expected['fixture_value']
        assert fixed_json.native_output_profile(configuration(), preset_id=ident) == native_profile(configuration(), ident)
        fixture = fixed_json.fixture_output_profile(preset_id=ident)
        assert fixture['version'] == 2 and fixture['synthetic'] is True
        assert fixture['format_sha256'] == expected['format_sha256']
        assert fixture['schema_json'] == expected['schema_json']


def expected_entry(value):
    return {key: deepcopy(value[key]) for key in ('label', 'instruction', 'schema', 'fixture_value')}


@pytest.mark.parametrize('field', ['label', 'instruction', 'schema', 'fixture_value'])
def test_every_definition_component_changes_format_identity(approved, field):
    from services.workers import json_presets
    entry = deepcopy(ENTRIES[0])
    old = json_presets.preset_ids()[2]
    if field in {'label', 'instruction'}:
        entry[field] += ' changed'
    elif field == 'schema':
        entry['schema']['properties']['title']['maxLength'] += 1
    else:
        entry['fixture_value']['title'] += ' changed'
    approved.write_text(packed({'version': 1, 'formats': [entry]}))
    new = 'registered-json-' + digest(definition(entry))
    assert json_presets.preset_ids() == (*json_presets.PRESET_IDS, new)
    assert new != old
    with pytest.raises(ValueError):
        json_presets.get_preset(old)


def test_key_order_and_detached_return_values_cannot_change_approved_identity(approved):
    from services.workers import json_presets
    before = json_presets.preset_ids()
    value = registry_document()
    approved.write_text(json.dumps(value, ensure_ascii=False, indent=3))
    assert json_presets.preset_ids() == before
    first = json_presets.get_preset(before[2])
    first['schema']['properties']['title']['maxLength'] = 999
    first['fixture_value']['title'] = 'mutated by caller'
    assert json_presets.get_preset(before[2])['schema'] == ENTRIES[0]['schema']
    assert json_presets.get_preset(before[2])['fixture_value'] == ENTRIES[0]['fixture_value']


@pytest.mark.parametrize('fault', [
    'duplicate-entry', 'duplicate-key', 'nonfinite', 'surrogate', 'invalid-utf8',
    'oversized', 'unknown-envelope', 'boolean-version', 'unknown-entry',
    'unbounded-array', 'additional-properties', 'external-ref', 'missing-required',
    'bad-fixture', 'too-many-formats', 'public-mode', 'symlink',
])
def test_invalid_registry_grants_no_custom_authority_and_preserves_legacy(approved, fault):
    from services.workers import json_presets
    value = registry_document()
    if fault == 'duplicate-entry': value['formats'].append(deepcopy(value['formats'][0]))
    elif fault == 'unknown-envelope': value['endpoint'] = 'https://example.test'
    elif fault == 'boolean-version': value['version'] = True
    elif fault == 'unknown-entry': value['formats'][0]['endpoint'] = 'https://example.test'
    elif fault == 'unbounded-array': del value['formats'][0]['schema']['properties']['items']['maxItems']
    elif fault == 'additional-properties': value['formats'][0]['schema']['additionalProperties'] = True
    elif fault == 'external-ref': value['formats'][0]['schema']['$ref'] = 'https://example.test/schema'
    elif fault == 'missing-required': value['formats'][0]['schema']['required'] = ['title']
    elif fault == 'bad-fixture': value['formats'][0]['fixture_value']['extra'] = True
    elif fault == 'too-many-formats': value['formats'] = [dict(deepcopy(ENTRIES[0]), label='Format ' + str(i)) for i in range(17)]
    approved.write_text(packed(value))
    if fault == 'duplicate-key': approved.write_text(packed(value).replace('"version":1', '"version":1,"version":1', 1))
    elif fault == 'nonfinite': approved.write_text('{"version":1,"formats":[NaN]}')
    elif fault == 'surrogate':
        value['formats'][0]['label'] = '\ud800'
        approved.write_text(json.dumps(value, ensure_ascii=True))
    elif fault == 'invalid-utf8': approved.write_bytes(b'\xff')
    elif fault == 'oversized': approved.write_bytes(b' ' * (1048576 + 1))
    elif fault == 'public-mode': approved.chmod(0o644)
    elif fault == 'symlink':
        target = approved.with_suffix('.target')
        approved.rename(target)
        approved.symlink_to(target)
    assert json_presets.preset_ids() == json_presets.PRESET_IDS
    assert json_presets.get_preset()['schema_sha256'] == '3d2d881ceee329e1ebde091027eb7aecd874f2446b5fc7e3bc822d21377d15cc'
    assert json_presets.get_preset('outline-json-v1')['schema_sha256'] == '52b229b960cf21b2a30f709e2ba437e3ccf83715980d6fd6b37319e548d9302a'


@pytest.mark.parametrize('fault', ['format', 'schema-json', 'policy', 'parser', 'unqualified', 'other-format'])
def test_custom_native_authority_cannot_borrow_another_identity(approved, fault):
    from services.workers import fixed_json
    cfg = configuration()
    first, second = identities()
    profile = native_profile(cfg, first)
    if fault == 'format': profile['format_sha256'] = '0' * 64
    elif fault == 'schema-json': profile['schema_json'] = identities()[second]['schema_json']
    elif fault == 'policy': cfg['fixed_json_profiles'][first]['tokenizer_policy_sha256'] = '0' * 64
    elif fault == 'parser': cfg['parser_profile']['json_schema_digests'].remove(identities()[first]['schema_sha256'])
    elif fault == 'unqualified': cfg['fixed_json_profiles'][first]['qualified'] = False
    else: cfg['fixed_json_profiles'][first] = deepcopy(cfg['fixed_json_profiles'][second])
    with pytest.raises(fixed_json.FixedJSONError):
        fixed_json.assert_output_profile(cfg, profile)


@pytest.mark.parametrize('change', ['integer-bool', 'integer-range', 'enum', 'extra', 'nested-extra', 'nested-missing', 'too-many', 'string-long'])
def test_strict_nested_and_classification_values_fail_whole_result(approved, change):
    from services.workers import fixed_json
    first, second = identities()
    ident = second if change in {'integer-bool', 'integer-range', 'enum', 'extra'} else first
    value = deepcopy(identities()[ident]['fixture_value'])
    if change == 'integer-bool': value['priority'] = True
    elif change == 'integer-range': value['priority'] = 6
    elif change == 'enum': value['category'] = 'unapproved'
    elif change == 'extra': value['endpoint'] = 'https://example.test'
    elif change == 'nested-extra': value['items'][0]['extra'] = True
    elif change == 'nested-missing': del value['items'][0]['owner']
    elif change == 'too-many': value['items'] *= 5
    else: value['items'][0]['steps'] = ['x' * 257]
    with pytest.raises(fixed_json.FixedJSONError):
        fixed_json.validate_value(value, preset_id=ident)


def test_withdrawal_does_not_enable_new_dispatch_or_break_retained_v2_validation(approved):
    from services.workers import fixed_json, json_presets
    ident = next(iter(identities()))
    profile = native_profile(configuration(), ident)
    approved.unlink()
    assert json_presets.preset_ids() == json_presets.PRESET_IDS
    with pytest.raises(fixed_json.FixedJSONError):
        fixed_json.assert_output_profile(configuration(), profile)
    # Historical schema validation is an explicit separate interface owned by F0;
    # API/browser acceptance verifies retained history without re-resolving authority.


@pytest.mark.parametrize('fault', ['unsafe-minimum', 'unsafe-maximum', 'missing-minimum',
                                  'missing-maximum', 'unsafe-float-maximum'])
def test_registered_integer_schemas_require_explicit_javascript_safe_bounds(approved, fault):
    from services.workers import json_presets
    value = registry_document()
    schema = value['formats'][1]['schema']['properties']['priority']
    if fault == 'unsafe-minimum': schema['minimum'] = -(2**53)
    elif fault == 'unsafe-maximum': schema['maximum'] = 2**53
    elif fault == 'missing-minimum': del schema['minimum']
    elif fault == 'missing-maximum': del schema['maximum']
    else: schema['maximum'] = float(2**53)
    approved.write_text(packed(value))
    assert json_presets.preset_ids() == json_presets.PRESET_IDS
