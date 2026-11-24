"""Independent actual TCP proxy bounds using only two owned loopback addresses."""
import asyncio
from contextlib import asynccontextmanager, suppress
import errno
from pathlib import Path
import socket

import pytest

from ml import cell_proxy


async def eventually(predicate, timeout=2):
    deadline = asyncio.get_running_loop().time() + timeout
    while not predicate():
        if asyncio.get_running_loop().time() >= deadline:
            raise AssertionError('Owned proxy state did not reach its required condition')
        await asyncio.sleep(0.01)


def proxy_tasks():
    source = Path(cell_proxy.__file__).resolve()
    result = set()
    for task in asyncio.all_tasks():
        coroutine = task.get_coro()
        code = getattr(coroutine, 'cr_code', None) or getattr(coroutine, 'gi_code', None)
        if code is not None and Path(code.co_filename).resolve() == source and not task.done():
            result.add(task)
    return result


def listening(port):
    # Readiness without opening a connection or consuming the proxy's capacity.
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as check:
        check.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            check.bind(('127.0.0.1', port))
        except OSError as error:
            if error.errno == errno.EADDRINUSE:
                return True
            raise
    return False


@asynccontextmanager
async def running_proxy(handler=None, *, idle_timeout=3, connection_timeout=4, max_connections=8):
    state = {'active': set(), 'tasks': set(), 'accepted': 0, 'received': []}

    async def upstream(reader, writer):
        state['accepted'] += 1
        state['active'].add(writer)
        state['tasks'].add(asyncio.current_task())
        try:
            if handler:
                await handler(reader, writer, state)
            else:
                while block := await reader.read(65536):
                    state['received'].append(block)
        finally:
            writer.close()
            with suppress(OSError, asyncio.CancelledError):
                await writer.wait_closed()
            state['active'].discard(writer)
            state['tasks'].discard(asyncio.current_task())

    upstream_server = await asyncio.start_server(upstream, '127.0.0.2', 0)
    port = upstream_server.sockets[0].getsockname()[1]
    assert not listening(port), 'Selected loopback proxy port belongs to another listener'
    task = asyncio.create_task(cell_proxy.serve('127.0.0.2', port, '127.0.0.0/24',
                                               idle_timeout, connection_timeout,
                                               max_connections=max_connections))
    clients = []
    try:
        async def ready():
            while not listening(port):
                if task.done():
                    await task
                    raise AssertionError('Owned proxy returned before listener startup')
                await asyncio.sleep(0.01)
        await asyncio.wait_for(ready(), 2)
        yield state, port, clients, task
    finally:
        for writer in clients:
            writer.close()
        task.cancel()
        with suppress(asyncio.CancelledError):
            await asyncio.wait_for(task, 2)
        for writer in tuple(state['active']):
            writer.close()
        upstream_server.close()
        await upstream_server.wait_closed()
        remaining = tuple(state['tasks'])
        if remaining:
            done, pending = await asyncio.wait(remaining, timeout=1)
            for child in pending:
                child.cancel()
            await asyncio.gather(*pending, return_exceptions=True)
        for writer in clients:
            with suppress(OSError, asyncio.CancelledError):
                await writer.wait_closed()
        assert not state['active'] and not state['tasks'], 'Owned upstream connection/task survived'
        assert not listening(port), 'Owned proxy listener remained bound'
        assert not proxy_tasks(), 'Owned proxy/copy tasks survived shutdown'


async def connect(port, clients):
    reader, writer = await asyncio.open_connection('127.0.0.1', port)
    clients.append(writer)
    return reader, writer


@pytest.mark.parametrize('maximum', [2, 8])
async def test_proxy_overflow_closes_without_queue_or_delayed_forward(maximum):
    async with running_proxy(max_connections=maximum) as (state, port, clients, _):
        admitted = [await connect(port, clients) for _ in range(maximum)]
        await eventually(lambda: len(state['active']) == maximum)
        await asyncio.sleep(0.03)
        before = len(proxy_tasks())
        for _ in range(2):
            reader, _ = await connect(port, clients)
            result = await asyncio.wait_for(reader.read(4096), 0.8)
            assert result == b'' or result.startswith(b'HTTP/1.0 503') or result.startswith(b'HTTP/1.1 503')
        await asyncio.sleep(0.03)
        assert state['accepted'] == maximum and len(state['active']) == maximum
        assert len(proxy_tasks()) <= before, 'Rejected sockets retained forwarding tasks'
        admitted[0][1].close()
        await eventually(lambda: len(state['active']) == maximum - 1)
        await asyncio.sleep(0.05)
        assert state['accepted'] == maximum, 'A rejected queued connection was later forwarded'
        await connect(port, clients)
        await eventually(lambda: state['accepted'] == maximum + 1)


async def test_proxy_accept_deadline_includes_slow_upstream_connect(monkeypatch):
    original = asyncio.open_connection
    cancelled = asyncio.Event()

    async def delayed(host, port, *args, **kwargs):
        if host == '127.0.0.2':
            try:
                await asyncio.sleep(3)
            except asyncio.CancelledError:
                cancelled.set()
                raise
        return await original(host, port, *args, **kwargs)

    monkeypatch.setattr(cell_proxy.asyncio, 'open_connection', delayed)
    async with running_proxy(idle_timeout=1, connection_timeout=1.2) as (state, port, clients, _):
        reader, _ = await connect(port, clients)
        assert await asyncio.wait_for(reader.read(1), 1.9) == b''
        assert cancelled.is_set() and state['accepted'] == 0


async def test_proxy_large_duplex_payload_preserved_and_actual_drain_awaited(monkeypatch):
    payload = bytes(range(256)) * 2048

    async def echo(reader, writer, state):
        received = await reader.readexactly(len(payload))
        state['received'].append(received)
        for offset in range(0, len(received), 4096):
            writer.write(received[offset:offset + 4096])
            await writer.drain()

    original = asyncio.open_connection
    observed = {'writes': 0, 'drains': 0}

    class Writer:
        def __init__(self, actual):
            self.actual = actual

        def __getattr__(self, name):
            return getattr(self.actual, name)

        def write(self, value):
            observed['writes'] += 1
            return self.actual.write(value)

        async def drain(self):
            observed['drains'] += 1
            return await self.actual.drain()

    async def recording(host, port, *args, **kwargs):
        reader, writer = await original(host, port, *args, **kwargs)
        return reader, Writer(writer) if host == '127.0.0.2' else writer

    monkeypatch.setattr(cell_proxy.asyncio, 'open_connection', recording)
    async with running_proxy(echo) as (state, port, clients, _):
        reader, writer = await connect(port, clients)
        writer.write(payload)
        await writer.drain()
        assert await asyncio.wait_for(reader.readexactly(len(payload)), 2) == payload
        assert state['received'] == [payload]
        assert observed['writes'] > 1 and observed['drains'] >= observed['writes']


async def test_proxy_propagates_client_half_close_and_keeps_reverse_response():
    payload = b'Original request which ends with a TCP write half-close.'

    async def reply_after_eof(reader, writer, state):
        request = await reader.read(4096)
        pieces = [request]
        while request:
            request = await reader.read(4096)
            pieces.append(request)
        value = b''.join(pieces)
        state['received'].append(value)
        writer.write(b'ACK:' + value)
        await writer.drain()

    async with running_proxy(reply_after_eof) as (state, port, clients, _):
        reader, writer = await connect(port, clients)
        writer.write(payload)
        await writer.drain()
        writer.write_eof()
        assert await asyncio.wait_for(reader.readexactly(4 + len(payload)), 1.5) == b'ACK:' + payload
        assert state['received'] == [payload]
        assert await asyncio.wait_for(reader.read(1), 1) == b''


async def test_proxy_total_deadline_interrupts_real_writer_backpressure(monkeypatch):
    original = asyncio.open_connection
    drain_started = asyncio.Event()
    drain_cancelled = asyncio.Event()

    class BlockedWriter:
        def __init__(self, actual):
            self.actual = actual

        def __getattr__(self, name):
            return getattr(self.actual, name)

        async def drain(self):
            drain_started.set()
            try:
                await asyncio.sleep(3)
            except asyncio.CancelledError:
                drain_cancelled.set()
                raise

    async def delayed(host, port, *args, **kwargs):
        if host == '127.0.0.2':
            # Spend part of the accept-scoped budget before the real socket
            # opens. A later idle-only drain timer would close at ~1.7 seconds;
            # the absolute 1.2-second budget must win instead.
            await asyncio.sleep(0.7)
        reader, writer = await original(host, port, *args, **kwargs)
        return reader, BlockedWriter(writer) if host == '127.0.0.2' else writer

    monkeypatch.setattr(cell_proxy.asyncio, 'open_connection', delayed)
    async with running_proxy(idle_timeout=1, connection_timeout=1.2) as (_, port, clients, _):
        reader, writer = await connect(port, clients)
        writer.write(b'original-loopback-byte')
        await writer.drain()
        assert await asyncio.wait_for(reader.read(1), 1.5) == b''
        assert drain_started.is_set() and drain_cancelled.is_set()


async def test_proxy_cancel_closes_owned_active_connections_and_forward_tasks():
    async with running_proxy() as (state, port, clients, task):
        readers = []
        for _ in range(2):
            reader, _ = await connect(port, clients)
            readers.append(reader)
        await eventually(lambda: len(state['active']) == 2)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(task, 1)
        for reader in readers:
            assert await asyncio.wait_for(reader.read(1), 1) == b''
        await eventually(lambda: not state['active'])
        assert not proxy_tasks()


@pytest.mark.parametrize('address,subnet', [
    ('8.8.8.8', '8.8.8.0/24'),
    ('127.0.0.2', '127.0.0.0/8'),
    ('127.0.1.2', '127.0.0.0/24'),
    ('untrusted.example', '127.0.0.0/24'),
])
async def test_proxy_address_and_subnet_reject_before_listener_or_egress(monkeypatch, address, subnet):
    async def forbidden(*args, **kwargs):
        raise AssertionError('Invalid target must not create listener or egress')

    monkeypatch.setattr(cell_proxy.asyncio, 'start_server', forbidden)
    monkeypatch.setattr(cell_proxy.asyncio, 'open_connection', forbidden)
    with pytest.raises(ValueError):
        await cell_proxy.serve(address, 29000, subnet, 1, 2)
