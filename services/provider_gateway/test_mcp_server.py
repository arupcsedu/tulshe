"""Real MCP SDK handshake/list/call over a private loopback HTTP server."""
import asyncio
import gc
import logging
import warnings
import os
import subprocess
import sys
import json
import socket
import tempfile
import unittest
from pathlib import Path
import httpx
import uvicorn
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client
from .gateway import ProviderGateway
from .mcp_server import create_server
from .test_gateway import envelope
TOKEN='synthetic-private-service-key-32-characters'
TOOLS={'model.capabilities.v1','generation.submit.v1','generation.status.v1','generation.cancel.v1','usage.reconcile.v1'}
class MCPTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp=tempfile.TemporaryDirectory();self.gateway=ProviderGateway(Path(self.temp.name)/'gateway.sqlite')
        self.mcp,app=create_server(self.gateway,service_token=TOKEN)
        with socket.socket() as sock:sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
        self.url=f'http://127.0.0.1:{port}/mcp'
        self.server=uvicorn.Server(uvicorn.Config(app,host='127.0.0.1',port=port,access_log=False,log_level='critical'))
        self.task=asyncio.create_task(self.server.serve())
        for _ in range(100):
            if self.server.started:break
            await asyncio.sleep(0.01)
        self.assertTrue(self.server.started)
    async def asyncTearDown(self):
        self.server.should_exit=True;await asyncio.wait_for(self.task,5);self.temp.cleanup()
    async def test_real_protocol_handshake_list_submit_status_cancel_reconcile(self):
        async with streamablehttp_client(self.url,headers={'Authorization':'Bearer '+TOKEN}) as (read,write,_):
            async with ClientSession(read,write) as session:
                initialized=await session.initialize();self.assertTrue(initialized.protocolVersion)
                listed=await session.list_tools();self.assertEqual({tool.name for tool in listed.tools},TOOLS)
                submit_tool=next(tool for tool in listed.tools if tool.name=='generation.submit.v1')
                self.assertIn('envelope',submit_tool.inputSchema['properties'])
                caps=await session.call_tool('model.capabilities.v1',{});self.assertFalse(caps.structuredContent['live_enabled'])
                first=await session.call_tool('generation.submit.v1',{'envelope':envelope()});self.assertFalse(first.isError)
                second=await session.call_tool('generation.submit.v1',{'envelope':envelope()});self.assertEqual(first.structuredContent['remote_id'],second.structuredContent['remote_id'])
                status=await session.call_tool('generation.status.v1',{'request_id':'request_fixture'});self.assertEqual(status.structuredContent['state'],'processing')
                await session.call_tool('generation.cancel.v1',{'request_id':'request_fixture'})
                final=await session.call_tool('usage.reconcile.v1',{'request_id':'request_fixture'});self.assertEqual(final.structuredContent['state'],'cancelled')
                self.assertEqual(self.gateway.audit()['remote_submits'],1)
    async def test_twenty_session_shutdowns_close_transports_without_sdk_errors(self):
        if os.getenv('TULSHE_MCP_STRESS_ISOLATED_CHILD')!='1':
            # Own every loop/GC resource asserted below. A mixed pytest suite may
            # collect an unrelated prior policy loop while this test calls GC.
            # The fresh child runs the identical20-session assertions unchanged.
            result=await asyncio.to_thread(subprocess.run,[sys.executable,'-m','unittest','services.provider_gateway.test_mcp_server.MCPTests.test_twenty_session_shutdowns_close_transports_without_sdk_errors','-q'],env={**os.environ,'TULSHE_MCP_STRESS_ISOLATED_CHILD':'1'},capture_output=True,text=True,timeout=30)
            self.assertEqual(result.returncode,0,result.stdout+result.stderr)
            return
        records=[];transports=[]
        class Capture(logging.Handler):
            def emit(self,record):records.append(record)
        handler=Capture();logger=logging.getLogger('mcp.server.streamable_http');logger.addHandler(handler)
        try:
            with warnings.catch_warnings(record=True) as caught:
                warnings.simplefilter('always',ResourceWarning)
                for _ in range(20):
                    async with streamablehttp_client(self.url,headers={'Authorization':'Bearer '+TOKEN}) as (read,write,_):
                        async with ClientSession(read,write) as session:
                            await session.initialize();self.assertEqual(len((await session.list_tools()).tools),5);transports.extend(self.mcp.session_manager._server_instances.values())
                await asyncio.sleep(0.05);gc.collect();await asyncio.sleep(0.01)
                self.assertEqual([str(item.message) for item in caught if issubclass(item.category,ResourceWarning)],[])
            self.assertEqual([r.getMessage() for r in records if r.levelno>=logging.ERROR],[])
            self.assertEqual(len(self.mcp.session_manager._server_instances),0);self.assertEqual(len(transports),20)
            async with httpx.AsyncClient() as http:
                response=await http.post(self.url,headers={'Authorization':'Bearer '+TOKEN,'Mcp-Session-Id':transports[0].mcp_session_id},json={});self.assertEqual(response.status_code,404)
            for transport in transports:
                self.assertTrue(transport.is_terminated);self.assertFalse(transport._request_streams)
                for stream in [transport._read_stream,transport._read_stream_writer,transport._write_stream,transport._write_stream_reader]:self.assertTrue(stream._closed)
        finally:logger.removeHandler(handler)
    async def test_auth_and_schema_rejection_before_provider(self):
        async with httpx.AsyncClient() as http:
            for auth in [None,'Bearer ordinary-user-token']:
                result=await http.post(self.url,headers={} if auth is None else {'Authorization':auth},json={'jsonrpc':'2.0','id':1,'method':'initialize'})
                self.assertEqual(result.status_code,401)
        async with streamablehttp_client(self.url,headers={'Authorization':'Bearer '+TOKEN}) as (read,write,_):
            async with ClientSession(read,write) as session:
                await session.initialize();bad=envelope();bad['max_spend_minor']=True
                rejected=await session.call_tool('generation.submit.v1',{'envelope':bad});self.assertTrue(rejected.isError)
                bad=envelope();bad['session_token']='not-authorized-for-provider'
                rejected=await session.call_tool('generation.submit.v1',{'envelope':bad});self.assertTrue(rejected.isError)
                unknown=await session.call_tool('arbitrary.http',{'url':'https://example.test/'});self.assertTrue(unknown.isError)
        self.assertEqual(self.gateway.audit()['remote_submits'],0)
if __name__=='__main__':unittest.main()
