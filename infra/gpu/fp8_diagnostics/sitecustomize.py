"""Candidate-only Python stack capture; no arguments, environment or locals."""
import faulthandler
import hashlib
import json
import os
from pathlib import Path
import signal

_root = Path(os.environ.get('TULSHE_FAULT_TRACE_ROOT', '/runtime/stack-traces'))
_source = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
_trace = None


def _install():
    global _trace
    pid = os.getpid()
    # /proc/stat field22; the parenthesized command can contain spaces.
    ticks = Path('/proc/self/stat').read_text().rsplit(')', 1)[1].split()[19]
    _root.mkdir(parents=True, exist_ok=True, mode=0o700)
    stem = 'python-' + str(pid) + '-' + ticks
    descriptor = os.open(_root / (stem + '.trace'), os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW, 0o600)
    stream = os.fdopen(descriptor, 'wb', buffering=0)
    faulthandler.register(signal.SIGUSR1, file=stream, all_threads=True, chain=False)
    old, _trace = _trace, stream
    if old is not None:
        old.close()
    marker = {'pid': pid, 'start_ticks': ticks, 'source_sha256': _source, 'signal': 'SIGUSR1'}
    path = _root / (stem + '.json')
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'w') as target:
        json.dump(marker, target)


_install()
os.register_at_fork(after_in_child=_install)
