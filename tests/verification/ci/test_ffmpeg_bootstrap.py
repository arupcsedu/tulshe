"""Real hashing and bounded filesystem/fetch transitions for CI FFmpeg."""
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile

import pytest

from tools.ci import ffmpeg as acquisition


def digest(value):
    return hashlib.sha256(value).hexdigest()


def archive_bytes(extra=(), *, duplicate=False, omit=None, executable=True):
    output = io.BytesIO()
    with tarfile.open(fileobj=output, mode='w:xz') as archive:
        directory = tarfile.TarInfo(acquisition.DIRECTORY)
        directory.type = tarfile.DIRTYPE
        directory.mode = 0o755
        archive.addfile(directory)
        for name, content in [('ffmpeg', b'fixed test ffmpeg'), ('ffprobe', b'fixed test ffprobe')]:
            if name == omit:
                continue
            member = tarfile.TarInfo(acquisition.DIRECTORY + '/' + name)
            member.mode = 0o755 if executable else 0o644
            member.size = len(content)
            archive.addfile(member, io.BytesIO(content))
            if duplicate and name == 'ffmpeg':
                archive.addfile(member, io.BytesIO(content))
        for member in extra:
            archive.addfile(member)
    return output.getvalue()


@pytest.fixture
def fixture(tmp_path):
    tools = tmp_path / 'tools with spaces'
    tools.mkdir()
    data = archive_bytes()
    # Trusted test-only pins are computed from actual fixture bytes. Public
    # ensure_ffmpeg and the CLI have no pin/schema/URL override interface.
    pins = acquisition._Pins(digest(data), digest(b'fixed test ffmpeg'), digest(b'fixed test ffprobe'))
    return tools, data, pins


def fetch_bytes(data, calls=None):
    def fetch(url, destination):
        if calls is not None:
            calls.append(url)
        destination.write_bytes(data)
    return fetch


def cache(tools):
    target = tools / acquisition.DIRECTORY
    target.mkdir()
    for name in ('ffmpeg', 'ffprobe'):
        path = target / name
        path.write_bytes(('fixed test ' + name).encode())
        path.chmod(0o755)
    return target


def test_production_authority_remains_exact_and_has_no_cli_override():
    assert acquisition.PINS == acquisition._Pins(
        'abda8d77ce8309141f83ab8edf0596834087c52467f6badf376a6a2a4c87cf67',
        'e7e7fb30477f717e6f55f9180a70386c62677ef8a4d4d1a5d948f4098aa3eb99',
        '4f231a1960d83e403d08f7971e271707bec278a9ae18e21b8b5b03186668450d')
    assert acquisition.URLS == (
        'https://github.com/publicala/ffmpeg-static/releases/download/v7.0.2/ffmpeg-7.0.2-amd64-static.tar.xz',
        'https://johnvansickle.com/ffmpeg/releases/ffmpeg-7.0.2-amd64-static.tar.xz')
    with pytest.raises(TypeError):
        acquisition.ensure_ffmpeg(Path('/unused'), pins=acquisition.PINS)


def test_mirror_first_exact_success_and_private_temporary_cleanup(fixture):
    tools, data, pins = fixture
    calls = []
    target = acquisition._acquire(tools, pins, fetch_bytes(data, calls))
    assert calls == [acquisition.URLS[0]]
    assert target == tools / acquisition.DIRECTORY
    assert (target / 'ffmpeg').read_bytes() == b'fixed test ffmpeg'
    assert (target / 'ffprobe').stat().st_mode & 0o111
    assert set(tools.iterdir()) == {target}


def test_network_failure_discards_partial_and_falls_back(fixture):
    tools, data, pins = fixture
    calls = []
    def fetch(url, destination):
        calls.append(url)
        if len(calls) == 1:
            destination.write_bytes(b'partial download')
            raise acquisition.FetchError('injected bounded connection failure')
        assert not destination.exists()
        destination.write_bytes(data)
    acquisition._acquire(tools, pins, fetch)
    assert calls == list(acquisition.URLS)
    assert not list(tools.glob('.ffmpeg-acquire-*'))


def test_all_fetch_failures_preserve_unrelated_paths_and_remove_staging(fixture):
    tools, _, pins = fixture
    sentinel = tools / 'unrelated data'
    sentinel.write_text('keep')
    calls = []
    def fetch(url, destination):
        calls.append(url)
        destination.write_bytes(b'partial')
        raise acquisition.FetchError('injected timeout')
    with pytest.raises(acquisition.FetchError):
        acquisition._acquire(tools, pins, fetch)
    assert calls == list(acquisition.URLS)
    assert list(tools.iterdir()) == [sentinel]
    assert sentinel.read_text() == 'keep'


def test_archive_digest_mismatch_never_extracts_or_falls_back(tmp_path, monkeypatch):
    tools = tmp_path / 'tools'
    calls = []
    monkeypatch.setattr(acquisition, '_download', fetch_bytes(b'wrong archive', calls))
    def no_unpack(*args):
        raise AssertionError('No extraction is allowed before archive verification')
    monkeypatch.setattr(acquisition, '_unpack', no_unpack)
    with pytest.raises(acquisition.AcquisitionError, match='archive.*checksum'):
        acquisition.ensure_ffmpeg(tools)
    assert calls == [acquisition.URLS[0]]
    assert list(tools.iterdir()) == []


def test_valid_existing_cache_performs_zero_fetches(fixture):
    tools, _, pins = fixture
    target = cache(tools)
    def no_fetch(*args):
        raise AssertionError('Valid cached bytes require no network')
    assert acquisition._acquire(tools, pins, no_fetch) == target


@pytest.mark.parametrize('problem', ['ffmpeg', 'ffprobe', 'missing', 'nonexec', 'binary-link', 'directory-link', 'target-file'])
def test_invalid_existing_cache_is_never_replaced_or_fetched(fixture, problem):
    tools, _, pins = fixture
    target = cache(tools)
    if problem in ('ffmpeg', 'ffprobe'):
        (target / problem).write_bytes(b'changed cached bytes')
    elif problem == 'missing':
        (target / 'ffprobe').unlink()
    elif problem == 'nonexec':
        (target / 'ffprobe').chmod(0o644)
    elif problem == 'binary-link':
        (target / 'ffprobe').unlink()
        (target / 'ffprobe').symlink_to(target / 'ffmpeg')
    else:
        shutil.rmtree(target)
        if problem == 'directory-link':
            target.symlink_to(tools.parent, target_is_directory=True)
        else:
            target.write_text('preserve invalid target')
    before = sorted(str(p.relative_to(tools)) for p in tools.rglob('*'))
    def no_fetch(*args):
        raise AssertionError('Invalid cached paths must fail before any fetch')
    with pytest.raises((acquisition.AcquisitionError, OSError)):
        acquisition._acquire(tools, pins, no_fetch)
    assert sorted(str(p.relative_to(tools)) for p in tools.rglob('*')) == before
    assert not list(tools.glob('.ffmpeg-acquire-*'))


def test_fifo_cache_check_fails_promptly_without_waiting_for_a_writer(tmp_path):
    fifo = tmp_path / 'ffmpeg'
    os.mkfifo(fifo, mode=0o700)
    code = "from pathlib import Path; from tools.ci.ffmpeg import _sha256, AcquisitionError\ntry: _sha256(Path(__import__('sys').argv[1]),binary=True)\nexcept AcquisitionError: raise SystemExit(0)\nraise SystemExit(1)"
    result = subprocess.run([sys.executable, '-c', code, str(fifo)], cwd=Path(__file__).resolve().parents[3], timeout=3)
    assert result.returncode == 0
    assert fifo.is_fifo()


def test_correct_archive_with_wrong_binary_pin_is_not_published(fixture):
    tools, data, pins = fixture
    wrong = acquisition._Pins(pins.archive, pins.ffmpeg, digest(b'other ffprobe bytes'))
    with pytest.raises(acquisition.AcquisitionError, match='binaries.*checksums'):
        acquisition._acquire(tools, wrong, fetch_bytes(data))
    assert list(tools.iterdir()) == []


@pytest.mark.parametrize('problem', ['traversal', 'absolute', 'symlink', 'hardlink', 'fifo', 'duplicate', 'missing', 'nonexec'])
def test_hash_verified_archive_still_requires_safe_members(fixture, problem):
    tools, _, old_pins = fixture
    extra = []
    if problem in ('traversal', 'absolute'):
        member = tarfile.TarInfo('../escaped' if problem == 'traversal' else '/escaped')
        extra.append(member)
    if problem in ('symlink', 'hardlink', 'fifo'):
        member = tarfile.TarInfo(acquisition.DIRECTORY + '/unsafe')
        member.type = {'symlink': tarfile.SYMTYPE, 'hardlink': tarfile.LNKTYPE, 'fifo': tarfile.FIFOTYPE}[problem]
        member.linkname = '/escaped'
        extra.append(member)
    data = archive_bytes(extra, duplicate=problem == 'duplicate', omit='ffprobe' if problem == 'missing' else None, executable=problem != 'nonexec')
    pins = acquisition._Pins(digest(data), old_pins.ffmpeg, old_pins.ffprobe)
    with pytest.raises(acquisition.AcquisitionError):
        acquisition._acquire(tools, pins, fetch_bytes(data))
    assert list(tools.iterdir()) == []
    assert not (tools.parent / 'escaped').exists()


def test_target_appearing_during_fetch_is_never_replaced(fixture):
    tools, data, pins = fixture
    target = tools / acquisition.DIRECTORY
    def fetch(url, destination):
        target.mkdir()
        (target / 'new owner').write_text('keep')
        destination.write_bytes(data)
    with pytest.raises(acquisition.AcquisitionError, match='appeared'):
        acquisition._acquire(tools, pins, fetch)
    assert (target / 'new owner').read_text() == 'keep'
    assert set(target.iterdir()) == {target / 'new owner'}
    assert not list(tools.glob('.ffmpeg-acquire-*'))


def test_tools_root_symlink_is_rejected_before_fetch(fixture):
    tools, data, pins = fixture
    link = tools.parent / 'tools-alias'
    link.symlink_to(tools, target_is_directory=True)
    with pytest.raises(acquisition.AcquisitionError, match='directory'):
        acquisition._acquire(link, pins, fetch_bytes(data))
    assert list(tools.iterdir()) == []


def test_curl_has_closed_https_redirect_and_time_retry_size_bounds(tmp_path, monkeypatch):
    rows = []
    def run(args, **kwargs):
        rows.append((args, kwargs))
        raise subprocess.TimeoutExpired(args, kwargs['timeout'])
    monkeypatch.setattr(acquisition.subprocess, 'run', run)
    with pytest.raises(acquisition.FetchError):
        acquisition._download(acquisition.URLS[0], tmp_path / 'output')
    args, kwargs = rows[0]
    assert args[:2] == ['curl', '--disable']
    assert args[args.index('--connect-timeout') + 1] == '10'
    assert args[args.index('--max-time') + 1] == '60'
    assert args[args.index('--retry') + 1] == '1'
    assert args[args.index('--retry-max-time') + 1] == '75'
    assert args[args.index('--max-filesize') + 1] == str(acquisition.MAX_ARCHIVE_BYTES)
    assert kwargs == {'check': True, 'timeout': 90}
    assert args[args.index('--proto') + 1] == args[args.index('--proto-redir') + 1] == '=https'


def test_configured_app_cli_guard_precedes_every_mutation(tmp_path):
    helper = tmp_path / 'tools/ci/ffmpeg.py'
    helper.parent.mkdir(parents=True)
    shutil.copyfile(acquisition.__file__, helper)
    (tmp_path / '.data').mkdir()
    (tmp_path / '.data/runtime-env.json').write_text('{"secret":"must never print"}')
    before = sorted(str(p.relative_to(tmp_path)) for p in tmp_path.rglob('*'))
    result = subprocess.run([sys.executable, str(helper)], capture_output=True, text=True, timeout=3)
    assert result.returncode != 0 and 'clean checkout' in result.stderr
    assert 'must never print' not in result.stderr + result.stdout
    assert sorted(str(p.relative_to(tmp_path)) for p in tmp_path.rglob('*')) == before


def test_cli_failure_writes_only_safe_checksum_acquisition_receipt(tmp_path, monkeypatch):
    helper = tmp_path / 'tools/ci/ffmpeg.py'
    helper.parent.mkdir(parents=True)
    monkeypatch.setattr(acquisition, '__file__', str(helper))
    monkeypatch.setattr(sys, 'argv', ['ffmpeg.py'])
    monkeypatch.setattr(acquisition, '_download', fetch_bytes(b'bad archive'))
    with pytest.raises(SystemExit, match='archive.*checksum'):
        acquisition.main()
    report = json.loads((tmp_path / '.data/ci/reports/ffmpeg-bootstrap.json').read_text())
    assert report['passed'] is False and report['cache_state'] == 'absent'
    assert report['archive_sha256'] == digest(b'bad archive')
    assert report['expected_sha256']['archive'] == acquisition.PINS.archive
    assert report['attempts'] == [{'url': acquisition.URLS[0], 'fetch_state': 'fetched'}]
    assert report['error_class'] == 'AcquisitionError'
    assert report['binary_sha256'] == {}
    assert not list((tmp_path / '.tools').iterdir())
    assert not list((tmp_path / '.data/ci/reports').glob('.ffmpeg-bootstrap-*'))


def test_cli_fetch_failures_report_both_fixed_sources_and_error_classes(tmp_path, monkeypatch):
    helper = tmp_path / 'tools/ci/ffmpeg.py'
    helper.parent.mkdir(parents=True)
    monkeypatch.setattr(acquisition, '__file__', str(helper))
    monkeypatch.setattr(sys, 'argv', ['ffmpeg.py'])
    def failure(url, destination):
        destination.write_bytes(b'partial')
        raise acquisition.FetchError('fixed timeout')
    monkeypatch.setattr(acquisition, '_download', failure)
    with pytest.raises(SystemExit, match='timeout'):
        acquisition.main()
    report = json.loads((tmp_path / '.data/ci/reports/ffmpeg-bootstrap.json').read_text())
    assert report['passed'] is False and report['error_class'] == 'FetchError'
    assert report['archive_sha256'] is None and report['binary_sha256'] == {}
    assert report['attempts'] == [{'url': url, 'fetch_state': 'failed', 'error_class': 'FetchError'} for url in acquisition.URLS]
    assert not list((tmp_path / '.tools').iterdir())


def test_cli_invalid_cache_receipt_does_not_fetch_or_replace_bytes(tmp_path, monkeypatch):
    helper = tmp_path / 'tools/ci/ffmpeg.py'
    helper.parent.mkdir(parents=True)
    tools = tmp_path / '.tools'
    tools.mkdir()
    target = cache(tools)
    monkeypatch.setattr(acquisition, '__file__', str(helper))
    monkeypatch.setattr(sys, 'argv', ['ffmpeg.py'])
    def no_fetch(*args):
        raise AssertionError('Invalid cache must not fetch')
    monkeypatch.setattr(acquisition, '_download', no_fetch)
    with pytest.raises(SystemExit, match='Cached FFmpeg'):
        acquisition.main()
    report = json.loads((tmp_path / '.data/ci/reports/ffmpeg-bootstrap.json').read_text())
    assert report['passed'] is False and report['cache_state'] == 'invalid' and report['attempts'] == []
    assert report['binary_sha256'] == {'ffmpeg': digest(b'fixed test ffmpeg')}
    assert (target / 'ffmpeg').read_bytes() == b'fixed test ffmpeg'
    assert (target / 'ffprobe').read_bytes() == b'fixed test ffprobe'


def test_report_directory_symlink_is_rejected_without_outside_write(tmp_path, monkeypatch):
    helper = tmp_path / 'tools/ci/ffmpeg.py'
    helper.parent.mkdir(parents=True)
    (tmp_path / '.data').mkdir()
    outside = tmp_path / 'outside'
    outside.mkdir()
    (tmp_path / '.data/ci').symlink_to(outside, target_is_directory=True)
    monkeypatch.setattr(acquisition, '__file__', str(helper))
    monkeypatch.setattr(sys, 'argv', ['ffmpeg.py'])
    with pytest.raises(acquisition.AcquisitionError, match='report directory'):
        acquisition.main()
    assert list(outside.iterdir()) == []
    assert not (tmp_path / '.tools').exists()
