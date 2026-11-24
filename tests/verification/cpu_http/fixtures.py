"""Independent loopback HTTP fixtures; no tokenizer, model, database or GPU."""
from __future__ import annotations
from http.client import HTTPConnection
import json
import socket
import threading
import time


class RecordingCell:
    """Record calls at the business boundary without impersonating inference."""
    token = 'cpu-http-independent-fixture-token-not-a-production-secret'
    manifest = {
        'model_id': 'recording-cell-no-model',
        'release_id': 'independent-http-fixture',
        'adapter_sha256': '0' * 64,
        'checkpoint_digest': '0' * 64,
        'runtime_code_digest': '0' * 64,
        'workspace_namespace': 'http-fixture-only',
        'private_runtime_code_digest': '0' * 64,
    }

    def __init__(self):
        self.calls = []
        self.purges = []
        self.lock = threading.Lock()
        self.started = threading.Event()
        self.release = threading.Event()
        self.policy_allowed = True

    def policy_check(self):
        if not self.policy_allowed:
            raise ValueError('fixture policy is withdrawn')
        return {'synthetic_transport_fixture': True}

    def generate(self, body):
        with self.lock:
            self.calls.append(body)
        if body.get('request_id') == 'block-in-active-generation':
            self.started.set()
            if not self.release.wait(5):
                raise TimeoutError('independent fixture release was not signalled')
        if body.get('request_id') == 'throw-private-error':
            raise ValueError('must-not-expose-internal-fixture-error')
        return {'request_id': body.get('request_id'), 'state': 'completed',
                'text': 'Literal <b>data</b> — ঢাকা / 東京',
                'usage': {'input_tokens': 1, 'output_tokens': 1, 'total_tokens': 2},
                'synthetic_transport_fixture': True}

    def purge(self, request_id, workspace_id):
        with self.lock:
            self.purges.append((request_id, workspace_id))
        return {'purged': True, 'request_id': request_id}


def envelope(request_id='ordinary-complete-request'):
    return {'request_id': request_id, 'workspace_id': 'http-fixture-only',
            'job_id': request_id, 'release_id': 'independent-http-fixture',
            'checkpoint_digest': '0' * 64, 'prompt': 'Original transport fixture',
            'parameters': {'max_output_tokens': 1}}


def wait_until(predicate, timeout=2):
    deadline = time.monotonic() + timeout
    while not predicate():
        if time.monotonic() >= deadline:
            raise AssertionError('Owned HTTP state did not reach the required condition')
        time.sleep(0.01)


def http(address, method='GET', path='/healthz', *, body=None, authorized=True, timeout=2, additional_headers=None):
    connection = HTTPConnection(address[0], address[1], timeout=timeout)
    headers = {'Authorization': 'Bearer ' + RecordingCell.token} if authorized else {}
    headers.update(additional_headers or {})
    if body is not None:
        body = json.dumps(body).encode()
        headers['Content-Type'] = 'application/json'
    try:
        connection.request(method, path, body=body, headers=headers)
        response = connection.getresponse()
        raw = response.read(65537)
        assert len(raw) <= 65536
        return response.status, dict(response.getheaders()), raw
    finally:
        connection.close()


def connection(address, initial=b''):
    stream = socket.create_connection(address, timeout=2)
    if initial:
        stream.sendall(initial)
    return stream


def post_headers(*, length='4096', path='/generate', authorized=True, extra=()):
    rows = [f'POST {path} HTTP/1.0', 'Host: 127.0.0.1']
    if authorized:
        rows.append('Authorization: Bearer ' + RecordingCell.token)
    if length is not None:
        rows.append('Content-Length: ' + length)
    rows.extend(extra)
    return ('\r\n'.join(rows) + '\r\n\r\n').encode()


def read_until_closed(stream, *, timeout=2):
    deadline = time.monotonic() + timeout
    raw = bytearray()
    while True:
        remaining = deadline - time.monotonic()
        assert remaining > 0, 'Owned connection was not bounded'
        stream.settimeout(remaining)
        try:
            chunk = stream.recv(8192)
        except ConnectionResetError:
            break
        if not chunk:
            break
        raw.extend(chunk)
        assert len(raw) <= 65536
    return bytes(raw)


class Trickler:
    """Keep writing inside the idle budget until a total deadline closes us."""
    def __init__(self, stream, *, byte=b' ', interval=0.04):
        self.stream = stream
        self.byte = byte
        self.interval = interval
        self.stop = threading.Event()
        self.closed = threading.Event()
        self.sent = 0
        self.thread = threading.Thread(target=self.run, name='owned-http-trickler')

    def run(self):
        while not self.stop.is_set():
            try:
                self.stream.sendall(self.byte)
                self.sent += 1
            except OSError:
                self.closed.set()
                return
            self.stop.wait(self.interval)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *error):
        self.stop.set()
        self.thread.join(timeout=1)
        assert not self.thread.is_alive(), 'Owned trickler thread did not stop'
