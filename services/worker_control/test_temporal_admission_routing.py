"""Offline dispatch-scope and relay mechanics; no SQL, server or model calls."""
import asyncio
from contextlib import contextmanager
from copy import deepcopy
import sys

from fastapi import HTTPException
import pytest
from temporalio.exceptions import WorkflowAlreadyStartedError

from services.api import db, native_temporal as routing
from services.workers import text_registry
from services.workers.media.native import video_hd
from services.worker_control import temporal_worker as temporal


def quoted(capability):
    return {**deepcopy(capability), 'capability_id': capability['id'],
            'parameters': {}, 'input': {'prompt': 'A red boat floats on a quiet blue lake.', 'asset_ids': []}}


@pytest.fixture
def text(monkeypatch):
    monkeypatch.setattr(text_registry, 'status', lambda: {})
    return quoted(text_registry.capability(30))


@pytest.fixture
def video():
    return quoted(video_hd.capabilities('creator', 30, health={}, include_disabled=True)[0])


def enable(monkeypatch, profiles=None):
    import json
    monkeypatch.setenv(routing.ENABLED_ENV, '1')
    monkeypatch.setenv(routing.PROFILES_ENV, json.dumps(profiles if profiles is not None else list(routing.PROFILE_QUEUES)))


def test_exact_native_capabilities_and_default_controls_match_closed_profiles(text, video):
    assert routing.profile_for(text) == routing.TEXT_PROFILE
    assert routing.profile_for(video) == routing.VIDEO_PROFILE
    video['parameters'] = video_hd.settings(video['input']['prompt'])
    assert routing.profile_for(video) == routing.VIDEO_PROFILE
    text['parameters']['max_output_tokens'] = 2000
    assert routing.profile_for(text) == routing.TEXT_PROFILE


@pytest.mark.parametrize('field,value', [
    ('capability_id', 'text-qwen38-27b'), ('route', 'native-sglang-text'),
    ('model_id', 'other/model'), ('mode', 'deep_research'), ('release_id', 'future-release'),
    ('environment_profile', 'gpu-dedicated-cache'), ('checkpoint_revision', '0' * 40),
    ('runtime_version', 'future-vllm'), ('output_profile', {}), ('tool_profile', {}),
    ('tool_profile_sha256', ''), ('text_profile_sha256', ''), ('cache_profile_id', 'shared'),
    ('cache_profile_digest', ''), ('deployment_cell_id', ''), ('workspace_namespace', ''),
    ('native_private_pins', {}), ('conditioning', {}), ('conditioning_refs', []),
    ('conditioning_adapter_digest', ''),
])
def test_text_profiles_outside_qualified_scope_keep_existing_dispatch(text, field, value):
    text[field] = value
    assert routing.profile_for(text) is None


@pytest.mark.parametrize('parameters', [
    {'max_output_tokens': True}, {'max_output_tokens': 2001}, {'max_output_tokens': 0},
    {'max_output_tokens': 1.0}, {'output_preset': 'json'}, {'tool_preset': 'calculator'},
    {'reasoning': True}, {'temperature': .7}, {'cache_mode': 'shared'},
])
def test_unqualified_text_parameters_are_not_temporal(text, parameters):
    text['parameters'] = parameters
    assert routing.profile_for(text) is None


@pytest.mark.parametrize('change', ['1080', 'crop', 'budget', 'frame_rate', 'frame_count', 'tiling', 'steps', 'bool', 'seed', 'reference'])
def test_only_native720_geometry_and_fixed_controls_are_temporal(video, change):
    if change == '1080':
        video = quoted(video_hd.capabilities('creator', 30, health={}, include_disabled=True)[1])
    elif change == 'crop': video['limits']['crop_pixels']['top'] = 4
    elif change == 'budget': video['limits']['max_execution_seconds'] = 1800
    elif change == 'frame_rate': video['limits']['frame_rate'] = 24  # type is part of this frozen profile
    elif change == 'frame_count': video['limits']['frame_count'] = 120
    elif change == 'tiling': video['limits']['vae_tiling']['tile_sample_stride_height'] = 128
    elif change == 'steps': video['parameters']['num_inference_steps'] = 11
    elif change == 'bool': video['parameters']['duration_seconds'] = True
    elif change == 'seed': video['parameters']['seed'] = 43
    elif change == 'reference': video['input']['asset_ids'] = ['unqualified-reference']
    assert routing.profile_for(video) is None


@pytest.mark.parametrize('limits', [
    {'max_input_tokens': 65536, 'max_output_tokens': 2000},
    {'max_input_tokens': 8000, 'max_output_tokens': 2000, 'new_mode': True},
    {'max_input_tokens': 8000, 'max_output_tokens': 2000.0},
])
def test_text_context_and_policy_extensions_require_explicit_expansion(text, limits):
    text['limits'] = limits
    assert routing.profile_for(text) is None


def test_default_off_and_unselected_profiles_keep_local_ownership(monkeypatch, text, video):
    monkeypatch.delenv(routing.ENABLED_ENV, raising=False)
    monkeypatch.setenv(routing.PROFILES_ENV, 'malformed but inactive')
    assert routing.admission(text) is None
    assert routing.admission(video) is None
    enable(monkeypatch, [routing.TEXT_PROFILE])
    selected = routing.admission(text)
    assert selected.profile_id == routing.TEXT_PROFILE
    assert routing.workflow_id('job-opaque', selected) == 'tulshe-job-opaque'
    assert routing.admission(video) is None
    assert routing.workflow_id('job-opaque', None) is None
    enable(monkeypatch, [])
    assert routing.admission(text) is None


@pytest.mark.parametrize('raw', ['', 'yes', 'true', '01', '2'])
def test_invalid_enable_setting_fails_closed_for_qualified_native_only(monkeypatch, text, raw):
    monkeypatch.setenv(routing.ENABLED_ENV, raw)
    with pytest.raises(HTTPException) as error: routing.admission(text)
    assert error.value.status_code == 503 and error.value.detail['code'] == 'native_temporal_unavailable'
    assert routing.admission({'capability_id': 'text-standard', 'route': 'fixture-vllm'}) is None


@pytest.mark.parametrize('raw', ['', 'null', '{}', 'true', '"qwen35-9b-plain-v1"',
    '["native-vllm-text"]', '[1]', '[true]', '["qwen35-9b-plain-v1","qwen35-9b-plain-v1"]', '[' * 1025])
def test_invalid_closed_allowlist_cannot_grant_temporal_ownership(monkeypatch, text, raw):
    monkeypatch.setenv(routing.ENABLED_ENV, '1')
    monkeypatch.setenv(routing.PROFILES_ENV, raw)
    with pytest.raises(HTTPException) as error: routing.admission(text)
    assert error.value.status_code == 503


@pytest.mark.parametrize('change', ['disable', 'remove-profile', 'invalid', 'wrong-queue', 'enable-after-snapshot'])
def test_capacity_wait_policy_changes_refuse_before_reservation(monkeypatch, text, change):
    enable(monkeypatch)
    if change == 'enable-after-snapshot': monkeypatch.setenv(routing.ENABLED_ENV, '0')
    previous = routing.admission(text)
    queue = 'interactive'
    if change == 'disable': monkeypatch.setenv(routing.ENABLED_ENV, '0')
    elif change == 'remove-profile': enable(monkeypatch, [routing.VIDEO_PROFILE])
    elif change == 'invalid': monkeypatch.setenv(routing.PROFILES_ENV, 'not json')
    elif change == 'wrong-queue': queue = 'provider'
    else: monkeypatch.setenv(routing.ENABLED_ENV, '1')
    with pytest.raises(HTTPException) as error: routing.recheck(text, previous, queue)
    assert error.value.status_code == 503


class RelayDB:
    """Records SQL ownership/commit boundaries; owned-PG tests check real SQL."""
    def __init__(self, rows):
        self.rows = {row['job_id']: deepcopy(row) for row in rows}
        self.commits = 0
        self.queries = []

    @contextmanager
    def transaction(self):
        yield self
        self.commits += 1

    def execute(self, sql, params):
        self.queries.append((sql, params))
        self.value = None
        if sql.startswith('SELECT o.*'):
            job_id, repeated = params[:2]
            assert job_id == repeated
            preassigned_only = "o.workflow_id='tulshe-'||o.job_id" in sql
            if preassigned_only:
                from services.api import capacity
                assert params[2] == capacity.MAX_ADMITTED_JOBS
            matches = []
            for row in self.rows.values():
                if (not row['done'] and row['dispatched_at'] is None
                        and (job_id is None or row['job_id'] == job_id)
                        and (not preassigned_only or row['workflow_id'] == 'tulshe-' + row['job_id'])):
                    matches.append(deepcopy(row))
            self.value = matches[:params[2]] if preassigned_only else (matches[0] if matches else None)
        elif sql.startswith('UPDATE outbox SET workflow_id='):
            workflow_id, job_id = params
            self.rows[job_id]['workflow_id'] = workflow_id
        elif sql.startswith('UPDATE outbox SET dispatched_at='):
            self.rows[params[0]]['dispatched_at'] = 'committed'
        else: raise AssertionError('Unexpected offline relay query')
        return self

    def fetchone(self): return self.value

    def fetchall(self): return self.value


def row(ident, payload, *, assigned=False):
    return {'job_id': ident, 'payload': payload, 'task_queue': 'interactive', 'done': False,
            'workflow_id': 'tulshe-' + ident if assigned else None, 'dispatched_at': None}


@pytest.mark.asyncio
async def test_preassigned_relay_commit_before_rpc_retry_unknown_ack_and_flag_withdrawal(monkeypatch, text):
    store = RelayDB([row('cpu', {'route': 'fixture-vllm'}), row('native', text, assigned=True)])
    monkeypatch.setattr(db, 'transaction', store.transaction)
    calls = []
    class Client:
        async def start_workflow(self, _run, **kwargs):
            assert store.commits >= 1 and store.rows['native']['workflow_id'] == 'tulshe-native'
            calls.append(kwargs)
            if len(calls) == 1: raise ConnectionError('Injected uncertain acknowledgement')
            raise WorkflowAlreadyStartedError('tulshe-native', 'TulsheJob')
    with pytest.raises(ConnectionError): await temporal.relay_once(Client(), preassigned_only=True)
    assert store.rows['native']['dispatched_at'] is None
    monkeypatch.setenv(routing.ENABLED_ENV, '0')
    monkeypatch.setenv(routing.PROFILES_ENV, 'withdrawn')
    assert await temporal.relay_once(Client(), preassigned_only=True)
    assert not await temporal.relay_once(Client(), preassigned_only=True)
    assert len(calls) == 2 and calls[0] == calls[1]
    assert calls[0]['args'] == ['native', 600, True]
    assert calls[0]['task_queue'] == 'tulshe-interactive'
    assert store.rows['cpu']['workflow_id'] is None and store.rows['cpu']['dispatched_at'] is None
    assert 'A red boat' not in repr(calls)


@pytest.mark.asyncio
async def test_legacy_relay_default_can_still_claim_unassigned_jobs(monkeypatch, text):
    store = RelayDB([row('legacy', text)])
    monkeypatch.setattr(db, 'transaction', store.transaction)
    calls = []
    class Client:
        async def start_workflow(self, _run, **kwargs): calls.append(kwargs)
    assert not await temporal.relay_once(Client(), 'legacy', preassigned_only=True)
    assert await temporal.relay_once(Client(), 'legacy')
    assert not await temporal.relay_once(Client(), 'legacy')
    assert len(calls) == 1 and calls[0]['id'] == 'tulshe-legacy'


@pytest.mark.asyncio
@pytest.mark.parametrize('value', [None, 0, 1, 'true'])
async def test_invalid_relay_policy_refuses_before_database_or_rpc(monkeypatch, value):
    monkeypatch.setattr(db, 'transaction', lambda: pytest.fail('Invalid relay policy touched SQL'))
    with pytest.raises(ValueError): await temporal.relay_once(object(), preassigned_only=value)


@pytest.mark.asyncio
@pytest.mark.parametrize('preassigned', [False, True])
async def test_cli_opt_in_is_forwarded_without_changing_legacy_default(monkeypatch, preassigned):
    monkeypatch.setattr(sys, 'argv', ['temporal_worker', 'relay', '--once', *(['--preassigned-only'] if preassigned else [])])
    calls = []
    async def connect(address): assert address == '127.0.0.1:7233'; return object()
    async def relay(client, job_id, **kwargs): calls.append(kwargs); return False
    monkeypatch.delenv('TEMPORAL_ADDRESS', raising=False)
    monkeypatch.setattr(temporal.Client, 'connect', connect)
    monkeypatch.setattr(temporal, 'relay_once', relay)
    await temporal.main()
    assert calls == ([{'preassigned_only': True}] if preassigned else [{}])


@pytest.mark.asyncio
@pytest.mark.parametrize('legacy', ['unsupported', 'malformed', 'wrong-queue'])
async def test_selective_relay_skips_legacy_canonical_markers_outside_static_scope(monkeypatch, text, legacy):
    first = row('older-legacy', deepcopy(text), assigned=True)
    if legacy == 'unsupported': first['payload']['parameters'] = {'tool_preset': 'calculator'}
    elif legacy == 'malformed': first['payload'] = 'malformed legacy payload'
    else: first['task_queue'] = 'provider'
    store = RelayDB([first, row('later-qualified', text, assigned=True)])
    monkeypatch.setattr(db, 'transaction', store.transaction)
    monkeypatch.setenv(routing.ENABLED_ENV, '0')
    monkeypatch.setenv(routing.PROFILES_ENV, 'withdrawn')
    calls = []
    class Client:
        async def start_workflow(self, _run, **options): calls.append(options)
    assert await temporal.relay_once(Client(), preassigned_only=True)
    assert not await temporal.relay_once(Client(), preassigned_only=True)
    assert len(calls) == 1 and calls[0]['id'] == 'tulshe-later-qualified'
    assert store.rows['older-legacy']['dispatched_at'] is None
    assert store.rows['older-legacy']['workflow_id'] == 'tulshe-older-legacy'
