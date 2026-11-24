"""Private MCP 1.21 transport over the durable approved provider gateway.

Five fixed versioned tools, explicit service authentication, strict schemas and no
user tokens/arbitrary endpoints. Live provider routes remain disabled.
"""
from __future__ import annotations
import hmac
import json
import os
from pathlib import Path
from typing import Annotated,Any,Literal
from pydantic import BaseModel,ConfigDict,Field,StrictInt,field_validator
from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import CallToolResult,TextContent,ToolAnnotations
from .gateway import ProviderGateway,ProviderError

ID=Annotated[str,Field(min_length=1,max_length=128)]
class StrictModel(BaseModel):model_config=ConfigDict(extra='forbid',strict=True)
class ProviderConsent(StrictModel):
    accepted:Literal[True]
    @field_validator('accepted',mode='before')
    @classmethod
    def exact_consent(cls,value):
        if value is not True:raise ValueError('Explicit boolean consent is required')
        return value
    provider:Literal['fixture-provider']
    region:Literal['us']
    policy_version:Literal['fixture-consent-v1']
    retention_policy:str|None=None
    accepted_at:str|None=None
class ScopedAsset(StrictModel):
    asset_id:ID
    url:Annotated[str,Field(max_length=2048)]
    expires_at:str
class ProviderInput(StrictModel):
    prompt:Annotated[str,Field(min_length=1,max_length=32000)]
    lyrics:Annotated[str,Field(max_length=32000)]|None=None
    style:Annotated[str,Field(max_length=2000)]|None=None
class Invocation(StrictModel):
    schema_version:Literal['1.0.0']
    request_id:ID
    attempt_id:ID
    job_id:ID
    reservation_id:ID
    provider_id:Literal['fixture-provider']
    model_id:Literal['external-video-fixture','external-audio-fixture']
    region:Literal['us']
    rate_revision:Literal['fixture-rate-v1']
    max_spend_minor:Annotated[StrictInt,Field(gt=0,le=65)]
    currency:Literal['USD']
    max_units:Annotated[StrictInt,Field(gt=0,le=120)]
    unit:Literal['seconds']
    consent:ProviderConsent
    asset_refs:Annotated[list[ScopedAsset],Field(max_length=4)]
    input:ProviderInput
    deadline:str

class ServiceAuthentication:
    def __init__(self,app,service_token:str,session_manager=None,session_bounds=None):
        if len(service_token)<32:raise ValueError('A distinct private service token of at least32characters is required')
        self.app=app;self.service_token=service_token;self.session_manager=session_manager;self.session_bounds=session_bounds
    async def __call__(self,scope,receive,send):
        if scope['type']!='http':return await self.app(scope,receive,send)
        headers=scope.get('headers',[]);auth=[value for name,value in headers if name.lower()==b'authorization']
        expected=('Bearer '+self.service_token).encode()
        if len(auth)!=1 or not hmac.compare_digest(auth[0],expected):
            await send({'type':'http.response.start','status':401,'headers':[(b'content-type',b'application/json'),(b'cache-control',b'no-store')]})
            await send({'type':'http.response.body','body':b'{"error":{"code":"SERVICE_AUTH_REQUIRED","message":"Private service authentication required"}}'})
            return
        sessions=[value for name,value in headers if name.lower()==b'mcp-session-id']
        if sessions and self.session_manager is not None and (len(sessions)!=1 or sessions[0].decode('ascii',errors='replace') not in self.session_manager._server_instances):
            await send({'type':'http.response.start','status':404,'headers':[(b'cache-control',b'no-store')]})
            await send({'type':'http.response.body','body':b''})
            return
        # These five request/response tools never emit server-initiated messages.
        # MCP permits405 for optional standalone GET/SSE. Avoid the pinned SDK's
        # unowned GET receive stream while preserving POST and session DELETE.
        if scope.get('method')=='GET':
            await send({'type':'http.response.start','status':405,'headers':[(b'allow',b'POST, DELETE'),(b'cache-control',b'no-store')]})
            await send({'type':'http.response.body','body':b''})
            return
        if self.session_bounds is not None:return await self.session_bounds.handle(self.app,scope,receive,send,sessions)
        return await self.app(scope,receive,send)

def _result(fn,*args):
    try:
        value=fn(*args)
        return CallToolResult(content=[TextContent(type='text',text=json.dumps(value))],structuredContent=value)
    except ProviderError as error:
        value={'error':{'code':error.code,'message':str(error)}}
        return CallToolResult(isError=True,content=[TextContent(type='text',text=json.dumps(value))],structuredContent=value)

def create_server(gateway:ProviderGateway,*,service_token:str,session_policy=None,session_clock=None):
    mcp=FastMCP('Tulshe private approved-provider gateway',json_response=True,stateless_http=False,log_level='WARNING',transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=True,allowed_hosts=['127.0.0.1:*','localhost:*'],allowed_origins=['http://127.0.0.1:*','http://localhost:*']))
    @mcp.tool(name='model.capabilities.v1',annotations=ToolAnnotations(readOnlyHint=True,idempotentHint=True,openWorldHint=False))
    def capabilities(schema_version:Literal['1.0.0']='1.0.0')->dict[str,Any]:
        """Discover only reviewed local provider fixture capabilities."""
        return {'schema_version':schema_version,'provider_id':'fixture-provider','environment_profile':'cpu-dev','live_enabled':False,'models':[{'id':'external-video-fixture','region':'us','unit':'seconds','max_units':5,'max_spend_minor':65,'rate_revision':'fixture-rate-v1'},{'id':'external-audio-fixture','region':'us','unit':'seconds','max_units':120,'max_spend_minor':11,'rate_revision':'fixture-rate-v1'}]}
    @mcp.tool(name='generation.submit.v1',annotations=ToolAnnotations(readOnlyHint=False,idempotentHint=True,openWorldHint=False))
    def submit(envelope:Invocation)->CallToolResult:
        """Submit one explicitly scoped immutable request; uncertainty never repeats a chargeable attempt."""
        return _result(gateway.submit,envelope.model_dump(exclude_none=True))
    @mcp.tool(name='generation.status.v1',annotations=ToolAnnotations(readOnlyHint=True,idempotentHint=True,openWorldHint=False))
    def status(request_id:ID)->CallToolResult:
        """Read the recorded provider state for an authorized control-plane request."""
        return _result(gateway.status,request_id)
    @mcp.tool(name='generation.cancel.v1',annotations=ToolAnnotations(readOnlyHint=False,idempotentHint=True,openWorldHint=False))
    def cancel(request_id:ID)->CallToolResult:
        """Request best-effort cancellation; uncertain work retains its original operation."""
        return _result(gateway.cancel,request_id)
    @mcp.tool(name='usage.reconcile.v1',annotations=ToolAnnotations(readOnlyHint=False,idempotentHint=True,openWorldHint=False))
    def reconcile(request_id:ID)->CallToolResult:
        """Poll the approved original operation; never accepts caller-authored usage or new submits."""
        return _result(gateway.poll,request_id)
    app=mcp.streamable_http_app()
    from .mcp_lifecycle import install
    bounds=install(mcp.session_manager,server=mcp._mcp_server,session_policy=session_policy,clock=session_clock)
    bounds.bind_lifespan(app)
    return mcp,ServiceAuthentication(app,service_token,mcp.session_manager,bounds)

def main():
    import argparse
    import uvicorn
    p=argparse.ArgumentParser();p.add_argument('--database',type=Path,required=True);p.add_argument('--port',type=int,default=8105);args=p.parse_args()
    token=os.environ.get('TULSHE_MCP_SERVICE_TOKEN','')
    _,app=create_server(ProviderGateway(args.database),service_token=token)
    uvicorn.run(app,host='127.0.0.1',port=args.port,log_level='warning',access_log=False)
if __name__=='__main__':main()
