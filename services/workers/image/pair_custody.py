"""Pair-only physical custody with a durable pre-CUDA unknown-drain fence.

The exact shared .poison name is understood by every existing GPU peer. It is
created before work and removed only after the supplied real CUDA sync returns,
while the original physical flock and exact filesystem identities are retained.
No orphan/foreign fence is ever adopted or cleared by startup/shutdown.
"""
from __future__ import annotations
from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import secrets
import stat
import threading
import time

from .validation import ImageError


def need(value, code):
    if not value:
        raise ImageError(code, 'The physical pair worker requires operator reconciliation.')


def identity(info):
    return (info.st_dev, info.st_ino, info.st_uid, stat.S_IMODE(info.st_mode), info.st_nlink)


def file_identity(info):
    return (*identity(info), info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def process_identity():
    return {'pid': os.getpid(), 'start_ticks': Path('/proc/self/stat').read_text().rsplit(')', 1)[1].split()[19]}


class DeviceCustody:
    def __init__(self, lock_path):
        self.path = Path(lock_path)
        need(self.path.is_absolute() and self.path.parent.resolve() == self.path.parent and self.path.name == 'gpu0.lock',
             'PAIR_DEVICE_SCOPE')
        self.parent, self.poison = self.path.parent, self.path.name + '.poison'
        self.owner, self.process = secrets.token_hex(16), process_identity()
        self.mutex, self.closing = threading.RLock(), threading.Event()
        self.active = None
        self.faulted = False
        self.unfenced_fault = False
        self.retained = []
        self.shutdown_fence = None

    def begin_closing(self):
        self.closing.set()

    def _parent(self):
        need(self.parent.resolve() == self.parent and not self.parent.is_symlink(), 'PAIR_CUSTODY_PATH_CHANGED')
        fd = os.open(self.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            info = os.fstat(fd)
            need(stat.S_ISDIR(info.st_mode) and info.st_uid == os.getuid()
                 and stat.S_IMODE(info.st_mode) == 0o700, 'PAIR_CUSTODY_PRIVATE_DIRECTORY')
            pin = identity(info)
            self._parent_guard(fd, pin)
            return fd, pin
        except BaseException:
            os.close(fd)
            raise

    def _parent_guard(self, fd, pin):
        need(self.parent.resolve() == self.parent and identity(os.fstat(fd)) == pin
             and identity(os.stat(self.parent, follow_symlinks=False)) == pin, 'PAIR_CUSTODY_PATH_CHANGED')

    def _lock_guard(self, work):
        self._parent_guard(work['dirfd'], work['parent_pin'])
        info = os.fstat(work['lockfd'])
        need(identity(info) == work['lock_pin']
             and identity(os.stat(self.path.name, dir_fd=work['dirfd'], follow_symlinks=False)) == work['lock_pin']
             and identity(os.stat(self.path, follow_symlinks=False)) == work['lock_pin'], 'PAIR_CUSTODY_LOCK_CHANGED')

    def _exists(self, directory):
        try:
            os.stat(self.poison, dir_fd=directory, follow_symlinks=False)
            return True
        except FileNotFoundError:
            return False

    def _marker_guard(self, marker):
        self._parent_guard(marker['dirfd'], marker['parent_pin'])
        observed = file_identity(os.fstat(marker['fd']))
        need(observed == marker['pin']
             and file_identity(os.stat(self.poison, dir_fd=marker['dirfd'], follow_symlinks=False)) == observed
             and file_identity(os.stat(self.parent / self.poison, follow_symlinks=False)) == observed
             and os.pread(marker['fd'], len(marker['bytes']) + 1, 0) == marker['bytes'], 'PAIR_CUSTODY_FENCE_CHANGED')

    def _persist(self, directory, parent_pin, phase, attempt):
        self._parent_guard(directory, parent_pin)
        raw = json.dumps({'version': 1, 'error_class': 'PairCudaDrainUnconfirmed', 'owner': self.owner,
                          'owner_process': self.process, 'phase': phase, 'attempt_sha256': hashlib.sha256(attempt.encode()).hexdigest(),
                          'created_at': time.time()}, sort_keys=True, separators=(',', ':')).encode()
        fd = os.open(self.poison, os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=directory)
        try:
            info = os.fstat(fd)
            need(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid() and stat.S_IMODE(info.st_mode) == 0o600
                 and info.st_nlink == 1, 'PAIR_CUSTODY_PRIVATE_FENCE')
            offset = 0
            while offset < len(raw):
                count = os.write(fd, raw[offset:]); need(count > 0, 'PAIR_CUSTODY_FENCE_WRITE'); offset += count
            os.fsync(fd)
            os.fsync(directory)
            marker = {'fd': fd, 'dirfd': directory, 'parent_pin': parent_pin,
                      'pin': file_identity(os.fstat(fd)), 'bytes': raw}
            self._marker_guard(marker)
            return marker
        except BaseException:
            # An incomplete/unknown entry remains for operator reconciliation.
            # No CUDA operation has been yielded by this creation path.
            os.close(fd)
            raise

    def _confirm(self, marker):
        self._marker_guard(marker)
        os.fsync(marker['fd'])
        os.fsync(marker['dirfd'])
        self._marker_guard(marker)

    def ready(self):
        with self.mutex:
            if self.closing.is_set() or self.faulted:
                return False
            directory, pin = self._parent()
            try:
                self._parent_guard(directory, pin)
                return not self._exists(directory)
            finally:
                os.close(directory)

    @contextmanager
    def operational_status(self):
        """An exact live own fence means busy, not permission for new CUDA.

        The mutex and fresh path/marker proof span the caller's legacy health
        read and the return boundary. Foreign/orphan/closing/fault states never
        become operational through this separate observer.
        """
        with self.mutex:
            directory = None
            try:
                need(not self.closing.is_set(), 'PAIR_WORKER_CLOSING')
                need(not self.faulted and not self.unfenced_fault, 'GPU_DEVICE_FENCED')
                work = self.active
                if work is None:
                    directory, pin = self._parent()
                    self._parent_guard(directory, pin)
                    need(not self._exists(directory), 'GPU_DEVICE_FENCED')
                else:
                    self._lock_guard(work)
                    self._marker_guard(work['marker'])
                yield {'busy': work is not None, 'device_custody': 'owned-active' if work is not None else 'idle'}
                need(not self.closing.is_set() and not self.faulted and self.active is work, 'GPU_DEVICE_FENCED')
                if work is None:
                    self._parent_guard(directory, pin)
                    need(not self._exists(directory), 'GPU_DEVICE_FENCED')
                else:
                    self._lock_guard(work)
                    self._marker_guard(work['marker'])
            except Exception as error:
                if isinstance(error, ImageError) and error.code == 'PAIR_WORKER_CLOSING':
                    raise
                self.faulted = True
                raise ImageError('GPU_DEVICE_FENCED', 'The pair operational custody could not be verified.') from error
            finally:
                if directory is not None:
                    os.close(directory)

    def safe_to_exit(self):
        with self.mutex:
            return self.active is None and not self.unfenced_fault

    def persist_unknown(self):
        """Shutdown may confirm only its exact marker, never a foreign fence.

        The caller still joins all workers. This is not permission to return a
        bounded shutdown or to release the Store owner before actual join.
        """
        with self.mutex:
            try:
                if self.active is not None:
                    self._lock_guard(self.active)
                    self._confirm(self.active['marker'])
                    return True
                if self.shutdown_fence is not None:
                    self._confirm(self.shutdown_fence)
                    return True
                directory, pin = self._parent()
                try:
                    marker = self._persist(directory, pin, 'shutdown', self.owner)
                except BaseException:
                    os.close(directory)
                    raise
                self.shutdown_fence = marker
                return True
            except BaseException:
                self.faulted = True
                return False

    @contextmanager
    def serial(self, *, cancelled, synchronize, phase='inference', attempt_id=None, timeout=300):
        need(callable(cancelled) and callable(synchronize) and phase in {'model-preload', 'model-load', 'inference'}
             and type(timeout) in {int, float} and 0 < timeout <= 300, 'PAIR_CUSTODY_BOUNDARY_REQUIRED')
        attempt = attempt_id or secrets.token_hex(16)
        need(type(attempt) is str and 1 <= len(attempt.encode()) <= 160, 'PAIR_CUSTODY_ATTEMPT')
        directory, parent_pin = self._parent()
        lockfd = None; locked = False; retained = False; primary = None; work = None
        try:
            need(not self.closing.is_set() and not cancelled(), 'PAIR_WORKER_CLOSING')
            need(not self._exists(directory), 'GPU_DEVICE_FENCED')
            lockfd = os.open(self.path.name, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600, dir_fd=directory)
            info = os.fstat(lockfd)
            need(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid() and info.st_nlink == 1
                 and stat.S_IMODE(info.st_mode) == 0o600, 'PAIR_CUSTODY_PRIVATE_LOCK')
            work = {'dirfd': directory, 'parent_pin': parent_pin, 'lockfd': lockfd, 'lock_pin': identity(info)}
            started = time.monotonic()
            while True:
                if self.closing.is_set() or cancelled():
                    raise InterruptedError('Pair worker cancelled before physical custody')
                self._lock_guard(work)
                need(not self._exists(directory), 'GPU_DEVICE_FENCED')
                try:
                    fcntl.flock(lockfd, fcntl.LOCK_EX | fcntl.LOCK_NB); locked = True; break
                except BlockingIOError:
                    need(time.monotonic() - started < timeout, 'PAIR_DEVICE_QUEUE_TIMEOUT')
                    time.sleep(.02)
            with self.mutex:
                self._lock_guard(work)
                need(self.active is None and not self.faulted and not self._exists(directory), 'GPU_DEVICE_FENCED')
                if self.closing.is_set() or cancelled():
                    raise InterruptedError('Pair worker cancelled before CUDA ownership')
                work['marker'] = self._persist(directory, parent_pin, phase, attempt)
                self.active = work
            try:
                # No call supplied by the caller can run before the durable fence.
                yield
            except BaseException as error:
                primary = error
                raise
            finally:
                cleanup = None; synced = False
                try:
                    synchronize()
                    synced = True
                    with self.mutex:
                        self._lock_guard(work)
                        self._marker_guard(work['marker'])
                        os.unlink(self.poison, dir_fd=directory)
                        os.fsync(directory)
                        self._parent_guard(directory, parent_pin)
                        self._lock_guard(work)
                except BaseException as error:
                    cleanup = error
                    with self.mutex:
                        self.faulted = True
                        try:
                            self._lock_guard(work)
                            if self._exists(directory):
                                self._confirm(work['marker'])
                            else:
                                # A successful sync followed by an unlink/fsync
                                # fault still requires a fresh durable fence.
                                # Creation is exclusive: a foreign entry is
                                # never overwritten or adopted here.
                                replacement = self._persist(directory, parent_pin, 'cleanup-unknown', attempt)
                                os.close(work['marker']['fd'])
                                work['marker'] = replacement
                                self._confirm(replacement)
                        except BaseException:
                            # No durable canonical fence can be proved. Keep
                            # both actual descriptors and process ownership.
                            retained = True
                            self.unfenced_fault = True
                            self.retained.append(work)
                finally:
                    with self.mutex:
                        if self.active is work:
                            self.active = None
                if cleanup is not None:
                    if primary is not None:
                        primary.add_note('PAIR_CUDA_CUSTODY_CLEANUP_FAILED:' + type(cleanup).__name__)
                    else:
                        raise ImageError('GPU_DEVICE_FENCED', 'Pair CUDA drain or custody could not be confirmed.') from cleanup
        finally:
            if not retained:
                if work is not None and work.get('marker') is not None:
                    os.close(work['marker']['fd'])
                if locked:
                    fcntl.flock(lockfd, fcntl.LOCK_UN)
                if lockfd is not None:
                    os.close(lockfd)
                os.close(directory)


def gpu_serial(cancelled=lambda: False, *, synchronize=None, custody=None, attempt_id=None):
    need(isinstance(custody, DeviceCustody), 'PAIR_CUSTODY_BOUNDARY_REQUIRED')
    return custody.serial(cancelled=cancelled, synchronize=synchronize, phase='inference', attempt_id=attempt_id)
