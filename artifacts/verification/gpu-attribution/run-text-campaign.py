"""Bounded private vLLM qualification; --run is required for any side effect.

Operator-only local fixture campaign. It pauses new model admission, drains the
pool, preserves the canonical runtime file and restores the owned control. No
provider, model restart, download, wallet write or generation retry is performed.
"""
import argparse
import asyncio
from dataclasses import asdict, replace
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from infra.gpu import text_load as load
from infra.gpu.attribution import Observation, process_identity
from infra.gpu.resident_hardening import maintenance, host_lock
from services.api.db import transaction, audit
from services.workers.gpu_device import fenced
from services.workers.text_adapter import RuntimeConfig
from services.workers.text_registry import private_origin


def matrix():
    return {"version": 1, "public_synthetic": True, "rows": [
        {"id": "short128-512", "fixture": "arithmetic-v1", "input_tokens": 128,
         "output_tokens": 512, "repetitions": 3, "observation": "resident_state_unknown"},
        {"id": "standard4000-512", "fixture": "library-v1", "input_tokens": 4000,
         "output_tokens": 512, "repetitions": 3, "observation": "resident_state_unknown"},
        {"id": "extended8000-2000", "fixture": "library-v1", "input_tokens": 8000,
         "output_tokens": 2000, "repetitions": 1, "observation": "resident_state_unknown"},
        {"id": "extended8000-cancel", "fixture": "library-v1", "input_tokens": 8000,
         "output_tokens": 2000, "repetitions": 1, "observation": "resident_state_unknown",
         "cancel_after_seconds": 2},
    ]}


def live_jobs(conn):
    return conn.execute("""SELECT count(*) n FROM jobs j LEFT JOIN job_capacity c ON c.job_id=j.id
        WHERE j.state NOT IN ('completed','partial','failed','cancelled') AND
        (c.pool_id='gpu-text' OR j.payload->>'route' IN ('native-vllm-text','native-dedicated-text'))""").fetchone()["n"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", action="store_true")
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    config_file = ROOT / ".data/text-runtime.json"
    original_bytes = config_file.read_bytes()
    raw = json.loads(original_bytes)
    canonical = RuntimeConfig(**{key: value for key, value in raw.items() if key in RuntimeConfig.__dataclass_fields__})
    private_origin(canonical.base_url)
    plans = json.loads((ROOT / ".data/resident-hardening/plans.json").read_text())
    cell_plan = next(row for row in plans if row["cell"] == "tulshe-text-gpu0")
    flags = cell_plan["flags"]
    assert int(flags[flags.index("--max-num-seqs") + 1]) >= 2
    fixtures = matrix()
    campaigns = []
    for concurrency in [1, 2]:
        cfg = replace(canonical, concurrency=concurrency)
        plan = load.Plan(concurrency=concurrency, max_requests=8, max_seconds=450,
                         request_timeout_seconds=150, max_output_tokens_total=7072,
                         end_slo_seconds=120, gpu_count=1)
        jobs = load.matrix_rows(fixtures, cfg, plan)
        campaigns.append((cfg, plan, jobs))
    assert sum(sum(job["output_tokens"] for job in jobs) for _, _, jobs in campaigns) == 14144 <= 15000
    if not args.run:
        print(json.dumps({"execution": "plan_only", "requests": 16, "maximum_output_tokens_total": 14144,
                          "campaigns": [{"concurrency": cfg.concurrency, "plan": asdict(plan)} for cfg, plan, _ in campaigns]}, indent=2))
        return
    args.output_dir.mkdir(parents=True, exist_ok=True)
    receipt = args.output_dir / "run.json"
    descriptor = os.open(receipt, os.O_CREAT | os.O_EXCL | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    run_id = secrets.token_hex(12)
    intent = {"schema_version": "1.0.0", "run_id": run_id, "state": "prepared", "generation_may_have_started": False,
              "created_at": datetime.now(timezone.utc).isoformat(), "public_synthetic": True,
              "canonical_configuration_sha256": hashlib.sha256(original_bytes).hexdigest(), "output_token_ceiling_total": 14144,
              "harness_source_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
              "scope": "Bounded direct private-adapter workload, not public wallet/admission, matched-engine, response-quality or production qualification."}
    load._receipt(descriptor, intent)
    controls = None
    owned_at = None
    operator = None
    restored = False
    results = []
    try:
        assert not any((args.output_dir / ("concurrency-" + str(value) + ".json")).exists() for value in [1, 2]), "EXISTING_CAMPAIGN_EVIDENCE"
        inspected = json.loads(subprocess.check_output(["docker", "inspect", "tulshe-text-gpu0"], text=True))[0]
        assert inspected["State"]["Running"] and inspected["Image"] == canonical.image_digest
        assert any(request.get("DeviceIDs") == ["0"] for request in inspected["HostConfig"]["DeviceRequests"])
        root_process = process_identity(inspected["State"]["Pid"])
        assert root_process is not None and not fenced(host_lock(cell_plan))
        physical_uuid = subprocess.check_output(["nvidia-smi", "-i", "0", "--query-gpu=uuid", "--format=csv,noheader,nounits"], text=True).strip()
        token = load._secret(ROOT / ".data/text-runtime.token")
        with maintenance(cell_plan):
            try:
                with transaction() as conn:
                    controls = conn.execute("SELECT * FROM operations_controls WHERE scope='model' AND resource_id=%s FOR UPDATE", (canonical.model_id,)).fetchone()
                    assert not controls or not controls["paused"]
                    operator = conn.execute("SELECT id FROM users WHERE is_staff=true AND deleted_at IS NULL ORDER BY id LIMIT 1").fetchone()["id"]
                    owned_at = conn.execute("""INSERT INTO operations_controls(scope,resource_id,paused,unsafe,reason_code,operator_id,expires_at)
                        VALUES('model',%s,true,false,'maintenance',%s,clock_timestamp()+interval '20 minutes')
                        ON CONFLICT(scope,resource_id) DO UPDATE SET paused=true,unsafe=false,reason_code='maintenance',operator_id=excluded.operator_id,
                        expires_at=excluded.expires_at,updated_at=clock_timestamp() RETURNING updated_at""", (canonical.model_id, operator)).fetchone()["updated_at"]
                    audit(conn, None, operator, "verification.text_load_pause", canonical.model_id, {"run_id": run_id})
                deadline = time.monotonic() + 60
                while True:
                    with transaction() as conn:
                        count = live_jobs(conn)
                    if count == 0:
                        break
                    assert time.monotonic() < deadline, "TEXT_POOL_DRAIN_TIMEOUT"
                    time.sleep(.25)
                campaign_deadline = time.monotonic() + 900
                for index, (cfg, plan, jobs) in enumerate(campaigns):
                    remaining = campaign_deadline - time.monotonic()
                    if remaining <= .01:
                        results.append({"concurrency": cfg.concurrency, "state": "skipped_global_deadline", "planned": len(jobs), "generation_attempts": 0})
                        continue
                    plan = replace(plan, max_seconds=min(plan.max_seconds, remaining))
                    assert config_file.read_bytes() == original_bytes, "CANONICAL_CONFIG_CHANGED"
                    assert process_identity(root_process.pid) == root_process and not fenced(host_lock(cell_plan))
                    with transaction() as conn:
                        assert live_jobs(conn) == 0, "CANONICAL_TEXT_WORK_APPEARED"
                    intent.update(state="in_progress", generation_may_have_started=True, current_campaign=index)
                    load._receipt(descriptor, intent)
                    def observer_factory(ident, runtime_config):
                        return Observation(ident, [physical_uuid], root_process, interval=.5, max_seconds=160)
                    report = asyncio.run(load.live(cfg, raw, plan, jobs, token, run_id=run_id + "_c" + str(cfg.concurrency), observation_factory=observer_factory))
                    report.update(experiment_concurrency_only_override=cfg.concurrency != canonical.concurrency,
                                  canonical_runtime_file_unchanged=True,
                                  canonical_container_image_verified=inspected["Image"],
                                  physical_gpu_uuid=physical_uuid,
                                  parent_campaign_run_id=run_id,
                                  actual_hardware_fiat_cost_usd=None)
                    target = args.output_dir / ("concurrency-" + str(cfg.concurrency) + ".json")
                    with target.open("x") as stream:
                        json.dump(report, stream, indent=2)
                        stream.write("\n")
                    results.append({"path": str(target), "concurrency": cfg.concurrency, "denominators": report["denominators"],
                                    "actual_usage_totals": report["actual_usage_totals"], "sha256": hashlib.sha256(target.read_bytes()).hexdigest()})
                    print(json.dumps({"concurrency": cfg.concurrency, "outcomes": report["denominators"]["outcomes"],
                                      "observation_errors": report["telemetry"]["observer_errors"]}), flush=True)
            finally:
                if owned_at is not None:
                    with transaction() as conn:
                        row = conn.execute("SELECT * FROM operations_controls WHERE scope='model' AND resource_id=%s FOR UPDATE", (canonical.model_id,)).fetchone()
                        assert row and row["updated_at"] == owned_at and row["operator_id"] == operator, "CONTROL_OWNERSHIP_CHANGED"
                        if controls is None:
                            conn.execute("DELETE FROM operations_controls WHERE scope='model' AND resource_id=%s", (canonical.model_id,))
                        else:
                            conn.execute("""UPDATE operations_controls SET paused=%s,unsafe=%s,reason_code=%s,operator_id=%s,expires_at=%s,updated_at=%s
                                WHERE scope='model' AND resource_id=%s""", tuple(controls[key] for key in ["paused", "unsafe", "reason_code", "operator_id", "expires_at", "updated_at"]) + (canonical.model_id,))
                        audit(conn, None, operator, "verification.text_load_restore", canonical.model_id, {"run_id": run_id})
                        restored = True
        assert config_file.read_bytes() == original_bytes
        result = {**intent, "state": "complete", "campaigns": results, "controls_restored": restored,
                  "canonical_configuration_unchanged": True, "completed_at": datetime.now(timezone.utc).isoformat(),
                  "model_calls_planned": 16, "generation_attempts_retried": 0, "production_eligible": False}
        load._finalize(receipt, descriptor, result, intent)
    except BaseException as error:
        intent.update(state="incomplete_unknown" if intent["generation_may_have_started"] else "failed_before_dispatch",
                      error_class=type(error).__name__, controls_restored=restored, completed_campaigns=results)
        load._receipt(descriptor, intent)
        raise
    finally:
        os.close(descriptor)


if __name__ == "__main__":
    main()
