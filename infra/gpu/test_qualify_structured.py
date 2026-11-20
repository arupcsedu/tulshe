"""Protocol/measurement boundaries with explicit mock transport; no GPU calls."""
from contextlib import redirect_stdout
from copy import deepcopy
import io
import json
from unittest.mock import patch

import httpx
import pytest

from infra.gpu import qualify_structured as structured
from services.workers.test_text_adapter import config


def primitive():
    return structured.cases()[0]


def completion(content='{"count":3,"label":"ok"}', cap=2, *, finish="stop"):
    return {"choices": [{"message": {"content": content}, "finish_reason": finish}],
            "usage": {"prompt_tokens": 42, "completion_tokens": cap, "total_tokens": 42 + cap}}


def test_static_cases_stay_inside_declared_request_and_output_ceiling():
    cases = structured.cases()
    assert len(cases) == 8 and sum(case["max_tokens"] for case in cases) == 721
    assert sum(case["kind"] == "positive" for case in cases) == 5
    assert {case["kind"] for case in cases} == {"positive", "malformed", "cancel", "truncation"}
    assert all(len(case["prompt"].encode()) <= 4096 for case in cases)


def test_independent_schema_and_existing_bounded_parser_both_accept_valid_output():
    record = structured.completion_record(completion(), primitive(), 42)
    assert record["outcome"] == "schema_valid"
    assert record["jsonschema_valid"] and record["bounded_parser_valid"]
    assert record["validated_output"] == {"count": 3, "label": "ok"}


def test_schema_integer_semantics_cannot_hide_strict_codec_numeric_difference():
    record = structured.completion_record(completion('{"count":3.0,"label":"ok"}'), primitive(), 42)
    assert record["jsonschema_valid"] is True
    assert record["bounded_parser_valid"] is False and record["outcome"] == "schema_invalid"


@pytest.mark.parametrize("content", ['{"count":3,"count":3,"label":"ok"}', '{"count":NaN,"label":"ok"}', '{"count":true,"label":"ok"}', '{"count":3,"label":"ok","extra":1}'])
def test_duplicate_nonfinite_boolean_and_extra_fields_cannot_count_as_schema_success(content):
    record = structured.completion_record(completion(content), primitive(), 42)
    assert record["schema_valid"] is False and record["outcome"] == "schema_invalid"


def test_unicode_fixture_is_validated_as_exact_codepoints():
    case = next(case for case in structured.cases() if case["id"] == "unicode")
    record = structured.completion_record(completion(json.dumps({"city": "ঢাকা", "symbol": "東京"})), case, 42)
    assert record["validated_output"] == {"city": "ঢাকা", "symbol": "東京"}


def test_length_stop_does_not_become_a_successful_schema_result():
    case = next(case for case in structured.cases() if case["kind"] == "truncation")
    record = structured.completion_record(completion('{', cap=1, finish="length"), case, 42)
    assert record["outcome"] == "token_limit_truncated" and record["schema_valid"] is False


@pytest.mark.parametrize("mutation", ["input", "cap", "boolean", "total"])
def test_usage_mismatch_does_not_turn_valid_json_into_qualified_completion(mutation):
    payload = completion()
    if mutation == "input": payload["usage"].update(prompt_tokens=43, total_tokens=45)
    elif mutation == "cap": payload["usage"].update(completion_tokens=100, total_tokens=142)
    elif mutation == "boolean": payload["usage"]["completion_tokens"] = True
    else: payload["usage"]["total_tokens"] = 99
    with pytest.raises(structured.ProbeError):
        structured.completion_record(payload, primitive(), 42)


@pytest.mark.parametrize("channel,value", [("reasoning_content", "Unexpected thinking"), ("tool_calls", [{"id": "unqualified"}])])
def test_unqualified_channels_are_rejected_without_tool_execution(channel, value):
    payload = completion();payload["choices"][0]["message"][channel] = value
    with pytest.raises(structured.ProbeError, match="UNQUALIFIED_OUTPUT_CHANNEL"):
        structured.completion_record(payload, primitive(), 42)


def test_refusal_is_retained_separately_from_schema_valid_output():
    payload = completion();payload["choices"][0]["message"].update(refusal="Synthetic benign refusal", content=None)
    record = structured.completion_record(payload, primitive(), 42)
    assert record["outcome"] == "refusal" and record["schema_valid"] is False


@pytest.mark.asyncio
async def test_real_protocol_shape_uses_one_explicit_mocked_attempt_and_preserves_format_rejection():
    seen = []
    async def handle(request):
        seen.append(json.loads(request.content))
        return httpx.Response(422, json={"error": {"type": "synthetic_invalid_format"}})
    async with httpx.AsyncClient(base_url="http://runtime.test", transport=httpx.MockTransport(handle)) as client:
        case = next(case for case in structured.cases() if case["kind"] == "malformed")
        record = await structured.probe(client, config(), case, list(range(42)), "synthetic_rejected")
    assert record["outcome"] == "request_rejected" and record["expected_rejection"] is True
    assert record["transport_attempts"] == len(seen) == 1
    assert "name" not in seen[0]["response_format"]["json_schema"]


@pytest.mark.asyncio
async def test_cancel_closes_mock_stream_and_retains_unknown_usage_without_schema_claim():
    import asyncio
    closed = []
    class Waiting(httpx.AsyncByteStream):
        async def __aiter__(self):
            await asyncio.sleep(2)
            yield b"data: [DONE]\n\n"
        async def aclose(self): closed.append(True)
    calls = []
    async def handle(request):
        calls.append(request)
        return httpx.Response(200, stream=Waiting(), headers={"content-type": "text/event-stream"})
    async with httpx.AsyncClient(base_url="http://runtime.test", transport=httpx.MockTransport(handle)) as client:
        case = next(case for case in structured.cases() if case["kind"] == "cancel")
        record = await structured.probe(client, config(), case, list(range(42)), "synthetic_cancel", cancel_after=.005)
    assert len(calls) == 1 and closed
    assert record["outcome"] == "cancelled_after_headers" and record["final_usage_unknown"] is True
    assert record["schema_valid"] is None and record["usage"] is None


@pytest.mark.asyncio
async def test_response_bound_failure_is_preserved_without_hidden_retry():
    calls = []
    async def handle(request):
        calls.append(request)
        return httpx.Response(200, content=b"x" * (structured.MAX_RESPONSE + 1))
    async with httpx.AsyncClient(base_url="http://runtime.test", transport=httpx.MockTransport(handle)) as client:
        record = await structured.probe(client, config(), primitive(), list(range(42)), "synthetic_large")
    assert record["outcome"] == "probe_failed" and record["error_code"] == "RESPONSE_BOUND"
    assert len(calls) == 1 and record["response_bytes"] <= structured.MAX_RESPONSE


@pytest.mark.asyncio
async def test_preflight_output_bound_rejects_before_any_transport():
    calls = []
    async def handle(request): calls.append(request);return httpx.Response(500)
    case = deepcopy(primitive());case["max_tokens"] = 129
    async with httpx.AsyncClient(base_url="http://runtime.test", transport=httpx.MockTransport(handle)) as client:
        with pytest.raises(structured.ProbeError, match="OUTPUT_BOUND"):
            await structured.probe(client, config(), case, list(range(42)), "synthetic_excess")
    assert calls == []


def test_default_plan_reads_no_credential_and_makes_no_network_or_db_request():
    with patch.object(structured.httpx, "AsyncClient", side_effect=AssertionError("no network")), patch.object(structured, "transaction", side_effect=AssertionError("no database")), redirect_stdout(io.StringIO()):
        plan = structured.main([])
    assert plan["execution"] == "plan_only" and plan["output_token_ceiling_total"] == 1442
    assert plan["generation_requests_maximum"] == 16 and plan["public_parser_activation"] is False


def test_existing_unknown_receipt_cannot_start_another_attempt(tmp_path):
    path = tmp_path / "unknown.json";path.write_text('{"state":"incomplete_unknown"}')
    with patch.object(structured.text_load, "_secret", side_effect=AssertionError("must not read key")), pytest.raises(FileExistsError):
        structured.main(["--run", "--output", str(path)])


@pytest.mark.asyncio
async def test_expired_global_deadline_skips_all_cases_without_even_opening_clients():
    with patch.object(structured.httpx, "AsyncClient", side_effect=AssertionError("expired campaign must not open network clients")):
        records = await structured.campaign(config(), {}, "synthetic", "expired", lambda *_: pytest.fail("no submission"), 10, clock=lambda: 11)
    assert len(records) == 8 and all(row["transport_attempts"] == 0 and row["outcome"] == "skipped_global_deadline" for row in records)


@pytest.mark.asyncio
async def test_tokenizer_finishing_at_deadline_cannot_start_late_generation(monkeypatch):
    current = [0.0]; requests = []; before = []
    original_client = httpx.AsyncClient
    async def handle(request):
        requests.append(request.url.path)
        return httpx.Response(200)
    def client(**kwargs):
        kwargs["transport"] = httpx.MockTransport(handle)
        return original_client(**kwargs)
    async def slow_tokenize(*_):
        current[0] = 11
        return list(range(42))
    monkeypatch.setattr(structured.httpx, "AsyncClient", client)
    monkeypatch.setattr(structured, "tokenize", slow_tokenize)
    records = await structured.campaign(config(base_url="http://127.0.0.1:18000"), {}, "synthetic", "late", lambda *_: before.append(True), 10, clock=lambda: current[0])
    assert requests == ["/health"] and before == []
    assert len(records) == 8 and all(row["transport_attempts"] == 0 for row in records)
