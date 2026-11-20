"""Explicit, bounded JSON-schema protocol probes of existing private engines.

No public parser activation, engine flag change, model restart or provider call.
Only the static synthetic cases below can be sent. A failed/unknown attempt is
recorded and never retried. Tiny grammar compatibility is not release quality.
"""
from __future__ import annotations

import argparse
import asyncio
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import time

import httpx
from jsonschema import Draft202012Validator, ValidationError

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from infra.gpu import text_load
from infra.gpu.attribution import process_identity
from infra.gpu.resident_hardening import maintenance, host_lock, idle
from services.api.db import transaction, audit
from services.workers.gpu_device import fenced
from services.workers.text_adapter import RuntimeConfig
from services.workers.text_registry import private_origin
from services.workers.text_parsing import check_schema, validate as validate_bounded_schema

MAX_RESPONSE = 262144
OUTPUT_CAP_PER_ENGINE = 721
PROFILES = {
    "vllm": ("text-runtime", "tulshe-text-gpu0", 0),
    "sglang": ("research-runtime", "tulshe-research-gpu2", 2),
}


class ProbeError(ValueError):
    pass


def require(value, code):
    if not value:
        raise ProbeError(code)


def packed(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()


def sha(value):
    return hashlib.sha256(value).hexdigest()


def strict_json(raw):
    def pairs(values):
        result = {}
        for key, value in values:
            require(key not in result, "DUPLICATE_JSON_KEY")
            result[key] = value
        return result
    return json.loads(raw, object_pairs_hook=pairs,
                      parse_constant=lambda _: (_ for _ in ()).throw(ProbeError("NONFINITE_JSON")))


def object_schema(properties):
    return {"type": "object", "properties": properties, "required": list(properties), "additionalProperties": False}


def cases():
    specifications = [
        ("primitive", "Return count3 and labelok.", object_schema({"count": {"type": "integer", "enum": [3]}, "label": {"type": "string", "enum": ["ok"]}}), 96, "positive"),
        ("unicode", "Use the exact Unicode values from the schema.", object_schema({"city": {"type": "string", "enum": ["ঢাকা"]}, "symbol": {"type": "string", "enum": ["東京"]}}), 128, "positive"),
        ("array", "Return three small allowed values.", object_schema({"values": {"type": "array", "items": {"type": "integer", "enum": [1, 2, 3]}, "minItems": 3, "maxItems": 3}}), 128, "positive"),
        ("boolean-null", "Return validtrue and notenull.", object_schema({"valid": {"type": "boolean", "enum": [True]}, "note": {"type": "null"}}), 128, "positive"),
        ("insufficient", "No evidence was supplied; use insufficient_information and a null answer.", object_schema({"status": {"type": "string", "enum": ["insufficient_information"]}, "answer": {"type": "null"}}), 96, "positive"),
        ("malformed-envelope", "Return an allowed status.", object_schema({"status": {"type": "string", "enum": ["ok"]}}), 16, "malformed"),
        ("cancel", "Return twenty small allowed values.", object_schema({"values": {"type": "array", "items": {"type": "integer", "enum": [0, 1]}, "minItems": 20, "maxItems": 20}}), 128, "cancel"),
        ("token-limit", "Return the full required message.", object_schema({"message": {"type": "string", "enum": ["one two three four five six seven eight nine ten"]}}), 1, "truncation"),
    ]
    result = []
    for ident, instruction, schema, cap, kind in specifications:
        def bound_strings(value):
            if value.get("type") == "string":
                value["maxLength"] = 80
            for child in value.get("properties", {}).values():
                bound_strings(child)
            if "items" in value:
                bound_strings(value["items"])
        bound_strings(schema)
        check_schema(schema)
        Draft202012Validator.check_schema(schema)
        prompt = "Return JSON only. " + instruction + " JSON Schema: " + packed(schema).decode()
        require(len(prompt.encode()) <= 4096 and len(packed(schema)) <= 4096, "FIXTURE_BOUND")
        result.append({"id": ident, "prompt": prompt, "schema": schema, "max_tokens": cap, "kind": kind})
    require(len(result) == 8 and sum(row["max_tokens"] for row in result) == OUTPUT_CAP_PER_ENGINE, "FIXTURE_BOUND")
    return result


def completion_record(payload, case, input_tokens):
    require(isinstance(payload, dict) and isinstance(payload.get("choices"), list) and len(payload["choices"]) == 1, "COMPLETION_FORMAT")
    choice = payload["choices"][0]
    require(isinstance(choice, dict) and isinstance(choice.get("message"), dict), "COMPLETION_FORMAT")
    message = choice["message"]
    require(not message.get("tool_calls") and not message.get("reasoning_content"), "UNQUALIFIED_OUTPUT_CHANNEL")
    usage = payload.get("usage")
    require(isinstance(usage, dict) and all(type(usage.get(key)) is int and usage[key] >= 0 for key in ["prompt_tokens", "completion_tokens", "total_tokens"]), "USAGE_FORMAT")
    require(usage["total_tokens"] == usage["prompt_tokens"] + usage["completion_tokens"], "USAGE_FORMAT")
    require(usage["prompt_tokens"] == input_tokens and usage["completion_tokens"] <= case["max_tokens"], "USAGE_ENVELOPE")
    if message.get("refusal"):
        return {"outcome": "refusal", "schema_valid": False, "usage": usage, "finish_reason": choice.get("finish_reason")}
    content = message.get("content")
    require(isinstance(content, str) and len(content.encode()) <= 65536, "OUTPUT_FORMAT")
    valid, jsonschema_valid, decoded = False, False, None
    try:
        decoded = strict_json(content)
        Draft202012Validator(case["schema"]).validate(decoded)
        jsonschema_valid = True
        validate_bounded_schema(decoded, case["schema"])
        valid = True
    except (ValueError, ValidationError):
        pass
    finish = choice.get("finish_reason")
    outcome = "schema_valid" if valid and finish == "stop" else "token_limit_truncated" if finish == "length" else "schema_invalid"
    result = {"outcome": outcome, "schema_valid": valid, "jsonschema_valid": jsonschema_valid,
              "bounded_parser_valid": valid, "usage": usage, "finish_reason": finish,
              "output_sha256": sha(content.encode()), "output_bytes": len(content.encode())}
    if valid:
        result["validated_output"] = decoded
    return result


async def bounded_read(response):
    data = bytearray()
    async for block in response.aiter_bytes():
        data.extend(block)
        require(len(data) <= MAX_RESPONSE, "RESPONSE_BOUND")
    return bytes(data)


async def tokenize(client, cfg, messages):
    body = {"model": cfg.model_id, "messages": messages, "add_generation_prompt": True,
            "add_special_tokens": False, "chat_template_kwargs": cfg.chat_template_kwargs}
    async with client.stream("POST", "/tokenize", json=body) as response:
        raw = await bounded_read(response)
        require(response.status_code == 200, "TOKENIZER_UNAVAILABLE")
    value = strict_json(raw)
    require(type(value.get("count")) is int and isinstance(value.get("tokens"), list)
            and value["count"] == len(value["tokens"])
            and all(type(token) is int and token >= 0 for token in value["tokens"]), "TOKENIZER_FORMAT")
    return value["tokens"]


async def probe(client, cfg, case, tokens, request_id, *, timeout=45, cancel_after=.02, capture_response=None):
    require(type(case["max_tokens"]) is int and 1 <= case["max_tokens"] <= min(128, cfg.max_output_tokens), "OUTPUT_BOUND")
    require(isinstance(case["prompt"], str) and len(case["prompt"].encode()) <= 4096, "FIXTURE_BOUND")
    check_schema(case["schema"])
    require(0 < len(tokens) <= cfg.max_input_tokens and len(tokens) + case["max_tokens"] + cfg.reserved_context_tokens <= cfg.context_window, "CONTEXT_BOUND")
    body = {"model": cfg.model_id, "messages": [{"role": "user", "content": case["prompt"]}],
            "temperature": 0, "top_p": 1, "max_tokens": case["max_tokens"], "stream": False,
            "chat_template_kwargs": cfg.chat_template_kwargs,
            "response_format": {"type": "json_schema", "json_schema": {"name": case["id"], "schema": case["schema"], "strict": True}}}
    if case["kind"] == "malformed":
        del body["response_format"]["json_schema"]["name"]
    if case["kind"] == "cancel":
        body.update(stream=True, stream_options={"include_usage": True})
    record = {"case": case["id"], "kind": case["kind"], "request_id": request_id, "transport_attempts": 0,
              "schema_sha256": sha(packed(case["schema"])), "prompt_sha256": sha(case["prompt"].encode()),
              "input_tokens_preflight": len(tokens), "output_token_ceiling": case["max_tokens"],
              "schema_valid": False, "usage": None, "http_status": None}
    started = time.monotonic()
    chunks = bytearray()
    async def send():
        record["transport_attempts"] += 1
        require(record["transport_attempts"] == 1, "HIDDEN_RETRY")
        async with client.stream("POST", "/v1/chat/completions", json=body, headers={"X-Request-ID": request_id}) as response:
            record["http_status"] = response.status_code
            async for block in response.aiter_bytes():
                require(len(chunks) + len(block) <= MAX_RESPONSE, "RESPONSE_BOUND")
                chunks.extend(block)
    task = asyncio.create_task(send())
    try:
        if case["kind"] == "cancel":
            try:
                await asyncio.wait_for(asyncio.shield(task), min(cancel_after, timeout))
                record.update(outcome="completed_before_cancel", schema_valid=None)
            except asyncio.TimeoutError:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
                record.update(outcome="cancelled_after_headers" if record["http_status"] == 200 else "cancelled_acceptance_unknown",
                              cancel_requested=True, final_usage_unknown=True, schema_valid=None)
        else:
            await asyncio.wait_for(task, timeout)
            status = record["http_status"]
            if status != 200:
                record.update(outcome="request_rejected" if status in {400, 422} else "http_failure",
                              expected_rejection=case["kind"] == "malformed" and status in {400, 422})
            else:
                record.update(completion_record(strict_json(chunks), case, len(tokens)))
                if case["kind"] == "malformed":
                    record["outcome"] = "accepted_malformed_envelope"
    except asyncio.TimeoutError:
        record.update(outcome="unknown_transport_timeout", final_usage_unknown=True)
    except Exception as error:
        record.update(outcome="probe_failed", error_code=error.args[0] if isinstance(error, ProbeError) else type(error).__name__, final_usage_unknown=True)
    finally:
        if not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        record["wall_seconds"] = time.monotonic() - started
        record["response_sha256"] = sha(chunks)
        record["response_bytes"] = len(chunks)
        if capture_response:
            try:
                record["private_response"] = capture_response(request_id, bytes(chunks))
            except Exception as error:
                record["response_capture_error"] = type(error).__name__
    return record


@contextmanager
def model_window(cfg, plan, run_id):
    """Audited host-operator maintenance; never overwrite another operator."""
    previous, owned_at, operator = None, None, None
    with maintenance(plan):
        try:
            with transaction() as conn:
                previous = conn.execute("SELECT * FROM operations_controls WHERE scope='model' AND resource_id=%s FOR UPDATE", (cfg.model_id,)).fetchone()
                require(not previous or not previous["paused"], "MODEL_ALREADY_PAUSED")
                operator = conn.execute("SELECT id FROM users WHERE is_staff=true AND deleted_at IS NULL ORDER BY id LIMIT 1").fetchone()["id"]
                owned_at = conn.execute("""INSERT INTO operations_controls(scope,resource_id,paused,unsafe,reason_code,operator_id,expires_at)
                    VALUES('model',%s,true,false,'maintenance',%s,clock_timestamp()+interval '20 minutes')
                    ON CONFLICT(scope,resource_id) DO UPDATE SET paused=true,unsafe=false,reason_code='maintenance',operator_id=excluded.operator_id,
                    expires_at=excluded.expires_at,updated_at=clock_timestamp() RETURNING updated_at""", (cfg.model_id, operator)).fetchone()["updated_at"]
                audit(conn, None, operator, "verification.structured_pause", cfg.model_id, {"run_id": run_id})
            deadline = time.monotonic() + 30
            while True:
                if idle(plan):
                    break
                require(time.monotonic() < deadline, "MODEL_DRAIN_TIMEOUT")
                time.sleep(.2)
            require(not fenced(host_lock(plan)), "GPU_DEVICE_FENCED")
            yield
        finally:
            if owned_at is not None:
                with transaction() as conn:
                    row = conn.execute("SELECT * FROM operations_controls WHERE scope='model' AND resource_id=%s FOR UPDATE", (cfg.model_id,)).fetchone()
                    require(row and row["updated_at"] == owned_at and row["operator_id"] == operator, "CONTROL_OWNERSHIP_CHANGED")
                    if previous is None:
                        conn.execute("DELETE FROM operations_controls WHERE scope='model' AND resource_id=%s", (cfg.model_id,))
                    else:
                        conn.execute("""UPDATE operations_controls SET paused=%s,unsafe=%s,reason_code=%s,operator_id=%s,expires_at=%s,updated_at=%s
                            WHERE scope='model' AND resource_id=%s""", tuple(previous[key] for key in ["paused", "unsafe", "reason_code", "operator_id", "expires_at", "updated_at"]) + (cfg.model_id,))
                    audit(conn, None, operator, "verification.structured_restore", cfg.model_id, {"run_id": run_id})


async def campaign(cfg, raw, key, run_id, before_case, deadline, *, after_case=None, capture_response=None, clock=None):
    clock = clock or time.monotonic
    records = []
    if clock() >= deadline:
        for case in cases():
            record = {"case": case["id"], "kind": case["kind"], "outcome": "skipped_global_deadline", "transport_attempts": 0}
            records.append(record)
            if after_case:after_case(record)
        return records
    tokenizer_origin = private_origin(raw.get("tokenizer_base_url") or cfg.base_url)
    kwargs = {"headers": {"Authorization": "Bearer " + key}, "trust_env": False, "follow_redirects": False, "timeout": 45}
    async with httpx.AsyncClient(base_url=private_origin(cfg.base_url), transport=httpx.AsyncHTTPTransport(retries=0), **kwargs) as client, httpx.AsyncClient(base_url=tokenizer_origin, transport=httpx.AsyncHTTPTransport(retries=0), **kwargs) as tokenizer:
        require((await asyncio.wait_for(client.get("/health"), min(5, max(.001, deadline - clock())))).status_code == 200, "ENGINE_NOT_READY")
        for case in cases():
            remaining = deadline - clock()
            if remaining <= .1:
                record = {"case": case["id"], "kind": case["kind"], "outcome": "skipped_global_deadline", "transport_attempts": 0}
                records.append(record)
                if after_case:after_case(record)
                continue
            tokens = await asyncio.wait_for(tokenize(tokenizer, cfg, [{"role": "user", "content": case["prompt"]}]), min(10, remaining))
            if clock() >= deadline:
                record = {"case": case["id"], "kind": case["kind"], "outcome": "skipped_global_deadline", "transport_attempts": 0}
                records.append(record)
                if after_case:after_case(record)
                continue
            request_id = "structured_" + run_id + "_" + cfg.engine + "_" + case["id"]
            before_case(case, request_id)
            remaining = deadline - clock()
            if remaining <= 0:
                record = {"case": case["id"], "kind": case["kind"], "outcome": "skipped_global_deadline", "transport_attempts": 0}
            else:
                record = await probe(client, cfg, case, tokens, request_id, timeout=min(45, remaining), capture_response=capture_response)
            records.append(record)
            if after_case:after_case(record)
            if record["outcome"] == "unknown_transport_timeout":
                for later in cases()[len(records):]:
                    record = {"case": later["id"], "kind": later["kind"], "outcome": "skipped_after_unknown_attempt", "transport_attempts": 0}
                    records.append(record)
                    if after_case:after_case(record)
                break
    return records


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", action="store_true")
    parser.add_argument("--engine", choices=sorted(PROFILES), action="append")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    engines = args.engine or ["vllm", "sglang"]
    require(len(engines) == len(set(engines)), "DUPLICATE_ENGINE")
    if not args.run:
        result = {"execution": "plan_only", "engines": engines, "generation_requests_maximum": 8 * len(engines),
                  "output_token_ceiling_total": OUTPUT_CAP_PER_ENGINE * len(engines), "global_seconds": 600, "public_parser_activation": False,
                  "cases": [{key: value for key, value in case.items() if key != "prompt"} for case in cases()]}
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return result
    require(args.output is not None, "EXCLUSIVE_RECEIPT_REQUIRED")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    descriptor = os.open(args.output, os.O_CREAT | os.O_EXCL | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    intent = {"schema_version": "1.0.0", "execution": "private_live_protocol", "run_id": secrets.token_hex(10), "state": "prepared",
              "created_at": datetime.now(timezone.utc).isoformat(), "generation_may_have_started": False,
              "source_sha256": sha(Path(__file__).read_bytes()), "output_token_ceiling_total": OUTPUT_CAP_PER_ENGINE * len(engines),
              "global_seconds": 600, "engines": {}, "public_parser_activation": False, "production_qualified": False}
    text_load._receipt(descriptor, intent)
    deadline = time.monotonic() + 600
    raw_directory = ROOT / ".data/structured-runtime" / intent["run_id"]
    raw_directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    def capture_response(request_id, raw):
        target = raw_directory / (request_id + ".response")
        fd = os.open(target, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "wb") as stream:
            stream.write(raw)
        return str(target.relative_to(ROOT))
    try:
        plans = json.loads((ROOT / ".data/resident-hardening/plans.json").read_text())
        for engine in engines:
            basename, container, gpu = PROFILES[engine]
            require(gpu in {0, 2}, "DISPLAY_GPU_EXCLUDED")
            file = ROOT / ".data" / (basename + ".json")
            original = file.read_bytes()
            raw = json.loads(original)
            cfg = RuntimeConfig(**{key: value for key, value in raw.items() if key in RuntimeConfig.__dataclass_fields__})
            require(cfg.engine == engine and not cfg.parser_profile, "CANONICAL_PROFILE_CHANGED")
            private_origin(cfg.base_url)
            inspected = json.loads(subprocess.check_output(["docker", "inspect", container], text=True))[0]
            require(inspected["State"]["Running"] and inspected["Image"] == cfg.image_digest, "CANONICAL_CELL_CHANGED")
            require(any(request.get("DeviceIDs") == [str(gpu)] for request in inspected["HostConfig"]["DeviceRequests"]), "GPU_ASSIGNMENT_CHANGED")
            identity = process_identity(inspected["State"]["Pid"])
            require(identity is not None, "CANONICAL_PROCESS_MISSING")
            device = subprocess.check_output(["nvidia-smi", "-i", str(gpu), "--query-gpu=uuid", "--format=csv,noheader,nounits"], text=True).strip()
            plan = next(row for row in plans if row["cell"] == container)
            key = text_load._secret(ROOT / ".data" / (basename + ".token"))
            entry = {"canonical_configuration_sha256": sha(original), "runtime_pins": {k: getattr(cfg, k) for k in ["engine", "model_id", "release_id", "image_digest", "checkpoint_digest", "tokenizer_digest", "template_digest"]},
                     "gpu_index": gpu, "gpu_uuid": device, "controls_restored": False, "records": []}
            intent["engines"][engine] = entry
            def before_case(case, request_id):
                require(file.read_bytes() == original and process_identity(identity.pid) == identity, "CANONICAL_PROFILE_CHANGED")
                intent.update(state="submitting", generation_may_have_started=True, current_engine=engine, current_case=case["id"], request_id=request_id)
                text_load._receipt(descriptor, intent)
            def after_case(record):
                entry["records"].append(record)
                intent["state"] = "case_recorded"
                text_load._receipt(descriptor, intent)
            with model_window(cfg, plan, intent["run_id"]):
                asyncio.run(campaign(cfg, raw, key, intent["run_id"], before_case, deadline, after_case=after_case, capture_response=capture_response))
            entry["controls_restored"] = True
            require(file.read_bytes() == original and process_identity(identity.pid) == identity, "CANONICAL_PROFILE_CHANGED")
            entry["canonical_configuration_unchanged"] = True
            intent["state"] = "engine_complete"
            text_load._receipt(descriptor, intent)
            print(json.dumps({"engine": engine, "outcomes": [row["outcome"] for row in entry["records"]]}), flush=True)
        result = {**intent, "state": "complete", "completed_at": datetime.now(timezone.utc).isoformat(),
                  "qualification": "Curated shallow JSON grammar compatibility only. No statistical schema-validity/locale/model/tool/thinking/safety qualification or public parser activation.",
                  "input_meter": "Exact private chat-template tokenizer including the schema explicitly placed in the prompt; returned usage must match.",
                  "no_retries": True, "provider_calls": 0}
        text_load._finalize(args.output, descriptor, result, intent)
        return result
    except BaseException as error:
        intent.update(state="incomplete_unknown" if intent["generation_may_have_started"] else "failed_before_dispatch", error_code=error.args[0] if isinstance(error, ProbeError) else type(error).__name__)
        text_load._receipt(descriptor, intent)
        raise
    finally:
        os.close(descriptor)


if __name__ == "__main__":
    main()
