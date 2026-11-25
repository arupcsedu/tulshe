"""Import-safe editor pins, original generation and independent sample checks."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import threading
import wave

from tests.verification.cpu_http_model.support import (
    MAIN, ROOT, disposable_dsn, file_hash, free_port, port_released,
    resolve_node, source_snapshot, stop, utc, write_json)

OWNED = ('tests/verification/editor_envelope',
         'apps/web/playwright.editor-envelope.config.ts',
         'apps/web/tests/browser/backend-editor-envelope.spec.ts')
FRAMES = 8_640_000
RATE = 48_000
MASTER_BYTES = 17_280_044
CAP = 128 * 1024 * 1024
PLAN_SHA256 = '45c3d66559c398682f292b0ce12703358d7caca0267f652a6e2f567f8a2a1aa8'


def released():
    if os.environ.get('TULSHE_EDITOR_ENVELOPE_EXECUTION_RELEASE') != '1':
        raise RuntimeError('Packet 4 editor execution has not been explicitly released')


def sources():
    return source_snapshot(extra_paths=OWNED)


def approved_plan():
    """A revised reviewed plan is required; never execute the obsolete mono plan."""
    selected = Path(os.environ['TULSHE_EDITOR_ENVELOPE_PLAN']).resolve()
    expected = os.environ['TULSHE_EDITOR_ENVELOPE_PLAN_SHA256']
    if (selected != MAIN / '.data/editor-envelope-20261124/plan-v2.json'
            or expected != PLAN_SHA256 or file_hash(selected) != expected):
        raise RuntimeError('An exact coordinator-reviewed editor plan is required')
    value = json.loads(selected.read_text())
    master = value['original_inputs']['master']
    if (value.get('version') != 2 or value.get('order') != 4
            or master['channels'] != 2 or master['sample_rate'] != RATE
            or master['frames'] != FRAMES or master['expected_wav_bytes'] != MASTER_BYTES
            or '8' not in master['format'] or 'unsigned' not in master['format'].lower()):
        raise RuntimeError('The reviewed stereo unsigned-8-bit editor plan is required')
    required = {'clips': 16, 'captions': 100, 'duration_ms': 180000,
                'width': 1920, 'height': 1080, 'pixels': 2073600,
                'max_output_bytes': CAP, 'upload_bytes': 20 * 1024 * 1024}
    if value['limits'] != required:
        raise RuntimeError('The fixed editor envelope changed')
    for name, digest in value['source_sha256'].items():
        if file_hash(ROOT / name) != digest:
            raise RuntimeError('An editor source pin changed: ' + name)
    return selected, expected, value


def make_originals(directory):
    """Only after release: new deterministic synthetic CC0 media, never a corpus."""
    released()
    from PIL import Image
    directory = Path(directory)
    directory.mkdir(mode=0o700)
    rows = []
    for index in range(16):
        color = [32 + (index * 37) % 190, 28 + (index * 67) % 196,
                 36 + (index * 97) % 180]
        path = directory / f'editor-cc0-{index:02}.png'
        Image.new('RGB', (320, 256), tuple(color)).save(path, format='PNG')
        rows.append({'filename': path.name, 'path': str(path), 'mime_type': 'image/png',
                     'size_bytes': path.stat().st_size, 'sha256': file_hash(path),
                     'color': color, 'index': index})
    path = directory / 'editor-cc0-stereo-u8.wav'
    with wave.open(str(path), 'wb') as stream:
        stream.setparams((2, 1, RATE, FRAMES, 'NONE', 'not compressed'))
        for start in range(0, FRAMES, 48_000):
            # Independent nontrivial signals on each channel; no rematrix needed.
            raw = bytearray()
            for frame in range(start, min(start + 48_000, FRAMES)):
                raw.extend(((frame * 13 + 17) % 251 + 2,
                            (frame * 29 + 113) % 241 + 7))
            stream.writeframesraw(raw)
    assert path.stat().st_size == MASTER_BYTES
    master = {'filename': path.name, 'path': str(path), 'mime_type': 'audio/wav',
              'size_bytes': MASTER_BYTES, 'sha256': file_hash(path),
              'sample_rate': RATE, 'channels': 2, 'sample_width': 1, 'frames': FRAMES}
    assert len({row['sha256'] for row in [*rows, master]}) == 17
    return {'rights': 'New deterministic synthetic CC0 test media',
            'stills': rows, 'master': master}


def wav_oracle(original, exported):
    """Compare all output samples to the actual uploaded original, not generator code."""
    from array import array
    import sys
    frames = 0
    with wave.open(str(original), 'rb') as source, wave.open(str(exported), 'rb') as output:
        assert (source.getnchannels(), source.getsampwidth(), source.getframerate(),
                source.getnframes()) == (2, 1, RATE, FRAMES)
        assert (output.getnchannels(), output.getsampwidth(), output.getframerate(),
                output.getnframes(), output.getcomptype()) == (2, 2, RATE, FRAMES, 'NONE')
        while raw := source.readframes(48_000):
            wanted = array('h', ((value - 128) << 8 for value in raw))
            if sys.byteorder != 'little':
                wanted.byteswap()
            actual = output.readframes(len(raw) // 2)
            assert actual == wanted.tobytes(), 'Whole canonical PCM differs from uploaded U8 master'
            frames += len(raw) // 2
        assert output.readframes(1) == b'' and frames == FRAMES
    return {'frames_compared': frames, 'samples_compared': frames * 2,
            'canonical_pcm_bytes_compared': frames * 4, 'sample_rate': RATE,
            'channels': 2, 'output_sample_bits': 16, 'all_samples_exact': True,
            'oracle': 'Each actual original channel byte becomes (u8 - 128) << 8; no resampling/rematrix'}


class DecoderCustody:
    """Observe actual pinned offline decoder subprocesses; never replace results."""
    def __init__(self, folder, scratch, image, *, limit=128):
        self.folder, self.scratch, self.image = Path(folder), Path(scratch), image
        self.limit, self.calls, self.denied = limit, [], []
        self.concat_directories = []
        self.lock = threading.Lock()
        self.original = subprocess.Popen
        self.original_tempdir = tempfile.TemporaryDirectory

    def install(self):
        subprocess.Popen = self.popen
        tempfile.TemporaryDirectory = self.temporary_directory

    def temporary_directory(self, *args, **kwargs):
        value = self.original_tempdir(*args, **kwargs)
        path = Path(value.name)
        if kwargs.get('prefix') == 'tulshe-concat-' and path.parent == Path('/dev/shm'):
            stat = path.stat()
            with self.lock:
                self.concat_directories.append({'path': str(path), 'device': stat.st_dev,
                    'inode': stat.st_ino, 'uid': stat.st_uid})
                write_json(self.folder / 'concat-custody.json', self.concat_directories)
        return value

    def popen(self, command, *args, **kwargs):
        parts = list(command) if isinstance(command, (list, tuple)) else []
        name = parts[parts.index('--name') + 1] if '--name' in parts else ''
        valid = False
        if parts[:2] == ['docker', 'run']:
            mounts = [parts[i + 1] for i, part in enumerate(parts[:-1]) if part == '--mount']
            option = lambda flag: parts[parts.index(flag) + 1] if flag in parts[:-1] else None
            memory = option('--memory')
            valid = (re.fullmatch(r'tulshe-decode-[0-9a-f]{24}', name)
                     and parts[-1] == self.image and '--gpus' not in parts and '--device' not in parts
                     and '--privileged' not in parts and '--read-only' in parts
                     and option('--cpus') == '1' and option('--pids-limit') == '64'
                     and memory in {'536870912', '1073741824'} and option('--memory-swap') == memory
                     and option('--ipc') == 'none' and option('--cap-drop') == 'ALL'
                     and option('--security-opt') == 'no-new-privileges:true'
                     and option('--user') == f'{os.getuid()}:{os.getgid()}'
                     and '--network' in parts and parts[parts.index('--network') + 1] == 'none'
                     and '--pull' in parts and parts[parts.index('--pull') + 1] == 'never'
                     and len(mounts) == 1
                     and mounts[0].startswith('type=bind,src=' + str(self.scratch / 'decode') + '/cell-')
                     and mounts[0].endswith(',dst=/inputs,readonly'))
            if valid:
                with self.lock:
                    if len(self.calls) >= self.limit:
                        raise AssertionError('Finite editor decoder invocation bound exceeded')
                    row = {'name': name, 'image_id': self.image, 'mount': mounts[0],
                           'network': 'none', 'gpu': False, 'started_at': utc(),
                           'invoked_limits': {'cpu': 1, 'memory_bytes': int(memory), 'pids': 64,
                               'read_only_root': True, 'capabilities_dropped': 'ALL',
                               'no_new_privileges': True, 'ipc': 'none'},
                           'command_sha256': hashlib.sha256(json.dumps(parts).encode()).hexdigest()}
                    self.calls.append(row)
                    write_json(self.folder / 'decoder-custody.json', self.calls)
                process = self.original(command, *args, **kwargs)
                with self.lock:
                    row['host_pid'] = process.pid
                    write_json(self.folder / 'decoder-custody.json', self.calls)
                return process
        elif parts[:2] in [['docker', 'kill'], ['docker', 'rm']]:
            valid = bool(parts and parts[-1] in {row['name'] for row in self.calls})
        if not valid:
            self.denied.append('unrelated_subprocess')
            raise AssertionError('Editor subprocess escaped exact offline decoder custody')
        return self.original(command, *args, **kwargs)
