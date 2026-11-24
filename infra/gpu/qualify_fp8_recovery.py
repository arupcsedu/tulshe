"""Bounded, isolated FP8 readiness diagnostic with exact BF16 restoration.

No application profile/pin is changed. CPU snapshot verification precedes the
GPU2 maintenance window. Candidate startup cannot generate health-check tokens;
one explicit SSE request is sent without replay. Every container side effect is
bound to the inspected immutable identity and the shared device fence.
"""
from __future__ import annotations

import argparse
import asyncio
from concurrent.futures import ThreadPoolExecutor
import copy
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import sys as _launch_policy_sys
_launch_policy_sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from infra.gpu.launch_policy import guard_docker, require_device
import re
import secrets
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
import httpx
from infra.gpu import resident_hardening as hardening
from services.workers.gpu_device import fenced

CANONICAL = "tulshe-research-gpu2"
IMAGE = "sha256:2e2a89d9ceaba3acea105e3d095fefa4eb175e780351dfb64f541b4e15a9840d"
MODEL_ID = "Qwen/Qwen3.8-27B-FP8"
REVISION = "c3a462cc3d38cf351f3b26cbd763469eeb74ef81"
CHECKPOINT = "108224f1aa17a00f78d9bca688c849718ae78836c45b333e5a67db7ede362ae9"
MODEL = Path("/raid/arup/.cache/tulshe-models/Qwen3.8-27B-FP8") / REVISION
LABEL = "com.tulshe.fp8-recovery"


class RecoveryError(RuntimeError):
    pass


def require(condition, code):
    if not condition:
        raise RecoveryError(code)


def sha(path):
    with Path(path).open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def command(args, timeout=30):
    guard_docker(args)
    result = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    require(result.returncode == 0, "CONTROL_COMMAND_FAILED")
    return result.stdout


def inspection(ident):
    result = subprocess.run(["docker", "inspect", ident], capture_output=True, text=True, timeout=10)
    if result.returncode:
        require("No such" in result.stderr, "INSPECTION_FAILED")
        return None
    return json.loads(result.stdout)[0]


def verify_snapshot(folder=MODEL):
    manifest = json.loads((folder / "snapshot-manifest.json").read_text())
    require(manifest.get("model_id") == MODEL_ID and manifest.get("upstream_revision") == REVISION
            and manifest.get("checkpoint_digest") == CHECKPOINT and manifest.get("gated") is False
            and manifest.get("license") == "apache-2.0", "FP8_SNAPSHOT_IDENTITY_CHANGED")
    rows = manifest["files"]
    require(isinstance(rows, list) and len(rows) == 80 and manifest.get("bytes") == 30890040135
            and hardening.digest(rows) == CHECKPOINT, "FP8_MANIFEST_CHANGED")
    def verify(row):
        path = folder / row["path"]
        require(path.resolve().is_relative_to(folder.resolve()) and not path.is_symlink()
                and path.is_file() and path.stat().st_size == row["size_bytes"]
                and sha(path) == row["sha256"], "FP8_WEIGHT_BYTES_CHANGED")
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(verify, rows))
    return {"model_id": MODEL_ID, "upstream_revision": REVISION, "checkpoint_digest": CHECKPOINT,
            "files_verified": len(rows), "bytes_verified": manifest["bytes"], "all_file_hashes_verified": True}


def canonical_plan():
    plans = hardening.private_json(ROOT / ".data/resident-hardening/plans.json")
    plan = next(plan for plan in plans if plan["cell"] == CANONICAL)
    require(plan["target"] == "sglang" and plan["gpu"] == 2 and plan["pool_id"] == "gpu-research"
            and plan["device_lock"] == "/shared/gpu2.lock", "CANONICAL_PLAN_CHANGED")
    return plan


def check_canonical(row, expected_id=None):
    require(row is not None and row["Name"] == "/" + CANONICAL and row["Image"] == IMAGE
            and (expected_id is None or row["Id"] == expected_id), "CANONICAL_IDENTITY_CHANGED")
    host = row["HostConfig"]
    require(host.get("ReadonlyRootfs") is True and host.get("CapDrop") == ["ALL"]
            and "no-new-privileges" in host.get("SecurityOpt", [])
            and any(item.get("DeviceIDs") == ["2"] for item in host.get("DeviceRequests", [])), "CANONICAL_ISOLATION_CHANGED")


def candidate_plan(plan, folder, run_id):
    require(re.fullmatch(r"[a-f0-9]{16}", run_id) is not None, "INVALID_RUN_ID")
    result = copy.deepcopy(plan)
    result.update(cell="tulshe-fp8-recovery-" + run_id, network="tulshe-fp8-recovery-" + run_id,
                  plan_id=hashlib.sha256((plan["plan_id"] + run_id + "fp8-skipwarmup-8k-v1").encode()).hexdigest())
    result["mounts"] = [dict(mount) for mount in result["mounts"]]
    require({mount["destination"] for mount in result["mounts"]} == {"/models", "/runtime", "/shared", "/run/cell.token"}, "UNEXPECTED_CANONICAL_MOUNT")
    for mount in result["mounts"]:
        if mount["destination"] == "/models":
            mount.update(source=str(MODEL), readonly=True)
        elif mount["destination"] == "/runtime":
            mount.update(source=str(folder / "runtime"), readonly=False)
        elif mount["destination"] == "/run/cell.token":
            mount.update(source=str(folder / "candidate.token"), readonly=True)
        else:
            require(mount["source"] == str(ROOT / ".data/resident-hardening/devices") and mount["readonly"] is False, "SHARED_DEVICE_SCOPE_CHANGED")
    result["flags"] = ["--model-path", "/models", "--tokenizer-path", "/models", "--served-model-name", MODEL_ID,
        "--dtype", "bfloat16", "--context-length", "8192", "--max-running-requests", "1", "--mem-fraction-static", "0.80",
        "--max-total-tokens", "8192", "--max-mamba-cache-size", "1", "--chunked-prefill-size", "512", "--disable-radix-cache",
        "--disable-cuda-graph", "--disable-piecewise-cuda-graph", "--skip-server-warmup", "--tokenizer-worker-num", "1",
        "--host", "0.0.0.0", "--port", "8000"]
    return result


def launch_args(plan, run_id):
    args = hardening.launch_args(plan, IMAGE)
    at = args.index("--entrypoint")
    args[at:at] = ["--label", LABEL + "=" + run_id, "-e", "SGLANG_FORCE_FP8_MARLIN=1",
                   "-e", "SGLANG_ENABLE_HEALTH_ENDPOINT_GENERATION=0"]
    return args


def gpu_snapshot():
    raw = command(["nvidia-smi", "-i", "2", "--query-gpu=index,uuid,name,memory.used,memory.free,utilization.gpu", "--format=csv,noheader,nounits"], timeout=5).strip()
    fields = [part.strip() for part in raw.split(",")]
    require(len(fields) == 6 and fields[0] == "2" and "A100" in fields[2], "ASSIGNED_GPU_CHANGED")
    return {"index": 2, "uuid": fields[1], "name": fields[2], "device_memory_used_mib": int(fields[3]),
            "device_memory_free_mib": int(fields[4]), "utilization_percent": int(fields[5])}


def require_empty_gpu():
    row = gpu_snapshot()
    processes = command(["nvidia-smi", "-i", "2", "--query-compute-apps=pid", "--format=csv,noheader,nounits"], timeout=5).strip()
    require(not processes and row["device_memory_used_mib"] <= 64, "GPU2_IS_NOT_DRAINED")


def pause_model(run_id, receipt):
    from services.api.db import transaction, audit
    with transaction() as conn:
        conn.execute("SET LOCAL lock_timeout='5s'")
        # All admissions first read/lock workspaces. This short barrier waits
        # out prior transactions so none can pass an earlier control snapshot.
        conn.execute("LOCK TABLE workspaces IN ACCESS EXCLUSIVE MODE")
        old = conn.execute("SELECT * FROM operations_controls WHERE scope='model' AND resource_id='Qwen/Qwen3.8-27B' FOR UPDATE").fetchone()
        require(old is None or old["paused"] is False, "EXISTING_MODEL_CONTROL_MUST_BE_RESOLVED")
        user = conn.execute("SELECT id FROM users WHERE is_staff=true AND deleted_at IS NULL ORDER BY id LIMIT 1").fetchone()
        require(user is not None, "STAFF_OPERATOR_MISSING")
        row = conn.execute("INSERT INTO operations_controls(scope,resource_id,paused,unsafe,reason_code,operator_id,expires_at) VALUES('model','Qwen/Qwen3.8-27B',true,false,'maintenance',%s,NULL) ON CONFLICT(scope,resource_id) DO UPDATE SET paused=true,unsafe=false,reason_code='maintenance',operator_id=excluded.operator_id,expires_at=NULL,updated_at=now() RETURNING updated_at", (user["id"],)).fetchone()
        audit(conn, None, user["id"], "operations.fp8_diagnostic_pause", "Qwen/Qwen3.8-27B", {"run_id": run_id, "gpu": 2})
        # Preserve the receipt before commit acknowledgment; ambiguous commit
        # recovery can inspect and restore this exact control instead of losing it.
        receipt.update(old=old, operator_id=user["id"], updated_at=row["updated_at"])


def restore_control(saved, run_id):
    from services.api.db import transaction, audit
    with transaction() as conn:
        current = conn.execute("SELECT * FROM operations_controls WHERE scope='model' AND resource_id='Qwen/Qwen3.8-27B' FOR UPDATE").fetchone()
        if current == saved["old"]:
            return  # A failed/ambiguous pause transaction actually rolled back.
        require(current is not None and current["updated_at"] == saved["updated_at"] and current["operator_id"] == saved["operator_id"]
                and current["paused"] is True and current["unsafe"] is False, "MODEL_CONTROL_CHANGED_DURING_WINDOW")
        if saved["old"] is None:
            conn.execute("DELETE FROM operations_controls WHERE scope='model' AND resource_id='Qwen/Qwen3.8-27B'")
        else:
            old = saved["old"]
            conn.execute("UPDATE operations_controls SET paused=%s,unsafe=%s,reason_code=%s,operator_id=%s,expires_at=%s,updated_at=%s WHERE scope='model' AND resource_id='Qwen/Qwen3.8-27B'", tuple(old[key] for key in ["paused", "unsafe", "reason_code", "operator_id", "expires_at", "updated_at"]))
        audit(conn, None, saved["operator_id"], "operations.fp8_diagnostic_restored", "Qwen/Qwen3.8-27B", {"run_id": run_id})


def await_ready(base_url, token, container_id, *, timeout=240):
    started = time.monotonic()
    with httpx.Client(timeout=2, trust_env=False, follow_redirects=False) as client:
        while time.monotonic() - started < timeout:
            row = inspection(container_id)
            require(row is not None and row["State"]["Running"] is True, "RUNTIME_EXITED_BEFORE_READINESS")
            try:
                response = client.get(base_url + "/health", headers={"Authorization": "Bearer " + token})
                if response.status_code == 200:
                    denied = client.get(base_url + "/v1/models")
                    require(denied.status_code in {401, 403}, "PRIVATE_MODEL_AUTH_NOT_ENFORCED")
                    models = client.get(base_url + "/v1/models", headers={"Authorization": "Bearer " + token})
                    require(models.status_code == 200, "MODEL_LIST_UNAVAILABLE")
                    return {"startup_seconds": time.monotonic() - started, "model_ids": [value["id"] for value in models.json()["data"]], "unauthenticated_model_status": denied.status_code}
            except httpx.HTTPError:
                pass
            time.sleep(1)
    raise RecoveryError("STARTUP_DEADLINE")


def one_stream(base_url, token):
    body = {"model": MODEL_ID, "messages": [{"role": "user", "content": "Answer with exactly the numeral 4: what is two plus two?"}],
            "max_tokens": 32, "temperature": 0, "stream": True, "stream_options": {"include_usage": True}, "chat_template_kwargs": {"enable_thinking": False}}
    row = {"requests_sent": 1, "automatic_retries": 0, "state": "dispatching", "prompt_sha256": hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()}
    pieces = []; usage = None; finished = False; first = None; start = time.monotonic()
    try:
        with httpx.Client(timeout=httpx.Timeout(60, connect=3), trust_env=False, follow_redirects=False) as client:
            with client.stream("POST", base_url + "/v1/chat/completions", headers={"Authorization": "Bearer " + token}, json=body) as response:
                row["http_status"] = response.status_code
                require(response.status_code == 200, "STREAM_HTTP_FAILURE")
                for line in response.iter_lines():
                    if time.monotonic() - start > 120:
                        raise RecoveryError("STREAM_TOTAL_DEADLINE")
                    if not line.startswith("data:"):
                        continue
                    text = line[5:].strip()
                    if text == "[DONE]":
                        finished = True; break
                    event = json.loads(text)
                    if event.get("usage") is not None:
                        usage = event["usage"]
                    for choice in event.get("choices", []):
                        content = choice.get("delta", {}).get("content") or ""
                        if content:
                            first = first if first is not None else time.monotonic() - start
                            pieces.append(content)
                        if choice.get("finish_reason") is not None:
                            row["finish_reason"] = choice["finish_reason"]
        text = "".join(pieces)
        require(finished and text.strip() and isinstance(usage, dict) and type(usage.get("prompt_tokens")) is int and usage["prompt_tokens"] > 0
                and type(usage.get("completion_tokens")) is int and 0 < usage["completion_tokens"] <= 32
                and type(usage.get("total_tokens")) is int and usage["total_tokens"] == usage["prompt_tokens"] + usage["completion_tokens"], "INCOMPLETE_STREAM_OR_USAGE")
        row.update(state="completed", output_sha256=hashlib.sha256(text.encode()).hexdigest(), output_chars=len(text),
                   output_text=text, expected_synthetic_answer=text.strip() == "4", usage=usage, time_to_first_token_seconds=first)
    except Exception as exc:
        row.update(state="failed_or_uncertain", error_code=str(exc) if isinstance(exc, RecoveryError) else type(exc).__name__)
    row["wall_seconds"] = time.monotonic() - start
    return row


def prepare_native_input(secret):
    """Reuse the CPU companion only with identical tokenizer and template bytes."""
    config = json.loads((ROOT / ".data/research-runtime.json").read_text())
    tokenizer_digest = sha(MODEL / "tokenizer.json")
    template_digest = sha(MODEL / "chat_template.jinja")
    require(config["tokenizer_digest"] == tokenizer_digest and config["template_digest"] == template_digest, "CPU_TOKENIZER_BYTES_DIFFER")
    body = {"model": "Qwen/Qwen3.8-27B", "messages": [{"role": "user", "content": "Answer with exactly the numeral 4: what is two plus two?"}],
            "add_generation_prompt": True, "add_special_tokens": False, "chat_template_kwargs": {"enable_thinking": False}}
    with httpx.Client(timeout=10, trust_env=False, follow_redirects=False) as client:
        response = client.post("http://127.0.0.1:18002/tokenize", headers={"Authorization": "Bearer " + secret}, json=body)
        require(response.status_code == 200, "CPU_TOKENIZER_UNAVAILABLE")
        value = response.json()
    ids = value.get("tokens")
    require(isinstance(ids, list) and ids and all(type(item) is int and item >= 0 for item in ids)
            and value.get("count") == len(ids) and len(ids) + 32 + 2 <= 8192, "INVALID_PRETOKENIZED_ENVELOPE")
    return {"input_ids": ids, "input_tokens": len(ids), "tokenizer_digest": tokenizer_digest, "template_digest": template_digest,
            "reserved_context_tokens": 2, "protocol_scope": "Native generation kernel diagnostic, not OpenAI chat/application qualification"}


def one_native_stream(base_url, token, prepared, run_id):
    return asyncio.run(_one_native_stream(base_url, token, prepared, run_id))


async def _one_native_stream(base_url, token, prepared, run_id):
    body = {"input_ids": prepared["input_ids"], "sampling_params": {"temperature": 0, "max_new_tokens": 32},
            "stream": True, "rid": "fp8-native-" + run_id}
    row = {"requests_sent": 1, "automatic_retries": 0, "state": "dispatching", "protocol": "/generate",
           "request_sha256": hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest(), "prepared_input": prepared}
    text = ""; meta = {}; done = False; first = None; start = time.monotonic()
    try:
        async with asyncio.timeout(120), httpx.AsyncClient(timeout=httpx.Timeout(120, connect=3), trust_env=False, follow_redirects=False) as client:
            async with client.stream("POST", base_url + "/generate", headers={"Authorization": "Bearer " + token}, json=body) as response:
                row["http_status"] = response.status_code
                if response.status_code != 200:
                    raw = (await response.aread())[:2048]
                    row["error_response"] = raw.decode(errors="replace").replace(token, "[REDACTED]")
                    raise RecoveryError("NATIVE_STREAM_HTTP_FAILURE")
                async for line in response.aiter_lines():
                    if time.monotonic() - start > 120:
                        raise RecoveryError("NATIVE_STREAM_TOTAL_DEADLINE")
                    if not line.startswith("data:"):
                        continue
                    raw = line[5:].strip()
                    if raw == "[DONE]":
                        done = True; break
                    event = json.loads(raw)
                    value = event.get("text", "")
                    require(isinstance(value, str) and value.startswith(text), "NATIVE_STREAM_TEXT_REWRITE")
                    if value and first is None:
                        first = time.monotonic() - start
                    text = value; meta = event.get("meta_info", {})
        finish = meta.get("finish_reason")
        require(done and text.strip() and isinstance(finish, dict) and finish.get("type") in {"stop", "length"}
                and meta.get("prompt_tokens") == prepared["input_tokens"] and type(meta.get("completion_tokens")) is int
                and 0 < meta["completion_tokens"] <= 32, "NATIVE_STREAM_INCOMPLETE_OR_USAGE_MISMATCH")
        row.update(state="completed", output_text=text, output_sha256=hashlib.sha256(text.encode()).hexdigest(),
                   expected_synthetic_answer=text.strip() == "4", usage={"input_tokens": meta["prompt_tokens"], "output_tokens": meta["completion_tokens"], "authoritative": True},
                   finish_reason=finish, time_to_first_token_seconds=first)
    except Exception as exc:
        row.update(state="failed_or_uncertain", error_code=str(exc) if isinstance(exc, RecoveryError) else type(exc).__name__)
    row["wall_seconds"] = time.monotonic() - start
    return row


def cleanup_candidate(candidate, candidate_id, run_id, token, canonical_secret, folder, record):
    """Inspect lost launch acknowledgments; never remove a foreign identity."""
    live = inspection(candidate_id or candidate["cell"])
    if live is not None:
        require(live["Image"] == IMAGE and live["Config"]["Labels"].get(LABEL) == run_id
                and (candidate_id is None or live["Id"] == candidate_id), "CANDIDATE_CLEANUP_IDENTITY_CHANGED")
        logs = subprocess.run(["docker", "logs", live["Id"]], capture_output=True, text=True, timeout=10)
        sanitized = (logs.stdout + logs.stderr).replace(token, "[REDACTED]").replace(canonical_secret, "[REDACTED]")
        log = folder / "candidate.log"; log.write_text(sanitized)
        record["private_candidate_log"] = str(log.relative_to(ROOT))
        record["private_candidate_log_sha256"] = hashlib.sha256(sanitized.encode()).hexdigest()
        command(["docker", "rm", "-f", live["Id"]], timeout=35)
    response = subprocess.run(["docker", "network", "inspect", candidate["network"]], capture_output=True, text=True, timeout=10)
    if response.returncode == 0:
        network = json.loads(response.stdout)[0]
        require(network.get("Labels", {}).get(LABEL) == run_id and not network.get("Containers"), "NETWORK_CLEANUP_IDENTITY_CHANGED")
        command(["docker", "network", "rm", network["Id"]])
    else:
        require("No such" in response.stderr or "not found" in response.stderr, "NETWORK_INSPECTION_FAILED")


def restore_canonical(identity, fingerprint, config_file, original_config, secret, lock):
    current = inspection(CANONICAL); check_canonical(current, identity)
    require(not fenced(lock), "GPU_DEVICE_FENCED")
    if not current["State"]["Running"]:
        require_empty_gpu()
        command(["docker", "start", identity], timeout=30)
    restored = await_ready("http://127.0.0.1:18001", secret, identity, timeout=180)
    require("Qwen/Qwen3.8-27B" in restored["model_ids"], "RESTORED_MODEL_ALIAS_CHANGED")
    require(config_file.read_bytes() == original_config and hardening.fingerprint(inspection(identity), 2) == fingerprint, "CANONICAL_CONFIGURATION_CHANGED")
    return restored


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", action="store_true")
    parser.add_argument("--output-directory", type=Path, required=True)
    parser.add_argument("--native-input-ids", action="store_true", help="One separately versioned native kernel diagnostic; does not retry the prior chat operation")
    args = parser.parse_args(argv)
    require(args.run, "EXPLICIT_RUN_REQUIRED")
    require_device(2)
    output = args.output_directory.resolve(); output.mkdir(parents=True, exist_ok=False)
    run_id = secrets.token_hex(8); folder = ROOT / ".data/fp8-recovery" / run_id
    folder.mkdir(parents=True, mode=0o700); (folder / "runtime/home").mkdir(parents=True)
    token_file = folder / "candidate.token"; token_file.write_text(secrets.token_hex(32)); token_file.chmod(0o600)
    token = token_file.read_text().strip()
    plan = canonical_plan(); canonical = inspection(CANONICAL); check_canonical(canonical)
    require(canonical["State"]["Running"] is True, "CANONICAL_MUST_START_HEALTHY")
    identity = canonical["Id"]; fingerprint = hardening.fingerprint(canonical, 2)
    candidate = candidate_plan(plan, folder, run_id)
    record = {"schema_version": "1.0.0", "started_at": datetime.now(timezone.utc).isoformat(),
              "snapshot": verify_snapshot(), "canonical_container_id": identity, "canonical_image": IMAGE,
              "canonical_fingerprint_before": fingerprint, "candidate_profile": "fp8-marlin-skipwarmup-8k-native-v2" if args.native_input_ids else "fp8-marlin-skipwarmup-8k-v1",
              "candidate_flags": candidate["flags"], "actual_explicit_requests": 0, "automatic_retries": 0,
              "health_generation_disabled": True, "public_capability_activated": False, "production_qualified": False,
              "canonical_restored": False, "controls_restored": False, "hardware_before": gpu_snapshot()}
    candidate_id = None; saved_control = {}; stop_requested = False; maintenance_entered = False
    config_file = ROOT / ".data/research-runtime.json"
    original_config = config_file.read_bytes(); record["canonical_config_sha256_before"] = hashlib.sha256(original_config).hexdigest()
    canonical_secret = hardening.token_bytes(ROOT / ".data/research-runtime.token")
    prepared = prepare_native_input(canonical_secret) if args.native_input_ids else None
    if prepared:
        record["prepared_native_input"] = prepared
    lock = hardening.host_lock(plan)
    window_start = None
    maintenance = hardening.maintenance(plan)
    try:
        maintenance.__enter__(); maintenance_entered = True
        require(not fenced(lock), "GPU_DEVICE_FENCED")
        pause_model(run_id, saved_control)
        require(hardening.idle(plan), "RESEARCH_POOL_NOT_DRAINED")
        check_canonical(inspection(CANONICAL), identity)
        window_start = time.monotonic(); stop_requested = True
        print("STOPPING_EXACT_CANONICAL_GPU2", flush=True)
        command(["docker", "stop", "-t", "20", identity], timeout=35)
        require_empty_gpu(); require(not fenced(lock), "GPU_DEVICE_FENCED")
        command(["docker", "network", "create", "--internal", "--label", LABEL + "=" + run_id, candidate["network"]])
        candidate_id = command(["docker", *launch_args(candidate, run_id)], timeout=30).strip()
        live = inspection(candidate_id)
        require(live["Image"] == IMAGE and live["Config"]["Labels"].get(LABEL) == run_id, "CANDIDATE_IDENTITY_CHANGED")
        address = live["NetworkSettings"]["Networks"][candidate["network"]]["IPAddress"]
        record["candidate_container_id"] = candidate_id
        ready = await_ready("http://" + address + ":8000", token, candidate_id)
        require(ready["model_ids"] == [MODEL_ID], "CANDIDATE_MODEL_ALIAS_CHANGED")
        record["candidate_ready"] = ready; record["hardware_ready"] = gpu_snapshot()
        print("CANDIDATE_READY_SENDING_ONE_STREAM", flush=True)
        record["actual_explicit_requests"] = 1
        record["stream"] = one_native_stream("http://" + address + ":8000", token, prepared, run_id) if prepared else one_stream("http://" + address + ":8000", token)
        record["hardware_after_stream"] = gpu_snapshot()
    except Exception as exc:
        record["error_code"] = str(exc) if isinstance(exc, (RecoveryError, hardening.HardeningError)) else type(exc).__name__
    finally:
        try:
            cleanup_candidate(candidate, candidate_id, run_id, token, canonical_secret, folder, record)
        except Exception as exc:
            # Restoration still runs. If a candidate survived, empty-device
            # validation prevents loading canonical weights beside it.
            record["cleanup_error_code"] = str(exc) if isinstance(exc, RecoveryError) else type(exc).__name__
        if stop_requested:
            try:
                print("RESTORING_EXACT_CANONICAL_GPU2", flush=True)
                restored = restore_canonical(identity, fingerprint, config_file, original_config, canonical_secret, lock)
                record.update(canonical_restored=True, restoration=restored, hardware_restored=gpu_snapshot(), canonical_config_sha256_after=sha(config_file))
            except Exception as exc:
                record["restore_error_code"] = str(exc) if isinstance(exc, RecoveryError) else type(exc).__name__
        else:
            record["canonical_restored"] = True
        if saved_control and record["canonical_restored"]:
            try:
                restore_control(saved_control, run_id); record["controls_restored"] = True
            except Exception as exc:
                record["control_restore_error"] = str(exc) if isinstance(exc, RecoveryError) else type(exc).__name__
        elif not saved_control:
            record["controls_restored"] = True
        record["window_seconds"] = time.monotonic() - window_start if window_start else 0
        record["completed_at"] = datetime.now(timezone.utc).isoformat()
        record["source_sha256"] = sha(Path(__file__).resolve())
        (output / "result.json").write_text(json.dumps(record, indent=2) + "\n")
        print(json.dumps({"canonical_restored": record["canonical_restored"], "controls_restored": record["controls_restored"],
                          "stream_state": record.get("stream", {}).get("state"), "error_code": record.get("error_code"), "window_seconds": record["window_seconds"]}), flush=True)
        if maintenance_entered:
            maintenance.__exit__(None, None, None)
    require(record["canonical_restored"] and record["controls_restored"], "CANONICAL_RESTORATION_INCOMPLETE")
    require(record.get("stream", {}).get("state") == "completed", "FP8_INFERENCE_NOT_VERIFIED")


if __name__ == "__main__":
    main()
