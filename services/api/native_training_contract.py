"""Closed operator actions for bounded original-fixture training.

This validates transport only. The controller must separately authorize the
current workspace/owner, resolve IDs, freeze rights and enforce runtime limits.
Caller-supplied paths, namespaces, rights approvals and credentials are rejected.
"""
import re

from .errors import fail

PROFILES = frozenset({'qwen35-9b-lora', 'ace15-turbo-lora', 'flux2-klein4b-lora'})
ACTION_FIELDS = {
    'native_training.dataset_fixture': frozenset({'profile_id'}),
    'native_training.train': frozenset({'profile_id', 'dataset_id', 'steps', 'seed'}),
    'native_training.resume': frozenset({'run_id', 'steps'}),
    'native_training.evaluate': frozenset({'run_id'}),
    'native_training.register': frozenset({'run_id'}),
    'native_training.deploy': frozenset({'release_id'}),
    'native_training.withdraw': frozenset({'dataset_id'}),
    'native_training.pause': frozenset({'paused'}),
}
KINDS = frozenset(ACTION_FIELDS)
_IDENTIFIER = re.compile(r'[A-Za-z0-9][A-Za-z0-9_-]{0,159}\Z')


def _reject(message):
    fail(422, 'invalid_native_training_action', message)


def validate(kind, parameters):
    """Return a fresh validated object; no defaults or authority are inferred."""
    if type(kind) is not str or kind not in ACTION_FIELDS:
        _reject('Choose a supported native training action.')
    if type(parameters) is not dict or set(parameters) != ACTION_FIELDS[kind]:
        _reject('Provide exactly the declared fields for this training action.')
    if 'profile_id' in parameters:
        profile = parameters['profile_id']
        if type(profile) is not str or profile not in PROFILES:
            _reject('Choose one of the three approved training profiles.')
    for field in ('dataset_id', 'run_id', 'release_id'):
        if field in parameters:
            value = parameters[field]
            if type(value) is not str or _IDENTIFIER.fullmatch(value) is None:
                _reject('Use a bounded recorded dataset, run or release identifier.')
    if kind == 'native_training.train':
        if type(parameters['steps']) is not int or parameters['steps'] not in {2, 4}:
            _reject('Start an original fixture run with exactly two or four optimizer steps.')
        if type(parameters['seed']) is not int or parameters['seed'] != 42:
            _reject('The bounded fixture profile requires the fixed seed 42.')
    if kind == 'native_training.resume':
        if type(parameters['steps']) is not int or parameters['steps'] not in {2, 3}:
            _reject('Resume with exactly two or three additional optimizer steps.')
    if kind == 'native_training.pause' and type(parameters['paused']) is not bool:
        _reject('Training admission pause must be an explicit boolean.')
    return dict(parameters)
