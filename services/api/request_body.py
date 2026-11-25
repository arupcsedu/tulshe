"""Route-scoped body limits; ASGI transport/middleware allocations are upstream.

The deadline covers input acquisition only. Authentication and business work
after a complete body are outside this context and are never retried here.
"""
import asyncio
import math

from starlette.requests import ClientDisconnect, Request

from .errors import fail

DEFAULT_BODY_TIMEOUT = 10.0


async def read_body(request: Request, *, max_bytes: int, oversize_code: str,
                    oversize_message: str, timeout: float = DEFAULT_BODY_TIMEOUT) -> bytes:
    """Collect at most max_bytes with one absolute, caller-owned read deadline.

    A short timeout may be supplied by trusted callers for focused tests. It
    cannot extend the production ten-second bound. Content-Length is only an
    early rejection hint; actual stream bytes remain authoritative.
    """
    if isinstance(max_bytes, bool) or not isinstance(max_bytes, int) or max_bytes < 1:
        raise ValueError('The body cap must be a positive integer')
    if (isinstance(timeout, bool) or not isinstance(timeout, (int, float))
            or not 0 < timeout <= DEFAULT_BODY_TIMEOUT or not math.isfinite(timeout)):
        raise ValueError('The body read timeout must be finite and at most ten seconds')

    declared = request.headers.get('content-length', '').strip()
    if declared.isascii() and declared.isdecimal():
        # Compare decimal strings, avoiding integer conversion of an untrusted
        # arbitrarily long header. Framing validation remains the server's job.
        declared = declared.lstrip('0') or '0'
        cap = str(max_bytes)
        if len(declared) > len(cap) or (len(declared) == len(cap) and declared > cap):
            fail(413, oversize_code, oversize_message)

    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    body = bytearray()
    try:
        async with asyncio.timeout_at(deadline):
            async for chunk in request.stream():
                # A ready stream can yield without giving the timer callback a
                # turn; empty/hot fragments still consume the absolute budget.
                if loop.time() >= deadline:
                    fail(408, 'request_body_timeout', 'The request body did not arrive before its deadline.')
                if len(chunk) > max_bytes - len(body):
                    fail(413, oversize_code, oversize_message)
                body.extend(chunk)
            if loop.time() >= deadline:
                fail(408, 'request_body_timeout', 'The request body did not arrive before its deadline.')
    except TimeoutError:
        fail(408, 'request_body_timeout', 'The request body did not arrive before its deadline.')
    except ClientDisconnect:
        fail(400, 'request_body_incomplete', 'The request body was interrupted.')
    return bytes(body)
