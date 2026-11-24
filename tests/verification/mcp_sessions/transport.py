"""Real loopback MCP fixtures; no provider network, model or app database."""
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace
import asyncio
import json
import os
import socket
import time

import anyio
import httpx
import uvicorn
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

TOKEN='independent-mcp-session-fixture-service-token-20261124'
TOOLS={'model.capabilities.v1','generation.submit.v1','generation.status.v1','generation.cancel.v1','usage.reconcile.v1'}
INITIALIZE={'jsonrpc':'2.0','id':1,'method':'initialize','params':{'protocolVersion':'2025-06-18','capabilities':{},'clientInfo':{'name':'independent-session-fixture','version':'1'}}}
HEADERS={'Authorization':'Bearer '+TOKEN,'Accept':'application/json, text/event-stream','Content-Type':'application/json'}

class Clock:
    def __init__(self):self.now=100.0
    def __call__(self):return self.now

def port():
    with socket.socket() as sock:sock.bind(('127.0.0.1',0));return sock.getsockname()[1]

async def until(predicate,timeout=5):
    end=time.monotonic()+timeout
    while not predicate():
        assert time.monotonic()<end,'Owned MCP fixture did not reach the requested state'
        await asyncio.sleep(.01)

class DisconnectScope:
    """Controlled ASGI cancellation after actual client TCP disconnect.

    JSON HTTP responses do not otherwise monitor receive while a tool waits.
    This adversarial fixture lets the independent SDK handler outlive its HTTP
    scope and verifies logical ownership rather than a live socket counter.
    """
    def __init__(self,app,world):self.app=app;self.world=world
    async def __call__(self,scope,receive,send):
        if scope['type']!='http' or scope.get('method')!='POST' or not self.world.abort_disconnect:
            return await self.app(scope,receive,send)
        messages=[];body=bytearray()
        while True:
            message=await receive();messages.append(message)
            if message['type']!='http.request':break
            body.extend(message.get('body',b''))
            if not message.get('more_body'):break
        try:is_tool=json.loads(body).get('method')=='tools/call'
        except (ValueError,AttributeError):is_tool=False
        async def replay():return messages.pop(0) if messages else await receive()
        if not is_tool:return await self.app(scope,replay,send)
        async with anyio.create_task_group() as tasks:
            with anyio.CancelScope() as cancel:
                async def watch():
                    while True:
                        if (await receive())['type']=='http.disconnect':
                            self.world.http_disconnects+=1;cancel.cancel();return
                tasks.start_soon(watch)
                await self.app(scope,replay,send)
            tasks.cancel_scope.cancel()

@asynccontextmanager
async def server(folder,*,factory='fixture',capacity=2,idle=1,clock=None,abort_disconnect=False):
    from services.provider_gateway.mcp_sessions import SessionPolicy
    if factory=='fixture':
        from services.provider_gateway.gateway import ProviderGateway
        from services.provider_gateway.mcp_server import create_server
        gateway=ProviderGateway(Path(folder)/'gateway.sqlite')
    else:
        from services.provider_gateway.live import LiveProviderGateway
        from services.provider_gateway.live_mcp import create_live_server as create_server
        gateway=LiveProviderGateway(Path(folder)/'gateway.sqlite')
    clock=clock or Clock()
    mcp,app=create_server(gateway,service_token=TOKEN,session_policy=SessionPolicy(capacity,idle),session_clock=clock)
    world=SimpleNamespace(mcp=mcp,bounds=app.session_bounds,gateway=gateway,clock=clock,
        abort_disconnect=abort_disconnect,http_disconnects=0,port=port(),folder=Path(folder))
    world.url=f'http://127.0.0.1:{world.port}/mcp'
    instance=uvicorn.Server(uvicorn.Config(DisconnectScope(app,world),host='127.0.0.1',port=world.port,access_log=False,log_level='critical'))
    task=asyncio.create_task(instance.serve());world.server=instance;world.task=task
    try:
        await until(lambda:instance.started or task.done());assert instance.started
        yield world
    finally:
        instance.should_exit=True
        try:await asyncio.wait_for(task,10)
        finally:
            if not task.done():task.cancel();await asyncio.gather(task,return_exceptions=True)
        with socket.socket() as sock:
            sock.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1);sock.bind(('127.0.0.1',world.port))

@asynccontextmanager
async def client(world,*,terminate=True):
    async with streamablehttp_client(world.url,headers={'Authorization':'Bearer '+TOKEN},terminate_on_close=terminate) as (read,write,ident):
        async with ClientSession(read,write) as session:
            await session.initialize();yield session,ident()

async def initialize(world,http):return await http.post(world.url,headers=HEADERS,json=INITIALIZE)

def slot(world,ident):
    return next(item for item in world.bounds._slots.values() if item.transport is not None and item.transport.mcp_session_id==ident)

def raw_resources(world):
    transports=list(world.mcp.session_manager._server_instances.values())
    rss=None
    for line in Path('/proc/self/status').read_text().splitlines():
        if line.startswith('VmRSS:'):rss=int(line.split()[1])*1024
    return {**world.bounds.snapshot(),'async_tasks':len(asyncio.all_tasks()),
        'request_streams':sum(len(value._request_streams) for value in transports),
        'fd_count':len(list(Path('/proc/self/fd').iterdir())),'rss_bytes':rss}
