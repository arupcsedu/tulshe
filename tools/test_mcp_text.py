"""CLI envelope checks and no-resubmit recovery, without any model/network call."""
import argparse
import asyncio
from contextlib import asynccontextmanager
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace

import pytest


spec = importlib.util.spec_from_file_location('mcp_text_cli', Path(__file__).with_name('mcp-text.py'))
cli = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cli)


@pytest.mark.parametrize('url', [
    'http://127.0.0.1:8110/mcp', 'http://localhost:8110/mcp',
    'http://[::1]:8110/mcp', 'https://approved.example/mcp',
])
def test_allowed_private_or_tls_endpoint(url):
    assert cli.endpoint(url) == url


@pytest.mark.parametrize('url', [
    'http://external.example/mcp', 'http://192.168.1.2/mcp', 'http://localhost.evil/mcp',
    'https://user:secret@example.test/mcp', 'https://example.test/mcp?token=secret',
    'https://example.test/mcp#secret', 'file:///tmp/server',
    'http://127.0.0.1:0/mcp', 'https://example.test:65536/mcp',
    'http://127.0.0.1/\nmcp',
])
def test_endpoint_rejects_remote_plaintext_credential_and_ambiguous_urls(url):
    with pytest.raises(argparse.ArgumentTypeError):
        cli.endpoint(url)


def test_private_key_refuses_world_permissions_and_symlink(tmp_path):
    token = tmp_path / 'service.token'
    token.write_text('synthetic-private-service-key-32-characters\n')
    token.chmod(0o600)
    assert cli.private_token(str(token)) == token.read_text().strip()
    linked = tmp_path / 'linked.token'
    linked.symlink_to(token)
    with pytest.raises(cli.ClientError):
        cli.private_token(str(linked))
    token.chmod(0o644)
    with pytest.raises(cli.ClientError):
        cli.private_token(str(token))


@pytest.mark.parametrize('value', ['0', '661', 'True', '1.5', '-1'])
def test_timeout_is_bounded(value):
    with pytest.raises(argparse.ArgumentTypeError):
        cli.timeout_limit(value)


def test_default_read_timeout_covers_maximum_model_deadline():
    options = cli.parser().parse_args(['--service-token-file', '/unused/service.token', 'discover'])
    assert options.timeout_seconds == 660


def test_output_is_private_sanitized_and_never_replaced(tmp_path, capsys):
    path = tmp_path / 'evidence.json'
    cli.write_evidence({'answer': 'secret https://example.test/key /raid/arup/private/file'},
                       str(path), ('secret',))
    written = json.loads(path.read_text())
    assert written == {'answer': '[redacted] [redacted-url] [redacted-path]'}
    assert path.stat().st_mode & 0o777 == 0o600
    assert 'secret' not in capsys.readouterr().out
    with pytest.raises(cli.ClientError):
        cli.write_evidence({'answer': 'replacement'}, str(path))
    assert json.loads(path.read_text()) == written


def args():
    return SimpleNamespace(command='generate', url='http://127.0.0.1:8110/mcp',
        profile_id='approved-text', workspace_id='smoke-workspace', request_id='smoke-001',
        prompt='Reply with exactly: MCP connection verified.', max_output_tokens=32)


def profile():
    return {'id': 'approved-text', 'label': 'Approved model', 'model_id': 'model-request-alias',
        'profile_sha256': 'a' * 64, 'region': 'local', 'retention_policy': 'No supplier transfer',
        'max_input_chars': 8000, 'max_output_tokens': 64,
        'expires_at': (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()}


def completed():
    return {'schema_version': '1.0.0', 'request_id': 'smoke-001', 'workspace_id': 'smoke-workspace',
        'profile_id': 'approved-text', 'model_id': 'model-returned-version-alias', 'state': 'completed',
        'text': 'MCP connection verified.',
        'usage': {'prompt_tokens': 11, 'completion_tokens': 5, 'total_tokens': 16}}


def unknown():
    return {'schema_version': '1.0.0', 'request_id': 'smoke-001', 'workspace_id': 'smoke-workspace',
        'profile_id': 'approved-text', 'state': 'unknown', 'error_code': 'ACCEPTANCE_UNKNOWN',
        'text': None, 'usage': None}


@pytest.mark.parametrize('mutate', [
    lambda value: value.update(text=None, usage=None, error_code='RESPONSE_EXPIRED'),
    lambda value: value.update(workspace_id='foreign'),
    lambda value: value['usage'].update(completion_tokens=True),
    lambda value: value['usage'].update(total_tokens=99),
    lambda value: value['usage'].update(completion_tokens=33, total_tokens=44),
    lambda value: value.update(profile_id='changed-profile'),
])
def test_completed_requires_exact_scope_text_and_real_bounded_usage(mutate):
    value = completed()
    mutate(value)
    with pytest.raises(cli.ClientError):
        cli.generation_value(value, args(), profile())


def test_returned_alias_and_unknown_tombstone_are_valid_but_distinct():
    assert cli.generation_value(completed(), args(), profile())['answer'] == 'MCP connection verified.'
    assert cli.generation_value(unknown(), args(), profile())['state'] == 'unknown'


def fixture_session(monkeypatch, generate, status):
    calls = []
    class Session:
        async def list_tools(self):
            return SimpleNamespace(tools=[SimpleNamespace(name=name) for name in
                ('model.capabilities.v1', 'text.generate.v1', 'generation.status.v1')])
        async def call_tool(self, name, parameters):
            calls.append((name, deepcopy(parameters)))
            if name == 'model.capabilities.v1':
                value = {'schema_version': '1.0.0', 'models': [profile()]}
            elif name == 'text.generate.v1':
                if isinstance(generate, Exception):
                    raise generate
                value = generate
            else:
                if isinstance(status, Exception):
                    raise status
                value = status
            return SimpleNamespace(structuredContent=deepcopy(value), isError=False)
    @asynccontextmanager
    async def connection(_args, _token):
        yield Session(), '2025-06-18'
    monkeypatch.setattr(cli, 'session_for', connection)
    return calls


def test_one_completed_prompt_with_pinned_consent_and_no_status_call(monkeypatch):
    calls = fixture_session(monkeypatch, completed(), RuntimeError('unexpected status'))
    value = asyncio.run(cli.execute(args(), 'not-a-real-token'))
    assert value['completed_prompt_verified'] is True
    assert value['generation_submit_calls'] == 1
    assert value['status_recovery_calls'] == 0
    assert [name for name, _ in calls].count('text.generate.v1') == 1
    envelope = next(value['envelope'] for name, value in calls if name == 'text.generate.v1')
    assert envelope['consent'] == {'accepted': True, 'profile_sha256': 'a' * 64}


@pytest.mark.parametrize('reply', [TimeoutError('lost reply'), unknown()])
def test_lost_or_unknown_reply_recovers_completed_original_by_status_only(monkeypatch, reply):
    calls = fixture_session(monkeypatch, reply, completed())
    value = asyncio.run(cli.execute(args(), 'not-a-real-token'))
    assert value['completed_prompt_verified'] is True
    assert value['result']['answer'] == 'MCP connection verified.'
    assert value['status_recovery_calls'] == 1
    assert [name for name, _ in calls].count('text.generate.v1') == 1
    assert [name for name, _ in calls].count('generation.status.v1') == 1
    assert value['automatic_generation_resubmissions'] == 0


def test_ambiguous_status_stays_unknown_and_never_resubmits(monkeypatch):
    calls = fixture_session(monkeypatch, TimeoutError('lost reply'), TimeoutError('lost status'))
    value = asyncio.run(cli.execute(args(), 'not-a-real-token'))
    assert value['connection_verified'] is False
    assert value['completed_prompt_verified'] is False
    assert value['result']['state'] == 'unknown'
    assert [name for name, _ in calls].count('text.generate.v1') == 1
    assert [name for name, _ in calls].count('generation.status.v1') == 1


def test_status_command_never_submits_or_discovers(monkeypatch):
    calls = fixture_session(monkeypatch, RuntimeError('forbidden generation'), completed())
    options = args()
    options.command = 'status'
    value = asyncio.run(cli.execute(options, 'not-a-real-token'))
    assert value['connection_verified'] is True
    assert [name for name, _ in calls] == ['generation.status.v1']


def test_profile_miss_fails_before_generation(monkeypatch):
    calls = fixture_session(monkeypatch, completed(), completed())
    options = args()
    options.profile_id = 'unknown-profile'
    with pytest.raises(cli.ClientError):
        asyncio.run(cli.execute(options, 'not-a-real-token'))
    assert [name for name, _ in calls] == ['model.capabilities.v1']
