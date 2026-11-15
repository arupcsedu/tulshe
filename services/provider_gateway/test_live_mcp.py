"""The real vendor wire boundary over the actual MCP SDK, still HTTP-mocked only."""
import asyncio,socket,tempfile,unittest
from pathlib import Path
import httpx,uvicorn
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client
from .live_mcp import create_live_server
from .live import LiveProviderGateway
from .test_live import NOW,REMOTE,envelope,policy
from .test_mcp_server import TOKEN,TOOLS
class LiveMCPTests(unittest.IsolatedAsyncioTestCase):
 async def asyncSetUp(self):
  self.temp=tempfile.TemporaryDirectory();self.calls=[]
  def response(request):self.calls.append(request);return httpx.Response(200,json={'id':REMOTE})
  self.gateway=LiveProviderGateway(Path(self.temp.name)/'gateway.sqlite',policies={'runway':policy()},transport=httpx.MockTransport(response),clock=lambda:NOW)
  self.mcp,app=create_live_server(self.gateway,service_token=TOKEN)
  with socket.socket() as sock:sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
  self.url=f'http://127.0.0.1:{port}/mcp';self.server=uvicorn.Server(uvicorn.Config(app,host='127.0.0.1',port=port,access_log=False,log_level='critical'));self.task=asyncio.create_task(self.server.serve())
  for _ in range(100):
   if self.server.started:break
   await asyncio.sleep(.01)
  self.assertTrue(self.server.started)
 async def asyncTearDown(self):
  self.server.should_exit=True;await asyncio.wait_for(self.task,5);self.temp.cleanup()
 async def test_exact_tools_scoped_mock_submit_and_unknown_invoice_tool(self):
  async with streamablehttp_client(self.url,headers={'Authorization':'Bearer '+TOKEN}) as (read,write,_):
   async with ClientSession(read,write) as session:
    await session.initialize();self.assertEqual({t.name for t in (await session.list_tools()).tools},TOOLS)
    caps=await session.call_tool('model.capabilities.v1',{});self.assertFalse(caps.structuredContent['live_enabled'])
    first=await session.call_tool('generation.submit.v1',{'envelope':envelope()});self.assertFalse(first.isError);self.assertEqual(first.structuredContent['remote_id'],REMOTE)
    duplicate=await session.call_tool('generation.submit.v1',{'envelope':envelope()});self.assertEqual(duplicate.structuredContent,first.structuredContent)
    denied=await session.call_tool('generation.status.v1',{'request_id':'request_test','workspace_id':'workspace_beta'});self.assertTrue(denied.isError)
    denied=await session.call_tool('invoice.ingest.v1',{'amount_minor':1});self.assertTrue(denied.isError)
  self.assertEqual(len(self.calls),1)
 async def test_strict_numeric_consent_unknown_field_and_missing_scope_deny_before_dispatch(self):
  async with httpx.AsyncClient() as client:self.assertEqual((await client.post(self.url,json={})).status_code,401)
  async with streamablehttp_client(self.url,headers={'Authorization':'Bearer '+TOKEN}) as (read,write,_):
   async with ClientSession(read,write) as session:
    await session.initialize()
    for update in [lambda e:e['consent'].update(accepted=1),lambda e:e.update(endpoint='https://attacker.test'),lambda e:e.pop('workspace_id')]:
     e=envelope();update(e);denied=await session.call_tool('generation.submit.v1',{'envelope':e});self.assertTrue(denied.isError)
  self.assertEqual(self.calls,[]);self.assertEqual(self.gateway.audit()['attempts'],0)
if __name__=='__main__':unittest.main()
