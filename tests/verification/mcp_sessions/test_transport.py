"""Independent real pinned-SDK HTTP admission, lifetime and ownership checks."""
from copy import deepcopy
from pathlib import Path
from types import MethodType
import asyncio
import json
import sys

import httpx
import pytest
from .transport import TOKEN,TOOLS,HEADERS,INITIALIZE,Clock,server,client,initialize,slot,until,raw_resources


@pytest.mark.parametrize('value',[True,False,0,257,1.0,'2',None])
def test_session_capacity_policy_is_a_strict_bounded_integer(value):
    from services.provider_gateway.mcp_sessions import SessionPolicy
    with pytest.raises((ValueError,TypeError)):SessionPolicy(max_sessions=value)


@pytest.mark.parametrize('value',[True,False,0,.999,3600.001,10**400,float('nan'),float('inf'),float('-inf'),'120',None])
def test_idle_policy_is_finite_bounded_real_without_bool_or_coercion(value):
    from services.provider_gateway.mcp_sessions import SessionPolicy
    with pytest.raises((ValueError,TypeError)):SessionPolicy(idle_timeout_seconds=value)


def test_policy_defaults_boundaries_and_direct_runtime_create_no_watcher():
    from services.provider_gateway.mcp_sessions import SessionPolicy
    assert SessionPolicy().max_sessions==64 and SessionPolicy().idle_timeout_seconds==120
    for cap,idle in [(1,1),(256,3600),(2,1.5)]:assert SessionPolicy(cap,idle).max_sessions==cap


@pytest.mark.asyncio
@pytest.mark.parametrize('factory',['fixture','live'])
async def test_pinned_sdk_actual_handshake_and_orderly_delete_releases_all_ownership(tmp_path,factory):
    async with server(tmp_path,factory=factory) as world:
        baseline=raw_resources(world)
        async with client(world) as (session,ident):
            assert {tool.name for tool in (await session.list_tools()).tools}==TOOLS
            assert world.bounds.snapshot()['slots']==1
            transports=list(world.mcp.session_manager._server_instances.values())
            assert len(transports)==1 and transports[0].mcp_session_id==ident
        await until(lambda:world.bounds.snapshot()['slots']==0)
        assert not world.mcp.session_manager._server_instances
        for transport in transports:
            assert transport.is_terminated and not transport._request_streams
            assert all(getattr(transport,name)._closed for name in ['_read_stream','_read_stream_writer','_write_stream','_write_stream_reader'])
        async with httpx.AsyncClient() as http:
            response=await http.post(world.url,headers={**HEADERS,'Mcp-Session-Id':ident},json={})
            assert response.status_code==404
        assert baseline['slots']==0 and world.gateway.audit()['attempts']==0
        assert world.bounds.snapshot()['termination_faults']==0
    assert not world.bounds.snapshot()['sweeper_running']


@pytest.mark.asyncio
@pytest.mark.parametrize('factory',['fixture','live'])
async def test_auth_unknown_and_get_denials_precede_any_admission_or_idle_touch(tmp_path,factory):
    async with server(tmp_path,factory=factory,capacity=1) as world:
        async with httpx.AsyncClient() as http:
            for auth in [[],[('Authorization','Bearer wrong')],[('Authorization','Bearer '+TOKEN),('Authorization','Bearer '+TOKEN)]]:
                for method in ['POST','GET','DELETE']:
                    result=await http.request(method,world.url,headers=auth,json=INITIALIZE if method=='POST' else None)
                    assert result.status_code==401 and world.bounds.snapshot()['slots']==0
            for method in ['POST','GET','DELETE']:
                result=await http.request(method,world.url,headers={**HEADERS,'Mcp-Session-Id':'never-an-owned-session'},json=INITIALIZE if method=='POST' else None)
                assert result.status_code==404 and world.bounds.snapshot()['slots']==0
            assert (await http.get(world.url,headers=HEADERS)).status_code==405
            async with client(world,terminate=False) as (session,ident):
                await session.list_tools()
                await until(lambda:world.bounds.snapshot()['http_active']==world.bounds.snapshot()['logical_active']==0 and not world.bounds.snapshot()['queued_sessions'])
                before=slot(world,ident).last_activity
                world.clock.now=before+.9
                for _ in range(3):
                    assert (await http.get(world.url,headers={**HEADERS,'Mcp-Session-Id':ident})).status_code==405
                assert slot(world,ident).last_activity==before
            world.clock.now=before+1
            await world.bounds.sweep_once();await until(lambda:world.bounds.snapshot()['slots']==0)
            for method in ['POST','GET','DELETE']:
                result=await http.request(method,world.url,headers={**HEADERS,'Mcp-Session-Id':ident},json=INITIALIZE if method=='POST' else None)
                assert result.status_code==404
        assert world.gateway.audit()['attempts']==0


@pytest.mark.asyncio
@pytest.mark.parametrize('factory',['fixture','live'])
async def test_simultaneous_valid_initializes_obey_one_atomic_capacity(tmp_path,factory):
    async with server(tmp_path,factory=factory,capacity=2) as world:
        async with httpx.AsyncClient(timeout=10) as http:
            responses=await asyncio.gather(*(initialize(world,http) for _ in range(10)))
            accepted=[r for r in responses if r.status_code==200];denied=[r for r in responses if r.status_code==429]
            assert len(accepted)==2 and len(denied)==8
            assert len({r.headers['mcp-session-id'] for r in accepted})==2
            for response in denied:
                assert response.json()['error']['code']=='MCP_SESSION_LIMIT'
                assert response.headers['retry-after']=='1' and response.headers['cache-control']=='no-store'
                assert 'mcp-session-id' not in response.headers
            state=world.bounds.snapshot();assert state['slots']==2 and state['admitted']==2 and state['rejected']==8
            for response in accepted:
                deleted=await http.delete(world.url,headers={**HEADERS,'Mcp-Session-Id':response.headers['mcp-session-id']})
                assert deleted.status_code==200
            await until(lambda:world.bounds.snapshot()['slots']==0)
            response=await initialize(world,http);assert response.status_code==200
            assert (await http.delete(world.url,headers={**HEADERS,'Mcp-Session-Id':response.headers['mcp-session-id']})).status_code==200
        await until(lambda:world.bounds.snapshot()['slots']==0)


@pytest.mark.asyncio
async def test_exact_monotonic_idle_boundary_and_one_instance_cannot_expire_another(tmp_path):
    left=tmp_path/'left';right=tmp_path/'right';left.mkdir();right.mkdir()
    async with server(left,capacity=1) as a,server(right,capacity=1) as b:
        async with client(a,terminate=False) as (_s,aid),client(b,terminate=False) as (_t,bid):pass
        before=slot(a,aid).last_activity;a.clock.now=before+1-1e-7
        await a.bounds.sweep_once();assert a.bounds.snapshot()['slots']==1
        a.clock.now=before+1;await a.bounds.sweep_once();await until(lambda:a.bounds.snapshot()['slots']==0)
        assert b.bounds.snapshot()['slots']==1 and bid in b.mcp.session_manager._server_instances
        b.clock.now=slot(b,bid).last_activity+1;await b.bounds.sweep_once();await until(lambda:b.bounds.snapshot()['slots']==0)


@pytest.mark.asyncio
@pytest.mark.parametrize('queued',[False,True,'pre_message'])
async def test_sdk_logical_work_survives_actual_peer_death_after_http_scope_is_cancelled(tmp_path,queued):
    from mcp.types import CallToolRequest
    async with server(tmp_path,capacity=1,abort_disconnect=True) as world:
        entered=asyncio.Event();release=asyncio.Event();low=world.mcp._mcp_server
        if queued=='pre_message':
            original=low._handle_message
            async def gate(*args,**kwargs):
                if isinstance(getattr(getattr(args[0],'request',None),'root',None),CallToolRequest):
                    assert args[1]._in_flight;entered.set();await release.wait()
                return await original(*args,**kwargs)
            low._handle_message=gate
        elif queued:
            original=low._handle_request
            async def gate(*args,**kwargs):
                if isinstance(args[1],CallToolRequest):entered.set();await release.wait()
                return await original(*args,**kwargs)
            low._handle_request=gate
        else:
            original=low.request_handlers[CallToolRequest]
            async def gate(request):entered.set();await release.wait();return await original(request)
            low.request_handlers[CallToolRequest]=gate
        token=tmp_path/'token';token.write_text(TOKEN);token.chmod(0o600);output=tmp_path/'client.json'
        child=await asyncio.create_subprocess_exec(sys.executable,str(Path(__file__).with_name('sdk_client.py')),
            '--url',world.url,'--token-file',str(token),'--output',str(output),'--tool','model.capabilities.v1',
            stdout=asyncio.subprocess.DEVNULL,stderr=asyncio.subprocess.DEVNULL)
        try:
            await asyncio.wait_for(entered.wait(),5);await until(output.exists)
            ident=json.loads(output.read_text())['session_id'];child.kill();assert await child.wait()==-9
            await until(lambda:world.http_disconnects==1)
            await until(lambda:world.bounds.snapshot()['http_active']==0)
            world.clock.now+=100
            await world.bounds.sweep_once()
            assert world.bounds.snapshot()['slots']==1 and not world.bounds.snapshot()['closing']
            assert world.bounds.snapshot()['queued_sessions']>=1 if queued else world.bounds.snapshot()['logical_active']>=1
            release.set();await until(lambda:world.bounds.snapshot()['logical_active']==0 and not world.bounds.snapshot()['queued_sessions'])
            ended=slot(world,ident).last_activity;assert ended==world.clock.now
            world.clock.now=ended+1-1e-7;await world.bounds.sweep_once();assert world.bounds.snapshot()['slots']==1
            world.clock.now=ended+1;await world.bounds.sweep_once();await until(lambda:world.bounds.snapshot()['slots']==0)
        finally:
            release.set()
            if child.returncode is None:child.kill();await child.wait()


@pytest.mark.asyncio
async def test_delayed_shielded_close_stays_counted_and_never_starts_a_duplicate_closer(tmp_path):
    async with server(tmp_path,capacity=1) as world:
        async with client(world,terminate=False) as (_s,ident):pass
        entry=slot(world,ident);original=entry._original_terminate;entered=asyncio.Event();release=asyncio.Event();attempts=[]
        async def delayed():attempts.append(True);entered.set();await release.wait();await original()
        entry._original_terminate=delayed;world.clock.now+=2
        try:
            calls=[asyncio.create_task(world.bounds.sweep_once()) for _ in range(3)]
            await asyncio.wait_for(entered.wait(),2)
            await asyncio.wait_for(asyncio.gather(*calls),3)
            assert len(attempts)==1 and world.bounds.snapshot()['slots']==world.bounds.snapshot()['closing']==1
            async with httpx.AsyncClient() as http:assert (await initialize(world,http)).status_code==429
            release.set();await until(lambda:world.bounds.snapshot()['slots']==0)
            assert len(attempts)==1
        finally:release.set();entry._original_terminate=original


@pytest.mark.asyncio
async def test_failed_close_remains_capacity_accounted_until_actual_transport_exit(tmp_path):
    async with server(tmp_path,capacity=1) as world:
        async with client(world,terminate=False) as (_s,ident):pass
        entry=slot(world,ident);original=entry._original_terminate;attempts=[]
        async def broken():attempts.append(True);raise RuntimeError('Independent close-failure fixture')
        entry._original_terminate=broken;world.clock.now+=2
        try:
            await world.bounds.sweep_once();await asyncio.sleep(.02)
            await world.bounds.sweep_once()
            assert len(attempts)==1 and world.bounds.snapshot()['slots']==world.bounds.snapshot()['closing']==1
            assert world.bounds.snapshot()['termination_faults']>=1
            async with httpx.AsyncClient() as http:assert (await initialize(world,http)).status_code==429
        finally:
            entry._original_terminate=original;await original();await until(lambda:world.bounds.snapshot()['slots']==0)


@pytest.mark.asyncio
@pytest.mark.parametrize('factory',['fixture','live'])
async def test_direct_inprocess_tool_calls_create_no_http_janitor_or_session(tmp_path,factory):
    if factory=='fixture':
        from services.provider_gateway.gateway import ProviderGateway
        from services.provider_gateway.mcp_server import create_server
        gateway=ProviderGateway(tmp_path/'gateway.sqlite')
    else:
        from services.provider_gateway.live import LiveProviderGateway
        from services.provider_gateway.live_mcp import create_live_server as create_server
        gateway=LiveProviderGateway(tmp_path/'gateway.sqlite')
    mcp,app=create_server(gateway,service_token=TOKEN)
    before=set(asyncio.all_tasks());await mcp.call_tool('model.capabilities.v1',{})
    assert set(asyncio.all_tasks())==before
    state=app.session_bounds.snapshot();assert state['slots']==0 and not state['sweeper_running']
