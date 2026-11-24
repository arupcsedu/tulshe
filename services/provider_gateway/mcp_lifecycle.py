"""Instance-local shutdown ordering for the pinned MCP1.21.0 transport.

The SDK closes receive endpoints while its router/GET writer still await them,
logging ClosedResourceError on normal session deletion. Close producers first;
consumer context managers then see EOF and close their own endpoints. This shim
never changes process-global SDK code, tool execution, authentication or retries.
"""
from importlib.metadata import version
from types import MethodType
import anyio
from mcp.server.streamable_http import GET_STREAM_KEY,StreamableHTTPServerTransport

async def _cleanup(self,request_id):
 if request_id!=GET_STREAM_KEY:
  return await StreamableHTTPServerTransport._clean_up_memory_streams(self,request_id)
 streams=self._request_streams.pop(request_id,None)
 if streams is not None:
  with anyio.CancelScope(shield=True):await streams[0].aclose()
 # The standalone SSE writer owns the receive endpoint in its async context.

async def _terminate(self):
 self._terminated=True
 with anyio.CancelScope(shield=True):
  for ident in list(self._request_streams):await self._clean_up_memory_streams(ident)
  self._request_streams.clear()
  if self._read_stream_writer is not None:await self._read_stream_writer.aclose()
  if self._write_stream is not None:await self._write_stream.aclose()
  # Give the server reader/router EOF before connect() closes their receivers.
  await anyio.lowlevel.checkpoint()
  # The authenticated wrapper returns404 for unknown session IDs, so closed
  # transports need not be retained as unbounded tombstones in the SDK map.
  self._tulshe_registry.pop(self.mcp_session_id,None)

class _Registry(dict):
 def __init__(self,bounds):super().__init__();self.bounds=bounds
 def __setitem__(self,key,transport):
  if key in self:raise RuntimeError('MCP session identity collision')
  transport._tulshe_registry=self
  transport._clean_up_memory_streams=MethodType(_cleanup,transport)
  transport.terminate=MethodType(_terminate,transport)
  self.bounds.attach(key,transport)
  super().__setitem__(key,transport)

def install(manager,*,server=None,session_policy=None,clock=None):
 if version('mcp')!='1.21.0':raise RuntimeError('Review the transport shutdown shim before changing the pinned MCP SDK')
 if manager.stateless:raise RuntimeError('This private gateway uses stateful MCP transport sessions')
 if manager._server_instances:raise RuntimeError('Install lifecycle ordering before starting MCP sessions')
 from .mcp_sessions import SessionBounds
 bounds=SessionBounds(manager,policy=session_policy,clock=clock)
 manager._server_instances=_Registry(bounds);manager._tulshe_bounds=bounds
 if server is not None:bounds.bind_server(server)
 return bounds
