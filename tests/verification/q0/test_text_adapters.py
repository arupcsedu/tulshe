"""D0 normalized adapters over independently authored private HTTP fixtures."""

import asyncio
from copy import deepcopy
import json

import httpx
import pytest

from services.workers.text_adapter import RuntimeConfig, TextAdapter, TextAdapterError


def config(engine="vllm", **extra):
    values = {"engine": engine, "base_url": "http://runtime.test", "model_id": "qa-model", "release_id": "qa-release", "checkpoint_digest": "1" * 64, "tokenizer_digest": "2" * 64, "template_digest": "3" * 64, "image_digest": "sha256:" + "4" * 64, "upstream_revision": "5" * 40}
    return RuntimeConfig(**{**values, **extra})


def envelope():
    return {"schema_version": "1.0.0", "request_id": "qa-request", "attempt_id": "qa-attempt", "job_id": "qa-job", "workspace_id": "qa-workspace", "model_id": "qa-model", "release_id": "qa-release", "checkpoint_digest": "1" * 64, "input": {"prompt": "A Unicode astronomy answer ☀️"}, "limits": {"input_tokens": 12, "output_tokens": 8}, "deadline": "2030-01-01T00:00:00Z", "lease_id": "qa-lease", "tenant_cache_namespace": "qa-workspace"}


def stream_body(*chunks):
    if not chunks:
        chunks = ({"model": "qa-model", "choices": [{"delta": {"content": "নমস্কার ☀️"}, "finish_reason": None}]}, {"choices": [{"delta": {}, "finish_reason": "stop"}]}, {"choices": [], "usage": {"prompt_tokens": 4, "completion_tokens": 3, "total_tokens": 7}})
    return "".join("data: " + json.dumps(chunk, ensure_ascii=False) + "\n\n" for chunk in chunks) + "data: [DONE]\n\n"


@pytest.mark.asyncio
@pytest.mark.parametrize("engine", ["vllm", "sglang"])
async def test_both_engines_preserve_stream_usage_release_and_private_transport(engine):
    calls = []
    def handler(request):
        calls.append(request)
        return httpx.Response(200, text=stream_body(), headers={"Content-Type": "text/event-stream"})
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="http://runtime.test") as http:
        adapter = TextAdapter(config(engine), lambda messages: [10, 11, 12, 13], service_token="synthetic-internal-token", http_client=http)
        result = [e async for e in adapter.stream(envelope())]
    assert [e["type"] for e in result] == ["token", "usage", "terminal"]
    assert result[0]["data"]["text"] == "নমস্কার ☀️"
    assert result[1]["data"]["input_tokens"] == 4 and result[1]["data"]["output_tokens"] == 3
    assert all(e["engine"] == engine and e["release_id"] == "qa-release" for e in result)
    assert len(calls) == 1 and calls[0].headers["Authorization"] == "Bearer synthetic-internal-token"
    body = json.loads(calls[0].content)
    assert body["max_tokens"] == 8 and body["stream_options"]["include_usage"] is True
    assert not {"workspace_id", "lease_id", "reservation_id"} & body.keys()


@pytest.mark.asyncio
async def test_actual_chat_template_token_overhead_is_rejected_before_transport():
    calls = []
    def handler(request):
        calls.append(request)
        return httpx.Response(200, text=stream_body(), headers={"Content-Type": "text/event-stream"})
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="http://runtime.test") as http:
        adapter = TextAdapter(config(), lambda messages: list(range(13)), service_token="private", http_client=http)
        with pytest.raises(TextAdapterError) as error:
            [e async for e in adapter.stream(envelope())]
        assert error.value.code == "TOKEN_LIMIT"
    assert not calls


@pytest.mark.asyncio
@pytest.mark.parametrize("chunk", [{"choices": [None]}, {"choices": [], "usage": {"prompt_tokens": 4, "completion_tokens": 3, "total_tokens": 7, "prompt_tokens_details": None}}])
async def test_malformed_runtime_fields_produce_typed_failure_and_release_slot(chunk):
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda request: httpx.Response(200, text=stream_body(chunk), headers={"Content-Type": "text/event-stream"})), base_url="http://runtime.test") as http:
        adapter = TextAdapter(config(), lambda messages: [1, 2, 3, 4], service_token="private", http_client=http)
        with pytest.raises(TextAdapterError):
            [e async for e in adapter.stream(envelope())]
        assert adapter.active_requests == 0


@pytest.mark.asyncio
async def test_cancel_during_prefill_does_not_wait_for_response_headers():
    started, release_headers, cancel = asyncio.Event(), asyncio.Event(), asyncio.Event()
    async def handler(request):
        started.set()
        await release_headers.wait()
        return httpx.Response(200, text=stream_body(), headers={"Content-Type": "text/event-stream"})
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="http://runtime.test") as http:
        adapter = TextAdapter(config(), lambda messages: [1, 2, 3, 4], service_token="private", http_client=http)
        async def collect():
            return [e async for e in adapter.stream(envelope(), cancel_event=cancel)]
        pending = asyncio.create_task(collect())
        await asyncio.wait_for(started.wait(), 1)
        cancel.set()
        try:
            result = await asyncio.wait_for(asyncio.shield(pending), 0.3)
        except asyncio.TimeoutError:
            release_headers.set()
            await pending
            pytest.fail("Cancellation waited for prefill response headers rather than closing the transport promptly")
        assert not [event for event in result if event["type"] == "token"]
        assert adapter.active_requests == 0
