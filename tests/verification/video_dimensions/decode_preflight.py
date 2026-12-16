#!/usr/bin/env python3
"""Check the existing CPU decoder broker before spending native GPU time.

Only self-created color/tone clips enter the decoder. No model, application
database, provider, broker restart or GPU activation is used. Failed evidence
is retained; a subsequent invocation requires a different output directory.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[3]
BROKER_SOURCES = tuple('services/asset_processing/' + name for name in
                       ('broker.py', 'client.py', 'recipes.py'))
MAX_BYTES = 64 * 1024 * 1024


def utc():
    return datetime.now(timezone.utc).isoformat()


def checksum(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def canonical(value, label):
    path = Path(value)
    if not path.is_absolute() or path != path.resolve():
        raise ValueError(label + ' must be an absolute canonical path')
    return path


def regular(path, *, private=False, maximum=65536):
    info = path.lstat()
    if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
            or info.st_nlink != 1 or not 0 < info.st_size <= maximum
            or info.st_mode & (0o077 if private else 0o022)):
        raise ValueError('An owned bounded regular configuration file is required')
    return info


def broker_boundary(directory):
    directory = canonical(directory, 'Broker directory')
    info = directory.lstat()
    if (not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid()
            or info.st_mode & 0o077):
        raise ValueError('The broker directory must be owned and private (0700)')
    token, socket = directory / 'token', directory / 'broker.sock'
    token_info = regular(token, private=True, maximum=4096)
    if token_info.st_size < 32:
        raise ValueError('A bounded existing private service token is required')
    socket_info = socket.lstat()
    if not stat.S_ISSOCK(socket_info.st_mode) or socket_info.st_uid != os.getuid():
        raise ValueError('An owned broker Unix socket is required')
    return directory, token, socket


def broker_identity(directory):
    """Observe optional PID/source receipts without requiring Linux procfs setup."""
    result = {'pid_record_present': (directory / 'pid').exists()}
    receipts = []
    for name in ('owner.json', 'ownership.json'):
        receipt = directory / name
        if not receipt.exists() and not receipt.is_symlink():
            continue
        regular(receipt, private=True)
        value = json.loads(receipt.read_text())
        if type(value) is not dict or type(value.get('pid')) is not int:
            raise ValueError('Invalid optional broker ownership receipt')
        receipts.append((receipt, value))
    if len(receipts) == 2 and receipts[0][1] != receipts[1][1]:
        raise ValueError('Conflicting broker ownership receipts')
    receipt, expected = receipts[0] if receipts else (None, None)
    if not result['pid_record_present'] and expected is None:
        return result
    if result['pid_record_present']:
        regular(directory / 'pid', maximum=32)
        raw = (directory / 'pid').read_text().strip()
    else:
        raw = str(expected['pid'])
    if not raw.isdecimal() or not 1 <= int(raw) <= 4194304:
        raise ValueError('Invalid existing broker PID record')
    pid = int(raw)
    process = Path('/proc') / str(pid)
    if process.stat().st_uid != os.getuid():
        raise ValueError('The recorded broker process belongs to another user')
    data = (process / 'stat').read_text()
    ticks = data[data.rindex(')') + 2:].split()[19]
    result.update(pid=pid, start_ticks=ticks, cwd=str((process / 'cwd').resolve()))
    source_root = Path(result['cwd'])
    if all((source_root / name).is_file() for name in BROKER_SOURCES):
        result['source_sha256_observed'] = {name: checksum(source_root / name)
                                           for name in BROKER_SOURCES}
    # This optional receipt can be supplied by a broker owner on another host.
    # Merely observing current source files cannot prove an old process loaded
    # them; the actual explicit-anchor transcode is the decisive compatibility check.
    if expected is not None:
        if (expected.get('pid') != pid
                or str(expected.get('start_ticks')) != ticks):
            raise ValueError('The optional broker ownership receipt changed')
        if ('source_sha256' in expected
                and expected['source_sha256'] != result.get('source_sha256_observed')):
            raise ValueError('The optional broker source receipt changed')
        result['ownership_receipt_name'] = receipt.name
        result['ownership_receipt_sha256'] = checksum(receipt)
        result['ownership_receipts_sha256'] = {path.name: checksum(path) for path, _value in receipts}
    return result


def clean_environment(ambient):
    # Do not inherit DSNs, application runtime paths, tokens, proxies or providers.
    result = {key: value for key, value in ambient.items() if key in
              {'HOME', 'USER', 'LOGNAME', 'PATH', 'LANG', 'LC_ALL', 'TZ',
               'DOCKER_HOST', 'DOCKER_CONTEXT'}}
    result.update(CUDA_VISIBLE_DEVICES='', NVIDIA_VISIBLE_DEVICES='void',
                  TULSHE_PROFILE='cpu-dev', TULSHE_OTEL_ENABLED='0',
                  HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1',
                  PYTHONNOUSERSITE='1', PYTHONDONTWRITEBYTECODE='1')
    return result


def local_docker_only():
    host = os.getenv('DOCKER_HOST')
    if host and not host.startswith('unix://'):
        raise ValueError('Only local CPU Docker through a Unix socket is supported')
    if host and not os.getenv('DOCKER_CONTEXT'):
        return
    row = subprocess.run(['docker', 'context', 'inspect'], capture_output=True,
                         text=True, check=True, timeout=10)
    if not json.loads(row.stdout)[0]['Endpoints']['docker']['Host'].startswith('unix://'):
        raise ValueError('Only a local Docker Unix socket is supported')


@contextmanager
def decoder_mode(mode):
    previous = {key: os.environ.get(key) for key in ('TULSHE_PROFILE', 'TULSHE_DECODE_MODE')}
    os.environ.update(TULSHE_PROFILE='cpu-dev' if mode == 'host' else 'gpu-staging',
                      TULSHE_DECODE_MODE=mode)
    try:
        yield
    finally:
        for key, value in previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def run_controls(folder, result):
    sys.path.insert(0, str(ROOT))
    from services.asset_processing import client
    from services.workers.media.native import story_ltx_binding as binding
    from services.workers.media.native import story_video_spec as spec

    pin = client.configuration()
    result['decoder'] = {'image_id': pin['image_id'], 'source_sha256': pin['source_sha256']}
    deadline = time.monotonic() + 900

    def step(row, label, call):
        started = time.monotonic()
        try:
            if started >= deadline:
                raise TimeoutError('CPU preflight deadline expired')
            value = call()
            row['steps'].append({'name': label, 'ok': True,
                                 'seconds': time.monotonic() - started, 'value': value})
            return value
        except BaseException as error:
            row['steps'].append({'name': label, 'ok': False,
                                 'seconds': time.monotonic() - started,
                                 'error_class': type(error).__name__,
                                 'code': getattr(error, 'code', None)})
            raise

    def create_native(width, height, path):
        # The broker intentionally requires an uploaded input. Generate these
        # trusted synthetic inputs in the existing confined host CPU decoder.
        with decoder_mode('host'):
            return client.run_ffmpeg([
                '-f', 'lavfi', '-i', f'color=c=blue:s={width}x{height}:r=24',
                '-f', 'lavfi', '-i', 'sine=frequency=220:sample_rate=24000',
                '-t', '1.04166667', '-c:v', 'libx264', '-preset', 'ultrafast',
                '-pix_fmt', 'yuv420p', '-threads', '2', '-c:a', 'aac',
                '-movflags', '+faststart', str(path)], output=path, timeout=90,
                max_output_bytes=MAX_BYTES)

    def encode(source, output, vf, af):
        return client.run_ffmpeg([
            '-i', str(source), '-map', '0:v:0', '-map', '0:a:0', '-t', '1',
            '-vf', vf, '-af', af, '-c:v', 'libx264', '-preset', 'veryfast',
            '-pix_fmt', 'yuv420p', '-threads', '2', '-c:a', 'aac',
            '-map_metadata', '-1', '-map_chapters', '-1', '-movflags', '+faststart',
            str(output)], inputs=[source], output=output, timeout=180,
            max_output_bytes=MAX_BYTES)

    with decoder_mode('broker'):
        result['readiness'] = client.readiness()
        if result['readiness'].get('ready') is not True:
            raise ValueError('Existing decoder broker is not ready')
        formats = spec.output_formats()
        if len(formats) != 6:
            raise ValueError('This preflight requires the six reviewed video formats')
        for geometry in formats:
            label = geometry['resolution'] + '-' + geometry['aspect_ratio'].replace(':', 'x')
            native, final = folder / (label + '-native.mp4'), folder / (label + '-final.mp4')
            row = {'geometry': geometry, 'steps': [], 'passed': False}
            result['formats'].append(row)
            nw, nh = geometry['native_width'], geometry['native_height']
            width, height = geometry['width'], geometry['height']
            step(row, 'synthetic-native-host-cpu', lambda: create_native(nw, nh, native))
            step(row, 'native-exact-probe', lambda: binding._probe(
                native, 1, 25, lambda: False, width=nw, height=nh))
            step(row, 'native-metadata', lambda: client.probe(
                native, count_frames=True, timeout=90, max_duration_seconds=1.1,
                max_width=nw, max_height=nh, max_tracks=2, max_frame_rate=24, max_frames=25))
            vf = (f'crop={width}:{height}:2*floor((iw-ow)*500/2000):'
                  '2*floor((ih-oh)*500/2000),fps=24,setsar=1')
            step(row, 'exact-crop-and-audio-trim', lambda: encode(
                native, final, vf, 'aresample=48000,atrim=end_sample=48000'))
            step(row, 'final-exact-probe', lambda: binding._probe(
                final, 1, 24, lambda: False, width=width, height=height))
            step(row, 'final-metadata', lambda: client.probe(
                final, count_frames=True, timeout=90, max_duration_seconds=1.08,
                max_width=width, max_height=height, max_tracks=2,
                max_frame_rate=24, max_frames=24))
            row['artifacts'] = {path.name: {'bytes': path.stat().st_size,
                                          'sha256': checksum(path)} for path in (native, final)}
            row['passed'] = True
        native = folder / '480p-16x9-native.mp4'
        anchored = 'crop=854:480:2*floor((iw-ow)*500/2000):2*floor((ih-oh)*500/2000),fps=24,setsar=1'
        for label, vf, af in (
            ('legacy-fps-audio-trim', 'fps=24', 'aresample=48000,atrim=end_sample=48000'),
            ('simple-crop-audio-trim', 'crop=854:480,fps=24,setsar=1', 'aresample=48000,atrim=end_sample=48000'),
            ('anchor-crop-audio-trim', anchored, 'aresample=48000,atrim=end_sample=48000'),
            ('anchor-crop-simple-audio', anchored, 'aresample=48000'),
        ):
            row = {'name': label, 'steps': [], 'passed': False}
            result['filter_matrix'].append(row)
            step(row, 'broker-admits-and-encodes', lambda: encode(
                native, folder / (label + '.mp4'), vf, af))
            row['passed'] = True


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--broker-directory', type=Path,
                        default=ROOT / '.data/conditioned-runtime/broker')
    parser.add_argument('--decoder-runtime', type=Path, default=ROOT / '.data/decode-runtime.json')
    parser.add_argument('--output', type=Path, required=True,
                        help='New absolute canonical directory; existing evidence is never replaced.')
    args = parser.parse_args(argv)
    os.umask(0o077)
    try:
        folder = canonical(args.output, 'Output')
        if not folder.parent.is_dir():
            raise ValueError('The canonical output parent must already exist')
        folder.mkdir(mode=0o700, exist_ok=False)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    result = {'schema_version': 'video-dimensions-cpu-decoder-preflight-v1',
              'started_at': utc(), 'passed': False, 'formats': [], 'filter_matrix': [],
              'native_generation_calls': 0, 'gpu_calls': False, 'broker_restarts': 0,
              'scope': 'Self-created CPU H264/AAC clips; no model, database or provider calls.'}
    try:
        broker, token, socket = broker_boundary(args.broker_directory)
        runtime = canonical(args.decoder_runtime, 'Decoder runtime')
        regular(runtime)
        before = broker_identity(broker)
        socket_before = socket.lstat()
        result['broker_before'] = before
        environment = clean_environment(os.environ)
        environment.update(TULSHE_DECODE_RUNTIME_FILE=str(runtime),
                           TULSHE_DECODE_BROKER_SOCKET=str(socket),
                           TULSHE_DECODE_BROKER_TOKEN_FILE=str(token),
                           TULSHE_DECODE_TMPDIR=str(folder / 'scratch'))
        os.environ.clear()
        os.environ.update(environment)
        local_docker_only()
        run_controls(folder, result)
        after, socket_after = broker_identity(broker), socket.lstat()
        result['broker_after'] = after
        if before != after or (socket_before.st_dev, socket_before.st_ino) != (socket_after.st_dev, socket_after.st_ino):
            raise ValueError('The broker identity changed during CPU verification')
        result['passed'] = True
    except BaseException as error:
        result.update(passed=False, error_class=type(error).__name__, code=getattr(error, 'code', None))
    result['formats_passed'] = sum(row['passed'] for row in result['formats'])
    result['filter_matrix_passed'] = sum(row['passed'] for row in result['filter_matrix'])
    result['passed'] = bool(result['passed'] and result['formats_passed'] == 6
                            and result['filter_matrix_passed'] == 4)
    result['finished_at'] = utc()
    path = folder / 'result.json'
    path.write_text(json.dumps(result, indent=2) + '\n')
    print(json.dumps({key: result[key] for key in ('passed', 'formats_passed', 'filter_matrix_passed')}
                     | {'result_path': str(path)}), flush=True)
    return 0 if result['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
