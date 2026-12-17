"""Operator-only OpenAI-compatible text models behind the private MCP boundary.

No caller-selected endpoints, native activation, customer-wallet mutation, retry
or fallback. An accepted intent is recorded before its single upstream POST.
"""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import asyncio
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
import time
from typing import Annotated, Literal
from urllib.parse import urlsplit, quote as url_quote

import httpx
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .gateway import ProviderError

ID = Annotated[str, Field(min_length=1, max_length=128, pattern=r'^[A-Za-z0-9_.:-]+$')]
SHA = Annotated[str, Field(pattern=r'^[a-f0-9]{64}$')]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)


def require(condition, code='TEXT_PROFILE_INVALID'):
    if not condition:
        raise ProviderError(code, 'The private text-model operation could not be completed.')


def packed(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False,
                      allow_nan=False).encode('utf-8')


def completion_digest(result):
    """Compact completion authority; request/scope binding lives in the ledger.

    Do not reconstruct this from untrusted saved payloads when migrating older
    rows. Only a newly checked completed transport result earns this digest.
    """
    require(type(result) is dict and all(key in result for key in ('text','model_id','usage','finish_reason')),
            'TEXT_COMPLETION_INVALID')
    body = {key: result[key] for key in ('text','model_id','usage','finish_reason')}
    if 'provider_usage' in result:
        body['provider_usage'] = result['provider_usage']
    return hashlib.sha256(packed(body)).hexdigest()


def private_file(path, maximum=65536):
    path = Path(path)
    require(path.is_absolute(), 'PRIVATE_FILE_REQUIRED')
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        try:
            record = os.fstat(fd)
            require(stat.S_ISREG(record.st_mode) and record.st_uid == os.getuid()
                    and not record.st_mode & 0o077 and 0 < record.st_size <= maximum,
                    'PRIVATE_FILE_REQUIRED')
            data = os.read(fd, maximum + 1)
            require(len(data) <= maximum, 'PRIVATE_FILE_REQUIRED')
            return data
        finally:
            os.close(fd)
    except OSError:
        raise ProviderError('PRIVATE_FILE_REQUIRED', 'A private operator file is unavailable.') from None


def secret(path, minimum=16):
    try:
        value = private_file(path, 8192).decode('ascii').strip()
    except UnicodeError:
        raise ProviderError('CREDENTIALS_MISSING', 'A private model credential is unavailable.') from None
    require(minimum <= len(value) <= 8192 and all(32 < ord(c) < 127 for c in value),
            'CREDENTIALS_MISSING')
    return value


class TextProfile(StrictModel):
    id: ID
    label: Annotated[str, Field(min_length=1, max_length=100)]
    model_id: Annotated[str, Field(min_length=1, max_length=256)]
    base_url: Annotated[str, Field(min_length=1, max_length=2048)]
    api_key_file: str | None = None
    allow_loopback_http: bool = False
    response_model_ids: Annotated[list[Annotated[str, Field(min_length=1, max_length=256)]],
                                  Field(min_length=1, max_length=8)]
    region: Annotated[str, Field(min_length=1, max_length=128)]
    retention_policy: Annotated[str, Field(min_length=1, max_length=1000)]
    max_input_chars: Annotated[int, Field(ge=1, le=32000)] = 8000
    max_output_tokens: Annotated[int, Field(ge=1, le=4096)] = 512
    max_calls: Annotated[int, Field(ge=1, le=1000)] = 10
    max_total_output_tokens: Annotated[int, Field(ge=1, le=4096000)] = 5120
    timeout_seconds: Annotated[int, Field(ge=1, le=600)] = 120
    response_retention_seconds: Annotated[int, Field(ge=60, le=604800)] = 86400
    expires_at: Annotated[str, Field(min_length=1, max_length=64)]
    output_token_parameter: Literal['max_tokens', 'max_completion_tokens'] = 'max_tokens'
    enable_thinking: bool | None = None

    @model_validator(mode='after')
    def checked(self):
        try:
            url = urlsplit(self.base_url)
            loopback = url.hostname == 'localhost'
            try:
                loopback = loopback or ipaddress.ip_address(url.hostname or '').is_loopback
            except ValueError:
                pass
            require(url.hostname and url.username is None and url.password is None
                    and not url.query and not url.fragment and url.port != 0
                    and not any(c.isspace() or ord(c) < 32 for c in self.base_url)
                    and not re.search(r'%[0-9a-fA-F]{2}', url.path)
                    and '..' not in url.path.split('/')
                    and (url.scheme == 'https' or
                         url.scheme == 'http' and loopback and self.allow_loopback_http))
            require(self.api_key_file is not None or loopback and self.allow_loopback_http)
            if self.api_key_file is not None:
                require(Path(self.api_key_file).is_absolute())
            require(self.max_total_output_tokens >= self.max_output_tokens)
            self.expiry()
        except (ValueError, TypeError):
            raise ValueError('Invalid private text profile') from None
        return self

    def expiry(self):
        value = datetime.fromisoformat(self.expires_at.replace('Z', '+00:00'))
        require(value.tzinfo is not None)
        return value.timestamp()

    @property
    def digest(self):
        return hashlib.sha256(packed(self.model_dump())).hexdigest()

    def public(self):
        return {**{key: getattr(self, key) for key in (
            'id', 'label', 'model_id', 'region', 'retention_policy', 'max_input_chars',
            'max_output_tokens', 'expires_at')}, 'profile_sha256': self.digest}


class Profiles(StrictModel):
    schema_version: Literal['1.0.0']
    profiles: Annotated[list[TextProfile], Field(min_length=1, max_length=8)]


def load_profiles(path):
    try:
        data = Profiles.model_validate_json(private_file(path))
        result = {profile.id: profile for profile in data.profiles}
        require(len(result) == len(data.profiles))
        return result
    except (ValueError, TypeError, UnicodeError):
        raise ProviderError('TEXT_PROFILE_INVALID', 'The private text-model profiles are invalid.') from None


class TextConsent(StrictModel):
    accepted: Literal[True]
    profile_sha256: SHA

    @field_validator('accepted', mode='before')
    @classmethod
    def literal_true(cls, value):
        if value is not True:
            raise ValueError('Explicit boolean consent is required')
        return value


class TextInvocation(StrictModel):
    schema_version: Literal['1.0.0']
    request_id: ID
    workspace_id: ID
    profile_id: ID
    profile_sha256: SHA
    prompt: Annotated[str, Field(min_length=1, max_length=32000)]
    max_output_tokens: Annotated[int, Field(ge=1, le=4096)]
    consent: TextConsent

    @field_validator('prompt')
    @classmethod
    def nonblank(cls, value):
        if not value.strip():
            raise ValueError('A nonblank prompt is required')
        return value


class TextModelGateway:
    """One durable local operation per workspace/request ID, including uncertainty.

    The state directory contains private response text until the configured
    expiry. Compact hashes, counters and request tombstones are retained so an
    expired response or a crashed process never authorizes another model POST.
    """
    def __init__(self, profiles, state_directory, *, transport=None, clock=time.time):
        self.profiles = dict(profiles)
        self.transport = transport
        self.clock = clock
        directory = Path(state_directory)
        require(directory.is_absolute() and not directory.is_symlink()
                and directory.resolve() == directory, 'PRIVATE_STATE_REQUIRED')
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        record = directory.stat()
        require(record.st_uid == os.getuid() and not record.st_mode & 0o077,
                'PRIVATE_STATE_REQUIRED')
        self.path = directory / 'text-operations.sqlite'
        fd = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        try:
            record = os.fstat(fd)
            require(stat.S_ISREG(record.st_mode) and record.st_uid == os.getuid()
                    and not record.st_mode & 0o077, 'PRIVATE_STATE_REQUIRED')
        finally:
            os.close(fd)
        with self.connect() as db:
            db.executescript('''
                CREATE TABLE IF NOT EXISTS profiles (
                    digest TEXT PRIMARY KEY, calls INTEGER NOT NULL,
                    output_tokens INTEGER NOT NULL);
                CREATE TABLE IF NOT EXISTS operations (
                    workspace TEXT NOT NULL, request TEXT NOT NULL, body_hash TEXT NOT NULL,
                    profile_digest TEXT NOT NULL, profile_id TEXT NOT NULL,
                    state TEXT NOT NULL, reserved_tokens INTEGER NOT NULL,
                    response TEXT, expires REAL NOT NULL,
                    PRIMARY KEY(workspace,request));
            ''')
            # Serialized additive migration: legacy rows and their existing
            # private status/replay behavior are preserved. A legacy completion
            # without a seal cannot authorize new public publication.
            db.execute('BEGIN IMMEDIATE')
            columns = {row['name'] for row in db.execute('PRAGMA table_info(operations)')}
            if 'completion_sha256' not in columns:
                db.execute('ALTER TABLE operations ADD COLUMN completion_sha256 TEXT')

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        # DELETE journaling and secure_delete avoid retained response payloads
        # in WAL history. The journal and database inherit private file modes.
        db.execute('PRAGMA secure_delete=ON')
        try:
            with db:
                yield db
        finally:
            db.close()

    def sweep(self):
        with self.connect() as db:
            self.purge(db)

    def purge(self, db):
        db.execute('UPDATE operations SET response=NULL WHERE expires<=? AND response IS NOT NULL',
                   (self.clock(),))

    def capabilities(self):
        return {'schema_version': '1.0.0', 'models': [profile.public()
                for profile in self.profiles.values() if profile.expiry() > self.clock()]}

    def row_result(self, row):
        if row['response']:
            return json.loads(row['response'])
        state = 'unknown' if row['state'] == 'dispatching' else row['state']
        return {'schema_version': '1.0.0', 'request_id': row['request'],
                'workspace_id': row['workspace'], 'profile_id': row['profile_id'],
                'state': state, 'error_code': 'RESPONSE_EXPIRED' if state == 'completed'
                else 'ACCEPTANCE_UNKNOWN', 'text': None, 'usage': None}

    def status(self, request_id, workspace_id):
        with self.connect() as db:
            self.purge(db)
            row = db.execute('SELECT * FROM operations WHERE workspace=? AND request=?',
                             (workspace_id, request_id)).fetchone()
            require(row is not None, 'NOT_FOUND')
            return self.row_result(row)

    def completion_receipt(self, request_id, workspace_id):
        """Read compact authority without purging or returning response text."""
        uri = 'file:' + url_quote(str(self.path), safe='/') + '?mode=ro'
        db = sqlite3.connect(uri, uri=True, timeout=10)
        db.row_factory = sqlite3.Row
        try:
            row = db.execute('SELECT state,body_hash,profile_digest,completion_sha256 FROM operations '
                             'WHERE workspace=? AND request=?', (workspace_id, request_id)).fetchone()
            require(row is not None, 'NOT_FOUND')
            return dict(row)
        finally:
            db.close()

    def generate(self, envelope):
        invocation = TextInvocation.model_validate(envelope)
        profile = self.profiles.get(invocation.profile_id)
        require(profile is not None, 'UNKNOWN_TEXT_PROFILE')
        require(invocation.profile_sha256 == profile.digest
                and invocation.consent.profile_sha256 == profile.digest, 'TEXT_PROFILE_CHANGED')
        require(len(invocation.prompt) <= profile.max_input_chars
                and invocation.max_output_tokens <= profile.max_output_tokens, 'TEXT_LIMIT_EXCEEDED')
        # Do not persist prompts. A scoped immutable body hash rejects changed
        # duplicate IDs, while an exact replay can recover already accepted work.
        body_hash = hashlib.sha256(packed(invocation.model_dump())).hexdigest()
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            self.purge(db)
            row = db.execute('SELECT * FROM operations WHERE workspace=? AND request=?',
                             (invocation.workspace_id, invocation.request_id)).fetchone()
            if row:
                require(row['body_hash'] == body_hash, 'IDEMPOTENCY_CONFLICT')
                return self.row_result(row)
            require(profile.expiry() > self.clock() + profile.timeout_seconds, 'TEXT_PROFILE_EXPIRED')
            # Read credentials before reserving; an absent key makes no intent
            # or network call. Secrets are never part of requests or discovery.
            key = secret(profile.api_key_file) if profile.api_key_file else None
            db.execute('INSERT OR IGNORE INTO profiles VALUES (?,0,0)', (profile.digest,))
            budget = db.execute('SELECT * FROM profiles WHERE digest=?', (profile.digest,)).fetchone()
            require(budget['calls'] < profile.max_calls
                    and budget['output_tokens'] + invocation.max_output_tokens
                    <= profile.max_total_output_tokens, 'TEXT_BUDGET_EXHAUSTED')
            db.execute('UPDATE profiles SET calls=calls+1,output_tokens=output_tokens+? WHERE digest=?',
                       (invocation.max_output_tokens, profile.digest))
            db.execute('INSERT INTO operations(workspace,request,body_hash,profile_digest,profile_id,state,reserved_tokens,response,expires) VALUES (?,?,?,?,?,?,?,?,?)', (
                invocation.workspace_id, invocation.request_id, body_hash, profile.digest,
                profile.id, 'dispatching', invocation.max_output_tokens, None,
                self.clock() + profile.response_retention_seconds))
        result = self.perform(profile, invocation, key)
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            if result['state'] == 'completed':
                db.execute('UPDATE profiles SET output_tokens=output_tokens-? WHERE digest=?', (
                    invocation.max_output_tokens - result['usage']['completion_tokens'], profile.digest))
            completed = completion_digest(result) if result['state'] == 'completed' else None
            db.execute('UPDATE operations SET state=?,response=?,completion_sha256=? WHERE workspace=? AND request=?',
                       (result['state'], packed(result).decode(), completed, invocation.workspace_id, invocation.request_id))
            self.purge(db)
        return result

    def perform(self, profile, invocation, key):
        return asyncio.run(self._perform(profile, invocation, key))

    async def _perform(self, profile, invocation, key):
        result = {'schema_version': '1.0.0', 'request_id': invocation.request_id,
                  'workspace_id': invocation.workspace_id, 'profile_id': profile.id,
                  'model_id': profile.model_id, 'state': 'unknown', 'text': None, 'usage': None}
        headers = {'Content-Type': 'application/json', 'Accept': 'application/json'}
        if key:
            headers['Authorization'] = 'Bearer ' + key
        body = {'model': profile.model_id, 'messages': [{'role': 'user', 'content': invocation.prompt}],
                'stream': False, profile.output_token_parameter: invocation.max_output_tokens}
        if profile.enable_thinking is not None:
            body['chat_template_kwargs'] = {'enable_thinking': profile.enable_thinking}
        try:
            # Exactly one POST. Redirects, environment proxies and retries are
            # disabled; even a malformed/timeout response retains the intent.
            async with asyncio.timeout(profile.timeout_seconds), httpx.AsyncClient(
                    transport=self.transport, timeout=profile.timeout_seconds,
                    trust_env=False, follow_redirects=False) as client:
                async with client.stream('POST', profile.base_url.rstrip('/') + '/chat/completions',
                                   headers=headers, json=body) as response:
                    require(response.status_code == 200, 'UPSTREAM_REJECTED')
                    payload = bytearray()
                    async for chunk in response.aiter_bytes():
                        payload.extend(chunk)
                        require(len(payload) <= 1048576, 'UPSTREAM_RESPONSE_LIMIT')
            data = json.loads(payload)
            require(isinstance(data, dict) and data.get('model') in profile.response_model_ids,
                    'UPSTREAM_MODEL_MISMATCH')
            choices = data.get('choices')
            require(isinstance(choices, list) and len(choices) == 1
                    and isinstance(choices[0], dict), 'UPSTREAM_RESPONSE_INVALID')
            choice = choices[0]
            message = choice.get('message')
            require(choice.get('finish_reason') in ('stop', 'length') and isinstance(message, dict)
                    and message.get('role') == 'assistant' and not message.get('tool_calls')
                    and not message.get('function_call'), 'UPSTREAM_RESPONSE_INVALID')
            text = message.get('content')
            require(isinstance(text, str) and text.strip() and len(text) <= 262144,
                    'UPSTREAM_RESPONSE_INVALID')
            usage = data.get('usage')
            require(isinstance(usage, dict) and all(type(usage.get(k)) is int and usage[k] >= 0
                    for k in ('prompt_tokens', 'completion_tokens', 'total_tokens'))
                    and 0 < usage['completion_tokens'] <= invocation.max_output_tokens
                    and usage['prompt_tokens'] + usage['completion_tokens'] == usage['total_tokens'],
                    'UPSTREAM_USAGE_INVALID')
            return {**result, 'model_id': data['model'], 'state': 'completed', 'text': text,
                    'finish_reason': choice['finish_reason'], 'usage': {key: usage[key]
                    for key in ('prompt_tokens', 'completion_tokens', 'total_tokens')}}
        except ProviderError as error:
            return {**result, 'error_code': error.code}
        except (httpx.HTTPError, TimeoutError, ValueError, TypeError, KeyError, UnicodeError):
            return {**result, 'error_code': 'UPSTREAM_ACCEPTANCE_UNKNOWN'}
