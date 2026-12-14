"""External-text policy and durable single-dispatch tests; no real model calls."""
from concurrent.futures import ThreadPoolExecutor
import asyncio
import time
from copy import deepcopy
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sqlite3
import threading

import httpx
import pytest
from pydantic import ValidationError

from .gateway import ProviderError
from .text_models import (
    TextInvocation, TextModelGateway, TextProfile, load_profiles, private_file, secret,
)

KEY = 'synthetic-provider-key-never-publish-as-real'
MODEL = 'external-text-v1'


def write_private(path, data):
    path.write_bytes(data if isinstance(data, bytes) else data.encode())
    path.chmod(0o600)
    return path


def profile_raw(tmp_path, **overrides):
    key = write_private(tmp_path / 'provider.key', KEY)
    return {
        'id': 'external-text', 'label': 'Approved external text', 'model_id': MODEL,
        'base_url': 'https://approved.example/v1', 'api_key_file': str(key),
        'response_model_ids': [MODEL], 'region': 'test-region',
        'retention_policy': 'Synthetic supplier policy; no genuine provider qualification.',
        'max_input_chars': 200, 'max_output_tokens': 24, 'max_calls': 10,
        'max_total_output_tokens': 240, 'timeout_seconds': 2,
        'response_retention_seconds': 60, 'expires_at': '2099-01-01T00:00:00Z',
        **overrides,
    }


def fake_response(**changes):
    return {
        'id': 'completion_synthetic', 'model': MODEL,
        'choices': [{'message': {'role': 'assistant', 'content': '4'}, 'finish_reason': 'stop'}],
        'usage': {'prompt_tokens': 3, 'completion_tokens': 4, 'total_tokens': 7},
        **changes,
    }


def envelope(profile, **changes):
    return {
        'schema_version': '1.0.0', 'request_id': 'request_one', 'workspace_id': 'workspace_one',
        'profile_id': profile.id, 'profile_sha256': profile.digest,
        'prompt': 'Return exactly 4 for 2 + 2.', 'max_output_tokens': 20,
        'consent': {'accepted': True, 'profile_sha256': profile.digest},
        **changes,
    }


@pytest.fixture
def setup_gateway(tmp_path):
    calls = []
    profile = TextProfile.model_validate(profile_raw(tmp_path))

    def respond(request):
        calls.append(request)
        return httpx.Response(200, json=fake_response())

    gateway = TextModelGateway({profile.id: profile}, tmp_path / 'state',
                               transport=httpx.MockTransport(respond))
    return gateway, profile, calls


def assert_error(code, callback):
    with pytest.raises(ProviderError) as caught:
        callback()
    assert caught.value.code == code


def test_profile_loading_private_and_discovery_redacts_paths_and_credentials(tmp_path):
    raw = profile_raw(tmp_path)
    path = write_private(tmp_path / 'profiles.json', json.dumps({'schema_version': '1.0.0', 'profiles': [raw]}))
    profiles = load_profiles(path)
    gateway = TextModelGateway(profiles, tmp_path / 'state')
    capability = gateway.capabilities()['models'][0]
    assert capability['id'] == raw['id']
    assert capability['profile_sha256'] == profiles[raw['id']].digest
    rendered = json.dumps(capability)
    for forbidden in ('base_url', 'api_key_file', raw['base_url'], str(tmp_path), KEY):
        assert forbidden not in rendered
    assert gateway.path.stat().st_mode & 0o777 == 0o600
    assert gateway.path.parent.stat().st_mode & 0o777 == 0o700


@pytest.mark.parametrize('updates', [
    {'base_url': 'http://approved.example/v1'},
    {'base_url': 'ftp://approved.example/v1'},
    {'base_url': 'https://user:password@approved.example/v1'},
    {'base_url': 'https://approved.example/v1?key=secret'},
    {'base_url': 'https://approved.example/v1#fragment'},
    {'base_url': 'https://approved.example:0/v1'},
    {'base_url': 'https://approved.example/v1/../admin'},
    {'base_url': 'https://approved.example/%2e%2e/admin'},
    {'base_url': 'https://approved.example/v1\n'},
    {'base_url': 'http://127.0.0.1:9000/v1', 'allow_loopback_http': False},
    {'base_url': 'http://10.0.0.2:9000/v1', 'allow_loopback_http': True},
    {'api_key_file': None}, {'api_key_file': 'relative.key'},
    {'max_output_tokens': True}, {'max_calls': True}, {'timeout_seconds': True},
    {'max_output_tokens': 25, 'max_total_output_tokens': 24},
    {'expires_at': '2099-01-01T00:00:00'},
    {'response_model_ids': []}, {'unexpected': 'value'},
])
def test_invalid_operator_profiles_reject(tmp_path, updates):
    with pytest.raises((ProviderError, ValidationError)):
        TextProfile.model_validate(profile_raw(tmp_path, **updates))


def test_explicit_loopback_profile_can_omit_key(tmp_path):
    profile = TextProfile.model_validate(profile_raw(tmp_path,
        base_url='http://127.0.0.1:9999/v1', allow_loopback_http=True, api_key_file=None))
    assert profile.api_key_file is None


def test_profile_json_rejects_duplicates_unknown_fields_and_oversize(tmp_path):
    raw = profile_raw(tmp_path)
    path = tmp_path / 'profiles.json'
    for data in ({'schema_version': '1.0.0', 'profiles': [raw, raw]},
                 {'schema_version': '1.0.0', 'profiles': [raw], 'unknown': True},
                 {'schema_version': '1.0.0', 'profiles': []}):
        write_private(path, json.dumps(data))
        with pytest.raises(ProviderError):
            load_profiles(path)
    write_private(path, ' ' * 65537)
    assert_error('TEXT_PROFILE_INVALID', lambda: load_profiles(path))


def test_private_files_reject_insecure_symlink_relative_empty_oversize(tmp_path):
    key = write_private(tmp_path / 'key', KEY)
    key.chmod(0o640)
    assert_error('PRIVATE_FILE_REQUIRED', lambda: secret(key))
    key.chmod(0o600)
    link = tmp_path / 'link'
    link.symlink_to(key)
    assert_error('PRIVATE_FILE_REQUIRED', lambda: secret(link))
    assert_error('PRIVATE_FILE_REQUIRED', lambda: private_file(Path('relative')))
    write_private(key, '')
    assert_error('PRIVATE_FILE_REQUIRED', lambda: secret(key))
    write_private(key, 's' * 8193)
    assert_error('PRIVATE_FILE_REQUIRED', lambda: secret(key))
    write_private(key, 'too-short')
    assert_error('CREDENTIALS_MISSING', lambda: secret(key))
    write_private(key, 'valid-length-but embedded-space')
    assert_error('CREDENTIALS_MISSING', lambda: secret(key))


def test_private_state_directory_and_database_permissions_required(tmp_path):
    profile = TextProfile.model_validate(profile_raw(tmp_path))
    state = tmp_path / 'state'
    state.mkdir(mode=0o755)
    assert_error('PRIVATE_STATE_REQUIRED', lambda: TextModelGateway({profile.id: profile}, state))
    state.chmod(0o700)
    database = write_private(state / 'text-operations.sqlite', b'')
    database.chmod(0o644)
    assert_error('PRIVATE_STATE_REQUIRED', lambda: TextModelGateway({profile.id: profile}, state))


def test_happy_request_real_payload_usage_and_exact_duplicate(setup_gateway):
    gateway, profile, calls = setup_gateway
    request = envelope(profile)
    result = gateway.generate(request)
    assert result['state'] == 'completed'
    assert result['text'] == '4'
    assert result['usage'] == {'prompt_tokens': 3, 'completion_tokens': 4, 'total_tokens': 7}
    assert gateway.generate(request) == result
    assert gateway.status(request['request_id'], request['workspace_id']) == result
    assert len(calls) == 1
    assert calls[0].method == 'POST'
    assert str(calls[0].url) == 'https://approved.example/v1/chat/completions'
    assert calls[0].headers['authorization'] == 'Bearer ' + KEY
    assert json.loads(calls[0].content) == {
        'model': MODEL, 'messages': [{'role': 'user', 'content': request['prompt']}],
        'stream': False, 'max_tokens': 20,
    }
    stored = gateway.path.read_bytes()
    assert request['prompt'].encode() not in stored
    assert KEY.encode() not in stored
    with gateway.connect() as db:
        budget = db.execute('SELECT * FROM profiles').fetchone()
    assert budget['calls'] == 1 and budget['output_tokens'] == 4


def test_configured_token_parameter_and_thinking_are_server_owned(tmp_path):
    profile = TextProfile.model_validate(profile_raw(tmp_path,
        output_token_parameter='max_completion_tokens', enable_thinking=False))
    calls = []
    gateway = TextModelGateway({profile.id: profile}, tmp_path / 'state',
        transport=httpx.MockTransport(lambda request: calls.append(request) or httpx.Response(200, json=fake_response())))
    assert gateway.generate(envelope(profile))['state'] == 'completed'
    body = json.loads(calls[0].content)
    assert body['max_completion_tokens'] == 20 and 'max_tokens' not in body
    assert body['chat_template_kwargs'] == {'enable_thinking': False}
    bad = envelope(profile, request_id='request_two', base_url='https://evil.example')
    with pytest.raises(ValidationError):
        gateway.generate(bad)
    assert len(calls) == 1


@pytest.mark.parametrize('updates', [
    {'max_output_tokens': True}, {'max_output_tokens': 0}, {'prompt': '   '},
    {'prompt': 'x' * 32001}, {'prompt': 123}, {'request_id': 'bad/request'},
    {'workspace_id': ''}, {'untrusted_url': 'https://evil.example'},
    {'consent': {'accepted': 1, 'profile_sha256': 'a' * 64}},
    {'consent': {'accepted': False, 'profile_sha256': 'a' * 64}},
    {'consent': {'accepted': True, 'profile_sha256': 'a' * 64, 'extra': True}},
])
def test_bad_envelopes_reject_before_dispatch(setup_gateway, updates):
    gateway, profile, calls = setup_gateway
    with pytest.raises(ValidationError):
        gateway.generate(envelope(profile, **updates))
    assert calls == []
    with gateway.connect() as db:
        assert db.execute('SELECT count(*) FROM operations').fetchone()[0] == 0


@pytest.mark.parametrize(('updates', 'code'), [
    ({'profile_id': 'unknown'}, 'UNKNOWN_TEXT_PROFILE'),
    ({'profile_sha256': 'a' * 64}, 'TEXT_PROFILE_CHANGED'),
    ({'consent': {'accepted': True, 'profile_sha256': 'b' * 64}}, 'TEXT_PROFILE_CHANGED'),
    ({'prompt': 'x' * 201}, 'TEXT_LIMIT_EXCEEDED'),
    ({'max_output_tokens': 25}, 'TEXT_LIMIT_EXCEEDED'),
])
def test_policy_rejects_before_dispatch(setup_gateway, updates, code):
    gateway, profile, calls = setup_gateway
    assert_error(code, lambda: gateway.generate(envelope(profile, **updates)))
    assert calls == []
    with gateway.connect() as db:
        assert db.execute('SELECT count(*) FROM operations').fetchone()[0] == 0


def test_missing_credential_is_not_an_accepted_intent(setup_gateway):
    gateway, profile, calls = setup_gateway
    Path(profile.api_key_file).unlink()
    assert_error('PRIVATE_FILE_REQUIRED', lambda: gateway.generate(envelope(profile)))
    assert calls == []
    with gateway.connect() as db:
        assert db.execute('SELECT count(*) FROM operations').fetchone()[0] == 0


def test_changed_duplicate_conflicts_and_workspace_scope_is_distinct(setup_gateway):
    gateway, profile, calls = setup_gateway
    gateway.generate(envelope(profile))
    assert_error('IDEMPOTENCY_CONFLICT', lambda: gateway.generate(envelope(profile, prompt='Different prompt')))
    assert_error('NOT_FOUND', lambda: gateway.status('request_one', 'other_workspace'))
    assert gateway.generate(envelope(profile, workspace_id='other_workspace'))['state'] == 'completed'
    assert len(calls) == 2


def test_durable_restart_recovers_without_upstream(setup_gateway):
    gateway, profile, calls = setup_gateway
    first = gateway.generate(envelope(profile))
    recovered = TextModelGateway({profile.id: profile}, gateway.path.parent,
        transport=httpx.MockTransport(lambda request: pytest.fail('Restart must not dispatch')))
    assert recovered.generate(envelope(profile)) == first
    assert recovered.status('request_one', 'workspace_one') == first
    assert len(calls) == 1


def test_expired_profile_blocks_new_work_but_status_and_replay_recover(tmp_path):
    clock = [2_000_000_000.0]
    profile = TextProfile.model_validate(profile_raw(tmp_path,
        expires_at=datetime.fromtimestamp(clock[0] + 10, timezone.utc).isoformat()))
    calls = []
    gateway = TextModelGateway({profile.id: profile}, tmp_path / 'state', clock=lambda: clock[0],
        transport=httpx.MockTransport(lambda request: calls.append(request) or httpx.Response(200, json=fake_response())))
    result = gateway.generate(envelope(profile))
    clock[0] += 11
    assert gateway.capabilities()['models'] == []
    assert gateway.status('request_one', 'workspace_one') == result
    assert gateway.generate(envelope(profile)) == result
    assert_error('TEXT_PROFILE_EXPIRED', lambda: gateway.generate(envelope(profile, request_id='request_two')))
    assert len(calls) == 1


def test_response_retention_purges_content_but_keeps_nonredispatchable_tombstone(tmp_path):
    clock = [2_000_000_000.0]
    profile = TextProfile.model_validate(profile_raw(tmp_path))
    calls = []
    gateway = TextModelGateway({profile.id: profile}, tmp_path / 'state', clock=lambda: clock[0],
        transport=httpx.MockTransport(lambda request: calls.append(request) or httpx.Response(200, json=fake_response())))
    gateway.generate(envelope(profile))
    clock[0] += 61
    status = gateway.status('request_one', 'workspace_one')
    assert status['state'] == 'completed' and status['error_code'] == 'RESPONSE_EXPIRED'
    assert status['text'] is None and status['usage'] is None
    assert gateway.generate(envelope(profile)) == status
    with gateway.connect() as db:
        row = db.execute('SELECT * FROM operations').fetchone()
        assert row['response'] is None
        assert db.execute('SELECT count(*) FROM operations').fetchone()[0] == 1
    assert len(calls) == 1


def test_call_budget_and_output_budget_enforced_across_restart(tmp_path):
    profile = TextProfile.model_validate(profile_raw(tmp_path, max_calls=1))
    calls = []
    gateway = TextModelGateway({profile.id: profile}, tmp_path / 'state',
        transport=httpx.MockTransport(lambda request: calls.append(request) or httpx.Response(200, json=fake_response())))
    gateway.generate(envelope(profile))
    recovered = TextModelGateway({profile.id: profile}, gateway.path.parent, transport=gateway.transport)
    assert_error('TEXT_BUDGET_EXHAUSTED', lambda: recovered.generate(envelope(profile, request_id='request_two')))
    assert len(calls) == 1


def test_completed_usage_releases_only_unused_output_reservation(tmp_path):
    profile = TextProfile.model_validate(profile_raw(tmp_path, max_total_output_tokens=24))
    calls = []
    gateway = TextModelGateway({profile.id: profile}, tmp_path / 'state',
        transport=httpx.MockTransport(lambda request: calls.append(request) or httpx.Response(200, json=fake_response())))
    gateway.generate(envelope(profile))
    gateway.generate(envelope(profile, request_id='request_two'))
    assert_error('TEXT_BUDGET_EXHAUSTED', lambda: gateway.generate(envelope(profile, request_id='request_three')))
    assert len(calls) == 2
    with gateway.connect() as db:
        assert db.execute('SELECT output_tokens FROM profiles').fetchone()[0] == 8


def test_timeout_keeps_full_reservation_and_never_reposts(tmp_path):
    profile = TextProfile.model_validate(profile_raw(tmp_path, max_total_output_tokens=24))
    calls = []
    def timeout(request):
        calls.append(request)
        raise httpx.ReadTimeout('synthetic accepted response was lost', request=request)
    gateway = TextModelGateway({profile.id: profile}, tmp_path / 'state', transport=httpx.MockTransport(timeout))
    result = gateway.generate(envelope(profile))
    assert result['state'] == 'unknown' and result['error_code'] == 'UPSTREAM_ACCEPTANCE_UNKNOWN'
    assert gateway.generate(envelope(profile)) == result
    assert gateway.status('request_one', 'workspace_one') == result
    assert_error('TEXT_BUDGET_EXHAUSTED', lambda: gateway.generate(envelope(profile, request_id='request_two')))
    assert len(calls) == 1
    with gateway.connect() as db:
        assert db.execute('SELECT output_tokens FROM profiles').fetchone()[0] == 20


def test_process_crash_after_intent_is_recoverable_without_redispatch(setup_gateway, monkeypatch):
    gateway, profile, calls = setup_gateway
    def crash(*args):
        raise RuntimeError('synthetic process crash after durable admission')
    monkeypatch.setattr(gateway, 'perform', crash)
    with pytest.raises(RuntimeError):
        gateway.generate(envelope(profile))
    recovered = TextModelGateway({profile.id: profile}, gateway.path.parent,
        transport=httpx.MockTransport(lambda request: pytest.fail('Crash recovery must not redispatch')))
    status = recovered.status('request_one', 'workspace_one')
    assert status['state'] == 'unknown' and status['error_code'] == 'ACCEPTANCE_UNKNOWN'
    assert recovered.generate(envelope(profile)) == status
    assert calls == []


def test_concurrent_duplicate_has_one_upstream_post(tmp_path):
    profile = TextProfile.model_validate(profile_raw(tmp_path))
    entered, release = threading.Event(), threading.Event()
    calls = []
    def held(request):
        calls.append(request)
        entered.set()
        assert release.wait(5)
        return httpx.Response(200, json=fake_response())
    gateway = TextModelGateway({profile.id: profile}, tmp_path / 'state', transport=httpx.MockTransport(held))
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(gateway.generate, envelope(profile))
        assert entered.wait(5)
        second = pool.submit(gateway.generate, envelope(profile))
        try:
            assert second.result(timeout=5)['state'] == 'unknown'
        finally:
            release.set()
        assert first.result(timeout=5)['state'] == 'completed'
    assert len(calls) == 1
    assert gateway.status('request_one', 'workspace_one')['state'] == 'completed'


@pytest.mark.parametrize(('data', 'code'), [
    (fake_response(model='unexpected-model'), 'UPSTREAM_MODEL_MISMATCH'),
    (fake_response(choices=[]), 'UPSTREAM_RESPONSE_INVALID'),
    (fake_response(choices=[{}, {}]), 'UPSTREAM_RESPONSE_INVALID'),
    (fake_response(choices=[{'message': {'role': 'user', 'content': '4'}, 'finish_reason': 'stop'}]), 'UPSTREAM_RESPONSE_INVALID'),
    (fake_response(choices=[{'message': {'role': 'assistant', 'content': ''}, 'finish_reason': 'stop'}]), 'UPSTREAM_RESPONSE_INVALID'),
    (fake_response(choices=[{'message': {'role': 'assistant', 'content': '4'}, 'finish_reason': 'tool_calls'}]), 'UPSTREAM_RESPONSE_INVALID'),
    (fake_response(choices=[{'message': {'role': 'assistant', 'content': '4', 'tool_calls': [{'name': 'bad'}]}, 'finish_reason': 'stop'}]), 'UPSTREAM_RESPONSE_INVALID'),
    (fake_response(usage=None), 'UPSTREAM_USAGE_INVALID'),
    (fake_response(usage={'prompt_tokens': 3, 'completion_tokens': True, 'total_tokens': 4}), 'UPSTREAM_USAGE_INVALID'),
    (fake_response(usage={'prompt_tokens': 3, 'completion_tokens': 4, 'total_tokens': 99}), 'UPSTREAM_USAGE_INVALID'),
    (fake_response(usage={'prompt_tokens': -1, 'completion_tokens': 4, 'total_tokens': 3}), 'UPSTREAM_USAGE_INVALID'),
    (fake_response(usage={'prompt_tokens': 3, 'completion_tokens': 21, 'total_tokens': 24}), 'UPSTREAM_USAGE_INVALID'),
    (fake_response(usage={'prompt_tokens': 3, 'completion_tokens': 0, 'total_tokens': 3}), 'UPSTREAM_USAGE_INVALID'),
])
def test_malformed_upstream_remains_unknown_and_never_reposts(tmp_path, data, code):
    profile = TextProfile.model_validate(profile_raw(tmp_path))
    calls = []
    gateway = TextModelGateway({profile.id: profile}, tmp_path / 'state',
        transport=httpx.MockTransport(lambda request: calls.append(request) or httpx.Response(200, json=data)))
    result = gateway.generate(envelope(profile))
    assert result['state'] == 'unknown' and result['error_code'] == code
    assert result['text'] is None and result['usage'] is None
    assert gateway.generate(envelope(profile)) == result
    assert len(calls) == 1


@pytest.mark.parametrize(('response', 'code'), [
    (lambda: httpx.Response(302, headers={'Location': 'https://evil.example/v1'}), 'UPSTREAM_REJECTED'),
    (lambda: httpx.Response(429, text='secret vendor error body'), 'UPSTREAM_REJECTED'),
    (lambda: httpx.Response(200, content=b'not-json'), 'UPSTREAM_ACCEPTANCE_UNKNOWN'),
    (lambda: httpx.Response(200, content=b'x' * 1048577), 'UPSTREAM_RESPONSE_LIMIT'),
])
def test_redirect_http_error_invalid_json_and_oversize_are_single_dispatch(tmp_path, response, code):
    profile = TextProfile.model_validate(profile_raw(tmp_path))
    calls = []
    gateway = TextModelGateway({profile.id: profile}, tmp_path / 'state',
        transport=httpx.MockTransport(lambda request: calls.append(request) or response()))
    result = gateway.generate(envelope(profile))
    assert result['state'] == 'unknown' and result['error_code'] == code
    assert 'secret vendor error body' not in json.dumps(result)
    assert gateway.generate(envelope(profile)) == result
    assert len(calls) == 1


def test_total_deadline_bounds_a_trickling_upstream_response(tmp_path):
    profile = TextProfile.model_validate(profile_raw(tmp_path, timeout_seconds=1))
    calls = []
    closed = []

    class Trickle(httpx.AsyncByteStream):
        async def __aiter__(self):
            for _ in range(100):
                await asyncio.sleep(0.2)
                yield b' '

        async def aclose(self):
            closed.append(True)

    async def respond(request):
        calls.append(request)
        return httpx.Response(200, stream=Trickle())

    gateway = TextModelGateway({profile.id: profile}, tmp_path / 'state',
        transport=httpx.MockTransport(respond))
    started = time.monotonic()
    result = gateway.generate(envelope(profile))
    assert time.monotonic() - started < 3
    assert result['state'] == 'unknown' and result['error_code'] == 'UPSTREAM_ACCEPTANCE_UNKNOWN'
    assert closed == [True]
    assert gateway.generate(envelope(profile)) == result
    assert len(calls) == 1


def test_text_result_size_limit_rejects_without_publishing_partial_text(tmp_path):
    profile = TextProfile.model_validate(profile_raw(tmp_path))
    data = fake_response(choices=[{
        'message': {'role': 'assistant', 'content': 'x' * 262145}, 'finish_reason': 'stop'}])
    gateway = TextModelGateway({profile.id: profile}, tmp_path / 'state',
        transport=httpx.MockTransport(lambda request: httpx.Response(200, json=data)))
    result = gateway.generate(envelope(profile))
    assert result['state'] == 'unknown' and result['error_code'] == 'UPSTREAM_RESPONSE_INVALID'
    assert result['text'] is None
