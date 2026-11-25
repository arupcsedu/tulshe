"""Finite independent raw-HTTP acceptance; never import the API in this process."""
from __future__ import annotations
import argparse
from contextvars import ContextVar
import hashlib
import hmac
import http.client
import json
import os
from pathlib import Path
import secrets
import signal
import socket
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[3]
CURRENT_REQUEST = ContextVar('webhook_qa_request', default=None)
ROUTES = {'fixture': ('/v1/webhooks/fixture', 100000, 'invalid_event'),
          'commerce': ('/v1/webhooks/stripe', 1048576, 'event_size_limit')}
MODES = ('tiny', 'exact-cap', 'declared-overflow', 'chunked-overflow',
         'stall', 'trickle', 'disconnect')
SOURCE_FILES = ('services/api/main.py', 'services/api/commerce.py',
    'services/api/request_body.py', 'services/api/errors.py', 'services/api/db.py',
    'services/api/purchases.py', 'services/api/config.py', 'services/api/billing.py',
    'services/api/jobs.py', 'services/api/payment_channels.py',
    'observability/telemetry.py', 'observability/error_boundary.py',
    'tests/verification/webhook_body/campaign.py',
    'tests/verification/webhook_body/fixture.py',
    'tests/verification/webhook_body/test_http.py')
FORBIDDEN_PORTS = {8000, 8001, 5173, 55432, 7233, 18210}


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def write_json(path, value):
    temporary = path.with_suffix(path.suffix + '.tmp')
    with temporary.open('w') as stream:
        os.fchmod(stream.fileno(), 0o600)
        json.dump(value, stream, indent=2); stream.write('\n')
    os.replace(temporary, path)


def make_observed_app(app, nonce, counters, handoffs):
    """Transparent byte/hash observer. Only the private state endpoint is added."""
    records = {}
    async def observed(scope, receive, send):
        if scope['type'] != 'http':
            return await app(scope, receive, send)
        headers = dict(scope.get('headers', []))
        if scope.get('path') == '/_qa/state':
            allowed = scope.get('method') == 'GET' and headers.get(b'x-qa-control') == nonce.encode()
            body = json.dumps({'requests': records, 'business_counters': counters,
                               'auth_handoffs': handoffs} if allowed else {'error': 'private_control'}).encode()
            await send({'type': 'http.response.start', 'status': 200 if allowed else 403,
                        'headers': [(b'content-type', b'application/json'),
                                    (b'content-length', str(len(body)).encode())]})
            return await send({'type': 'http.response.body', 'body': body})
        ident = headers.get(b'x-qa-id', b'').decode('ascii', errors='replace')
        if (scope.get('method') != 'POST' or scope.get('path') not in {v[0] for v in ROUTES.values()}
                or not ident.startswith(nonce[:8] + '-') or ident in records or len(records) >= 14):
            raise RuntimeError('Only fourteen exact owned QA requests are permitted')
        if any(row['active'] for row in records.values()):
            counters['concurrent_data'] = counters.get('concurrent_data', 0) + 1
            raise RuntimeError('Only one data request may be active')
        row = {'path': scope['path'], 'active': True, 'received_bytes': 0,
               'response_status': None, 'accepted_at': time.monotonic()}
        records[ident] = row; checksum = hashlib.sha256()
        async def counted_receive():
            message = await receive()
            if message['type'] == 'http.request':
                block = message.get('body', b''); checksum.update(block)
                row['received_bytes'] += len(block); row['sha256'] = checksum.hexdigest()
                if not message.get('more_body', False):
                    row['input_eof_at'] = time.monotonic()
            elif message['type'] == 'http.disconnect':
                row['disconnect_at'] = time.monotonic()
            return message
        async def counted_send(message):
            if message['type'] == 'http.response.start':
                row['response_status'] = message['status']
                row['response_started_at'] = time.monotonic()
            await send(message)
        token = CURRENT_REQUEST.set(ident)
        try:
            return await app(scope, counted_receive, counted_send)
        finally:
            row.update(active=False, finished_at=time.monotonic())
            CURRENT_REQUEST.reset(token)
    return observed


def state(port, nonce):
    connection = http.client.HTTPConnection('127.0.0.1', port, timeout=1)
    try:
        connection.request('GET', '/_qa/state', headers={'X-Qa-Control': nonce})
        response = connection.getresponse(); raw = response.read(65537)
        if response.status != 200 or len(raw) > 65536:
            raise RuntimeError('Private observer unavailable')
        return json.loads(raw)
    finally:
        connection.close()


class Response:
    def __init__(self, connection):
        self.connection = connection; self.raw = bytearray(); self.value = None
    def poll(self, seconds):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            self.connection.settimeout(max(.001, deadline - time.monotonic()))
            try:
                block = self.connection.recv(16385 - len(self.raw))
            except TimeoutError:
                return None
            if not block:
                break
            self.raw.extend(block)
            if len(self.raw) > 16384:
                raise AssertionError('Error response exceeded its independent cap')
            if b'\r\n\r\n' not in self.raw:
                continue
            head, body = bytes(self.raw).split(b'\r\n\r\n', 1)
            lines = head.split(b'\r\n'); status = int(lines[0].split()[1])
            fields = dict(line.lower().split(b':', 1) for line in lines[1:])
            length = int(fields[b'content-length'].strip())
            if len(body) >= length:
                detail = json.loads(body[:length])
                self.value = {'status': status, 'code': detail.get('error', {}).get('code')}
                return self.value
        return self.value


def settled(port, nonce, ident, seconds=2):
    deadline = time.monotonic() + seconds
    while True:
        value = state(port, nonce); row = value['requests'].get(ident)
        if row is not None and not row['active']:
            assert not any(value['business_counters'].values()), value['business_counters']
            return value, row
        if time.monotonic() >= deadline:
            raise AssertionError('Owned request did not leave active state')
        time.sleep(.02)


def one_case(port, nonce, kind, mode, secret):
    path, cap, oversize_code = ROUTES[kind]
    ident = nonce[:8] + '-' + kind + '-' + mode
    tiny = b'{\r\n  "message": "caf\xc3\xa9", "n": 1\r\n}\n'
    body = tiny if mode == 'tiny' else tiny + b' ' * (cap - len(tiny)) if mode == 'exact-cap' else b'{' + b'x' * cap
    chunked = mode in {'tiny', 'chunked-overflow'}
    size = cap + 1 if mode.endswith('overflow') else cap if mode == 'exact-cap' else 64
    connection = socket.create_connection(('127.0.0.1', port), timeout=2)
    response = Response(connection); started = time.monotonic()
    result = {'id': ident, 'kind': kind, 'mode': mode, 'path': path, 'cap_bytes': cap}
    try:
        headers = [f'POST {path} HTTP/1.1', 'Host: 127.0.0.1', 'Content-Type: application/json',
                   'Connection: close', 'X-Qa-Id: ' + ident,
                   'X-Fixture-Signature: deliberately-invalid-synthetic-signature',
                   'Stripe-Signature: deliberately-invalid-synthetic-signature',
                   'Transfer-Encoding: chunked' if chunked else 'Content-Length: ' + str(size)]
        connection.sendall(('\r\n'.join(headers) + '\r\n\r\n').encode())
        if mode in {'tiny', 'exact-cap'}:
            split = tiny.index(b'\xc3') + 1
            pieces = [body[:1], body[1:split], body[split:]]
            for piece in pieces:
                connection.sendall((format(len(piece), 'x').encode() + b'\r\n' + piece + b'\r\n') if chunked else piece)
            if chunked:
                connection.sendall(b'0\r\n\r\n')
            actual = response.poll(2)
            expected = 'invalid_signature' if kind == 'fixture' else 'invalid_payment_notification'
            assert actual == {'status': 401, 'code': expected}, actual
            result['response'] = actual
        elif mode == 'declared-overflow':
            # Do not send any body: declaration must reject before first receive.
            actual = response.poll(2)
            assert actual == {'status': 413, 'code': oversize_code}, actual
            result['response'] = actual
        elif mode == 'chunked-overflow':
            connection.sendall(format(len(body), 'x').encode() + b'\r\n' + body + b'\r\n')
            actual = response.poll(2)  # No terminating zero-chunk is ever supplied.
            assert actual == {'status': 413, 'code': oversize_code}, actual
            result['response'] = actual
        elif mode in {'stall', 'trickle'}:
            connection.sendall(b'{')
            until = started + 12
            actual = None
            while time.monotonic() < until and actual is None:
                actual = response.poll(min(.4, until - time.monotonic()))
                if actual is None and mode == 'trickle':
                    connection.sendall(b' ')
            assert actual == {'status': 408, 'code': 'request_body_timeout'}, actual
            # The production input deadline is still10s;2s is scheduler/transport
            # observation tolerance, not a changed application timeout.
            assert 9 <= time.monotonic() - started < 12
            result['response'] = actual
        else:
            connection.sendall(b'{')
            connection.shutdown(socket.SHUT_RDWR)
    finally:
        connection.close()
    value, row = settled(port, nonce, ident)
    result.update(seconds=time.monotonic() - started, observer=row)
    if mode in {'tiny', 'exact-cap'}:
        assert row['received_bytes'] == len(body) and row['sha256'] == hashlib.sha256(body).hexdigest()
        assert 'input_eof_at' in row
        if kind == 'fixture':
            expected_handoff = {'bytes': len(body), 'sha256': hashlib.sha256(body).hexdigest(),
                'synthetic_hmac': hmac.new(secret.encode(), b'1700000000.' + body, hashlib.sha256).hexdigest()}
            assert value['auth_handoffs'][ident] == expected_handoff
            result['raw_bytes_and_real_fixture_signer_preserved'] = True
    elif mode == 'declared-overflow':
        assert row['received_bytes'] == 0 and 'input_eof_at' not in row
    elif mode == 'chunked-overflow':
        assert row['received_bytes'] == cap + 1 and 'input_eof_at' not in row
    elif mode == 'disconnect':
        assert row['response_status'] == 400 and 'disconnect_at' in row
    else:
        assert row['received_bytes'] < 64 and 'input_eof_at' not in row
    return result


def start_ticks(pid):
    return (Path('/proc') / str(pid) / 'stat').read_text().rsplit(')', 1)[1].split()[19]


def process_matches(process, ticks):
    try:
        return process.poll() is None and start_ticks(process.pid) == ticks
    except FileNotFoundError:
        return False



def listener_owned(pid, ticks, port):
    if start_ticks(pid) != ticks:
        raise RuntimeError('Owned server start identity changed')
    sockets = set()
    for fd in (Path('/proc') / str(pid) / 'fd').iterdir():
        try:
            target = str(fd.readlink())
        except OSError:
            continue
        if target.startswith('socket:['):
            sockets.add(target.removeprefix('socket:[').removesuffix(']'))
    matches = []
    for line in Path('/proc/net/tcp').read_text().splitlines()[1:]:
        fields = line.split()
        if (fields[1] == '0100007F:' + format(port, '04X')
                and fields[3] == '0A' and fields[9] in sockets):
            matches.append(fields[9])
    if len(matches) != 1:
        raise RuntimeError('Exact child does not own the recorded loopback listener')
    return matches[0]


def git(*arguments):
    return subprocess.run(['git', *arguments], cwd=ROOT, capture_output=True, text=True,
                          check=True, timeout=2).stdout.strip()


def run(folder, source_commit):
    started = time.monotonic(); deadline = started + 90
    folder = Path(folder).absolute()
    if folder.exists() or git('rev-parse', 'HEAD') != source_commit or git('status', '--porcelain', '--untracked-files=no'):
        raise RuntimeError('Fresh private folder and exact clean committed source required')
    folder.mkdir(mode=0o700, parents=True)
    before = {p: sha(ROOT / p) for p in SOURCE_FILES}
    nonce = secrets.token_hex(16); secret = 'synthetic-probe-' + secrets.token_hex(32)
    result = {'scope': 'Fourteen actual raw-HTTP cases through guarded real API; direct ASGI only',
        'source_commit': source_commit, 'source_before': before, 'passed': False,
        'cases': [], 'production_body_timeout_seconds': 10, 'outer_budget_seconds': 90,
        'staged_Nginx_or_external_payment_qualification': False}
    process = listener = log = None; ticks = None; port = None
    try:
        listener = socket.socket(); listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind(('127.0.0.1', 0)); listener.listen(16); port = listener.getsockname()[1]
        assert port not in FORBIDDEN_PORTS
        for name in ('data', 'home', 'tmp'):
            (folder / name).mkdir(mode=0o700)
        env = {'PATH': os.environ.get('PATH', '/usr/bin:/bin'), 'HOME': str(folder / 'home'),
            'LANG': 'C.UTF-8', 'PYTHONUNBUFFERED': '1', 'PYTHONDONTWRITEBYTECODE': '1',
            'PYTHONNOUSERSITE': '1', 'TULSHE_PROFILE': 'cpu-dev',
            'TULSHE_DATA_ROOT': str(folder / 'data'), 'TMPDIR': str(folder / 'tmp'),
            'DATABASE_URL': 'postgresql://synthetic:synthetic@127.0.0.1:1/unreachable',
            'TULSHE_SIGNING_KEY': 'synthetic-probe-' + secrets.token_hex(32),
            'TULSHE_FIXTURE_WEBHOOK_SECRET': secret, 'TULSHE_WEBHOOK_BODY_CHILD': '1',
            'TULSHE_PAYMENT_SANDBOX_ENABLED': '0', 'TULSHE_PROVIDER_ENABLED': '0',
            'TULSHE_RESEARCH_WEB_ENABLED': '0', 'TULSHE_OTEL_ENABLED': '0',
            'TULSHE_DECODE_MODE': 'disabled', 'TULSHE_CALCULATOR_ENABLED': '0',
            'TULSHE_CALCULATOR_FIXTURE_ENABLED': '0', 'TULSHE_FIXED_JSON_FIXTURE_ENABLED': '0',
            'TULSHE_TEXT_ENABLED': '0', 'TULSHE_SGLANG_TEXT_ENABLED': '0'}
        settings = {'scope': 'isolated-synthetic-webhook-body-probe', 'source_root': str(ROOT),
            'source_commit': source_commit, 'run_root': str(folder), 'source_sha256': before,
            'port': port, 'listen_fd': listener.fileno(), 'control_nonce': nonce}
        write_json(folder / 'private-settings.json', settings)
        log = (folder / 'server.log').open('xb')
        process = subprocess.Popen([sys.executable, '-B', '-m', 'tests.verification.webhook_body.fixture',
            '--settings', str(folder / 'private-settings.json')], cwd=ROOT, env=env,
            pass_fds=(listener.fileno(),), start_new_session=True, stdin=subprocess.DEVNULL,
            stdout=log, stderr=subprocess.STDOUT)
        ticks = start_ticks(process.pid); listener.close(); listener = None
        result['owned_server'] = {'pid': process.pid, 'start_ticks': ticks, 'port': port}
        ready_until = min(started + 12, deadline - 75)
        while True:
            if not process_matches(process, ticks):
                raise RuntimeError('Guarded API source process exited during startup')
            try:
                initial = state(port, nonce); break
            except (OSError, http.client.HTTPException):
                if time.monotonic() >= ready_until:
                    raise TimeoutError('Guarded API startup deadline')
                time.sleep(.03)
        bootstrap = json.loads((folder / 'server-bootstrap.json').read_text())
        if (any(initial['business_counters'].values()) or initial['requests']
                or bootstrap['lifespan'] != 'off' or bootstrap['pid'] != process.pid
                or bootstrap['source_commit'] != source_commit
                or bootstrap['source_sha256'] != before
                or len(bootstrap['guards_installed']) < 30):
            raise RuntimeError('Actual guarded bootstrap is not safe for data requests')
        result['owned_server']['listener_inode'] = listener_owned(process.pid, ticks, port)
        result['guarded_bootstrap'] = bootstrap
        for kind in ROUTES:
            for mode in MODES:
                if time.monotonic() >= deadline - 22:
                    raise TimeoutError('No budget for the next bounded case and cleanup')
                result['next_case'] = {'kind': kind, 'mode': mode}
                result['cases'].append(one_case(port, nonce, kind, mode, secret))
                write_json(folder / 'checkpoint.json', result)
        result['observer'] = state(port, nonce)
        assert len(result['observer']['requests']) == 14
        assert all(not r['active'] for r in result['observer']['requests'].values())
        assert not any(result['observer']['business_counters'].values())
        assert len(result['observer']['auth_handoffs']) == 2
        result['passed'] = True
    except BaseException as error:
        result['error_class'] = type(error).__name__
        result['error_message'] = str(error)[:250]
    finally:
        if listener is not None:
            listener.close()
        if process is not None and process_matches(process, ticks):
            try:
                result['observer_at_cleanup'] = state(port, nonce)
            except (OSError, http.client.HTTPException):
                result['observer_unavailable_at_cleanup'] = True
            try:
                os.killpg(process.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            try:
                process.wait(timeout=4)
            except subprocess.TimeoutExpired:
                if process_matches(process, ticks):
                    try:
                        os.killpg(process.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                process.wait(timeout=2)
        if log is not None:
            log.close()
        result['owned_process_stopped'] = process is None or process.poll() is not None
        result['owned_port_released'] = True
        if port is not None:
            with socket.socket() as check:
                check.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                try:
                    check.bind(('127.0.0.1', port))
                except OSError:
                    result['owned_port_released'] = False
        result['source_after'] = {p: sha(ROOT / p) for p in SOURCE_FILES}
        result['source_unchanged'] = before == result['source_after'] and git('rev-parse', 'HEAD') == source_commit and not git('status', '--porcelain', '--untracked-files=no')
        final = folder / 'server-final.json'
        result['server_final'] = json.loads(final.read_text()) if final.exists() else None
        result['all_guard_counters_zero'] = bool(result['server_final']) and not any(result['server_final']['business_counters'].values())
        result['seconds'] = time.monotonic() - started
        result['passed'] = bool(result['passed'] and result['owned_process_stopped']
            and result['owned_port_released'] and result['source_unchanged']
            and result['all_guard_counters_zero'] and result['seconds'] <= 90)
        result['diagnostic_hashes'] = {p.name: sha(p) for p in folder.iterdir() if p.is_file()
                                      and p.name != 'private-settings.json'}
        write_json(folder / 'result.json', result)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--folder', type=Path, required=True)
    parser.add_argument('--source-commit', required=True)
    args = parser.parse_args()
    if os.environ.get('TULSHE_WEBHOOK_BODY_EXECUTION_RELEASE') != '1':
        raise RuntimeError('Coordinator execution not released')
    result = run(args.folder, args.source_commit)
    print(json.dumps({k: result[k] for k in ('passed', 'seconds', 'owned_process_stopped',
                                           'owned_port_released', 'source_unchanged')}))
    return 0 if result['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
