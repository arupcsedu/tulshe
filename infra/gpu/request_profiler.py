"""Opt-in one-child profiler mechanics; no raw trace ever uses a disk path.

The caller retains physical-device ownership, native deadlines, engine teardown,
child reap and all web/SQL custody. Unknown profiler/CUDA drain MUST keep its
existing device fence. Export failures cannot replace an existing model error.
"""
from contextlib import contextmanager
import ctypes
import fcntl
import os
import resource
import signal
import stat
import sys
import threading
import time

from . import request_kernel as kernel

_LOCK = threading.Lock()
FINALIZATION_SECONDS = 30


def anonymous_descriptor():
    """Linux memfd, including Python builds without the optional wrappers.

    Values are the Linux UAPI memfd.h/fcntl.h constants. There is no named-file
    fallback, syscall-number assumption or architecture-specific machine code.
    """
    kernel.need(sys.platform.startswith('linux'), 'REQUEST_MEMFD_UNAVAILABLE')
    if hasattr(os, 'memfd_create'):
        descriptor = os.memfd_create('tulshe-request-kernel-raw', 0x0001 | 0x0002)
    else:
        try:
            create = ctypes.CDLL(None, use_errno=True).memfd_create
        except (AttributeError, OSError):
            raise kernel.RequestKernelError('REQUEST_MEMFD_UNAVAILABLE') from None
        create.argtypes = [ctypes.c_char_p, ctypes.c_uint]
        create.restype = ctypes.c_int
        descriptor = create(b'tulshe-request-kernel-raw', 0x0001 | 0x0002)
        if descriptor < 0:
            raise OSError(ctypes.get_errno(), 'Anonymous memfd creation failed')
    try:
        info = os.fstat(descriptor)
        kernel.need(stat.S_ISREG(info.st_mode) and info.st_nlink == 0
                    and fcntl.fcntl(descriptor, fcntl.F_GETFD) & fcntl.FD_CLOEXEC
                    and fcntl.fcntl(descriptor, 1034) == 0, 'REQUEST_ANONYMOUS_MEMFD_REQUIRED')
    except BaseException:
        os.close(descriptor)
        raise
    return descriptor


def anonymous_export(profiler):
    """Bound raw export in a Linux memfd; return an owned sealed descriptor.

    RLIMIT_FSIZE/SIGXFSZ changes are confined to this explicitly one-shot child
    on its main thread and restored in every return path. The parent's fixed
    native deadline must terminate an exporter that never returns.
    """
    kernel.need(threading.current_thread() is threading.main_thread(), 'REQUEST_EXPORT_MAIN_THREAD')
    descriptor = anonymous_descriptor()
    original_limit = resource.getrlimit(resource.RLIMIT_FSIZE)
    original_signal = signal.getsignal(signal.SIGXFSZ)
    limit_changed = signal_changed = succeeded = False
    try:
        hard = original_limit[1]
        ceiling = kernel.MAX_RAW if hard == resource.RLIM_INFINITY else min(hard, kernel.MAX_RAW)
        if original_limit[0] != resource.RLIM_INFINITY: ceiling = min(ceiling, original_limit[0])
        kernel.need(ceiling > 0, 'REQUEST_EXPORT_LIMIT')
        signal.signal(signal.SIGXFSZ, signal.SIG_IGN); signal_changed = True
        resource.setrlimit(resource.RLIMIT_FSIZE, (ceiling, hard)); limit_changed = True
        profiler.export_chrome_trace('/proc/self/fd/' + str(descriptor))
        size = os.fstat(descriptor).st_size
        kernel.need(0 < size <= ceiling, 'REQUEST_EXPORT_SIZE')
        fcntl.fcntl(descriptor, 1033, 0x0001 | 0x0002 | 0x0004 | 0x0008)
        kernel.need(fcntl.fcntl(descriptor, 1034) == 0x000f, 'REQUEST_MEMFD_SEALS_REQUIRED')
        os.lseek(descriptor, 0, os.SEEK_SET)
        succeeded = True
    finally:
        try:
            if limit_changed: resource.setrlimit(resource.RLIMIT_FSIZE, original_limit)
        except BaseException:
            succeeded = False; raise
        finally:
            try:
                if signal_changed: signal.signal(signal.SIGXFSZ, original_signal)
            except BaseException:
                succeeded = False; raise
            finally:
                if not succeeded: os.close(descriptor)
    return descriptor


class RequestProfiler:
    """Strict phase scopes and explicit drain status for one original request.

    Importing this module never imports torch. No retry or child/GPU lifecycle
    exists here. A parent-owned finalization marker/deadline can be supplied; it
    receives only a static stage and the already opaque intent digest.
    """
    def __init__(self, value, *, torch_module, clock=time.monotonic,
                 finalizing=lambda *_: None):
        self.intent = kernel.intent(value); self.names = kernel.marker_names(self.intent)
        self.torch = torch_module; self.clock = clock; self.finalizing = finalizing
        self.next_phase = 0; self.active_phase = None; self.profiler = self.marker = None
        self.profiler_attempted = self.profiler_drained = self.cuda_drained = self.entered = False
        self.device_verified = False
        self.projected = self.measurement = None; self.errors = []
        self.result = {'status': 'NOT_STARTED', 'recorded_kernel_union_seconds': None,
                       'profiler_drained': False, 'cuda_drained': False, 'device_fence_must_remain': True}

    def _error(self, code):
        if code not in self.errors: self.errors.append(code)

    def _sync(self):
        self.cuda_drained = False
        self.torch.cuda.synchronize(0)
        self.cuda_drained = True

    def _close(self, kind, value, traceback):
        if self.device_verified:
            try: self._sync()
            except BaseException: self._error('REQUEST_CUDA_DRAIN_UNCONFIRMED')
        if self.marker is not None:
            try: self.marker.__exit__(kind, value, traceback)
            except BaseException: self._error('REQUEST_OUTER_MARKER_CLOSE_FAILED')
            self.marker = None
        if self.profiler_attempted:
            try:
                self.profiler.__exit__(kind, value, traceback)
                self.profiler_drained = True
            except BaseException: self._error('REQUEST_PROFILER_DRAIN_UNCONFIRMED')
        else: self.profiler_drained = True
        if self.device_verified:
            try: self._sync()
            except BaseException: self._error('REQUEST_CUDA_DRAIN_UNCONFIRMED')

    def __enter__(self):
        kernel.need(_LOCK.acquire(blocking=False), 'REQUEST_PROFILER_ALREADY_ACTIVE')
        self.owns_lock = True
        try:
            cuda = self.torch.profiler.ProfilerActivity.CUDA
            kernel.need(cuda in self.torch.profiler.supported_activities(), 'REQUEST_CUPTI_UNAVAILABLE')
            kernel.need(self.torch.cuda.device_count() == 1, 'REQUEST_ONE_LOGICAL_DEVICE')
            actual = str(self.torch.cuda.get_device_properties(0).uuid)
            actual = actual if actual.startswith('GPU-') else 'GPU-' + actual
            kernel.need(actual == self.intent['physical_gpu_uuid'], 'REQUEST_PHYSICAL_DEVICE_CHANGED')
            self.device_verified = True
            self._sync()
            self.profiler = self.torch.profiler.profile(
                activities=[self.torch.profiler.ProfilerActivity.CPU, cuda], record_shapes=False,
                profile_memory=False, with_stack=False, with_flops=False, with_modules=False)
            self.profiler_attempted = True
            self.profiler.__enter__()
            self.marker = self.torch.profiler.record_function(self.names['outer']); self.marker.__enter__()
            self.entered = True; self.started = self.clock()
            self.result['status'] = 'CAPTURING'
            return self
        except BaseException:
            self._close(*sys.exc_info()); self._finish_result('SETUP_FAILED')
            if self.profiler_drained and self.owns_lock: _LOCK.release(); self.owns_lock = False
            raise kernel.RequestKernelError('REQUEST_PROFILER_SETUP_FAILED') from None

    @contextmanager
    def phase(self, name):
        kernel.need(self.entered and self.active_phase is None and self.next_phase < len(kernel.PHASES)
                    and name == kernel.PHASES[self.next_phase], 'REQUEST_PHASE_SEQUENCE')
        self._sync(); marker = self.torch.profiler.record_function(self.names[name]); marker.__enter__()
        self.active_phase = name; primary = None; boundary_error = False
        try: yield
        except BaseException:
            primary = sys.exc_info(); raise
        finally:
            try: self._sync()
            except BaseException: self._error('REQUEST_PHASE_CUDA_SYNC_FAILED'); boundary_error = True
            try: marker.__exit__(*(primary or (None, None, None)))
            except BaseException: self._error('REQUEST_PHASE_MARKER_CLOSE_FAILED'); boundary_error = True
            self.active_phase = None; self.next_phase += 1
            if boundary_error and primary is None: raise kernel.RequestKernelError('REQUEST_PHASE_DRAIN_UNCONFIRMED')

    def _finish_result(self, status):
        self.result = {'status': status, 'recorded_kernel_union_seconds': None,
                       'profiler_drained': self.profiler_drained, 'cuda_drained': self.cuda_drained,
                       'device_fence_must_remain': not (self.profiler_drained and self.cuda_drained),
                       'errors': list(self.errors), 'production_qualified': False}

    def __exit__(self, kind, value, traceback):
        self._close(kind, value, traceback)
        self._finish_result('FAILED')
        try:
            if kind is not None: self._error('REQUEST_PRIMARY_ATTEMPT_FAILED')
            if not self.profiler_drained or not self.cuda_drained: return False
            if kind is not None or self.errors or self.next_phase != len(kernel.PHASES):
                if self.next_phase != len(kernel.PHASES): self._error('REQUEST_PHASES_INCOMPLETE')
                return False
            began = self.clock()
            self.finalizing('projecting-recorded-kernels', kernel.digest(kernel.packed(self.intent)))
            descriptor = anonymous_export(self.profiler)
            with os.fdopen(descriptor, 'rb') as incoming:
                projected, report = kernel.capture_projection(incoming, self.intent)
            kernel.need(self.clock() - began <= FINALIZATION_SECONDS, 'REQUEST_FINALIZATION_BUDGET')
            report.update(profiler_drained=True, cuda_drained=True, profiled_elapsed_seconds=self.clock() - self.started)
            self.projected, self.measurement = projected, report
            self._finish_result('CAPTURED')
            self.result['recorded_kernel_union_seconds'] = report['recorded_kernel_union_seconds']
        except BaseException as error:
            # A completed primary artifact keeps its contract. Only measurement
            # fails, provided stop+CUDA drain are known. No exception details or
            # raw trace data are retained or printed.
            self._error(str(error) if isinstance(error, kernel.RequestKernelError) else 'REQUEST_MEASUREMENT_FAILED')
            if isinstance(error, (KeyboardInterrupt, SystemExit)): raise
        finally:
            self.result['errors'] = list(self.errors)
            if self.profiler_drained and self.owns_lock: _LOCK.release(); self.owns_lock = False
        return False
