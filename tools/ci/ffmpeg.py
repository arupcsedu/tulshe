"""Acquire CI FFmpeg from fixed sources with caller-independent checksum pins."""
from __future__ import annotations

import argparse
import ctypes
from dataclasses import dataclass
import errno
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import stat
import subprocess
import tarfile
import tempfile

DIRECTORY = 'ffmpeg-7.0.2-amd64-static'
URLS = (
    'https://github.com/publicala/ffmpeg-static/releases/download/v7.0.2/' + DIRECTORY + '.tar.xz',
    'https://johnvansickle.com/ffmpeg/releases/' + DIRECTORY + '.tar.xz',
)
MAX_ARCHIVE_BYTES = 128 * 1024 * 1024
MAX_BINARY_BYTES = 128 * 1024 * 1024
MAX_MEMBERS = 4096
MAX_UNPACKED_BYTES = 512 * 1024 * 1024
FETCH_TIMEOUT_SECONDS = 90


@dataclass(frozen=True)
class _Pins:
    archive: str
    ffmpeg: str
    ffprobe: str


PINS = _Pins(
    'abda8d77ce8309141f83ab8edf0596834087c52467f6badf376a6a2a4c87cf67',
    'e7e7fb30477f717e6f55f9180a70386c62677ef8a4d4d1a5d948f4098aa3eb99',
    '4f231a1960d83e403d08f7971e271707bec278a9ae18e21b8b5b03186668450d',
)


class AcquisitionError(RuntimeError):
    pass


class FetchError(AcquisitionError):
    pass


def _download(url: str, destination: Path) -> None:
    try:
        subprocess.run([
            'curl', '--disable', '--fail', '--silent', '--show-error', '--location',
            '--proto', '=https', '--proto-redir', '=https', '--max-redirs', '3',
            '--connect-timeout', '10', '--max-time', '60', '--retry', '1',
            '--retry-delay', '1', '--retry-max-time', '75',
            '--max-filesize', str(MAX_ARCHIVE_BYTES), url, '--output', str(destination),
        ], check=True, timeout=FETCH_TIMEOUT_SECONDS)
    except (subprocess.SubprocessError, OSError) as error:
        raise FetchError('FFmpeg source could not be fetched within its bounded retry budget') from error


def _sha256(path: Path, *, binary: bool = False) -> str:
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(descriptor, 'rb') as stream:
        before = os.fstat(stream.fileno())
        maximum = MAX_BINARY_BYTES if binary else MAX_ARCHIVE_BYTES
        if (not stat.S_ISREG(before.st_mode) or before.st_size > maximum
                or (binary and not before.st_mode & 0o111)):
            raise AcquisitionError('FFmpeg artifact must be a bounded regular executable file')
        digest = hashlib.file_digest(stream, 'sha256').hexdigest()
        after = os.fstat(stream.fileno())
    current = path.lstat()
    identity = lambda value: (value.st_dev, value.st_ino, value.st_size, value.st_mtime_ns)
    if identity(before) != identity(after) or identity(after) != identity(current):
        raise AcquisitionError('FFmpeg artifact changed during verification')
    return digest


def _verify_cache(target: Path, pins: _Pins, observation: dict | None = None) -> None:
    if not stat.S_ISDIR(target.lstat().st_mode):
        raise AcquisitionError('Cached FFmpeg directory must not be a link or another file type')
    for name in ('ffmpeg', 'ffprobe'):
        digest = _sha256(target / name, binary=True)
        if observation is not None:
            observation['binary_sha256'][name] = digest
        if digest != getattr(pins, name):
            raise AcquisitionError('Cached FFmpeg binaries do not match the frozen checksums')


def _unpack(archive: Path, stage: Path) -> Path:
    """Inspect every bounded member, then copy only the two regular binaries."""
    target = stage / DIRECTORY
    target.mkdir(mode=0o755)
    with tarfile.open(archive, mode='r:xz') as source:
        seen = set()
        selected = {}
        unpacked = 0
        for index, member in enumerate(source):
            name = member.name.rstrip('/')
            parts = name.split('/')
            if (index >= MAX_MEMBERS or len(name) > 512 or '\\' in name
                    or any(part in {'', '.', '..'} for part in parts)
                    or PurePosixPath(name).is_absolute() or parts[0] != DIRECTORY
                    or name in seen or not (member.isfile() or member.isdir())):
                raise AcquisitionError('FFmpeg archive contains an unsafe or excessive member')
            seen.add(name)
            unpacked += member.size
            if unpacked > MAX_UNPACKED_BYTES:
                raise AcquisitionError('FFmpeg archive exceeds its unpacked size bound')
            if name in {DIRECTORY + '/ffmpeg', DIRECTORY + '/ffprobe'}:
                if not member.isfile() or not member.mode & 0o111 or member.size > MAX_BINARY_BYTES:
                    raise AcquisitionError('FFmpeg archive binary is not a bounded regular executable')
                selected[parts[-1]] = member
        if set(selected) != {'ffmpeg', 'ffprobe'}:
            raise AcquisitionError('FFmpeg archive is missing a required binary')
        for name, member in selected.items():
            stream = source.extractfile(member)
            if stream is None:
                raise AcquisitionError('FFmpeg archive binary could not be read')
            with stream, (target / name).open('xb') as output:
                shutil.copyfileobj(stream, output, length=1024 * 1024)
            (target / name).chmod(0o755)
    return target


def _publish(source: Path, target: Path) -> None:
    # Linux CI needs atomic no-replace semantics, including an existing empty
    # directory appearing during the fetch. Plain rename can replace that path.
    libc = ctypes.CDLL(None, use_errno=True)
    rename = getattr(libc, 'renameat2', None)
    if rename is None:
        raise AcquisitionError('Atomic no-replace FFmpeg installation is unavailable')
    rename.argtypes = (ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint)
    rename.restype = ctypes.c_int
    if rename(-100, os.fsencode(source), -100, os.fsencode(target), 1):
        code = ctypes.get_errno()
        if code in {errno.EEXIST, errno.ENOTEMPTY}:
            raise AcquisitionError('FFmpeg cache appeared during acquisition; it was not replaced')
        raise OSError(code, os.strerror(code))


def _acquire(tools: Path, pins: _Pins, fetch, observation: dict | None = None) -> Path:
    """Internal trusted-fixture seam; CLI and ensure_ffmpeg always use PINS."""
    tools = Path(tools)
    if not tools.exists():
        tools.mkdir(mode=0o755)
    if not stat.S_ISDIR(tools.lstat().st_mode):
        raise AcquisitionError('CI tools directory must not be a link or another file type')
    target = tools / DIRECTORY
    if os.path.lexists(target):
        if observation is not None:
            observation['cache_state'] = 'invalid'
        _verify_cache(target, pins, observation)
        if observation is not None:
            observation['cache_state'] = 'valid'
        return target
    if observation is not None:
        observation['cache_state'] = 'absent'
    with tempfile.TemporaryDirectory(prefix='.ffmpeg-acquire-', dir=tools) as temporary:
        stage = Path(temporary)
        archive = stage / 'ffmpeg.tar.xz'
        for index, url in enumerate(URLS):
            attempt = {'url': url, 'fetch_state': 'started'}
            if observation is not None:
                observation['attempts'].append(attempt)
            try:
                fetch(url, archive)
                attempt['fetch_state'] = 'fetched'
                break
            except FetchError as error:
                attempt.update(fetch_state='failed', error_class=type(error).__name__)
                archive.unlink(missing_ok=True)
                if index == len(URLS) - 1:
                    raise
        archive_digest = _sha256(archive)
        if observation is not None:
            observation['archive_sha256'] = archive_digest
        if archive_digest != pins.archive:
            raise AcquisitionError('Downloaded FFmpeg archive does not match the frozen checksum')
        candidate = _unpack(archive, stage)
        _verify_cache(candidate, pins, observation)
        _publish(candidate, target)
    return target


def ensure_ffmpeg(tools: Path, *, observation: dict | None = None) -> Path:
    try:
        return _acquire(tools, PINS, _download, observation)
    except (OSError, tarfile.TarError, EOFError) as error:
        raise AcquisitionError('FFmpeg acquisition failed; cached binaries were not replaced') from error


def _checkout_guard(root: Path) -> None:
    if (os.path.lexists(root / '.data/runtime-env.json')
            or any((root / part).is_symlink()
                   for part in ('.data', '.venv', '.tools', 'apps/web/node_modules'))):
        raise AcquisitionError('Use a clean checkout; FFmpeg acquisition never modifies a configured application')


def _report_directory(root: Path) -> Path:
    current = root
    for part in ('.data', 'ci', 'reports'):
        current = current / part
        if not os.path.lexists(current):
            current.mkdir(mode=0o755)
        if not stat.S_ISDIR(current.lstat().st_mode):
            raise AcquisitionError('FFmpeg acquisition report directory must not be a link')
    return current


def _write_report(directory: Path, report: dict) -> None:
    descriptor, name = tempfile.mkstemp(prefix='.ffmpeg-bootstrap-', dir=directory)
    temporary = Path(name)
    try:
        with os.fdopen(descriptor, 'w') as stream:
            json.dump(report, stream, sort_keys=True, indent=2)
            stream.write('\n')
        os.replace(temporary, directory / 'ffmpeg-bootstrap.json')
    finally:
        temporary.unlink(missing_ok=True)


def main() -> None:
    argparse.ArgumentParser(description=__doc__).parse_args()
    root = Path(__file__).resolve().parents[2]
    # This must precede report-directory creation as well as acquisition.
    _checkout_guard(root)
    directory = _report_directory(root)
    report = {'schema_version': 1, 'passed': False, 'cache_state': 'unknown',
              'attempts': [], 'archive_sha256': None, 'binary_sha256': {},
              'expected_sha256': {'archive': PINS.archive, 'ffmpeg': PINS.ffmpeg, 'ffprobe': PINS.ffprobe}}
    try:
        ensure_ffmpeg(root / '.tools', observation=report)
    except AcquisitionError as error:
        report['error_class'] = type(error).__name__
        _write_report(directory, report)
        raise SystemExit(str(error)) from error
    report['passed'] = True
    _write_report(directory, report)


if __name__ == '__main__':
    try:
        main()
    except AcquisitionError as error:
        raise SystemExit(str(error)) from error
