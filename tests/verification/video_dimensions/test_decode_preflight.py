"""CPU-only preflight custody controls; no Docker, broker or model calls."""
import json
import os
from pathlib import Path
import socket

import pytest

from tests.verification.video_dimensions import decode_preflight as tool


def test_environment_drops_application_provider_proxy_and_gpu_configuration():
    ambient = {'PATH': '/usr/bin', 'HOME': '/synthetic-home',
               'DATABASE_URL': 'synthetic-not-a-dsn', 'OPENAI_API_KEY': 'synthetic-secret',
               'TULSHE_STORY_VIDEO_RUNTIME_FILE': '/unapproved-runtime',
               'HTTP_PROXY': 'http://unapproved.test', 'CUDA_VISIBLE_DEVICES': '0,4',
               'NVIDIA_VISIBLE_DEVICES': 'all'}
    result = tool.clean_environment(ambient)
    assert not {'DATABASE_URL', 'OPENAI_API_KEY', 'TULSHE_STORY_VIDEO_RUNTIME_FILE', 'HTTP_PROXY'} & result.keys()
    assert result['CUDA_VISIBLE_DEVICES'] == '' and result['NVIDIA_VISIBLE_DEVICES'] == 'void'
    assert result['PATH'] == '/usr/bin' and result['HOME'] == '/synthetic-home'


@pytest.fixture
def broker(tmp_path):
    directory = tmp_path / 'broker'
    directory.mkdir(mode=0o700)
    token = directory / 'token'
    token.write_text('synthetic-private-token-' + 'x' * 40)
    token.chmod(0o600)
    with socket.socket(socket.AF_UNIX) as server:
        server.bind(str(directory / 'broker.sock'))
        yield directory


def test_private_owned_socket_and_token_do_not_require_a_pid_record(broker):
    directory, token, socket = tool.broker_boundary(broker)
    assert (directory, token, socket) == (broker, broker / 'token', broker / 'broker.sock')
    assert tool.broker_identity(broker) == {'pid_record_present': False}


@pytest.mark.parametrize('change', ['directory_public', 'token_public', 'token_symlink', 'socket_regular'])
def test_untrusted_broker_boundary_is_rejected(broker, change):
    if change == 'directory_public':
        broker.chmod(0o755)
    elif change == 'token_public':
        (broker / 'token').chmod(0o644)
    elif change == 'token_symlink':
        original = broker / 'token-original'
        (broker / 'token').rename(original)
        (broker / 'token').symlink_to(original)
    else:
        (broker / 'broker.sock').unlink()
        (broker / 'broker.sock').write_bytes(b'not a socket')
    with pytest.raises(ValueError):
        tool.broker_boundary(broker)


def test_optional_pid_receipt_cannot_claim_different_process_start(broker):
    (broker / 'pid').write_text(str(os.getpid()))
    (broker / 'pid').chmod(0o600)
    identity = tool.broker_identity(broker)
    (broker / 'ownership.json').write_text(json.dumps({'pid': os.getpid(), 'start_ticks': 'wrong'}))
    (broker / 'ownership.json').chmod(0o600)
    assert identity['pid'] == os.getpid() and identity['start_ticks'].isdecimal()
    with pytest.raises(ValueError):
        tool.broker_identity(broker)


def test_optional_ownership_receipt_is_checked_without_pid_file(broker):
    receipt = broker / 'ownership.json'
    receipt.write_text(json.dumps({'pid': os.getpid(), 'start_ticks': 'wrong'}))
    receipt.chmod(0o600)
    with pytest.raises(ValueError):
        tool.broker_identity(broker)


def owner_receipt(broker, name='owner.json'):
    (broker / 'pid').write_text(str(os.getpid()))
    (broker / 'pid').chmod(0o600)
    identity = tool.broker_identity(broker)
    value = {'pid': identity['pid'], 'start_ticks': identity['start_ticks'],
             'source_sha256': identity['source_sha256_observed']}
    path = broker / name
    path.write_text(json.dumps(value))
    path.chmod(0o600)
    return path, value


@pytest.mark.parametrize('name', ['owner.json', 'ownership.json'])
def test_managed_or_legacy_owner_receipt_matches_pid_ticks_and_sources(broker, name):
    path, value = owner_receipt(broker, name)
    identity = tool.broker_identity(broker)
    assert identity['pid'] == value['pid'] and identity['start_ticks'] == value['start_ticks']
    assert identity['ownership_receipt_name'] == name
    assert identity['ownership_receipt_sha256'] == tool.checksum(path)
    assert identity['source_sha256_observed'] == value['source_sha256']


def test_identical_owner_aliases_choose_canonical_managed_receipt(broker):
    managed, value = owner_receipt(broker)
    legacy = broker / 'ownership.json'
    legacy.write_text(json.dumps(value, indent=2))
    legacy.chmod(0o600)
    identity = tool.broker_identity(broker)
    assert identity['ownership_receipt_name'] == 'owner.json'
    assert identity['ownership_receipts_sha256'] == {
        'owner.json': tool.checksum(managed), 'ownership.json': tool.checksum(legacy)}


def test_conflicting_owner_aliases_are_rejected(broker):
    _managed, value = owner_receipt(broker)
    legacy = broker / 'ownership.json'
    legacy.write_text(json.dumps({**value, 'unmatched_receipt_field': True}))
    legacy.chmod(0o600)
    with pytest.raises(ValueError, match='Conflicting'):
        tool.broker_identity(broker)


def test_managed_owner_cannot_change_source_hash(broker):
    path, value = owner_receipt(broker)
    path.write_text(json.dumps({**value, 'source_sha256': {'unapproved': '0' * 64}}))
    with pytest.raises(ValueError, match='source receipt changed'):
        tool.broker_identity(broker)


def test_relative_or_symlink_paths_are_not_canonical(tmp_path):
    with pytest.raises(ValueError):
        tool.canonical(Path('relative-output'), 'Output')
    original = tmp_path / 'original'
    original.mkdir()
    alias = tmp_path / 'alias'
    alias.symlink_to(original)
    with pytest.raises(ValueError):
        tool.canonical(alias, 'Output')


def test_existing_output_is_never_replaced(tmp_path, capsys):
    marker = tmp_path / 'retained.json'
    marker.write_text('retained evidence')
    with pytest.raises(SystemExit) as error:
        tool.main(['--output', str(tmp_path)])
    assert error.value.code == 2 and marker.read_text() == 'retained evidence'
    assert not (tmp_path / 'result.json').exists() and not capsys.readouterr().out


def test_invalid_boundary_retains_failure_without_decoder_calls(tmp_path, capsys):
    output = tmp_path / 'fresh-evidence'
    assert tool.main(['--output', str(output), '--broker-directory', str(tmp_path / 'missing-broker')]) == 1
    public = json.loads(capsys.readouterr().out)
    retained = json.loads((output / 'result.json').read_text())
    assert public == {'passed': False, 'formats_passed': 0, 'filter_matrix_passed': 0,
                      'result_path': str(output / 'result.json')}
    assert retained['native_generation_calls'] == 0 and retained['gpu_calls'] is False
    assert retained['formats'] == [] and retained['error_class'] == 'FileNotFoundError'
