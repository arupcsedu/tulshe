#!/usr/bin/env python3
"""Private MCP text discovery and one-shot prompt verification.

The caller selects an operator-approved profile. A lost generation reply is
recovered with status only; this program never automatically resubmits a prompt.
"""
from __future__ import annotations

import argparse
import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
import hashlib
import ipaddress
import json
import logging
import os
from pathlib import Path
import re
import stat
import sys
import time
from urllib.parse import urlsplit

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

VERSION = '1.0.0'
IDENTIFIER = re.compile(r'^[A-Za-z0-9_.:-]{1,128}$')
DIGEST = re.compile(r'^[0-9a-f]{64}$')
MAX_TEXT = 262144


class ClientError(Exception):
    """Safe bounded diagnostic; underlying transport exceptions stay private."""


def identifier(value):
    if not isinstance(value, str) or not IDENTIFIER.fullmatch(value):
        raise argparse.ArgumentTypeError('Use a 1–128 character identifier without spaces or slashes.')
    return value


def endpoint(value):
    try:
        parsed = urlsplit(value)
        if (not isinstance(value, str) or len(value) > 2048 or
                any(character.isspace() or ord(character) < 32 for character in value) or
                parsed.username is not None or parsed.password is not None or
                parsed.query or parsed.fragment or not parsed.hostname or
                parsed.scheme not in {'http', 'https'} or
                parsed.port is not None and not 1 <= parsed.port <= 65535):
            raise ValueError()
        if parsed.scheme == 'http':
            host = parsed.hostname
            if host != 'localhost' and not ipaddress.ip_address(host).is_loopback:
                raise ValueError()
        return value
    except (TypeError, ValueError):
        raise argparse.ArgumentTypeError('Use HTTPS or loopback HTTP, without credentials, query or fragment.') from None


def positive_limit(value):
    try:
        result = int(value)
        if not 1 <= result <= 65536:
            raise ValueError()
        return result
    except ValueError:
        raise argparse.ArgumentTypeError('Use an integer from 1 through 65536.') from None


def timeout_limit(value):
    try:
        result = int(value)
        if not 1 <= result <= 660:
            raise ValueError()
        return result
    except ValueError:
        raise argparse.ArgumentTypeError('Use a timeout from 1 through 660 seconds.') from None


def private_token(value):
    path = Path(value)
    try:
        if not path.is_absolute() or path.resolve() != path:
            raise ValueError()
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(descriptor, 'rb') as stream:
            before = os.fstat(stream.fileno())
            if (not stat.S_ISREG(before.st_mode) or before.st_uid != os.getuid() or
                    stat.S_IMODE(before.st_mode) & 0o077 or before.st_nlink != 1 or
                    not 32 <= before.st_size <= 8193):
                raise ValueError()
            raw = stream.read(8194)
            after = os.fstat(stream.fileno())
            linked = path.lstat()
            fields = ('st_dev', 'st_ino', 'st_size', 'st_mtime_ns', 'st_ctime_ns')
            if (any(getattr(before, field) != getattr(after, field) or
                    getattr(after, field) != getattr(linked, field) for field in fields) or
                    len(raw) != before.st_size):
                raise ValueError()
        result = raw.decode('ascii').strip()
        if not 32 <= len(result) <= 8192 or any(ord(c) < 33 or ord(c) > 126 for c in result):
            raise ValueError()
        return result
    except (OSError, ValueError, UnicodeError):
        raise ClientError('SERVICE_TOKEN_INVALID: use an owner-only regular credential file.') from None


def packed(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False)


def scrub(value, secrets=()):
    """Evidence contains selected safe fields, with endpoint/path text redacted."""
    if isinstance(value, str):
        for secret in secrets:
            if secret:
                value = value.replace(secret, '[redacted]')
        value = re.sub(r'https?://[^\s<>\"\']+', '[redacted-url]', value)
        return re.sub(r'(?<![\w])/(?:[A-Za-z0-9_.-]+/)+[A-Za-z0-9_.-]*', '[redacted-path]', value)
    if isinstance(value, list):
        return [scrub(item, secrets) for item in value]
    if isinstance(value, dict):
        return {key: scrub(item, secrets) for key, item in value.items()}
    return value


def write_evidence(value, path=None, secrets=()):
    raw = (json.dumps(scrub(value, secrets), indent=2, ensure_ascii=False, allow_nan=False) + '\n').encode()
    if path is not None:
        target = Path(path)
        try:
            # Never replace or follow an existing evidence file or symlink.
            descriptor = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            with os.fdopen(descriptor, 'wb') as stream:
                stream.write(raw)
                stream.flush()
                os.fsync(stream.fileno())
        except OSError:
            raise ClientError('EVIDENCE_WRITE_FAILED: choose a new file in an existing private directory.') from None
    sys.stdout.write(raw.decode())


def client_factory(headers=None, timeout=None, auth=None):
    # SDK defaults otherwise enable redirects and ambient proxy credentials.
    return httpx.AsyncClient(headers=headers, timeout=timeout or httpx.Timeout(30),
                             auth=auth, follow_redirects=False, trust_env=False)


@asynccontextmanager
async def session_for(args, token):
    timeout = getattr(args, 'timeout_seconds', 660)
    async with streamablehttp_client(args.url, headers={'Authorization': 'Bearer ' + token},
            timeout=15, sse_read_timeout=timeout, httpx_client_factory=client_factory) as (read, write, _):
        async with ClientSession(read, write, read_timeout_seconds=timedelta(seconds=timeout)) as session:
            initialized = await session.initialize()
            yield session, initialized.protocolVersion


def tool_value(result):
    value = result.structuredContent
    if not isinstance(value, dict) or len(packed(value).encode()) > 1048576:
        raise ClientError('MCP_RESULT_INVALID: expected a bounded structured result.')
    if result.isError:
        error = value.get('error', {})
        code = error.get('code') if isinstance(error, dict) else None
        code = code if isinstance(code, str) and re.fullmatch(r'[A-Za-z0-9_:-]{1,80}', code) else 'TOOL_REJECTED'
        raise ClientError(code + ': the private MCP tool rejected the request.')
    return value


def capability_rows(value):
    if (value.get('schema_version') != VERSION or not isinstance(value.get('models'), list) or
            len(value['models']) > 32):
        raise ClientError('CAPABILITIES_INVALID: expected bounded versioned profiles.')
    result = []
    seen = set()
    for row in value['models']:
        try:
            if (not isinstance(row, dict) or not IDENTIFIER.fullmatch(row['id']) or
                    row['id'] in seen or not DIGEST.fullmatch(row['profile_sha256']) or
                    not isinstance(row['model_id'], str) or not 1 <= len(row['model_id']) <= 256 or
                    type(row['max_input_chars']) is not int or not 1 <= row['max_input_chars'] <= MAX_TEXT or
                    type(row['max_output_tokens']) is not int or not 1 <= row['max_output_tokens'] <= 65536):
                raise ValueError()
            selected = {key: row[key] for key in ('id', 'label', 'model_id', 'profile_sha256',
                'region', 'retention_policy', 'max_input_chars', 'max_output_tokens', 'expires_at')}
            if any(not isinstance(selected[key], str) or len(selected[key]) > 2048 for key in
                    ('label', 'region', 'retention_policy', 'expires_at')):
                raise ValueError()
            expiry = datetime.fromisoformat(selected['expires_at'].replace('Z', '+00:00'))
            if expiry.tzinfo is None or expiry <= datetime.now(timezone.utc):
                raise ValueError()
        except (KeyError, TypeError, ValueError):
            raise ClientError('CAPABILITIES_INVALID: an approved profile is malformed or expired.') from None
        seen.add(row['id'])
        result.append(selected)
    return result


def generation_value(value, args, profile=None):
    if (value.get('schema_version') != VERSION or value.get('request_id') != args.request_id or
            value.get('workspace_id') != args.workspace_id or
            value.get('state') not in {'completed', 'unknown', 'dispatching'}):
        raise ClientError('GENERATION_RESULT_INVALID: response identity or state differs.')
    if profile is not None and value.get('profile_id') != profile['id']:
        raise ClientError('GENERATION_RESULT_INVALID: response profile differs.')
    if not isinstance(value.get('profile_id'), str) or not IDENTIFIER.fullmatch(value['profile_id']):
        raise ClientError('GENERATION_RESULT_INVALID: response profile is missing.')
    selected = {key: value.get(key) for key in ('schema_version', 'request_id', 'workspace_id',
        'profile_id', 'model_id', 'state')}
    if value['state'] == 'completed':
        usage = value.get('usage')
        text = value.get('text')
        if (not isinstance(value.get('model_id'), str) or not 1 <= len(value['model_id']) <= 256 or
                not isinstance(text, str) or not text.strip() or len(text) > MAX_TEXT or
                not isinstance(usage, dict) or
                any(type(usage.get(key)) is not int or usage[key] < 0 for key in
                    ('prompt_tokens', 'completion_tokens', 'total_tokens')) or
                usage['completion_tokens'] < 1 or
                usage['total_tokens'] != usage['prompt_tokens'] + usage['completion_tokens'] or
                profile is not None and usage['completion_tokens'] > args.max_output_tokens):
            raise ClientError('GENERATION_RESULT_INVALID: completed text or authoritative usage is invalid.')
        selected.update(answer=text, usage={key: usage[key] for key in
            ('prompt_tokens', 'completion_tokens', 'total_tokens')})
    elif isinstance(value.get('error_code'), str) and re.fullmatch(r'[A-Za-z0-9_:-]{1,80}', value['error_code']):
        selected['error_code'] = value['error_code']
    return selected


async def status_once(args, token):
    async with session_for(args, token) as (session, protocol):
        value = tool_value(await session.call_tool('generation.status.v1',
            {'request_id': args.request_id, 'workspace_id': args.workspace_id}))
        return value, protocol


async def execute(args, token):
    started = time.monotonic()
    attempted = False
    profile = None
    result = {'schema_version': VERSION, 'command': args.command, 'generation_submit_calls': 0,
              'automatic_generation_resubmissions': 0, 'status_recovery_calls': 0}
    if args.command == 'status':
        value, protocol = await status_once(args, token)
        result.update(result=generation_value(value, args), mcp_protocol_version=protocol)
    else:
        try:
            async with session_for(args, token) as (session, protocol):
                listed = await session.list_tools()
                required = {'model.capabilities.v1'} | ({'text.generate.v1', 'generation.status.v1'}
                    if args.command == 'generate' else set())
                if not required <= {tool.name for tool in listed.tools}:
                    raise ClientError('TOOLS_UNAVAILABLE: the expected versioned tools are missing.')
                rows = capability_rows(tool_value(await session.call_tool('model.capabilities.v1', {})))
                result['mcp_protocol_version'] = protocol
                if args.command == 'discover':
                    result['models'] = rows
                else:
                    profile = next((row for row in rows if row['id'] == args.profile_id), None)
                    if profile is None:
                        raise ClientError('PROFILE_UNAVAILABLE: choose an exact profile from discovery.')
                    if (not args.prompt.strip() or len(args.prompt) > profile['max_input_chars'] or
                            args.max_output_tokens > profile['max_output_tokens']):
                        raise ClientError('PROMPT_LIMIT: the request exceeds the selected profile envelope.')
                    envelope = {'schema_version': VERSION, 'request_id': args.request_id,
                        'workspace_id': args.workspace_id, 'profile_id': profile['id'],
                        'profile_sha256': profile['profile_sha256'], 'prompt': args.prompt,
                        'max_output_tokens': args.max_output_tokens,
                        'consent': {'accepted': True, 'profile_sha256': profile['profile_sha256']}}
                    result['prompt_sha256'] = hashlib.sha256(args.prompt.encode()).hexdigest()
                    result['profile_sha256'] = profile['profile_sha256']
                    attempted = True
                    result['generation_submit_calls'] = 1
                    value = tool_value(await session.call_tool('text.generate.v1', {'envelope': envelope}))
                    result['result'] = generation_value(value, args, profile)
        except ClientError:
            raise
        except Exception:
            if not attempted:
                raise ClientError('MCP_CONNECTION_FAILED: discovery or private authentication failed.') from None
            # A timeout can follow provider acceptance. One fresh status-only
            # connection is safe; no branch calls text.generate.v1 again.
            result['status_recovery_calls'] = 1
            try:
                value, protocol = await status_once(args, token)
                result.update(result=generation_value(value, args, profile), mcp_protocol_version=protocol)
            except Exception:
                result['result'] = {'schema_version': VERSION, 'request_id': args.request_id,
                    'workspace_id': args.workspace_id, 'profile_id': args.profile_id,
                    'model_id': profile['model_id'] if profile else None,
                    'state': 'unknown', 'error_code': 'STATUS_RECOVERY_UNAVAILABLE'}
        if (attempted and result.get('result', {}).get('state') in {'unknown', 'dispatching'} and
                result['status_recovery_calls'] == 0):
            result['status_recovery_calls'] = 1
            try:
                value, protocol = await status_once(args, token)
                result.update(result=generation_value(value, args, profile), mcp_protocol_version=protocol)
            except Exception:
                # Preserve the original honest uncertainty if status is also
                # unavailable. The durable request ID remains recoverable.
                pass
    result['duration_seconds'] = round(time.monotonic() - started, 3)
    result['connection_verified'] = args.command == 'discover' or result.get('result', {}).get('state') == 'completed'
    if args.command == 'generate':
        result['completed_prompt_verified'] = result['connection_verified']
    return result


def parser():
    result = argparse.ArgumentParser(description=__doc__)
    result.add_argument('--url', type=endpoint, default='http://127.0.0.1:8110/mcp')
    result.add_argument('--service-token-file', required=True)
    result.add_argument('--output', help='New sanitized evidence file; existing files are never overwritten.')
    result.add_argument('--timeout-seconds', type=timeout_limit, default=660,
                        help='MCP read timeout, 1–660 seconds (default 660; covers a 600-second model deadline).')
    commands = result.add_subparsers(dest='command', required=True)
    commands.add_parser('discover', help='Initialize MCP and list approved model profiles; no generation.')
    generate = commands.add_parser('generate', help='Submit exactly one prompt after profile discovery.')
    generate.add_argument('--profile-id', type=identifier, required=True)
    generate.add_argument('--workspace-id', type=identifier, required=True)
    generate.add_argument('--request-id', type=identifier, required=True)
    generate.add_argument('--prompt', required=True)
    generate.add_argument('--max-output-tokens', type=positive_limit, default=32)
    status = commands.add_parser('status', help='Read an original request; never submits generation.')
    status.add_argument('--workspace-id', type=identifier, required=True)
    status.add_argument('--request-id', type=identifier, required=True)
    return result


def main(argv=None):
    args = parser().parse_args(argv)
    for name in ('mcp', 'httpx', 'httpcore'):
        logging.getLogger(name).setLevel(logging.CRITICAL)
    try:
        token = private_token(args.service_token_file)
        if args.output and (Path(args.output).exists() or Path(args.output).is_symlink() or
                not Path(args.output).parent.is_dir()):
            raise ClientError('EVIDENCE_WRITE_FAILED: choose a new file in an existing private directory.')
        value = asyncio.run(execute(args, token))
        write_evidence(value, args.output, (token, args.url, str(args.service_token_file)))
        return 0 if value['connection_verified'] else 3
    except ClientError as error:
        sys.stderr.write(str(error) + '\n')
        return 2
    except (KeyboardInterrupt, BrokenPipeError):
        return 130
    except Exception:
        sys.stderr.write('MCP_CLIENT_FAILED: use status for the original request before any new generation.\n')
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
