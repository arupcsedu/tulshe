"""Actual local SDK transport/lifetime mechanics; no paid provider/model calls."""
import asyncio
from contextlib import asynccontextmanager
from copy import deepcopy
import math
import socket
from types import SimpleNamespace

import httpx
import pytest
import uvicorn
import anyio
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client
from mcp.types import CallToolRequest

from .gateway import ProviderGateway
from .live import LiveProviderGateway
from .mcp_server import create_server
from .live_mcp import create_live_server
from .mcp_sessions import SessionPolicy

TOKEN='synthetic-owned-private-service-token-32characters'
INIT={'jsonrpc':'2.0','id':1,'method':'initialize','params':{'protocolVersion':'2025-06-18','capabilities':{},'clientInfo':{'name':'owned-fixture','version':'1'}}}
HEADERS={'Authorization':'Bearer '+TOKEN,'Accept':'application/json, text/event-stream'}


@pytest.fixture(params=['fixture','live-disabled'])
async def world(request,tmp_path):
    clock=[100.0]
    gateway=ProviderGateway(tmp_path/'fixture.sqlite') if request.param=='fixture' else LiveProviderGateway(tmp_path/'live.sqlite')
    factory=create_server if request.param=='fixture' else create_live_server
    mcp,app=factory(gateway,service_token=TOKEN,session_policy=SessionPolicy(2,10),session_clock=lambda:clock[0])
    bounds=app.session_bounds;assert not bounds.snapshot()['sweeper_running']
    state=SimpleNamespace(mcp=mcp,app=app,bounds=bounds,clock=clock,gateway=gateway,requests=[],capture=False)
    class Capture:
        async def __call__(self,scope,receive,send):
            if state.capture and scope['type']=='http' and scope['method']=='POST':state.requests.append(asyncio.current_task())
            await app(scope,receive,send)
    with socket.socket() as sock:sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
    server=uvicorn.Server(uvicorn.Config(Capture(),host='127.0.0.1',port=port,access_log=False,log_level='critical'))
    task=asyncio.create_task(server.serve());state.url='http://127.0.0.1:'+str(port)+'/mcp'
    for _ in range(100):
        if server.started:break
        await asyncio.sleep(.01)
    assert server.started and bounds.snapshot()['sweeper_running']
    try:yield state
    finally:
        server.should_exit=True
        await asyncio.wait_for(task,9)
        assert not bounds.snapshot()['sweeper_running']
        assert not mcp.session_manager._server_instances
        assert not bounds.snapshot()['slots']
        assert gateway.audit()['attempts']==0
        with socket.socket() as probe:
            probe.settimeout(.1);assert probe.connect_ex(('127.0.0.1',port))!=0


@asynccontextmanager
async def session(world,*,terminate=False):
    async with streamablehttp_client(world.url,headers={'Authorization':'Bearer '+TOKEN},terminate_on_close=terminate) as (read,write,get_id):
        async with ClientSession(read,write) as client:
            await client.initialize();yield client,get_id()


async def eventually(check):
    for _ in range(100):
        if check():return
        await asyncio.sleep(.01)
    assert check()


@pytest.mark.parametrize('max_sessions',[True,False,0,257,1.0,'2',None])
def test_strict_server_capacity(max_sessions):
    with pytest.raises(ValueError):SessionPolicy(max_sessions=max_sessions)


@pytest.mark.parametrize('idle',[True,False,0,.5,3601,10**400,float('nan'),float('inf'),'120',None])
def test_strict_finite_server_idle_duration(idle):
    with pytest.raises(ValueError):SessionPolicy(idle_timeout_seconds=idle)


def test_defaults_and_derived_cadence():
    assert SessionPolicy().max_sessions==64 and SessionPolicy().idle_timeout_seconds==120
    assert SessionPolicy(1,1).sweep_interval==.25 and SessionPolicy().sweep_interval==1


@pytest.mark.asyncio
@pytest.mark.parametrize('kind',['fixture','live-disabled'])
async def test_direct_fastmcp_call_creates_no_http_session_or_watcher(tmp_path,kind):
    gateway=ProviderGateway(tmp_path/'gateway.sqlite') if kind=='fixture' else LiveProviderGateway(tmp_path/'gateway.sqlite')
    factory=create_server if kind=='fixture' else create_live_server
    mcp,app=factory(gateway,service_token=TOKEN)
    await mcp.call_tool('model.capabilities.v1',{})
    observed=app.session_bounds.snapshot()
    assert observed['slots']==0 and observed['admitted']==0 and not observed['sweeper_running'] and not observed['accepting']
    assert gateway.audit()['attempts']==0


@pytest.mark.asyncio
async def test_auth_unknown_get_do_not_allocate_or_touch_and_exact_capacity_reply(world):
    async with session(world) as (_client,first),session(world) as (_second,second):
        slots=list(world.bounds._slots.values());last=[s.last_activity for s in slots]
        async with httpx.AsyncClient(headers=HEADERS) as http:
            result=await http.post(world.url,json=INIT)
            assert result.status_code==429 and result.json()['error']['code']=='MCP_SESSION_LIMIT'
            assert result.headers['retry-after']=='1' and result.headers['cache-control']=='no-store'
            assert 'mcp-session-id' not in result.headers
            assert (await http.post(world.url,headers={'Authorization':'Bearer wrong'},json=INIT)).status_code==401
            assert (await http.post(world.url,headers={'Mcp-Session-Id':'unknown'},json=INIT)).status_code==404
            assert (await http.get(world.url,headers={'Mcp-Session-Id':first})).status_code==405
            assert [s.last_activity for s in slots]==last and world.bounds.snapshot()['slots']==2
            assert (await http.delete(world.url,headers={'Mcp-Session-Id':first})).status_code==200
            assert (await http.delete(world.url,headers={'Mcp-Session-Id':second})).status_code==200
        await eventually(lambda:world.bounds.snapshot()['slots']==0)


@pytest.mark.asyncio
async def test_concurrent_initializations_never_oversubscribe_reserved_capacity(world):
    async with httpx.AsyncClient(headers=HEADERS) as http:
        responses=await asyncio.gather(*(http.post(world.url,json={**INIT,'id':i}) for i in range(8)))
        assert sum(r.status_code==200 for r in responses)==2
        assert sum(r.status_code==429 for r in responses)==6
        assert world.bounds.snapshot()['slots']==2 and world.bounds.snapshot()['reserved']==0
        for result in responses:
            if result.status_code==200:assert (await http.delete(world.url,headers={'Mcp-Session-Id':result.headers['mcp-session-id']})).status_code==200
    await eventually(lambda:world.bounds.snapshot()['slots']==0)


@pytest.mark.asyncio
async def test_idle_boundary_expires_actual_sdk_orphans_without_tools(world):
    async with session(world) as (_client,ident):pass
    await eventually(lambda:world.bounds.snapshot()['http_active']==world.bounds.snapshot()['logical_active']==0)
    slot=next(iter(world.bounds._slots.values()));world.clock[0]=slot.last_activity+9.999
    assert (await world.bounds.sweep_once())['slots']==1
    world.clock[0]=slot.last_activity+10
    await world.bounds.sweep_once();await eventually(lambda:world.bounds.snapshot()['slots']==0)
    assert world.bounds.snapshot()['expired']==1
    async with httpx.AsyncClient(headers=HEADERS) as http:
        assert (await http.post(world.url,headers={'Mcp-Session-Id':ident},json=INIT)).status_code==404


@pytest.mark.asyncio
async def test_logical_tool_work_survives_http_scope_cancellation_and_gets_full_idle_period(world):
    started=asyncio.Event();release=asyncio.Event()
    tool=world.mcp._tool_manager.get_tool('model.capabilities.v1');original=tool.fn
    async def gated(schema_version='1.0.0'):
        started.set();await release.wait();return original(schema_version=schema_version)
    tool.fn=gated;tool.is_async=True
    async with session(world) as (_client,ident):pass
    world.capture=True
    async with httpx.AsyncClient(headers=HEADERS,timeout=5) as http:
        call=asyncio.create_task(http.post(world.url,headers={'Mcp-Session-Id':ident},json={
            'jsonrpc':'2.0','id':50,'method':'tools/call','params':{'name':'model.capabilities.v1','arguments':{}}}))
        try:
            await asyncio.wait_for(started.wait(),3)
            assert world.bounds.snapshot()['logical_active']==1
            # Cancel only this owned ASGI request. The SDK server handler is a
            # separate task and must remain protected while the janitor runs.
            assert len(world.requests)==1;world.requests[0].cancel()
            try:await call
            except (httpx.HTTPError,asyncio.CancelledError):pass
            await eventually(lambda:world.bounds.snapshot()['http_active']==0)
            world.clock[0]=120
            assert (await world.bounds.sweep_once())['logical_active']==1
            assert world.bounds.snapshot()['initialized']==1 and world.bounds.snapshot()['closing']==0
        finally:release.set();world.capture=False
    await eventually(lambda:world.bounds.snapshot()['logical_active']==0)
    slot=next(iter(world.bounds._slots.values()));assert slot.last_activity==120
    world.clock[0]=129.999;assert (await world.bounds.sweep_once())['slots']==1
    world.clock[0]=130;await world.bounds.sweep_once();await eventually(lambda:world.bounds.snapshot()['slots']==0)


@pytest.mark.asyncio
@pytest.mark.parametrize('boundary',['request','message'])
async def test_first_queued_sdk_request_is_protected_before_logical_handler_enters(world,boundary):
    started=asyncio.Event();release=asyncio.Event();original=world.mcp._mcp_server._handle_request if boundary=='request' else world.mcp._mcp_server._handle_message
    async def queued(message,req,session,lifespan_context,raise_exceptions):
        started.set();await release.wait()
        return await original(message,req,session,lifespan_context,raise_exceptions)
    async def queued_message(message,session,lifespan_context,raise_exceptions):
        if isinstance(getattr(getattr(message,'request',None),'root',None),CallToolRequest):
            started.set();await release.wait()
        return await original(message,session,lifespan_context,raise_exceptions)
    if boundary=='request':world.mcp._mcp_server._handle_request=queued
    else:world.mcp._mcp_server._handle_message=queued_message
    async with session(world) as (_client,ident):pass
    world.capture=True
    async with httpx.AsyncClient(headers=HEADERS,timeout=5) as http:
        call=asyncio.create_task(http.post(world.url,headers={'Mcp-Session-Id':ident},json={
            'jsonrpc':'2.0','id':51,'method':'tools/call','params':{'name':'model.capabilities.v1','arguments':{}}}))
        try:
            await asyncio.wait_for(started.wait(),3)
            assert world.bounds.snapshot()['logical_active']==0 and world.bounds.snapshot()['queued_sessions']==1
            world.requests[0].cancel()
            try:await call
            except (httpx.HTTPError,asyncio.CancelledError):pass
            await eventually(lambda:world.bounds.snapshot()['http_active']==0)
            world.clock[0]=120
            observed=await world.bounds.sweep_once()
            assert observed['initialized']==1 and observed['closing']==0 and observed['queued_sessions']==1
        finally:release.set();world.capture=False
    await eventually(lambda:world.bounds.snapshot()['queued_sessions']==0)
    world.clock[0]=130;await world.bounds.sweep_once();await eventually(lambda:world.bounds.snapshot()['slots']==0)


@pytest.mark.asyncio
async def test_canceled_preallocation_reservation_is_released_without_a_transport(world):
    world.capture=True
    async with httpx.AsyncClient(headers=HEADERS,timeout=5) as http:
        async with world.mcp.session_manager._session_creation_lock:
            request=asyncio.create_task(http.post(world.url,json=INIT))
            await eventually(lambda:world.bounds.snapshot()['reserved']==1)
            observed=world.bounds.snapshot();assert observed['slots']==1 and observed['initialized']==0
            assert len(world.requests)==1;world.requests[0].cancel()
            try:await request
            except (httpx.HTTPError,asyncio.CancelledError):pass
            await eventually(lambda:world.bounds.snapshot()['slots']==0)
    world.capture=False


@pytest.mark.asyncio
async def test_failed_initialization_closes_its_exact_allocated_transport(world):
    async with httpx.AsyncClient(headers=HEADERS) as http:
        result=await http.post(world.url,headers={'Content-Type':'application/json'},content='not-json')
        assert result.status_code==400
    await eventually(lambda:world.bounds.snapshot()['slots']==0)
    assert not world.mcp.session_manager._server_instances
    async with session(world,terminate=True):assert world.bounds.snapshot()['slots']==1


@pytest.mark.asyncio
async def test_slow_shielded_close_stays_counted_and_has_only_one_runner(world):
    async with session(world) as (_client,ident):pass
    slot=next(iter(world.bounds._slots.values()));original=slot._original_terminate;release=asyncio.Event()
    async def delayed():await release.wait();await original()
    slot._original_terminate=delayed;world.clock[0]=slot.last_activity+10
    try:
        first=await world.bounds.sweep_once();task=slot.close_task
        assert first['closing']==1 and first['close_tasks']==1 and first['termination_faults']==1
        await world.bounds.sweep_once();assert slot.close_task is task
        async with session(world) as (_second,second):
            async with httpx.AsyncClient(headers=HEADERS) as http:
                assert (await http.post(world.url,json=INIT)).status_code==429
                assert (await http.post(world.url,headers={'Mcp-Session-Id':ident},json=INIT)).status_code==404
                assert (await http.delete(world.url,headers={'Mcp-Session-Id':second})).status_code==200
    finally:release.set()
    await eventually(lambda:world.bounds.snapshot()['slots']==0)


@pytest.mark.asyncio
async def test_failed_close_does_not_free_capacity_or_spawn_retries(world):
    async with session(world) as (_client,_ident):pass
    slot=next(iter(world.bounds._slots.values()))
    async def failed():raise RuntimeError('Synthetic close failure')
    slot._original_terminate=failed;world.clock[0]=slot.last_activity+10
    observed=await world.bounds.sweep_once();task=slot.close_task
    assert observed['closing']==1 and observed['slots']==1 and observed['termination_faults']==1
    await world.bounds.sweep_once();assert slot.close_task is task
    assert not slot.connect_exited


@pytest.mark.asyncio
async def test_shutdown_joins_its_own_shielded_cleanup_runner_and_reports_uncertain_sdk_cleanup(world):
    async with session(world):pass
    slot=next(iter(world.bounds._slots.values()));entered=asyncio.Event();never=asyncio.Event()
    async def shielded():
        with anyio.CancelScope(shield=True):
            entered.set();await never.wait()
    slot._original_terminate=shielded
    world.bounds._start_close(slot);await entered.wait()
    await world.bounds.shutdown()
    assert slot.close_task.done() and world.bounds.snapshot()['close_tasks']==0
    assert not world.bounds.snapshot()['accepting'] and world.bounds.snapshot()['shutdown_incomplete']
    # Failed cleanup cannot manufacture a transport-exit proof or free capacity.
    assert not slot.connect_exited and world.bounds.snapshot()['closing']==1


@pytest.mark.asyncio
async def test_normal_sdk_delete_reclaims_slot_and_closed_streams(world):
    async with session(world,terminate=True) as (_client,ident):
        transport=world.mcp.session_manager._server_instances[ident]
    await eventually(lambda:world.bounds.snapshot()['slots']==0)
    assert transport.is_terminated
    assert all(stream._closed for stream in [transport._read_stream,transport._read_stream_writer,transport._write_stream,transport._write_stream_reader])
