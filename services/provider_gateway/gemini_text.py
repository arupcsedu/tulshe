"""Bounded native Gemini text transport for the durable text-model gateway.

The caller records its one-dispatch intent before calling ``perform``. This
module sends one generateContent POST and never retries or falls back. Responses
are reduced to visible text and checked token counters; thought text, thought
signatures, tool calls and unrequested media never reach the public response.

Protocol references (reviewed 2026-12-17):
https://ai.google.dev/api/generate-content#UsageMetadata
https://ai.google.dev/gemini-api/docs/thinking
"""
from __future__ import annotations

import asyncio
import json
import re

import httpx

from .gateway import ProviderError
from .text_models import TextInvocation, TextProfile, require

ORIGIN = 'https://generativelanguage.googleapis.com/v1beta'
MODEL = re.compile(r'[A-Za-z0-9][A-Za-z0-9._-]{0,127}')
MAX_RESPONSE_BYTES = 1048576
MAX_TEXT_CHARACTERS = 262144
MAX_COUNTER = 2147483647


def _pairs(rows):
    result = {}
    for key, value in rows:
        require(key not in result, 'UPSTREAM_RESPONSE_INVALID')
        result[key] = value
    return result


def _counter(usage, name, *, default=None):
    value = usage.get(name, default)
    require(type(value) is int and 0 <= value <= MAX_COUNTER, 'UPSTREAM_USAGE_INVALID')
    return value


def _usage(data, maximum):
    usage = data.get('usageMetadata')
    require(type(usage) is dict, 'UPSTREAM_USAGE_INVALID')
    prompt = _counter(usage, 'promptTokenCount')
    visible = _counter(usage, 'candidatesTokenCount')
    thoughts = _counter(usage, 'thoughtsTokenCount', default=0)
    cached = _counter(usage, 'cachedContentTokenCount', default=0)
    tools = _counter(usage, 'toolUsePromptTokenCount', default=0)
    total = _counter(usage, 'totalTokenCount')
    # Cached prompt tokens are already included in promptTokenCount. Gemini
    # reports generated thoughts separately from visible candidate tokens;
    # both count toward our output reservation and the provider's total.
    output = visible + thoughts
    require(visible > 0 and 0 < output <= maximum and cached <= prompt and tools == 0
            and prompt + output == total, 'UPSTREAM_USAGE_INVALID')
    canonical = {'prompt_tokens': prompt, 'completion_tokens': output, 'total_tokens': total}
    measured = {'provider': 'google', 'prompt_tokens': prompt, 'visible_output_tokens': visible,
                'thinking_tokens': thoughts, 'cached_input_tokens': cached,
                'tool_use_prompt_tokens': tools, 'total_tokens': total}
    return canonical, measured


def _visible_text(data):
    feedback = data.get('promptFeedback', {})
    require(type(feedback) is dict and feedback.get('blockReason') in (None, 'BLOCK_REASON_UNSPECIFIED'),
            'UPSTREAM_RESPONSE_INVALID')
    candidates = data.get('candidates')
    require(type(candidates) is list and len(candidates) == 1 and type(candidates[0]) is dict,
            'UPSTREAM_RESPONSE_INVALID')
    candidate = candidates[0]
    finish = candidate.get('finishReason')
    require(finish in {'STOP', 'MAX_TOKENS'}, 'UPSTREAM_RESPONSE_INVALID')
    require('index' not in candidate or type(candidate['index']) is int and candidate['index'] == 0,
            'UPSTREAM_RESPONSE_INVALID')
    ratings = candidate.get('safetyRatings', [])
    require(type(ratings) is list and all(type(row) is dict
            and ('blocked' not in row or row['blocked'] is False) for row in ratings), 'UPSTREAM_RESPONSE_INVALID')
    # Grounding/tools were never requested by this route. A text-looking tool
    # result must not silently become a plain assistant response.
    require(not candidate.get('groundingMetadata'), 'UPSTREAM_RESPONSE_INVALID')
    content = candidate.get('content')
    require(type(content) is dict and content.get('role') in (None, '', 'model')
            and type(content.get('parts')) is list and 0 < len(content['parts']) <= 128,
            'UPSTREAM_RESPONSE_INVALID')
    text = []
    length = 0
    for part in content['parts']:
        require(type(part) is dict and set(part) <= {'text', 'thought', 'thoughtSignature'}
                and type(part.get('text')) is str and type(part.get('thought', False)) is bool,
                'UPSTREAM_RESPONSE_INVALID')
        if part.get('thought') is True:
            continue
        value = part['text']
        require('\x00' not in value, 'UPSTREAM_RESPONSE_INVALID')
        value.encode('utf-8', errors='strict')
        length += len(value)
        require(length <= MAX_TEXT_CHARACTERS, 'UPSTREAM_RESPONSE_LIMIT')
        text.append(value)
    result = ''.join(text)
    require(bool(result.strip()), 'UPSTREAM_RESPONSE_INVALID')
    return result, 'stop' if finish == 'STOP' else 'length'


async def perform(profile: TextProfile, invocation: TextInvocation, key, *, transport=None):
    """Return the gateway's result shape; uncertainty never authorizes a retry."""
    result = {'schema_version': '1.0.0', 'request_id': invocation.request_id,
              'workspace_id': invocation.workspace_id, 'profile_id': profile.id,
              'model_id': profile.model_id, 'state': 'unknown', 'text': None, 'usage': None}
    try:
        require(profile.base_url.rstrip('/') == ORIGIN and MODEL.fullmatch(profile.model_id) is not None,
                'TEXT_PROFILE_INVALID')
        require(type(key) is str and 16 <= len(key) <= 8192 and all(32 < ord(value) < 127 for value in key),
                'CREDENTIALS_MISSING')
        require(profile.enable_thinking is None, 'TEXT_PROFILE_INVALID')
        require(len(invocation.prompt) <= profile.max_input_chars
                and invocation.max_output_tokens <= profile.max_output_tokens, 'TEXT_LIMIT_EXCEEDED')
        headers = {'Content-Type': 'application/json', 'Accept': 'application/json', 'x-goog-api-key': key}
        body = {'contents': [{'role': 'user', 'parts': [{'text': invocation.prompt}]}],
                'generationConfig': {'candidateCount': 1, 'maxOutputTokens': invocation.max_output_tokens,
                                     'responseMimeType': 'text/plain'}}
        endpoint = ORIGIN + '/models/' + profile.model_id + ':generateContent'
        async with asyncio.timeout(profile.timeout_seconds), httpx.AsyncClient(
                transport=transport, timeout=profile.timeout_seconds, trust_env=False,
                follow_redirects=False) as client:
            async with client.stream('POST', endpoint, headers=headers, json=body) as response:
                require(response.status_code == 200, 'UPSTREAM_REJECTED')
                payload = bytearray()
                async for chunk in response.aiter_bytes():
                    require(len(payload) + len(chunk) <= MAX_RESPONSE_BYTES, 'UPSTREAM_RESPONSE_LIMIT')
                    payload.extend(chunk)
        data = json.loads(payload, object_pairs_hook=_pairs,
                          parse_constant=lambda _value: (_ for _ in ()).throw(ValueError('nonfinite_json')))
        require(type(data) is dict and data.get('modelVersion') in profile.response_model_ids,
                'UPSTREAM_MODEL_MISMATCH')
        text, finish = _visible_text(data)
        usage, measured = _usage(data, invocation.max_output_tokens)
        return {**result, 'model_id': data['modelVersion'], 'state': 'completed', 'text': text,
                'finish_reason': finish, 'usage': usage, 'provider_usage': measured}
    except ProviderError as error:
        return {**result, 'error_code': error.code}
    except (httpx.HTTPError, TimeoutError, ValueError, TypeError, KeyError, UnicodeError):
        return {**result, 'error_code': 'UPSTREAM_ACCEPTANCE_UNKNOWN'}
