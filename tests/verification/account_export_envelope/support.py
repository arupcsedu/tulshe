"""Import-safe deterministic originals, archive checks and owned-process metrics."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import signal
import threading
import time
import zipfile

from tests.verification.cpu_http_model.support import (
    MAIN, ROOT, disposable_dsn, file_hash, free_port, port_released,
    resolve_node, source_snapshot, stop, utc, write_json)

SIZE = 20 * 1024 * 1024
PART_SIZE = 5 * 1024 * 1024
ARCHIVE_LIMIT = 512 * 1024 * 1024
OWNED = (
    'tests/verification/account_export_envelope',
    'apps/web/playwright.account-export-envelope.config.ts',
    'apps/web/tests/browser/backend-account-export-envelope.spec.ts',
)


def released():
    if os.environ.get('TULSHE_ACCOUNT_EXPORT_EXECUTION_RELEASE') != '1':
        raise RuntimeError('The isolated account-export campaign has not been released')


def sources():
    result = source_snapshot()
    for name in OWNED:
        path = ROOT / name
        children = path.rglob('*') if path.is_dir() else [path]
        for child in children:
            if child.is_file() and '__pycache__' not in child.parts:
                result[str(child.relative_to(ROOT))] = file_hash(child)
    return dict(sorted(result.items()))


def original(index):
    """Hash before upload independently of JavaScript's Buffer.fill operation."""
    if isinstance(index, bool) or not 0 <= index < 26:
        raise ValueError('The finite campaign contains exactly 26 originals')
    pattern = ('Account export synthetic original %02d | ' % index
               + 'ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789' * 2 + '\n').encode('ascii')
    count, tail = divmod(SIZE, len(pattern))
    checksum = hashlib.sha256()
    block_repetitions = 4096
    block = pattern * block_repetitions
    while count >= block_repetitions:
        checksum.update(block)
        count -= block_repetitions
    checksum.update(pattern * count + pattern[:tail])
    return {'index': index, 'filename': 'account-original-%02d.txt' % index,
            'mime_type': 'text/plain', 'size_bytes': SIZE,
            'sha256': checksum.hexdigest(), 'pattern': pattern.decode('ascii')}


def inspect_archive(path, *, expected, project_id=None, user_id=None):
    """Stream every real ZIP entry, including canonical JSON secret/scope checks."""
    path = Path(path)
    assert path.is_file() and not path.is_symlink()
    assert 0 < path.stat().st_size <= ARCHIVE_LIMIT
    expected = [row for row in expected if project_id is None or row['project_id'] == project_id]
    wanted = {'assets/' + row['id'] + '.txt': row for row in expected}
    entries = []
    forbidden = {'token', 'token_hash', 'csrf_token', 'object_key', 'quarantine_key',
                 'credentials', 'service_token', 'private_key', 'keyring', 'password'}

    def public(value):
        if isinstance(value, dict):
            assert not (set(value) & forbidden), 'Secret storage/session field entered account JSON'
            for child in value.values():
                public(child)
        elif isinstance(value, list):
            for child in value:
                public(child)

    with zipfile.ZipFile(path) as archive:
        names = archive.namelist()
        assert len(names) == len(set(names))
        assert set(names) == {'account.json', *wanted}
        for name in names:
            components = PurePosixPath(name)
            assert not components.is_absolute() and '..' not in components.parts and '\\' not in name
        assert archive.getinfo('account.json').file_size <= 16 * 1024 * 1024
        content = json.loads(archive.read('account.json'))
        public(content)
        assert content['training_opt_in'] is False and content['jobs'] == [] and content['job_events'] == []
        if user_id is not None:
            assert content['user_id'] == user_id and content['user']['id'] == user_id
        assert {row['id'] for row in content['workspaces']} == {row['workspace_id'] for row in expected}
        assert {row['id'] for row in content['assets']} == {row['id'] for row in expected}
        assert {row['id'] for row in content['projects']} == {row['project_id'] for row in expected}
        for name, row in sorted(wanted.items()):
            info = archive.getinfo(name)
            assert info.file_size == row['size_bytes'] == SIZE
            checksum = hashlib.sha256()
            count = 0
            with archive.open(name) as stream:
                while block := stream.read(1024 * 1024):
                    checksum.update(block)
                    count += len(block)
            assert checksum.hexdigest() == row['sha256'] and count == row['size_bytes']
            entries.append({'name': name, 'asset_id': row['id'], 'project_id': row['project_id'],
                            'bytes': count, 'sha256': checksum.hexdigest()})
    return {'passed': True, 'project_id': project_id, 'asset_count': len(entries),
            'entry_count': len(entries) + 1, 'original_bytes': sum(row['bytes'] for row in entries),
            'archive_bytes': path.stat().st_size, 'archive_sha256': file_hash(path),
            'metadata_sha256': hashlib.sha256(json.dumps(content, sort_keys=True,
                separators=(',', ':'), ensure_ascii=False).encode()).hexdigest(),
            'entries': entries, 'secret_fields_absent': True, 'paths_and_scope_exact': True}


class ProcessSampler:
    """100-ms observed process-tree RSS/CPU; no systemwide/foreign attribution."""
    def __init__(self):
        self.roots = {}
        self.root_starts = {}
        self.peaks = {}
        self.rows = []
        self.identities = {}
        self.finished = threading.Event()
        self.thread = threading.Thread(target=self._run, name='owned-export-metrics', daemon=False)

    def start(self):
        self.started = time.monotonic()
        self.thread.start()

    def add(self, role, process):
        # Fresh Popen identities are the only traversal roots; never search by name.
        self.roots[role] = process.pid
        rows = self._processes()
        if process.pid in rows:
            self.root_starts[role] = rows[process.pid]['start_ticks']
            self.identities[process.pid] = rows[process.pid]['start_ticks']
        else:
            self.root_starts[role] = None

    @staticmethod
    def _processes():
        rows = {}
        for path in Path('/proc').iterdir():
            if not path.name.isdigit():
                continue
            try:
                raw = (path / 'stat').read_text()
                fields = raw[raw.rindex(')') + 2:].split()
                command = (path / 'cmdline').read_bytes().split(b'\0')[0].decode(errors='replace')
                rows[int(path.name)] = {'parent': int(fields[1]), 'ticks': int(fields[11]) + int(fields[12]),
                    'start_ticks': int(fields[19]),
                    'rss': int((path / 'statm').read_text().split()[1]) * os.sysconf('SC_PAGE_SIZE'),
                    'command': command}
            except (FileNotFoundError, ProcessLookupError, PermissionError, IndexError, ValueError):
                pass
        return rows

    def _run(self):
        while not self.finished.is_set():
            processes = self._processes()
            row = {'seconds': round(time.monotonic() - self.started, 4)}
            for role, pid in tuple(self.roots.items()):
                owned_root = pid in processes and processes[pid]['start_ticks'] == self.root_starts.get(role)
                members = {pid} if owned_root else set()
                while True:
                    expanded = members | {p for p, value in processes.items() if value['parent'] in members}
                    if members == expanded:
                        break
                    members = expanded
                for member in members:
                    self.identities[member] = processes[member]['start_ticks']
                if role == 'api':
                    members = {pid} if owned_root else set()
                if role == 'browser':
                    members = {p for p in members if 'chrome' in processes[p]['command'].lower()}
                rss = sum(processes[p]['rss'] for p in members)
                ticks = sum(processes[p]['ticks'] for p in members)
                peak = self.peaks.setdefault(role, {'sampled_peak_rss_bytes': 0,
                    'max_observed_live_cpu_ticks': 0, 'maximum_live_processes': 0})
                peak['sampled_peak_rss_bytes'] = max(peak['sampled_peak_rss_bytes'], rss)
                peak['max_observed_live_cpu_ticks'] = max(peak['max_observed_live_cpu_ticks'], ticks)
                peak['maximum_live_processes'] = max(peak['maximum_live_processes'], len(members))
                row[role] = {'rss_bytes': rss, 'live_cpu_ticks': ticks, 'processes': len(members)}
            if len(self.rows) < 36001:
                self.rows.append(row)
            self.finished.wait(.1)

    def close(self):
        self.finished.set()
        self.thread.join(timeout=3)
        assert not self.thread.is_alive()
        return {'interval_seconds': .1, 'cpu_ticks_per_second': os.sysconf('SC_CLK_TCK'),
            'boundary': 'RSS sum and CPU ticks of observed live owned processes. API measures the API process only; browser includes Chromium descendants only. Decoder/container CPU is excluded. Sampling does not claim kernel high-water or lifetime CPU totals after descendants exit.',
            'peaks': self.peaks, 'samples': self.rows}

    def cleanup_owned_descendants(self):
        """A PID may be signalled only while its observed kernel start ID matches."""
        def remaining():
            current = self._processes()
            return {pid for pid, start in self.identities.items()
                    if pid in current and current[pid]['start_ticks'] == start}
        for selected in [signal.SIGTERM, signal.SIGKILL]:
            targets = remaining()
            if not targets:
                break
            for pid in targets:
                try:
                    os.kill(pid, selected)
                except ProcessLookupError:
                    pass
            deadline = time.monotonic() + 2
            while remaining() and time.monotonic() < deadline:
                time.sleep(.05)
        return {'observed_identities': len(self.identities), 'remaining_owned_pids': sorted(remaining()),
                'identity_rule': 'Exact PID plus kernel /proc start-time ticks from an owned process tree'}
