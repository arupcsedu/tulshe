"""Actual private MCP SDK transport with a synthetic supplier HTTP transport."""
import asyncio
from copy import deepcopy
import json
import socket
import tempfile
import threading
import time
import unittest
from pathlib import Path

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client
import uvicorn

from .text_models import TextModelGateway, TextProfile
from .text_mcp import create_text_server
from .test_text_models import KEY, envelope, fake_response, profile_raw

TOKEN = 'synthetic-private-mcp-text-key-32-characters'
TOOLS = {'model.capabilities.v1', 'text.generate.v1', 'generation.status.v1'}


class TextMCPTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        self.calls = []
        self.profile = TextProfile.model_validate(profile_raw(root))
        def respond(request):
            self.calls.append(request)
            return httpx.Response(200, json=fake_response())
        self.gateway = TextModelGateway({self.profile.id: self.profile}, root / 'state',
            transport=httpx.MockTransport(respond))
        self.mcp, self.app = create_text_server(self.gateway, service_token=TOKEN)
        with socket.socket() as sock:
            sock.bind(('127.0.0.1', 0))
            port = sock.getsockname()[1]
        self.url = f'http://127.0.0.1:{port}/mcp'
        self.server = uvicorn.Server(uvicorn.Config(self.app, host='127.0.0.1', port=port,
            access_log=False, log_level='critical'))
        self.task = asyncio.create_task(self.server.serve())
        for _ in range(100):
            if self.server.started:
                break
            await asyncio.sleep(0.01)
        self.assertTrue(self.server.started)

    async def asyncTearDown(self):
        self.server.should_exit = True
        await asyncio.wait_for(self.task, 5)
        self.temp.cleanup()

    async def test_initialize_discover_generate_duplicate_status_and_session_cleanup(self):
        async with streamablehttp_client(self.url, headers={'Authorization': 'Bearer ' + TOKEN}) as (read, write, _):
            async with ClientSession(read, write) as session:
                initialized = await session.initialize()
                self.assertTrue(initialized.protocolVersion)
                listed = await session.list_tools()
                self.assertEqual({tool.name for tool in listed.tools}, TOOLS)
                generate = next(tool for tool in listed.tools if tool.name == 'text.generate.v1')
                self.assertTrue(generate.annotations.idempotentHint)
                self.assertFalse(generate.annotations.readOnlyHint)
                self.assertIn('envelope', generate.inputSchema['properties'])
                discovery = await session.call_tool('model.capabilities.v1', {})
                self.assertFalse(discovery.isError)
                self.assertEqual(discovery.structuredContent['models'][0]['profile_sha256'], self.profile.digest)
                self.assertNotIn(KEY, json.dumps(discovery.structuredContent))
                self.assertNotIn(str(Path(self.temp.name)), json.dumps(discovery.structuredContent))
                request = envelope(self.profile)
                first = await session.call_tool('text.generate.v1', {'envelope': request})
                self.assertFalse(first.isError)
                self.assertEqual(first.structuredContent['state'], 'completed')
                self.assertEqual(first.structuredContent['text'], '4')
                self.assertEqual(first.structuredContent['usage']['total_tokens'], 7)
                second = await session.call_tool('text.generate.v1', {'envelope': request})
                self.assertEqual(second.structuredContent, first.structuredContent)
                status = await session.call_tool('generation.status.v1', {
                    'request_id': request['request_id'], 'workspace_id': request['workspace_id']})
                self.assertEqual(status.structuredContent, first.structuredContent)
                transports = list(self.mcp.session_manager._server_instances.values())
                self.assertEqual(len(transports), 1)
        await asyncio.sleep(0.05)
        self.assertEqual(self.calls.__len__(), 1)
        self.assertEqual(len(self.mcp.session_manager._server_instances), 0)
        self.assertTrue(transports[0].is_terminated)
        self.assertFalse(transports[0]._request_streams)

    async def test_auth_duplicate_auth_unknown_session_and_get_reject_without_upstream(self):
        async with httpx.AsyncClient() as client:
            for headers in ({}, {'Authorization': 'Bearer ordinary-user-token'},
                            [('Authorization', 'Bearer ' + TOKEN), ('Authorization', 'Bearer ' + TOKEN)]):
                response = await client.post(self.url, headers=headers,
                    json={'jsonrpc': '2.0', 'id': 1, 'method': 'initialize'})
                self.assertEqual(response.status_code, 401)
            response = await client.post(self.url, headers={
                'Authorization': 'Bearer ' + TOKEN, 'Mcp-Session-Id': 'unknown-session'}, json={})
            self.assertEqual(response.status_code, 404)
            response = await client.get(self.url, headers={'Authorization': 'Bearer ' + TOKEN})
            self.assertEqual(response.status_code, 405)
        self.assertEqual(self.calls, [])

    async def test_strict_schema_unknown_tool_consent_and_profile_reject_before_upstream(self):
        async with streamablehttp_client(self.url, headers={'Authorization': 'Bearer ' + TOKEN}) as (read, write, _):
            async with ClientSession(read, write) as session:
                await session.initialize()
                for update in (
                    {'max_output_tokens': True}, {'base_url': 'https://evil.example'},
                    {'consent': {'accepted': 1, 'profile_sha256': self.profile.digest}},
                    {'consent': {'accepted': False, 'profile_sha256': self.profile.digest}},
                    {'prompt': ' '}, {'workspace_id': 'bad/workspace'},
                ):
                    bad = await session.call_tool('text.generate.v1', {'envelope': envelope(self.profile, **update)})
                    self.assertTrue(bad.isError)
                bad = await session.call_tool('text.generate.v1', {'envelope': envelope(self.profile, profile_id='unknown')})
                self.assertTrue(bad.isError)
                self.assertEqual(bad.structuredContent['error']['code'], 'UNKNOWN_TEXT_PROFILE')
                bad = await session.call_tool('generation.status.v1', {'request_id': 'absent', 'workspace_id': 'workspace_one'})
                self.assertTrue(bad.isError)
                self.assertEqual(bad.structuredContent['error']['code'], 'NOT_FOUND')
                bad = await session.call_tool('arbitrary.http', {'url': 'https://evil.example'})
                self.assertTrue(bad.isError)
        self.assertEqual(self.calls, [])
        with self.gateway.connect() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM operations').fetchone()[0], 0)

    async def test_unknown_acceptance_survives_mcp_session_reconnect_without_resubmission(self):
        def timeout(request):
            self.calls.append(request)
            raise httpx.ReadTimeout('synthetic lost supplier reply', request=request)
        self.gateway.transport = httpx.MockTransport(timeout)
        request = envelope(self.profile)
        async with streamablehttp_client(self.url, headers={'Authorization': 'Bearer ' + TOKEN}) as (read, write, _):
            async with ClientSession(read, write) as session:
                await session.initialize()
                first = await session.call_tool('text.generate.v1', {'envelope': request})
                self.assertEqual(first.structuredContent['state'], 'unknown')
        async with streamablehttp_client(self.url, headers={'Authorization': 'Bearer ' + TOKEN}) as (read, write, _):
            async with ClientSession(read, write) as session:
                await session.initialize()
                status = await session.call_tool('generation.status.v1', {
                    'request_id': request['request_id'], 'workspace_id': request['workspace_id']})
                self.assertEqual(status.structuredContent, first.structuredContent)
                duplicate = await session.call_tool('text.generate.v1', {'envelope': request})
                self.assertEqual(duplicate.structuredContent, first.structuredContent)
        self.assertEqual(len(self.calls), 1)


    async def test_idle_lifespan_sweep_expires_response_without_status_or_generation_calls(self):
        clock = [2_000_000_000.0]
        self.gateway.clock = lambda: clock[0]
        request = envelope(self.profile)
        async with streamablehttp_client(self.url, headers={'Authorization': 'Bearer ' + TOKEN}) as (read, write, _):
            async with ClientSession(read, write) as session:
                await session.initialize()
                result = await session.call_tool('text.generate.v1', {'envelope': request})
                self.assertEqual(result.structuredContent['state'], 'completed')
        with self.gateway.connect() as db:
            self.assertIsNotNone(db.execute('SELECT response FROM operations').fetchone()[0])
        clock[0] += 61
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            with self.gateway.connect() as db:
                retained = db.execute('SELECT response FROM operations').fetchone()[0]
            if retained is None:
                break
            await asyncio.sleep(0.05)
        self.assertIsNone(retained)
        self.assertEqual(len(self.calls), 1)

    async def test_running_generation_does_not_block_discovery(self):
        entered, release = threading.Event(), threading.Event()
        def held(request):
            self.calls.append(request)
            entered.set()
            if not release.wait(3):
                raise RuntimeError('Synthetic stalled caller did not release')
            return httpx.Response(200, json=fake_response())
        self.gateway.transport = httpx.MockTransport(held)
        async with streamablehttp_client(self.url, headers={'Authorization': 'Bearer ' + TOKEN}) as (read, write, _):
            async with ClientSession(read, write) as session:
                await session.initialize()
                pending = asyncio.create_task(session.call_tool('text.generate.v1', {'envelope': envelope(self.profile)}))
                try:
                    self.assertTrue(await asyncio.to_thread(entered.wait, 2))
                    discovery = await asyncio.wait_for(session.call_tool('model.capabilities.v1', {}), 1)
                    self.assertEqual(discovery.structuredContent['models'][0]['id'], self.profile.id)
                finally:
                    release.set()
                result = await asyncio.wait_for(pending, 3)
                self.assertEqual(result.structuredContent['state'], 'completed')
        self.assertEqual(len(self.calls), 1)


if __name__ == '__main__':
    unittest.main()
