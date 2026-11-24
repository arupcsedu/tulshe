"""Independent actual-loopback acceptance for both CPU serving transports.

Only the model/business object is a recording fixture. Handler parsing, socket
deadlines, admission, actual threads and cleanup belong to the production code.
"""
from contextlib import contextmanager
import importlib
import json
import socket
import threading
import time
from types import SimpleNamespace

import pytest

from tests.verification.cpu_http.fixtures import (
    RecordingCell, Trickler, connection, envelope, http, post_headers,
    read_until_closed, wait_until,
)

MODULES = ('ml.serve_pretrained', 'ml.serve_private')


def policy(**changes):
    from ml.serving_http import HTTPPolicy
    values = dict(max_connections=3, header_timeout=0.55,
                  header_idle_timeout=0.25, body_timeout=0.60,
                  body_idle_timeout=0.25, write_timeout=0.5,
                  max_header_bytes=2048, max_body_bytes=1024)
    values.update(changes)
    return HTTPPolicy(**values)


@contextmanager
def running(module_name, **limits):
    module = importlib.import_module(module_name)
    cell = RecordingCell()
    server = module.build_server(cell, 0, host='127.0.0.1', policy=policy(**limits))
    address = server.server_address
    assert address[0] == '127.0.0.1' and address[1] > 0
    thread = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': 0.01},
                              name='owned-independent-http-listener')
    thread.start()
    owned = SimpleNamespace(server=server, cell=cell, address=address, thread=thread)
    try:
        yield owned
    finally:
        cell.release.set()
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
        assert not thread.is_alive(), 'Owned listener thread remained alive'
        wait_until(lambda: server.snapshot()['active_connections'] == 0
                   and server.snapshot()['active_operations'] == 0)
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as check:
            check.settimeout(0.2)
            assert check.connect_ex(address) != 0, 'Owned port still accepts connections'
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as check:
            check.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            check.bind(address)


@pytest.fixture(params=MODULES)
def server(request):
    with running(request.param) as owned:
        yield owned


def assert_no_business(owned):
    assert owned.cell.calls == []
    assert owned.cell.purges == []
    assert owned.server.snapshot()['active_operations'] == 0


def rejected(raw):
    assert raw.startswith(b'HTTP/'), raw
    assert int(raw.split(b' ', 2)[1]) in {400, 408, 411, 413, 422, 431}, raw


def test_complete_request_returns_whole_literal_json_exactly_once(server):
    status, headers, raw = http(server.address, 'POST', '/generate', body=envelope())
    assert status == 200
    assert headers['Content-Type'].startswith('application/json')
    assert headers['Cache-Control'] == 'no-store'
    value = json.loads(raw)
    assert value['text'] == 'Literal <b>data</b> — ঢাকা / 東京'
    assert value['usage'] == {'input_tokens': 1, 'output_tokens': 1, 'total_tokens': 2}
    assert server.cell.calls == [envelope()]
    wait_until(lambda: server.server.snapshot()['active_connections'] == 0)
    assert http(server.address)[0] == 200
    assert server.cell.calls == [envelope()]


@pytest.mark.parametrize('method,path', [('GET', '/healthz'), ('POST', '/generate'),
                                         ('DELETE', '/v1/attempts/scoped-id')])
def test_missing_auth_is_401_before_business(server, method, path):
    status, _, _ = http(server.address, method, path, body={} if method == 'POST' else None,
                        authorized=False)
    assert status == 401
    assert_no_business(server)


def test_unauthorized_unfinished_body_does_not_wait_for_body_deadline(server):
    with connection(server.address, post_headers(length='512', authorized=False)) as stream:
        raw = read_until_closed(stream)
    assert raw.startswith(b'HTTP/') and int(raw.split(b' ', 2)[1]) == 401
    assert_no_business(server)


@pytest.mark.parametrize('method', ['GET', 'POST', 'DELETE'])
def test_authenticated_unknown_route_is_404_without_business(server, method):
    status, _, _ = http(server.address, method, '/not-an-endpoint', body={} if method == 'POST' else None)
    assert status == 404
    assert_no_business(server)


def test_unknown_authenticated_route_does_not_read_declared_stalled_body(server):
    with connection(server.address, post_headers(length='512', path='/not-an-endpoint')) as stream:
        raw = read_until_closed(stream)
    assert raw.startswith(b'HTTP/') and int(raw.split(b' ', 2)[1]) == 404
    assert_no_business(server)


@pytest.mark.parametrize('length', [None, '0', '-1', '+2', 'NaN', '1e1', '2,2', '1025'])
def test_invalid_or_oversize_lengths_fail_before_any_generate(server, length):
    with connection(server.address, post_headers(length=length) + b'{}') as stream:
        rejected(read_until_closed(stream))
    assert_no_business(server)


@pytest.mark.parametrize('extra', [
    ('Content-Length: 2',),
    ('Content-Length: 3',),
    ('Transfer-Encoding: chunked',),
    ('Transfer-Encoding: identity',),
])
def test_duplicate_or_transfer_encoding_framing_never_dispatches(server, extra):
    # Complete '{}' makes an implementation that ignores ambiguous headers call
    # the recording boundary; a timeout cannot accidentally prove rejection.
    with connection(server.address, post_headers(length='2', extra=extra) + b'{}') as stream:
        rejected(read_until_closed(stream))
    assert_no_business(server)


def test_complete_malformed_json_never_enters_business_operation(server):
    with connection(server.address, post_headers(length='1') + b'{') as stream:
        rejected(read_until_closed(stream))
    assert_no_business(server)


def test_oversized_headers_reject_without_business(server):
    prefix = ('GET /healthz HTTP/1.0\r\nHost: 127.0.0.1\r\nAuthorization: Bearer '
              + RecordingCell.token + '\r\nX-Oversized: ').encode()
    with connection(server.address, prefix + b'a' * 2500 + b'\r\n\r\n') as stream:
        rejected(read_until_closed(stream))
    assert_no_business(server)


def test_header_idle_timeout_closes_empty_connection_and_recovers_slot(server):
    with connection(server.address) as stream:
        wait_until(lambda: server.server.snapshot()['active_connections'] == 1)
        raw = read_until_closed(stream)
    assert not raw or raw.startswith(b'HTTP/')
    wait_until(lambda: server.server.snapshot()['active_connections'] == 0)
    assert server.server.snapshot()['timed_out_reads'] >= 1
    assert http(server.address)[0] == 200
    assert_no_business(server)


def test_header_absolute_timeout_survives_continuous_trickle(server):
    with connection(server.address, b'GET /healthz HTTP/1.0\r\nX-Slow: ') as stream:
        with Trickler(stream, byte=b'a') as writer:
            raw = read_until_closed(stream, timeout=1.8)
            assert writer.sent >= 2
    assert not raw or raw.startswith(b'HTTP/')
    wait_until(lambda: server.server.snapshot()['active_connections'] == 0)
    assert server.server.snapshot()['timed_out_reads'] >= 1
    assert_no_business(server)


def test_body_idle_timeout_closes_incomplete_json_before_generate(server):
    with connection(server.address, post_headers(length='512') + b'{') as stream:
        rejected(read_until_closed(stream))
    wait_until(lambda: server.server.snapshot()['active_connections'] == 0)
    assert server.server.snapshot()['timed_out_reads'] >= 1
    assert_no_business(server)


def test_body_absolute_timeout_survives_continuous_trickle(server):
    with connection(server.address, post_headers(length='512') + b'{') as stream:
        with Trickler(stream) as writer:
            rejected(read_until_closed(stream, timeout=1.8))
            assert writer.sent >= 2
    wait_until(lambda: server.server.snapshot()['active_connections'] == 0)
    assert server.server.snapshot()['timed_out_reads'] >= 1
    assert_no_business(server)


@pytest.mark.parametrize('module_name', MODULES)
def test_connection_overflow_recovers_after_only_stalled_owner_closes(module_name):
    with running(module_name, max_connections=2, body_idle_timeout=1.0, body_timeout=2.0) as owned:
        first = connection(owned.address, post_headers(length='512') + b'{')
        second = connection(owned.address, post_headers(length='512') + b'{')
        try:
            wait_until(lambda: owned.server.snapshot()['active_connections'] == 2)
            assert http(owned.address)[0] == 503
            assert owned.server.snapshot()['rejected_connections'] >= 1
            assert_no_business(owned)
        finally:
            first.close()
            second.close()
        wait_until(lambda: owned.server.snapshot()['active_connections'] == 0)
        assert http(owned.address)[0] == 200
        assert_no_business(owned)


@pytest.mark.parametrize('module_name', MODULES)
def test_complete_input_keeps_connected_result_after_input_deadline(module_name):
    with running(module_name, body_timeout=0.3, body_idle_timeout=0.15) as owned:
        body = json.dumps(envelope('block-in-active-generation')).encode()
        with connection(owned.address, post_headers(length=str(len(body))) + body) as stream:
            try:
                assert owned.cell.started.wait(1)
                time.sleep(0.45)
                assert owned.server.snapshot()['active_operations'] == 1
                assert len(owned.cell.calls) == 1
            finally:
                owned.cell.release.set()
            raw = read_until_closed(stream)
        head, response = raw.split(b'\r\n\r\n', 1)
        assert int(head.split(b' ', 2)[1]) == 200
        assert json.loads(response)['text'] == 'Literal <b>data</b> — ঢাকা / 東京'
        assert len(owned.cell.calls) == 1


@pytest.mark.parametrize('module_name', MODULES)
def test_active_disconnected_generation_keeps_operation_slot_past_input_deadline(module_name):
    with running(module_name, max_connections=3, body_timeout=0.3, body_idle_timeout=0.15) as owned:
        body = json.dumps(envelope('block-in-active-generation')).encode()
        stream = connection(owned.address, post_headers(length=str(len(body))) + body)
        try:
            assert owned.cell.started.wait(1)
            stream.close()
            # This is beyond both input deadlines; the complete body has already
            # become real work. Disconnect must not make its slot reusable.
            time.sleep(0.45)
            assert owned.server.snapshot()['active_operations'] == 1
            assert len(owned.cell.calls) == 1
            assert http(owned.address, 'POST', '/generate', body=envelope('must-not-be-dispatched'))[0] == 429
            assert len(owned.cell.calls) == 1
        finally:
            stream.close()
            owned.cell.release.set()
        wait_until(lambda: owned.server.snapshot()['active_operations'] == 0)
        assert http(owned.address, 'POST', '/generate', body=envelope('fresh-after-release'))[0] == 200
        assert [value['request_id'] for value in owned.cell.calls] == ['block-in-active-generation', 'fresh-after-release']


@pytest.mark.parametrize('module_name', MODULES)
def test_shutdown_retains_active_work_until_real_call_returns(module_name):
    with running(module_name, body_timeout=0.3, body_idle_timeout=0.15) as owned:
        body = json.dumps(envelope('block-in-active-generation')).encode()
        stream = connection(owned.address, post_headers(length=str(len(body))) + body)
        closed = threading.Event()

        def stop_owned():
            owned.server.shutdown()
            owned.server.server_close()
            closed.set()

        closer = threading.Thread(target=stop_owned, name='owned-independent-http-closer')
        try:
            assert owned.cell.started.wait(1)
            closer.start()
            wait_until(lambda: owned.server.snapshot()['closing'])
            time.sleep(0.45)
            assert not closed.is_set(), 'Shutdown falsely finished while real work remained'
            assert owned.server.snapshot()['active_operations'] == 1
            assert len(owned.cell.calls) == 1
        finally:
            owned.cell.release.set()
            if closer.ident is not None:
                closer.join(timeout=2)
        try:
            assert closed.is_set() and not closer.is_alive()
            raw = read_until_closed(stream)
            assert int(raw.split(b' ', 2)[1]) == 200
            assert len(owned.cell.calls) == 1
        finally:
            stream.close()


@pytest.mark.parametrize('module_name', MODULES)
def test_shutdown_releases_unfinished_input_without_waiting_its_longer_idle_budget(module_name):
    with running(module_name, header_timeout=3, header_idle_timeout=2,
                 body_timeout=3, body_idle_timeout=2) as owned:
        streams = [connection(owned.address, post_headers(length='512') + b'{') for _ in range(2)]
        closed = threading.Event()

        def stop_owned():
            owned.server.shutdown()
            owned.server.server_close()
            closed.set()

        closer = threading.Thread(target=stop_owned, name='owned-independent-input-closer')
        try:
            wait_until(lambda: owned.server.snapshot()['phases']['body'] == 2)
            closer.start()
            assert closed.wait(1.2), 'Shutdown waited for unfinished input idle expiry'
            assert owned.server.snapshot()['active_connections'] == 0
            assert_no_business(owned)
        finally:
            for stream in streams:
                stream.close()
            if closer.ident is not None:
                closer.join(timeout=3)
            assert not closer.is_alive()


@pytest.mark.parametrize('module_name', MODULES)
def test_two_instances_have_independent_connection_capacity(module_name):
    with running(module_name, max_connections=1, body_idle_timeout=1.0, body_timeout=2.0) as first:
        with running(module_name, max_connections=1) as second:
            stream = connection(first.address, post_headers(length='512') + b'{')
            try:
                wait_until(lambda: first.server.snapshot()['active_connections'] == 1)
                assert http(first.address)[0] == 503
                assert http(second.address)[0] == 200
                assert http(second.address, 'POST', '/generate', body=envelope())[0] == 200
                assert first.cell.calls == [] and second.cell.calls == [envelope()]
            finally:
                stream.close()


def test_business_error_is_generic_and_does_not_retry(server):
    status, _, raw = http(server.address, 'POST', '/generate', body=envelope('throw-private-error'))
    assert status == 422
    assert b'must-not-expose-internal-fixture-error' not in raw
    assert len(server.cell.calls) == 1
    wait_until(lambda: server.server.snapshot()['active_operations'] == 0)
    assert http(server.address)[0] == 200
    assert len(server.cell.calls) == 1


def test_scoped_delete_uses_one_purge_call_and_releases_operation_slot(server):
    status, _, raw = http(server.address, 'DELETE', '/v1/attempts/scoped-id',
                          additional_headers={'X-Workspace-ID': 'http-fixture-only'})
    assert status == 200 and json.loads(raw)['purged'] is True
    assert server.cell.purges == [('scoped-id', 'http-fixture-only')]
    assert server.cell.calls == []
    wait_until(lambda: server.server.snapshot()['active_operations'] == 0)


def test_private_health_withdrawal_preserves_existing_policy_behavior():
    with running('ml.serve_private') as owned:
        owned.cell.policy_allowed = False
        status, _, raw = http(owned.address)
        assert status == 503 and json.loads(raw)['ready'] is False
        assert_no_business(owned)
