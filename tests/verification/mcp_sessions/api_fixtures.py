"""Independent synthetic supplier fixtures; the API/bridge/gateway remain real.

No application module is imported until a caller installs its isolated environment.
Only the two-second video generator may execute an explicitly cached CPU codec.
"""
from contextlib import AbstractContextManager
from datetime import datetime, timedelta, timezone
from pathlib import Path
import asyncio
import json
import os
import socket
import subprocess
import threading
import time
import types
import uuid

import httpx

ROOT = Path(__file__).resolve().parents[3]
PRICE = 124
TOKEN = 'independent-mcp-sessions-fixture-token-never-for-real-vendors'


def write_json(path, value):
    path = Path(path)
    temporary = path.with_name(path.name + '.' + uuid.uuid4().hex + '.new')
    temporary.write_text(json.dumps(value, sort_keys=True))
    temporary.chmod(0o600)
    os.replace(temporary, path)


def write_control(path, **updates):
    path = Path(path)
    value = json.loads(path.read_text()) if path.exists() else {
        'mode': 'known', 'release_vendor': True, 'complete': False,
        'drop_submit_reply': False, 'gate_submit': False,
    }
    value.update(updates)
    write_json(path, value)
    return value


def record(event_file, **value):
    with Path(event_file).open('a') as stream:
        stream.write(json.dumps(value, sort_keys=True) + '\n')


def read_calls(path):
    path = Path(path)
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


def write_profile(folder):
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    credential = folder / 'supplier-fixture.key'
    token = folder / 'mcp-fixture.key'
    credential.write_text('synthetic-Runway-fixture-key-no-real-vendor-access')
    token.write_text(TOKEN)
    credential.chmod(0o600)
    token.chmod(0o600)
    expiry = (datetime.now(timezone.utc) + timedelta(hours=2)).isoformat()
    raw = {
        'id': 'mcp-recovery-runway-fixture-v1', 'enabled': True,
        'provider_id': 'runway', 'model_id': 'gen4.5',
        'release_id': 'mcp-runway-synthetic-v1',
        'label': 'Runway synthetic session-recovery fixture',
        'price_credits': PRICE, 'price_approved': True, 'deadline_seconds': 300,
        'service_token_file': str(token.resolve()), 'output_egress_approved': True,
        'policy': {
            'account_id': 'synthetic-mcp-account', 'region': 'us', 'project_id': '',
            'terms_version': 'synthetic-mcp-terms-v1',
            'retention_policy': 'CPU synthetic fixture only; no supplier transfer',
            'rate_revision': 'synthetic-mcp-rate-v1', 'rate_expires_at': expiry,
            'cost_ceiling_minor': 65, 'max_provider_credits': 100,
            'output_hosts': ['outputs.vendor.test'],
            'terms_approved': True, 'processor_approved': True,
            'region_approved': True, 'rates_approved': True,
            'credential_file': str(credential.resolve()),
        },
        'execution': {
            'enabled': True, 'authorization_id': 'synthetic-mcp-authority-v1',
            'qualification_sha256': 'c' * 64, 'expires_at': expiry,
            'max_calls': 20, 'max_spend_minor': 2000, 'provider_ids': ['runway'],
        },
    }
    profile_file = folder / 'profiles.json'
    write_json(profile_file, {'schema_version': '1.0.0', 'profiles': [raw]})
    return raw, profile_file, token


def fund_paid(conn, workspace, amount=1000):
    from services.api import billing
    conn.execute("UPDATE workspaces SET provider_allowlist='[\"runway\"]'::jsonb WHERE id=%s", (workspace,))
    billing.grant(conn, workspace, 'paid', amount, 'mcp-fixture-paid-' + uuid.uuid4().hex)


def build_video(folder):
    import hashlib
    codec = Path(os.getenv('TULSHE_GPU_MEDIA_FFMPEG', str(ROOT / '.tools/ffmpeg-7.0.2-amd64-static/ffmpeg')))
    pin_path = Path(os.getenv('TULSHE_DECODE_RUNTIME_FILE', str(ROOT / '.data/decode-runtime.json')))
    pin = json.loads(pin_path.read_text())
    assert codec.is_file() and hashlib.sha256(codec.read_bytes()).hexdigest() == pin['tool_sha256']['ffmpeg']
    path = Path(folder) / 'synthetic-blue.mp4'
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        subprocess.run([
            str(codec), '-nostdin', '-v', 'error', '-f', 'lavfi',
            '-i', 'color=c=blue:s=1280x720:r=24:d=2', '-c:v', 'libx264',
            '-threads', '2', '-preset', 'ultrafast', '-pix_fmt', 'yuv420p',
            '-map_metadata', '-1', '-y', str(path),
        ], check=True, timeout=20)
    return path


class MockVendor:
    """File-controlled, process-shareable fixed-origin vendor/download transport."""
    def __init__(self, folder, control_file=None, calls_file=None):
        self.folder = Path(folder)
        self.control_file = Path(control_file or self.folder / 'control.json')
        self.calls_file = Path(calls_file or self.folder / 'calls.jsonl')
        if not self.control_file.exists():
            write_control(self.control_file)

    def state(self):
        return json.loads(self.control_file.read_text())

    def vendor(self, request):
        assert request.url.host == 'api.dev.runwayml.com'
        remote = request.url.path.rsplit('/', 1)[-1]
        if request.method == 'POST':
            assert request.url.path == '/v1/text_to_video'
            # A fixed per-job idempotency envelope is already in the real SQLite
            # journal before this MockTransport is reached.
            remote = str(uuid.uuid4())
        record(self.calls_file, kind='mock_vendor', method=request.method,
               path=request.url.path, remote_id=remote)
        state = self.state()
        if request.method == 'POST':
            deadline = time.monotonic() + 20
            while state.get('gate_submit') and not state.get('release_vendor'):
                if time.monotonic() >= deadline:
                    raise AssertionError('Owned synthetic vendor gate was not released')
                time.sleep(.01)
                state = self.state()
            if state['mode'] == 'unknown':
                raise httpx.ReadTimeout('Synthetic vendor acceptance remains unknown')
            return httpx.Response(200, json={'id': remote})
        if request.method == 'DELETE':
            return httpx.Response(204)
        assert request.method == 'GET'
        return httpx.Response(200, json={
            'id': remote, 'status': 'SUCCEEDED' if state['complete'] else 'RUNNING',
            'cost': {'credits': 60},
            'output': ['https://outputs.vendor.test/original.mp4'] if state['complete'] else [],
        })

    def download(self, request):
        assert request.url.host == 'outputs.vendor.test'
        assert 'authorization' not in request.headers
        record(self.calls_file, kind='mock_download', method=request.method, path=request.url.path)
        return httpx.Response(200, headers={'content-type': 'video/mp4'},
                              stream=httpx.ByteStream(build_video(self.folder).read_bytes()))


def create_gateway(folder, raw, control_file=None, calls_file=None):
    from services.api import provider_runtime as runtime
    from services.provider_gateway.live import LiveProviderGateway
    profile = runtime.parse(raw)
    mock = MockVendor(folder, control_file, calls_file)
    return LiveProviderGateway(Path(folder) / 'gateway.sqlite',
        policies={'runway': profile.policy()}, execution_profile=profile.execution(),
        transport=httpx.MockTransport(mock.vendor))


def sdk_call(url, token, name, arguments, *, terminate=True, calls_file=None):
    from mcp import ClientSession
    from mcp.client.streamable_http import streamablehttp_client
    from services.provider_gateway.gateway import ProviderError

    async def perform():
        async with streamablehttp_client(url, headers={'Authorization': 'Bearer ' + token},
                                         terminate_on_close=terminate) as (read, write, ident):
            async with ClientSession(read, write) as session:
                await session.initialize()
                if calls_file:
                    record(calls_file, kind='mcp_rpc', tool=name, session_id=ident(),
                           request_id=arguments.get('request_id') or arguments.get('envelope', {}).get('request_id'))
                result = await session.call_tool(name, arguments)
                value = result.structuredContent
                if not isinstance(value, dict) and calls_file:
                    record(calls_file, kind='mcp_fixture_error', tool=name,
                           messages=[getattr(item, 'text', '')[:500] for item in result.content])
        # Raise outside the SDK task-group contexts, so a normal scoped tool
        # rejection retains the actual ProviderError contract at the bridge.
        if not isinstance(value, dict):
            raise AssertionError('Actual SDK returned no structured provider receipt')
        if value.get('error') and 'state' not in value:
            raise ProviderError(value['error'].get('code', 'PROVIDER_FAILED'), 'Synthetic private RPC rejection')
        return value
    return asyncio.run(perform())


def FixtureRuntime(profile_or_quote, folder, gateway_url, call_override=None):
    """Construct the real Runtime, replacing only its call transport with SDK HTTP."""
    from services.api import provider_runtime as runtime
    folder = Path(folder)
    profile = (profile_or_quote if hasattr(profile_or_quote, 'raw') else
               runtime.parse(profile_or_quote) if 'policy' in profile_or_quote else runtime.frozen(profile_or_quote))
    mock = MockVendor(folder)
    service = runtime.Runtime(profile, transport=httpx.MockTransport(mock.vendor),
        download_transport=httpx.MockTransport(mock.download),
        resolver=lambda *_a, **_k: [(socket.AF_INET, socket.SOCK_STREAM, 6, '', ('93.184.216.34', 443))])
    service.gateway = create_gateway(folder, profile.raw)

    def call(self, name, arguments):
        if call_override is not None:
            return call_override(self, name, arguments)
        drop = name == 'generation.submit.v1' and mock.state().get('drop_submit_reply')
        result = sdk_call(gateway_url, TOKEN, name, arguments,
                          terminate=not drop, calls_file=mock.calls_file)
        if drop:
            record(mock.calls_file, kind='lost_client_handoff', tool=name,
                   request_id=result['request_id'], remote_id=result.get('remote_id'))
            raise httpx.ReadError('Synthetic loss after the actual SDK received the original operation')
        return result
    service.call = types.MethodType(call, service)
    return service


class SDKServer(AbstractContextManager):
    """Owned authenticated loopback server with real SDK actors and bounded policy."""
    def __init__(self, folder, raw, *, idle=1.0, capacity=8):
        self.folder, self.raw, self.idle, self.capacity = Path(folder), raw, idle, capacity

    def __enter__(self):
        import uvicorn
        from services.provider_gateway.live_mcp import create_live_server
        from services.provider_gateway.mcp_sessions import SessionPolicy
        self.gateway = create_gateway(self.folder, self.raw)
        self.mcp, self.app = create_live_server(self.gateway, service_token=TOKEN,
            session_policy=SessionPolicy(self.capacity, self.idle))
        # The pinned SDK invokes synchronous tools inline. Only this fixture
        # offloads those same registered functions, preserving their metadata.
        for tool in self.mcp._tool_manager._tools.values():
            original = tool.fn
            async def offloaded(*args, _original=original, **kwargs):
                return await asyncio.to_thread(_original, *args, **kwargs)
            tool.fn = offloaded
            tool.is_async = True
        self.bounds = self.app.session_bounds
        with socket.socket() as sock:
            sock.bind(('127.0.0.1', 0)); self.port = sock.getsockname()[1]
        self.url = f'http://127.0.0.1:{self.port}/mcp'
        self.server = uvicorn.Server(uvicorn.Config(self.app, host='127.0.0.1', port=self.port,
                                                   access_log=False, log_level='critical'))
        self.thread = threading.Thread(target=lambda: asyncio.run(self.server.serve()), daemon=True)
        self.thread.start()
        deadline = time.monotonic() + 8
        while not self.server.started:
            assert self.thread.is_alive() and time.monotonic() < deadline, 'Owned MCP server did not start'
            time.sleep(.01)
        return self

    def wait_expired(self, minimum=1):
        deadline = time.monotonic() + 6
        while True:
            snapshot = self.bounds.snapshot()
            if snapshot['expired'] >= minimum and snapshot['slots'] == snapshot['close_tasks'] == 0:
                return snapshot
            assert time.monotonic() < deadline, 'The orphaned actual SDK session did not expire'
            time.sleep(.02)

    def __exit__(self, *error):
        write_control(self.folder / 'control.json', release_vendor=True)
        self.server.should_exit = True
        self.thread.join(10)
        assert not self.thread.is_alive(), 'Owned MCP server failed to stop'
        with socket.socket() as sock:
            assert sock.connect_ex(('127.0.0.1', self.port)) != 0, 'Owned MCP port remains open'
        return False
