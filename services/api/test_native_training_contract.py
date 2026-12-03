"""Pure transport rejection; no model, database or controller is invoked."""
from copy import deepcopy

import pytest
from fastapi import HTTPException

from .native_training_contract import PROFILES, validate


VALID = [
    ('native_training.dataset_fixture', {'profile_id': 'qwen35-9b-lora'}),
    ('native_training.train', {'profile_id': 'ace15-turbo-lora', 'dataset_id': 'ndat_original', 'steps': 2, 'seed': 42}),
    ('native_training.resume', {'run_id': 'nrun_original', 'steps': 2}),
    ('native_training.evaluate', {'run_id': 'nrun_original'}),
    ('native_training.register', {'run_id': 'nrun_original'}),
    ('native_training.deploy', {'release_id': 'nrel_original'}),
    ('native_training.withdraw', {'dataset_id': 'ndat_original'}),
    ('native_training.pause', {'paused': True}),
]


def rejected(kind, parameters):
    with pytest.raises(HTTPException) as caught:
        validate(kind, parameters)
    assert caught.value.status_code == 422
    assert caught.value.detail['code'] == 'invalid_native_training_action'


@pytest.mark.parametrize(('kind', 'parameters'), VALID)
def test_exact_action_roundtrips_without_mutating_or_aliasing_input(kind, parameters):
    original = deepcopy(parameters)
    result = validate(kind, parameters)
    assert result == original and parameters == original and result is not parameters


@pytest.mark.parametrize('profile_id', sorted(PROFILES))
@pytest.mark.parametrize('steps', [2, 4])
def test_all_three_profiles_accept_bounded_initial_steps(profile_id, steps):
    assert validate('native_training.train', {'profile_id': profile_id, 'dataset_id': 'ndat_recorded', 'steps': steps, 'seed': 42})['steps'] == steps


@pytest.mark.parametrize('steps', [2, 3])
def test_resume_steps_are_additional_transport_values(steps):
    assert validate('native_training.resume', {'run_id': 'nrun_recorded', 'steps': steps}) == {'run_id': 'nrun_recorded', 'steps': steps}


@pytest.mark.parametrize(('kind', 'parameters'), VALID)
def test_every_action_rejects_unknown_fields_and_caller_authority(kind, parameters):
    for field, value in [('path', '/tmp/model'), ('provider', 'external'), ('credentials', 'secret'),
                         ('workspace_id', 'foreign'), ('owner_id', 'foreign'), ('rights_approved', True)]:
        rejected(kind, {**parameters, field: value})
    for field in parameters:
        rejected(kind, {key: value for key, value in parameters.items() if key != field})


@pytest.mark.parametrize('kind', ['', 'training.verify', 'native_training.execute', 'native_training.__class__', None, True, []])
def test_unknown_actions_cannot_select_an_implementation(kind):
    rejected(kind, {})


@pytest.mark.parametrize('parameters', [None, [], '', 1, True])
def test_parameters_must_be_an_object(parameters):
    rejected('native_training.pause', parameters)


@pytest.mark.parametrize('profile', ['', 'unknown', 'qwen35-9b-lora/../../model', None, True, []])
def test_unknown_profile_is_rejected(profile):
    rejected('native_training.dataset_fixture', {'profile_id': profile})


@pytest.mark.parametrize('steps', [None, True, False, 0, 1, 3, 5, 2.0, '2'])
def test_train_step_types_and_bounds_are_exact(steps):
    rejected('native_training.train', {**VALID[1][1], 'steps': steps})


@pytest.mark.parametrize('seed', [None, True, False, 0, 41, 43, 42.0, '42'])
def test_seed_is_fixed_integer_not_coerced(seed):
    rejected('native_training.train', {**VALID[1][1], 'seed': seed})


@pytest.mark.parametrize('steps', [None, True, 0, 1, 4, 2.0, '3'])
def test_resume_rejects_unsupported_additional_steps(steps):
    rejected('native_training.resume', {'run_id': 'nrun_recorded', 'steps': steps})


@pytest.mark.parametrize(('kind', 'field'), [
    ('native_training.evaluate', 'run_id'), ('native_training.deploy', 'release_id'),
    ('native_training.withdraw', 'dataset_id'),
])
@pytest.mark.parametrize('ident', ['', 'x' * 161, '../outside', '/absolute', 'https://provider/model',
                                  'x y', 'x\n', 'x\x00', 'token=secret', None, True, 42])
def test_recorded_identifiers_cannot_be_paths_urls_or_other_types(kind, field, ident):
    rejected(kind, {field: ident})


def test_identifier_boundaries_and_both_pause_states_are_preserved():
    for ident in ('a', 'a' * 160, 'nrun_recorded-01'):
        assert validate('native_training.evaluate', {'run_id': ident})['run_id'] == ident
    for paused in (True, False):
        assert validate('native_training.pause', {'paused': paused}) == {'paused': paused}


@pytest.mark.parametrize('paused', [None, 0, 1, 'true', 'false', [], {}])
def test_pause_requires_boolean_not_truthiness(paused):
    rejected('native_training.pause', {'paused': paused})
