"""Pure execution-policy tests; no workflow service, DB or native inference."""
import asyncio
from datetime import timedelta

import pytest

from services.worker_control import temporal_worker as temporal
from services.workers.media.native import video_hd


def accepted(capability_id, seconds):
    return {'route': video_hd.ROUTE, 'capability_id': capability_id,
            'limits': {'max_execution_seconds': seconds}}


@pytest.mark.parametrize(('capability_id', 'seconds'), [
    (video_hd.CAPABILITY_720, 900),
    (video_hd.CAPABILITY_1080, 1800),
])
def test_known_native_hd_profile_uses_exact_accepted_budget_without_retry(capability_id, seconds):
    assert video_hd.profile(capability_id)['execution_seconds'] == seconds
    assert temporal.execution_options(accepted(capability_id, seconds)) == (seconds, True)


@pytest.mark.parametrize('capability_id', [None, '', 'unknown', 'video-kandinsky720', True, 720, {}])
def test_unknown_or_missing_hd_profile_cannot_fall_back_to_generic_budget(capability_id):
    with pytest.raises(ValueError):
        temporal.execution_options(accepted(capability_id, 900))


@pytest.mark.parametrize(('capability_id', 'seconds'), [
    (video_hd.CAPABILITY_720, 900),
    (video_hd.CAPABILITY_1080, 1800),
])
@pytest.mark.parametrize('bad', [None, True, False, 0, 600, 899, 901, 1799, 1801, 3000, '900', 900.0, 1800.0, float('inf')])
def test_hd_budget_rejects_stale_values_and_noninteger_types(capability_id, seconds, bad):
    assert type(bad) is not int or bad != seconds
    with pytest.raises(ValueError):
        temporal.execution_options(accepted(capability_id, bad))


@pytest.mark.parametrize('limits', [None, {}, [], '900', 900, {'max_execution_seconds': None}])
def test_hd_budget_requires_explicit_server_limits(limits):
    payload = accepted(video_hd.CAPABILITY_720, 900)
    payload['limits'] = limits
    with pytest.raises(ValueError):
        temporal.execution_options(payload)


@pytest.mark.parametrize(('capability_id', 'seconds'), [
    (video_hd.CAPABILITY_720, 900),
    (video_hd.CAPABILITY_1080, 1800),
])
def test_hd_workflow_passes_full_native_budget_and_one_attempt_to_activity(monkeypatch, capability_id, seconds):
    calls = []
    async def execute(name, *args, **options):
        calls.append((name, args, options))
        return 'completed'
    monkeypatch.setattr(temporal.workflow, 'execute_activity', execute)
    budget, no_retry = temporal.execution_options(accepted(capability_id, seconds))
    assert asyncio.run(temporal.TulsheJob().run('synthetic-hd-policy', budget, no_retry)) == 'completed'
    assert len(calls) == 1
    name, positional, options = calls[0]
    assert name == 'execute_existing_job' and positional == ()
    assert options['args'] == ['synthetic-hd-policy', True]
    assert options['start_to_close_timeout'] == timedelta(seconds=seconds + 60)
    assert options['schedule_to_close_timeout'] == timedelta(seconds=seconds + 300)
    assert options['heartbeat_timeout'] == timedelta(seconds=15)
    assert options['retry_policy'].maximum_attempts == 1


@pytest.mark.parametrize('bad', [True, False, 0, -1, 1799, 1801, 3600, '1800', 1800.0, float('inf')])
def test_workflow_rejects_invalid_budget_before_activity(monkeypatch, bad):
    async def forbidden(*_args, **_kwargs):
        raise AssertionError('Invalid policy must not schedule an activity')
    monkeypatch.setattr(temporal.workflow, 'execute_activity', forbidden)
    with pytest.raises(ValueError):
        asyncio.run(temporal.TulsheJob().run('synthetic-invalid-hd-policy', bad, True))


@pytest.mark.parametrize(('payload', 'expected'), [
    ({'route': 'fixture-vllm'}, (600, False)),
    ({'route': 'live-provider-runway'}, (600, False)),
    ({'route': 'native-diffusers-image'}, (600, True)),
    ({'route': 'native-kandinsky6-video'}, (600, True)),
    ({'route': 'trained-smollm-cpu'}, (600, True)),
    ({'route': 'trained-private-smollm-cpu'}, (600, True)),
    ({'route': 'native-kandinsky-video-720'}, (900, True)),
    ({'route': 'native-conditioned-video', 'conditioning': {'target': 'wan22-performer'},
      'limits': {'max_execution_seconds': 3000}}, (3000, True)),
    ({'route': 'native-conditioned-video', 'conditioning': {'target': 'kandinsky6-master-audio'},
      'limits': {'max_execution_seconds': 600}}, (600, True)),
])
def test_existing_native_and_nonnative_execution_policies_remain(payload, expected):
    assert temporal.execution_options(payload) == expected
