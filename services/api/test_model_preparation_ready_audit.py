"""Finite CPU regression: all observe-only promotions emit one original audit."""
from unittest.mock import patch

import pytest

from . import model_preparation_worker as worker
from . import test_model_preparation as fake


@pytest.mark.parametrize('state', ['queued', 'preparing', 'uncertain'])
def test_observed_ready_has_one_transactional_audit_without_lifecycle_replay(state):
    case = fake.Cases(); case.setUp()
    try:
        case.accept()
        original = case.db.rows[0]
        if state != 'queued':
            original.update(state=state, started_at=fake.prep.now(),
                activation_token='original-token', activation_intent={'fixture': 'original'})
        obj, events, live, stack, patches = case.consumer(ready=True)
        with stack:
            for control in patches: stack.enter_context(control)
            audit = stack.enter_context(patch.object(worker, 'audit'))
            assert obj.locked_once() is True
            assert obj.locked_once() is False
            assert case.db.rows[0]['state'] == 'ready'
            audit.assert_called_once_with(case.db, original['workspace_id'], original['user_id'],
                'model.preparation_ready', original['id'],
                {'profile_id': original['profile_id'], 'generation_calls': 0})
        assert not any(isinstance(e, tuple) and e[0] == 'activate' for e in events)
    finally:
        case.tearDown()
