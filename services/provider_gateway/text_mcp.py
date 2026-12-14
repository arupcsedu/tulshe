"""Private MCP HTTP backend for operator-configured external text models."""
from __future__ import annotations

import argparse
import asyncio
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Literal

from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import CallToolResult, ToolAnnotations

from .mcp_server import ServiceAuthentication, _result
from .text_models import ID, TextInvocation, TextModelGateway, load_profiles, secret


def create_text_server(gateway: TextModelGateway, *, service_token: str, session_policy=None):
    mcp = FastMCP('Tulshe private external text models', json_response=True,
                  stateless_http=False, log_level='WARNING',
                  transport_security=TransportSecuritySettings(
                      enable_dns_rebinding_protection=True,
                      allowed_hosts=['127.0.0.1:*', 'localhost:*'],
                      allowed_origins=['http://127.0.0.1:*', 'http://localhost:*']))

    @mcp.tool(name='model.capabilities.v1', annotations=ToolAnnotations(
        readOnlyHint=True, idempotentHint=True, openWorldHint=False))
    def capabilities(schema_version: Literal['1.0.0'] = '1.0.0') -> dict[str, Any]:
        """Discover configured text model IDs, immutable profile pins and transfer terms."""
        return gateway.capabilities()

    @mcp.tool(name='text.generate.v1', annotations=ToolAnnotations(
        readOnlyHint=False, idempotentHint=True, openWorldHint=True))
    async def generate(envelope: TextInvocation) -> CallToolResult:
        """Invoke one consented model request; duplicate IDs never repeat upstream generation."""
        return await asyncio.to_thread(_result, gateway.generate, envelope.model_dump())

    @mcp.tool(name='generation.status.v1', annotations=ToolAnnotations(
        readOnlyHint=True, idempotentHint=True, openWorldHint=False))
    async def status(request_id: ID, workspace_id: ID) -> CallToolResult:
        """Recover recorded work without contacting or re-submitting to the model."""
        return await asyncio.to_thread(_result, gateway.status, request_id, workspace_id)

    app = mcp.streamable_http_app()
    from .mcp_lifecycle import install
    bounds = install(mcp.session_manager, server=mcp._mcp_server, session_policy=session_policy)
    bounds.bind_lifespan(app)
    bounded_lifespan = app.router.lifespan_context

    @asynccontextmanager
    async def lifespan(instance):
        async with bounded_lifespan(instance):
            await asyncio.to_thread(gateway.sweep)
            stopping = asyncio.Event()

            async def retain():
                while not stopping.is_set():
                    try:
                        await asyncio.wait_for(stopping.wait(), timeout=1)
                    except TimeoutError:
                        try:
                            await asyncio.to_thread(gateway.sweep)
                        except Exception:
                            bounds.accepting = False
                            raise RuntimeError('Private text response retention is unavailable') from None

            task = asyncio.create_task(retain())
            try:
                yield
            finally:
                stopping.set()
                await task
                await asyncio.to_thread(gateway.sweep)

    app.router.lifespan_context = lifespan
    return mcp, ServiceAuthentication(app, service_token, mcp.session_manager, bounds)


def main(argv=None):
    import uvicorn
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--profiles', type=Path, required=True)
    parser.add_argument('--state-directory', type=Path, required=True)
    parser.add_argument('--service-token-file', type=Path, required=True)
    parser.add_argument('--port', type=int, default=8110)
    args = parser.parse_args(argv)
    if not 1024 <= args.port <= 65535:
        parser.error('Use an unprivileged loopback port.')
    gateway = TextModelGateway(load_profiles(args.profiles), args.state_directory)
    _, app = create_text_server(gateway, service_token=secret(args.service_token_file, 32))
    uvicorn.run(app, host='127.0.0.1', port=args.port, log_level='warning', access_log=False)


if __name__ == '__main__':
    main()
