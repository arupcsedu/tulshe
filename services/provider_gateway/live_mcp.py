"""Separate private five-tool vendor boundary; outbound paid transport stays disabled."""
from typing import Annotated,Any,Literal
from pydantic import Field,StrictInt,field_validator
from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import CallToolResult,ToolAnnotations
from .live import LiveProviderGateway
from .mcp_server import StrictModel,ID,ServiceAuthentication,_result

class LiveConsent(StrictModel):
 accepted:Literal[True]
 provider:Literal['runway','vertex-lyria']
 region:Annotated[str,Field(min_length=1,max_length=128)]
 policy_version:Annotated[str,Field(min_length=1,max_length=128)]
 retention_policy:Annotated[str,Field(min_length=1,max_length=256)]
 @field_validator('accepted',mode='before')
 @classmethod
 def exact_consent(cls,value):
  if value is not True:raise ValueError('Explicit boolean consent is required')
  return value
class LiveInput(StrictModel):
 prompt:Annotated[str,Field(min_length=1,max_length=1000)]
 negative_prompt:Annotated[str,Field(min_length=1,max_length=1000)]|None=None
class LiveInvocation(StrictModel):
 schema_version:Literal['1.0.0']
 request_id:ID
 attempt_id:ID
 job_id:ID
 workspace_id:ID
 reservation_id:ID
 provider_id:Literal['runway','vertex-lyria']
 model_id:Literal['gen4.5','lyria-002']
 region:Annotated[str,Field(min_length=1,max_length=128)]
 rate_revision:ID
 max_spend_minor:Annotated[StrictInt,Field(gt=0,le=1000000)]
 currency:Literal['USD']
 max_units:Annotated[StrictInt,Field(gt=0,le=32800)]
 unit:Literal['milliseconds']
 funding_source:Literal['paid']
 consent:LiveConsent
 asset_refs:Annotated[list[Any],Field(max_length=0)]
 input:LiveInput
 parameters:dict[str,Any]
 deadline:Annotated[str,Field(min_length=1,max_length=64)]

def create_live_server(gateway:LiveProviderGateway,*,service_token:str,session_policy=None,session_clock=None):
 mcp=FastMCP('Tulshe private reviewed vendor boundary',json_response=True,stateless_http=False,log_level='WARNING',transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=True,allowed_hosts=['127.0.0.1:*','localhost:*'],allowed_origins=['http://127.0.0.1:*','http://localhost:*']))
 @mcp.tool(name='model.capabilities.v1',annotations=ToolAnnotations(readOnlyHint=True,idempotentHint=True,openWorldHint=False))
 def capabilities(schema_version:Literal['1.0.0']='1.0.0')->dict[str,Any]:
  """List reviewed protocol implementations and their explicitly blocked live gates."""
  return gateway.capabilities()
 @mcp.tool(name='generation.submit.v1',annotations=ToolAnnotations(readOnlyHint=False,idempotentHint=True,openWorldHint=False))
 def submit(envelope:LiveInvocation)->CallToolResult:
  """Persist one scoped immutable intent; never re-submit an uncertain vendor request."""
  return _result(gateway.submit,envelope.model_dump(exclude_none=True))
 @mcp.tool(name='generation.status.v1',annotations=ToolAnnotations(readOnlyHint=True,idempotentHint=True,openWorldHint=False))
 def status(request_id:ID,workspace_id:ID)->CallToolResult:
  """Read recorded state without making a vendor request."""
  return _result(gateway.status,request_id,workspace_id)
 @mcp.tool(name='generation.cancel.v1',annotations=ToolAnnotations(readOnlyHint=False,idempotentHint=True,openWorldHint=False))
 def cancel(request_id:ID,workspace_id:ID)->CallToolResult:
  """Best-effort cancel the original operation; this does not prove a refund."""
  return _result(gateway.cancel,request_id,workspace_id)
 @mcp.tool(name='usage.reconcile.v1',annotations=ToolAnnotations(readOnlyHint=False,idempotentHint=True,openWorldHint=False))
 def reconcile(request_id:ID,workspace_id:ID)->CallToolResult:
  """Poll only the original operation; caller-authored usage/invoices are forbidden."""
  return _result(gateway.poll,request_id,workspace_id)
 app=mcp.streamable_http_app()
 from .mcp_lifecycle import install
 bounds=install(mcp.session_manager,server=mcp._mcp_server,session_policy=session_policy,clock=session_clock)
 bounds.bind_lifespan(app)
 return mcp,ServiceAuthentication(app,service_token,mcp.session_manager,bounds)
