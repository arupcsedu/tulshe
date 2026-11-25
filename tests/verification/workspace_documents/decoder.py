"""Explicit cached decoder preflight and exact owned-command observation only."""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import stat
import subprocess
import threading

from .support import ROOT, file_hash, utc, write_json

SOURCE_FILES = {'services/asset_processing/worker.py', 'infra/sandbox/Dockerfile',
                'infra/sandbox/fonts.conf'}


def reviewed_pin():
    selected = os.environ.get('TULSHE_WORKSPACE_DOCUMENTS_DECODE_RUNTIME_FILE')
    if not selected:
        raise RuntimeError('An explicit reviewed existing decoder pin is required')
    path = Path(selected)
    info = path.lstat()
    if path.is_symlink() or not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_size > 65536:
        raise RuntimeError('The decoder pin must be an owned bounded regular file')
    value = json.loads(path.read_text())
    if (value.get('version') != 1 or value.get('policy') != 'decode-cell-v1'
            or not re.fullmatch(r'sha256:[0-9a-f]{64}', str(value.get('image_id', '')))
            or set(value.get('source_sha256', {})) != SOURCE_FILES):
        raise RuntimeError('The reviewed decoder source closure is invalid')
    if any(file_hash(ROOT / name) != expected for name, expected in value['source_sha256'].items()):
        raise RuntimeError('The reviewed decoder source bytes have changed')
    result = subprocess.run(['docker', 'image', 'inspect', value['image_id']],
                            capture_output=True, text=True, timeout=10, check=True)
    rows = json.loads(result.stdout)
    if len(rows) != 1 or rows[0]['Id'] != value['image_id']:
        raise RuntimeError('The exact reviewed decoder image is not cached')
    return path, value


def install_observer(folder, scratch, image, *, maximum=16):
    """Allow only recorded CPU decoder names and their own subsequent cleanup."""
    folder, scratch = Path(folder), Path(scratch)
    original = subprocess.Popen
    lock = threading.Lock()
    rows, denied = [], []

    def reject(reason):
        with lock:
            denied.append(reason)
            write_json(folder / 'decoder-denied.json', denied)
        raise AssertionError('Subprocess escaped the exact owned offline decoder boundary')

    def popen(command, *args, **kwargs):
        values = list(command) if isinstance(command, (list, tuple)) else []
        row = None
        if values[:2] == ['docker', 'run']:
            if not all(flag in values for flag in ['--name', '--network', '--pull', '--mount', '--read-only', '--cpus', '--memory']):
                reject('missing_decoder_bounds')
            name = values[values.index('--name') + 1]
            mount = values[values.index('--mount') + 1]
            if (not re.fullmatch(r'tulshe-decode-[0-9a-f]{24}', name)
                    or values[-1] != image or '--gpus' in values or '--device' in values
                    or values[values.index('--network') + 1] != 'none'
                    or values[values.index('--pull') + 1] != 'never'
                    or not mount.startswith('type=bind,src=' + str(scratch / 'decode') + '/cell-')
                    or not mount.endswith(',dst=/inputs,readonly')):
                reject('decoder_custody_mismatch')
            with lock:
                if len(rows) >= maximum:
                    raise AssertionError('The finite decoder invocation bound was exhausted')
                row = {'name': name, 'image_id': image, 'mount': mount,
                       'network': 'none', 'gpu': False, 'started_at': utc()}
                rows.append(row)
                write_json(folder / 'decoder-custody.json', rows)
        elif values[:2] in (['docker', 'kill'], ['docker', 'rm']):
            with lock:
                known = {row['name'] for row in rows}
            if values[-1] not in known:
                reject('unrecorded_decoder_cleanup')
        else:
            reject('unrelated_subprocess')
        process = original(command, *args, **kwargs)
        if row is not None:
            with lock:
                row['host_pid'] = process.pid
                write_json(folder / 'decoder-custody.json', rows)
        return process

    subprocess.Popen = popen
    return rows, denied
