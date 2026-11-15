"""D1 real MCP SDK handshake and tools over an isolated loopback HTTP server."""

import asyncio
import socket

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client
import pytest
import uvicorn

from services.provider_gateway.gateway import ProviderGateway
from services.provider_gateway.mcp_server import create_server

from .test_provider_gateway import envelope

TOKEN = "qa-private-mcp-service-identity-32-characters"
TOOLS = {"model.capabilities.v1", "generation.submit.v1", "generation.status.v1", "generation.cancel.v1", "usage.reconcile.v1"}


@pytest.fixture
async def mcp_endpoint(tmp_path):
    gateway = ProviderGateway(tmp_path / "mcp.sqlite", clock=lambda: 1800000000)
    _, app = create_server(gateway, service_token=TOKEN)
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, log_level="critical", access_log=False))
    serving = asyncio.create_task(server.serve(sockets=[sock]))
    for _ in range(200):
        if server.started:
            break
        await asyncio.sleep(0.005)
    assert server.started
    try:
        yield f"http://127.0.0.1:{port}/mcp", gateway
    finally:
        server.should_exit = True
        await asyncio.wait_for(serving, 5)
        sock.close()


@pytest.mark.asyncio
async def test_mcp_authentication_and_dns_rebinding_protection_precede_tool_execution(mcp_endpoint):
    url, gateway = mcp_endpoint
    async with httpx.AsyncClient() as client:
        for headers in ({}, {"Authorization": "Bearer ordinary-user-session"}):
            response = await client.post(url, headers=headers, json={"jsonrpc": "2.0", "id": 1, "method": "initialize"})
            assert response.status_code == 401
        response = await client.post(url, headers={"Authorization": f"Bearer {TOKEN}", "Host": "attacker.example.test", "Accept": "application/json, text/event-stream"}, json={"jsonrpc": "2.0", "id": 1, "method": "initialize"})
        assert response.status_code in (400, 403, 421)
    assert gateway.audit()["remote_submits"] == 0


@pytest.mark.asyncio
async def test_actual_mcp_handshake_pinned_tools_and_idempotent_original_operation(mcp_endpoint):
    url, gateway = mcp_endpoint
    async with streamablehttp_client(url, headers={"Authorization": f"Bearer {TOKEN}"}) as (read, write, _):
        async with ClientSession(read, write) as session:
            initialized = await session.initialize()
            assert isinstance(initialized.protocolVersion, str) and initialized.protocolVersion
            tools = await session.list_tools()
            assert {tool.name for tool in tools.tools} == TOOLS
            caps = await session.call_tool("model.capabilities.v1", {})
            assert caps.structuredContent["live_enabled"] is False
            first = await session.call_tool("generation.submit.v1", {"envelope": envelope()})
            assert not first.isError
            repeated = await session.call_tool("generation.submit.v1", {"envelope": envelope()})
            assert not repeated.isError
            assert first.structuredContent["remote_id"] == repeated.structuredContent["remote_id"]
            cancelled = await session.call_tool("generation.cancel.v1", {"request_id": envelope()["request_id"]})
            assert cancelled.structuredContent["cancel_requested"] is True
            final = await session.call_tool("usage.reconcile.v1", {"request_id": envelope()["request_id"]})
            assert final.structuredContent["state"] == "cancelled"
    assert gateway.audit()["remote_submits"] == 1


@pytest.mark.asyncio
async def test_mcp_strict_credit_and_consent_schema_rejects_non_boolean_consent(mcp_endpoint):
    url, gateway = mcp_endpoint
    async with streamablehttp_client(url, headers={"Authorization": f"Bearer {TOKEN}"}) as (read, write, _):
        async with ClientSession(read, write) as session:
            await session.initialize()
            invalid_credit = envelope()
            invalid_credit["max_spend_minor"] = True
            response = await session.call_tool("generation.submit.v1", {"envelope": invalid_credit})
            assert response.isError
            invalid_consent = envelope()
            invalid_consent["consent"]["accepted"] = 1
            response = await session.call_tool("generation.submit.v1", {"envelope": invalid_consent})
            assert response.isError, "Numeric consent must not be coerced into explicit authorization"
    assert gateway.audit()["remote_submits"] == 0
