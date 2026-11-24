"""Pure proxy admission/guard tests; actual byte forwarding is independently tested."""
import asyncio
from unittest.mock import Mock

import pytest

from . import cell_proxy


@pytest.mark.parametrize('changes',[
    {'idle_timeout':0},{'idle_timeout':901},{'connection_timeout':34},
    {'connection_timeout':1201},{'max_connections':0},{'max_connections':True},
    {'max_connections':129},{'address':'8.8.8.8'},{'subnet':'0.0.0.0/0'},
    {'subnet':'10.0.0.0/8'},
])
def test_invalid_proxy_policy_is_rejected_before_any_listener(monkeypatch,changes):
    start=Mock();monkeypatch.setattr(cell_proxy.asyncio,'start_server',start)
    arguments={'address':'127.0.0.2','port':18200,'subnet':'127.0.0.0/24',**changes}
    with pytest.raises(ValueError):asyncio.run(cell_proxy.serve(**arguments))
    start.assert_not_called()


class Writer:
    def __init__(self):self.transport=self;self.closed=False;self.aborted=False;self.joined=False
    def abort(self):self.aborted=True
    def close(self):self.closed=True
    async def wait_closed(self):self.joined=True


class Reader:
    async def read(self,size):await asyncio.Event().wait()


def test_proxy_rejects_overflow_before_creating_another_forward_task(monkeypatch):
    async def scenario():
        ready=asyncio.Event();listeners=[];opened=[]
        class Server:
            def __init__(self,accept):self.accept=accept;self.closed=False;self.joined=False
            async def __aenter__(self):return self
            async def __aexit__(self,*args):return False
            async def serve_forever(self):ready.set();await asyncio.Event().wait()
            def close(self):self.closed=True
            async def wait_closed(self):self.joined=True
        async def start(accept,host,port,**kwargs):
            assert host=='127.0.0.1' and kwargs['backlog']==2
            server=Server(accept);listeners.append(server);ready.set();return server
        async def connect(address,port):
            writer=Writer();opened.append(writer);return Reader(),writer
        monkeypatch.setattr(cell_proxy.asyncio,'start_server',start)
        monkeypatch.setattr(cell_proxy.asyncio,'open_connection',connect)
        proxy=asyncio.create_task(cell_proxy.serve('127.0.0.2',18200,'127.0.0.0/24',max_connections=2))
        await ready.wait();server=listeners[0];clients=[Writer() for _ in range(3)]
        for client in clients:server.accept(Reader(),client)
        for _ in range(10):
            if len(opened)==2:break
            await asyncio.sleep(0)
        assert len(opened)==2 and clients[-1].aborted
        forwards=[task for task in asyncio.all_tasks() if task.get_coro().__qualname__=='serve.<locals>.forward']
        assert len(forwards)==2
        proxy.cancel()
        with pytest.raises(asyncio.CancelledError):await proxy
        assert server.closed and server.joined
        assert all(writer.closed and writer.joined for writer in clients[:2]+opened)
        assert not any(task.get_coro().__qualname__=='serve.<locals>.forward' for task in asyncio.all_tasks())
    asyncio.run(scenario())
