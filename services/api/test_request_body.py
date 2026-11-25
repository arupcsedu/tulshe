"""Pure ASGI stream tests: no API server, database, provider or model imports."""
import asyncio
from collections import deque
import hashlib
import hmac

from fastapi import HTTPException
import pytest
from starlette.requests import Request

from .request_body import DEFAULT_BODY_TIMEOUT, read_body


ROUTES = [(100000, 'invalid_event', 'Webhook is too large.'),
          (1048576, 'event_size_limit', 'The payment notification exceeds its byte cap.')]


class Receive:
    def __init__(self, messages):
        self.messages = deque(messages)
        self.calls = 0

    async def __call__(self):
        self.calls += 1
        assert self.messages, 'The rejected body must not be drained or read after EOF'
        return self.messages.popleft()


def request(receive, declared=None):
    headers = [] if declared is None else [(b'content-length', declared.encode('ascii'))]
    return Request({'type': 'http', 'method': 'POST', 'path': '/', 'headers': headers}, receive)


def fragment(body, *, more=False):
    return {'type': 'http.request', 'body': body, 'more_body': more}


async def collect(req, *, cap=32, timeout=DEFAULT_BODY_TIMEOUT):
    return await read_body(req, max_bytes=cap, oversize_code='bounded_event',
                           oversize_message='Bounded event exceeded.', timeout=timeout)


@pytest.mark.parametrize('cap,code,message', ROUTES)
async def test_declared_overflow_is_rejected_before_first_receive(cap, code, message):
    receive = Receive([fragment(b'not consumed')])
    with pytest.raises(HTTPException) as failure:
        await read_body(request(receive, str(cap + 1)), max_bytes=cap,
                        oversize_code=code, oversize_message=message)
    assert failure.value.status_code == 413
    assert failure.value.detail == {'code': code, 'message': message, 'details': {}}
    assert receive.calls == 0


@pytest.mark.parametrize('declared', ['9' * 10000, '00000000000000000033'])
async def test_decimal_length_hint_never_requires_unbounded_integer_conversion(declared):
    receive = Receive([])
    with pytest.raises(HTTPException) as failure:
        await collect(request(receive, declared))
    assert failure.value.status_code == 413 and receive.calls == 0


@pytest.mark.parametrize('cap,code,message', ROUTES)
async def test_chunked_overflow_stops_on_the_first_excess_fragment(cap, code, message):
    receive = Receive([fragment(b'a' * cap, more=True), fragment(b'x', more=True),
                       fragment(b'must remain unread')])
    with pytest.raises(HTTPException) as failure:
        await read_body(request(receive), max_bytes=cap, oversize_code=code, oversize_message=message)
    assert failure.value.status_code == 413
    assert failure.value.detail == {'code': code, 'message': message, 'details': {}}
    assert receive.calls == 2 and len(receive.messages) == 1


async def test_a_single_oversized_asgi_fragment_is_rejected_without_another_read():
    receive = Receive([fragment(b'x' * 33, more=True), fragment(b'EOF')])
    with pytest.raises(HTTPException) as failure:
        await collect(request(receive))
    assert failure.value.status_code == 413 and receive.calls == 1


@pytest.mark.parametrize('declared', [None, '0', '1', 'invalid', '-1', '1, 1'])
async def test_stream_cap_applies_independently_of_a_missing_or_unusable_length_hint(declared):
    receive = Receive([fragment(b'x' * 33, more=True), fragment(b'EOF')])
    with pytest.raises(HTTPException) as failure:
        await collect(request(receive, declared))
    assert failure.value.status_code == 413 and receive.calls == 1


@pytest.mark.parametrize('cap,code,message', ROUTES)
async def test_exact_route_cap_with_fragmented_eof_is_accepted(cap, code, message):
    raw = b'\x00\r\n' + b'x' * (cap - 3)
    receive = Receive([fragment(raw[:17], more=True), fragment(b'', more=True),
                       fragment(raw[17:], more=True), fragment(b'')])
    actual = await read_body(request(receive, str(cap)), max_bytes=cap,
                             oversize_code=code, oversize_message=message)
    assert actual == raw and receive.calls == 4


async def test_fragmented_raw_bytes_and_hmac_are_unchanged():
    raw = b'{ "notice": "caf\xc3\xa9",\r\n "n": 1 }\n'
    receive = Receive([fragment(raw[:20], more=True), fragment(raw[20:21], more=True),
                       fragment(raw[21:])])
    actual = await collect(request(receive), cap=len(raw))
    expected = hmac.new(b'synthetic-test-key', raw, hashlib.sha256).digest()
    assert actual == raw and hmac.compare_digest(hmac.new(b'synthetic-test-key', actual, hashlib.sha256).digest(), expected)


@pytest.mark.parametrize('declared', [None, '0'])
async def test_complete_empty_body_is_returned_for_existing_authentication(declared):
    receive = Receive([fragment(b'')])
    assert await collect(request(receive, declared)) == b'' and receive.calls == 1


async def test_disconnect_does_not_return_a_partial_body():
    receive = Receive([fragment(b'partial', more=True), {'type': 'http.disconnect'}])
    with pytest.raises(HTTPException) as failure:
        await collect(request(receive))
    assert failure.value.status_code == 400
    assert failure.value.detail == {'code': 'request_body_incomplete',
        'message': 'The request body was interrupted.', 'details': {}}
    assert receive.calls == 2


async def test_stalled_read_is_cancelled_at_its_deadline():
    cancelled = False
    async def stalled():
        nonlocal cancelled
        try:
            await asyncio.Event().wait()
        finally:
            cancelled = True
    with pytest.raises(HTTPException) as failure:
        await collect(request(stalled), timeout=.03)
    assert failure.value.status_code == 408
    assert failure.value.detail == {'code': 'request_body_timeout',
        'message': 'The request body did not arrive before its deadline.', 'details': {}}
    assert cancelled


async def test_trickle_fragments_do_not_reset_the_absolute_deadline():
    calls = 0
    async def trickle():
        nonlocal calls
        calls += 1
        await asyncio.sleep(.01)
        return fragment(b'x', more=calls < 100)
    with pytest.raises(HTTPException) as failure:
        await collect(request(trickle), cap=1000, timeout=.045)
    assert failure.value.status_code == 408 and calls < 20


async def test_hot_empty_fragments_cannot_starve_the_deadline_callback():
    class HotRequest:
        headers = {}
        async def stream(self):
            while True:
                yield b''
    with pytest.raises(HTTPException) as failure:
        await collect(HotRequest(), timeout=.01)
    assert failure.value.status_code == 408


async def test_completed_read_has_no_timer_that_can_cancel_following_work():
    receive = Receive([fragment(b'valid')])
    body = await collect(request(receive), timeout=.01)
    await asyncio.sleep(.03)
    assert body == b'valid'


async def test_external_cancellation_propagates_without_becoming_an_input_error():
    entered = asyncio.Event()
    async def stalled():
        entered.set()
        await asyncio.Event().wait()
    task = asyncio.create_task(collect(request(stalled)))
    await entered.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task


@pytest.mark.parametrize('timeout', [True, False, 0, -1, 10.01, float('inf'), float('nan'), '1', None])
async def test_untrusted_or_unbounded_timeout_configuration_is_rejected(timeout):
    receive = Receive([])
    with pytest.raises(ValueError):
        await collect(request(receive), timeout=timeout)
    assert receive.calls == 0


@pytest.mark.parametrize('cap', [True, False, 0, -1, 1.5, None])
async def test_invalid_body_cap_is_rejected_before_receive(cap):
    receive = Receive([])
    with pytest.raises(ValueError):
        await collect(request(receive), cap=cap)
    assert receive.calls == 0
