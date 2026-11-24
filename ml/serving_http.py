"""Finite CPU-cell transport admission; model execution has no input timer."""
from contextlib import contextmanager
from dataclasses import dataclass
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import math
import os
from pathlib import Path
import socket
import threading
import time

LEGACY_PUBLIC_SOURCES = ('serve_pretrained.py', 'pretrained.py', 'pipeline.py')
PUBLIC_SOURCES = LEGACY_PUBLIC_SOURCES + ('__init__.py', 'serving_http.py')
LEGACY_INIT_SHA256 = '39dd81d3cabab173df33341bc5974f5cf29cbafdee6c4174a9a825b8acaf18f4'
LEGACY_PRIVATE_SOURCES = ('serve_private.py', 'serve_pretrained.py', 'pretrained.py',
                          'pipeline.py', 'lineage.py', '__init__.py')
PRIVATE_SOURCES = LEGACY_PRIVATE_SOURCES + ('serving_http.py',)


def source_files(directory, *, private=False):
    # Presence chooses one closed format. Never retry a legacy digest after a
    # current-format mismatch, including a broken or linked helper.
    current = os.path.lexists(Path(directory) / 'serving_http.py')
    return (PRIVATE_SOURCES if current else LEGACY_PRIVATE_SOURCES) if private else (PUBLIC_SOURCES if current else LEGACY_PUBLIC_SOURCES)


def source_hashes(directory, *, private=False, closed=False):
    root = Path(directory)
    result = {}
    names = source_files(root, private=private)
    if closed:
        expected = set(names) | ({'__init__.py'} if not private else set())
        if {path.name for path in root.iterdir()} != expected:
            raise ValueError('Unexpected entry in the closed signed serving snapshot')
    if not private and names == LEGACY_PUBLIC_SOURCES:
        marker = root / '__init__.py'
        if marker.is_symlink() or not marker.is_file() or hashlib.sha256(marker.read_bytes()).hexdigest() != LEGACY_INIT_SHA256:
            raise ValueError('Legacy public serving requires its reviewed package initializer')
    for name in names:
        path = root / name
        if path.is_symlink() or not path.is_file():
            raise ValueError('The signed serving source must contain regular files')
        result[name] = hashlib.sha256(path.read_bytes()).hexdigest()
    return result


@dataclass(frozen=True)
class HTTPPolicy:
    max_connections: int = 16
    header_timeout: float = 5.0
    header_idle_timeout: float = 1.0
    body_timeout: float = 5.0
    body_idle_timeout: float = 1.0
    write_timeout: float = 2.0
    max_header_bytes: int = 16384
    max_body_bytes: int = 16384

    def __post_init__(self):
        for name, maximum in [('max_connections', 128), ('max_header_bytes', 65536), ('max_body_bytes', 16384)]:
            value = getattr(self, name)
            if type(value) is not int or not 1 <= value <= maximum:
                raise ValueError('Invalid bounded HTTP policy')
        for name in ('header_timeout', 'header_idle_timeout', 'body_timeout', 'body_idle_timeout', 'write_timeout'):
            value = getattr(self, name)
            if type(value) not in (int, float) or not math.isfinite(value) or not 0 < value <= 300:
                raise ValueError('Invalid bounded HTTP deadline')


class InputTimeout(TimeoutError):
    pass


class HeaderLimit(ValueError):
    pass


class CellBusy(RuntimeError):
    pass


class _Input:
    def __init__(self, connection, server):
        self.connection, self.server = connection, server
        self.buffer = bytearray()
        self.closed = False
        self.header_bytes = 0
        self.phase = 'headers'
        self.deadline = server.accepted_at(connection) + server.policy.header_timeout
        self.idle = server.policy.header_idle_timeout
        self.failed = False

    def _timeout(self):
        if not self.failed:
            self.failed = True
            self.server.read_timed_out()
        raise InputTimeout('Request input deadline exceeded')

    def _check(self):
        if self.deadline is not None and time.monotonic() >= self.deadline:
            self._timeout()

    def _receive(self, maximum=4096):
        self._check()
        remaining = self.deadline - time.monotonic()
        if remaining <= 0:
            self._timeout()
        self.connection.settimeout(min(self.idle, remaining))
        try:
            data = self.connection.recv(maximum)
        except TimeoutError:
            self._timeout()
        self._check()
        return data

    def readline(self, size=-1):
        self._check()
        maximum = self.server.policy.max_header_bytes - self.header_bytes + 1
        limit = min(size, maximum) if size >= 0 else maximum
        result = bytearray()
        while len(result) < limit:
            self._check()
            if self.buffer:
                available = min(len(self.buffer), limit - len(result))
                end = self.buffer.find(b'\n', 0, available)
                count = end + 1 if end >= 0 else available
                result.extend(self.buffer[:count])
                del self.buffer[:count]
                if end >= 0:
                    break
            else:
                data = self._receive()
                if not data:
                    break
                self.buffer.extend(data)
        self.header_bytes += len(result)
        if self.header_bytes > self.server.policy.max_header_bytes:
            raise HeaderLimit('Request headers exceed the bounded envelope')
        return bytes(result)

    def begin_body(self):
        self.phase = 'body'
        self.deadline = time.monotonic() + self.server.policy.body_timeout
        self.idle = self.server.policy.body_idle_timeout
        self.server.set_phase(self.connection, 'body')

    def read(self, size):
        result = bytearray()
        while len(result) < size:
            self._check()
            if self.buffer:
                count = min(len(self.buffer), size - len(result))
                result.extend(self.buffer[:count])
                del self.buffer[:count]
            else:
                data = self._receive(min(4096, size - len(result)))
                if not data:
                    break
                self.buffer.extend(data)
        self._check()
        return bytes(result)

    def finish_input(self):
        self.deadline = None
        self.connection.settimeout(None)
        self.server.set_phase(self.connection, 'ready')

    def close(self):
        self.closed = True
        self.buffer.clear()


class BoundedHandler(BaseHTTPRequestHandler):
    def setup(self):
        super().setup()
        self.rfile.close()
        self.rfile = _Input(self.connection, self.server)

    def handle_one_request(self):
        try:
            super().handle_one_request()
        except HeaderLimit:
            self.requestline = getattr(self, 'requestline', '')
            self.request_version = getattr(self, 'request_version', 'HTTP/1.0')
            self.command = getattr(self, 'command', None)
            try:
                self.send_error(431, 'Bounded request headers required')
            except OSError:
                pass
        except OSError:
            pass  # A disconnected caller cannot cancel or repeat model work.
        finally:
            self.close_connection = True  # One complete request per connection.

    def end_headers(self):
        self.server.set_phase(self.connection, 'write')
        self.connection.settimeout(self.server.policy.write_timeout)
        super().end_headers()

    def read_body(self):
        lengths = self.headers.get_all('Content-Length', [])
        if self.headers.get_all('Transfer-Encoding') or len(lengths) != 1:
            raise ValueError('One bounded Content-Length is required')
        value = lengths[0]
        if not value.isascii() or not value.isdecimal():
            raise ValueError('One bounded Content-Length is required')
        size = int(value)
        if not 1 <= size <= self.server.policy.max_body_bytes:
            raise ValueError('Bounded JSON body required')
        self.rfile.begin_body()
        raw = self.rfile.read(size)
        if len(raw) != size:
            raise ValueError('The complete JSON body is required')
        self.rfile.finish_input()
        return raw

    def call_cell(self, function, *args):
        self.rfile.finish_input()
        with self.server.operation(self.connection):
            return function(*args)


class BoundedHTTPServer(ThreadingHTTPServer):
    daemon_threads = False
    block_on_close = True

    def __init__(self, address, handler, *, policy=None):
        self.policy = policy or HTTPPolicy()
        self.request_queue_size = self.policy.max_connections
        self._capacity = threading.BoundedSemaphore(self.policy.max_connections)
        self._operation = threading.Lock()
        self._state_lock = threading.Lock()
        self._connections = {}
        self._active_operations = self._rejected = self._timeouts = 0
        self._closing = False
        super().__init__(address, handler)

    def snapshot(self):
        with self._state_lock:
            phases = {name: sum(row['phase'] == name for row in self._connections.values())
                      for name in ('headers', 'body', 'ready', 'work', 'write')}
            return {'active_connections': len(self._connections), 'active_operations': self._active_operations,
                    'rejected_connections': self._rejected, 'timed_out_reads': self._timeouts,
                    'phases': phases, 'closing': self._closing}

    def accepted_at(self, connection):
        with self._state_lock:
            return self._connections[connection]['accepted_at']

    def set_phase(self, connection, phase):
        with self._state_lock:
            if connection in self._connections:
                self._connections[connection]['phase'] = phase

    def read_timed_out(self):
        with self._state_lock:
            self._timeouts += 1

    def _reject(self, request):
        with self._state_lock:
            self._rejected += 1
        try:
            request.settimeout(min(.1, self.policy.write_timeout))
            request.sendall(b'HTTP/1.0 503 Service Unavailable\r\nContent-Type: application/json\r\nContent-Length: 21\r\nConnection: close\r\n\r\n{"error":"cell_busy"}')
        except OSError:
            pass
        finally:
            self.shutdown_request(request)

    def process_request(self, request, client_address):
        if not self._capacity.acquire(blocking=False):
            return self._reject(request)
        with self._state_lock:
            closing = self._closing
            if not closing:
                self._connections[request] = {'phase': 'headers', 'accepted_at': time.monotonic()}
        if closing:
            self._capacity.release()
            return self._reject(request)
        try:
            super().process_request(request, client_address)
        except BaseException:
            self._finished(request)
            self.shutdown_request(request)
            raise

    def _finished(self, request):
        with self._state_lock:
            removed = self._connections.pop(request, None)
        if removed is not None:
            self._capacity.release()

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._finished(request)

    @contextmanager
    def operation(self, connection):
        # Cell.generate already serializes its durable attempt. Admission here
        # is intentionally nonqueued and holds until the real operation returns.
        with self._state_lock:
            if self._closing or not self._operation.acquire(blocking=False):
                raise CellBusy('The CPU cell is already processing an operation')
            self._active_operations += 1
            self._connections[connection]['phase'] = 'work'
        try:
            yield
        finally:
            with self._state_lock:
                self._active_operations -= 1
                if connection in self._connections:
                    self._connections[connection]['phase'] = 'ready'
                self._operation.release()

    def _begin_close(self):
        with self._state_lock:
            self._closing = True
            readers = [connection for connection, row in self._connections.items()
                       if row['phase'] in {'headers', 'body'}]
        for connection in readers:
            try:
                connection.shutdown(socket.SHUT_RD)
            except OSError:
                pass

    def shutdown(self):
        self._begin_close()
        super().shutdown()

    def server_close(self):
        self._begin_close()
        super().server_close()  # Join real operations; never release them early.
