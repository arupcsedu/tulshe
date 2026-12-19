"""Bounded operator automation for preregistered LTX engineering prerequisites.

This runner cannot supply human reviews, freeze a scientific cohort, dispatch a
T0-T9 campaign or authorize a model release. Uncertain original work is status
only. Native children keep their own custody if this coordinator stops.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import time

from infra.gpu import ltx_campaign_probe as probe
from infra.gpu import ltx_resume_compare as comparison

ROOT = Path(__file__).resolve().parents[1]
GIB = 1024 ** 3
ROLES = ("fresh", "interrupted", "resumed")
SCHEMA = "ltx-qualification-autorun-plan-v1"
IDLE_HOLD_SCHEMA = "ltx-gpu0-idle-hold-plan-v1"
GPU0_UUID = "GPU-1de0ed93-2068-9ecc-ab8f-a040f14e6a9f"
GPU0_PROFILE = "research64k-bf16"
GPU0_CAPABILITY = "text-qwen38-27b-64k-bf16"


def device_of(plan):
    device = plan.get("device", 4)
    require(type(device) is int and device in {0, 4}, "AUTO_DEVICE")
    return device


def assert_host_sources(meta, gpu=None):
    if device_of(meta) != 0:
        return
    source = Path(meta["source_root"])
    require(source == ROOT, "AUTO_DEPLOYMENT_SOURCE_ROOTS")
    modules = [(probe, "infra/gpu/ltx_campaign_probe.py"),
               (comparison, "infra/gpu/ltx_resume_compare.py")]
    for name in ("ml.ltx_lab.campaign", "ml.ltx_lab.spec"):
        if name in sys.modules:
            modules.append((sys.modules[name], name.replace(".", "/") + ".py"))
    if gpu is not None:
        modules.append((gpu, "infra/gpu/two_a100.py"))
    require(all(Path(module.__file__).resolve() == source / relative for module, relative in modules),
            "AUTO_IMPORTED_SOURCE_CHANGED")


class AutoBlocked(RuntimeError):
    pass


def require(value, code):
    if not value:
        raise AutoBlocked(code)


def now():
    return time.time()


def private_dir(path, *, create=False):
    path = Path(path)
    require(path.is_absolute() and path.resolve() == path
            and not any(p.is_symlink() for p in [path, *path.parents]), "AUTO_PATH")
    if create:
        path.mkdir(mode=0o700, exist_ok=False)
    info = path.stat()
    require(stat.S_ISDIR(info.st_mode) and info.st_uid == os.getuid()
            and not info.st_mode & 0o077, "AUTO_PRIVATE_DIRECTORY")
    return path


def checked_json(path, expected):
    raw = comparison.private_bytes(Path(path))
    require(re.fullmatch(r"[a-f0-9]{64}", str(expected))
            and hashlib.sha256(raw).hexdigest() == expected, "AUTO_PLAN_HASH")
    return json.loads(raw)


def atomic_status(directory, value):
    target = directory / "status.json"
    require(not target.is_symlink(), "AUTO_STATUS_PATH")
    temporary = directory / (".status-" + os.urandom(8).hex())
    probe.write(temporary, value)
    os.replace(temporary, target)
    fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def used_bytes(roots):
    total = 0
    for root in roots:
        root = Path(root)
        if not root.exists():
            continue
        private_dir(root)
        for index, entry in enumerate(root.rglob("*")):
            require(index < 100000, "AUTO_FILE_COUNT")
            info = entry.lstat()
            require(not stat.S_ISLNK(info.st_mode) and info.st_uid == os.getuid()
                    and (stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode)), "AUTO_OUTPUT_SCOPE")
            if stat.S_ISREG(info.st_mode):
                total += info.st_size
    return total


def require_capacity(used, stage_elapsed, remaining_outer, plan):
    budgets = plan["budgets"]
    # Reserve the full output ceiling and the input helper's transient ceiling.
    require(used + 8 * GIB + GIB <= budgets["stage_max_retained_bytes"], "AUTO_STORAGE_CEILING")
    require(stage_elapsed + 480 <= budgets["stage_max_wall_seconds"]
            and remaining_outer >= 480, "AUTO_TIME_CEILING")


def resume_prior_scope(meta, resume, run_directory):
    """Count preserved prior attempts without reopening or reclassifying them."""
    names = ("resume_prior_stage_roots", "resume_prior_stage_wall_seconds")
    if not any(name in meta for name in names):
        return [], 0
    require(all(name in meta for name in names), "AUTO_RESUME_PRIOR_SCOPE")
    roots = meta[names[0]]
    wall = meta[names[1]]
    require(type(roots) is list and 1 <= len(roots) <= 8 and all(type(root) is str for root in roots)
            and type(wall) in {int, float} and math.isfinite(wall)
            and 0 <= wall <= resume["budgets"]["stage_max_wall_seconds"], "AUTO_RESUME_PRIOR_SCOPE")
    parent = Path(resume["host_probe_root"])
    base = parent.parent
    run = Path(run_directory)
    require(run.parent == base, "AUTO_RESUME_PRIOR_NAMESPACE")
    paths = [private_dir(Path(root)) for root in roots]
    require(len(paths) == len(set(paths))
            and all(path != base and path.is_relative_to(base) for path in paths),
            "AUTO_RESUME_PRIOR_NAMESPACE")
    selected = [parent, run, *paths]
    require(all(not left.is_relative_to(right) and not right.is_relative_to(left)
                for index, left in enumerate(selected) for right in selected[index + 1:]),
            "AUTO_RESUME_PRIOR_OVERLAP")
    return paths, wall


def parsed_command(command):
    argv = command["argv"]
    require(type(argv) is list and argv[1:5] == ["-B", "-m", "infra.gpu.ltx_campaign_probe", "run"]
            and all(type(x) is str and "\x00" not in x for x in argv), "AUTO_COMMAND")
    options = {"--output", "--image-record", "--dataset-root", "--import-id", "--expected-manifest-digest",
               "--deployment-root", "--weights", "--ffmpeg", "--gpu-uuid", "--trial", "--steps",
               "--max-wall-seconds", "--training-seed", "--resume-from", "--device"}
    flags = {"--deterministic", "--stop-after-checkpoint"}
    values, observed = {}, set()
    index = 5
    while index < len(argv):
        key = argv[index]
        require(key in options | flags and key not in values and key not in observed, "AUTO_COMMAND_FLAGS")
        if key in flags:
            observed.add(key)
            index += 1
        else:
            require(index + 1 < len(argv) and not argv[index + 1].startswith("--"), "AUTO_COMMAND_VALUE")
            values[key] = argv[index + 1]
            index += 2
    return values, observed


def command_for(plan, profile, role):
    require(role in ROLES and role in profile["commands"], "AUTO_ROLE")
    command = profile["commands"][role]
    argv = command["argv"]
    values, flags = parsed_command(command)
    device = device_of(plan)
    require(values.get("--device") == "0" if device == 0 else values.get("--device", "4") == "4",
            "AUTO_COMMAND_DEVICE")
    require(type(argv) is list and len(argv) < 70
            and all(type(x) is str and "\x00" not in x for x in argv), "AUTO_COMMAND")
    require(argv[1:5] == ["-B", "-m", "infra.gpu.ltx_campaign_probe", "run"], "AUTO_COMMAND")
    require(argv.count("--output") == 1
            and Path(argv[argv.index("--output") + 1]) == Path(plan["host_probe_root"]) / profile["operations"][role],
            "AUTO_COMMAND_OUTPUT")
    require(values.get("--steps") == "4" and values.get("--trial") == profile["config"]["trial_id"]
            and values.get("--max-wall-seconds") == "300"
            and values.get("--training-seed") == str(profile["config"]["recipe"]["training_seed"])
            and flags == ({"--deterministic", "--stop-after-checkpoint"} if role == "interrupted" else {"--deterministic"}),
            "AUTO_COMMAND_CONFIG")
    require(("--stop-after-checkpoint" in argv) is (role == "interrupted"), "AUTO_COMMAND_ROLE")
    if role == "resumed":
        require(argv.count("--resume-from") == 1
                and argv[argv.index("--resume-from") + 1] == str(Path(plan["host_probe_root"]) /
                    profile["operations"]["interrupted"] / "output/training/checkpoints/step-00002"),
                "AUTO_RESUME_LINEAGE")
    else:
        require("--resume-from" not in argv, "AUTO_RESUME_LINEAGE")
    return command


def verify_comparison(result, plan, profile):
    require(type(result) is dict and result.get("passed") is True
            and result.get("schema_version") == "ltx-broader-interrupted-resume-comparison-v1"
            and result.get("plan_sha256") == plan["_external_sha256"]
            and result.get("profile_id") == profile["id"]
            and result.get("source_commit") == plan["source_commit"]
            and type(result.get("physical_device")) is int
            and result.get("physical_device") == device_of(plan)
            and result.get("training_seed") == profile["config"]["recipe"]["training_seed"],
            "AUTO_COMPARISON_BINDING")
    checks = result.get("checks")
    required = {"midpoint_weights", "midpoint_all_state", "final_weights", "final_optimizer",
                "final_cpu_rng", "final_cuda_rng", "final_all_state", "loss_history", "gradient_history",
                "checkpoint_histories_bound", "cache_maps", "sigma_suffix", "caption_suffix",
                "adapter_matches_final_weights", "cuda_not_initialized"}
    if profile["config"]["trial_id"] == "S17":
        required.add("empty_caption_control_exercised")
    require(type(checks) is dict and required == set(checks)
            and all(value is True for value in checks.values()), "AUTO_COMPARISON_CHECKS")
    for key in ["receipt_sha256", "intent_sha256"]:
        values = result.get(key)
        require(type(values) is dict and set(values) == set(ROLES)
                and len(set(values.values())) == 3
                and all(re.fullmatch(r"[a-f0-9]{64}", str(value)) for value in values.values()),
                "AUTO_COMPARISON_ORIGINAL_IDENTITIES")
    require(re.fullmatch(r"[a-f0-9]{64}", str(result.get("interrupted_midpoint_manifest_sha256"))),
            "AUTO_COMPARISON_MIDPOINT")
    require(all(result.get(k) is False for k in ["quality_qualified", "main_app_resume_qualified", "techniques_completed"]),
            "AUTO_COMPARISON_SCOPE")


def run_native_once(command, dispatch_path, log_path, timeout_seconds=480, *,
                    popen=subprocess.Popen, monotonic=time.monotonic, sleep=time.sleep):
    """Claim before spawn; a lost acknowledgment never authorizes another call."""
    dispatch_path, log_path = Path(dispatch_path), Path(log_path)
    require(type(timeout_seconds) is int and 0 < timeout_seconds <= 480, "AUTO_TIMEOUT_SCOPE")
    argv = command["argv"]
    output = Path(argv[argv.index("--output") + 1])
    require(not output.exists() and not output.is_symlink(), "AUTO_ORIGINAL_OUTPUT_EXISTS_STATUS_ONLY")
    require(not dispatch_path.exists() and not dispatch_path.is_symlink(), "AUTO_DISPATCH_EXISTS_STATUS_ONLY")
    probe.write(dispatch_path, {"schema_version": "ltx-autorun-native-dispatch-v1", "command": command,
                               "claimed_at": now(), "timeout_is_status_only": True})
    # The helper's own CUDA/restore protocol owns cancellation. No timeout here
    # sends a signal, terminates a child, creates a replacement or closes custody.
    environment = {**os.environ, **command.get("environment", {})}
    with log_path.open("xb") as log:
        process = popen(argv, cwd=command["cwd"], env=environment, stdout=log,
                        stderr=subprocess.STDOUT, start_new_session=True)
        identity = {"pid": process.pid}
        try:
            identity["start_ticks"] = Path(f"/proc/{process.pid}/stat").read_text().rsplit(")", 1)[1].split()[19]
        except (OSError, IndexError):
            identity["start_ticks"] = None
        probe.write(dispatch_path.with_suffix(".process.json"), identity)
        started = monotonic()
        while process.poll() is None:
            if monotonic() - started >= timeout_seconds:
                probe.write(dispatch_path.with_suffix(".uncertain.json"), {
                    "status_only": True, "identity": identity, "no_signal_or_retry": True})
                raise AutoBlocked("AUTO_ORIGINAL_DRIVER_TIMEOUT_STATUS_ONLY")
            sleep(1)
        return process.returncode


def load_plan(path, expected):
    meta = checked_json(path, expected)
    require(meta.get("schema_version") == SCHEMA and type(meta.get("device")) is int
            and meta["device"] in {0, 4}
            and type(meta.get("max_watch_seconds")) is int and 1 <= meta["max_watch_seconds"] <= 8 * 3600
            and type(meta.get("poll_seconds")) is int and 15 <= meta["poll_seconds"] <= 60,
            "AUTO_ENVELOPE")
    if "absolute_deadline_epoch" in meta:
        require(type(meta["absolute_deadline_epoch"]) in {int, float}
                and math.isfinite(meta["absolute_deadline_epoch"])
                and meta["absolute_deadline_epoch"] > 0, "AUTO_ABSOLUTE_DEADLINE")
    for name in ["deployment_root", "source_root", "run_directory"]:
        value = Path(meta[name])
        require(value.is_absolute() and value.resolve() == value, "AUTO_PATH")
    if meta["device"] == 4:
        require(Path(meta["deployment_root"]) == ROOT, "AUTO_DEPLOYMENT_ROOT")
    else:
        require(Path(meta["source_root"]) == ROOT
                and (Path(meta["deployment_root"]) / ".data/two-a100/applied.json").is_file(),
                "AUTO_DEPLOYMENT_SOURCE_ROOTS")
    require(all(re.fullmatch(r"[a-f0-9]{64}", str(meta.get(key)))
                for key in ["runtime_environment_sha256", "applied_deployment_sha256"]), "AUTO_DEPLOYMENT_PINS")
    required_sources = {"tools/ltx_qualification_autorun.py",
                        "infra/gpu/ltx_campaign_probe.py", "infra/gpu/ltx_resume_compare.py",
                        "infra/gpu/two_a100.py", "ml/native/custody.py"}
    if meta["device"] == 4:
        required_sources.add("infra/gpu/ltx_probe_recovery.py")
    require(type(meta.get("sources")) is dict and required_sources <= set(meta["sources"])
            and all(re.fullmatch(r"[a-f0-9]{64}", str(v)) for v in meta["sources"].values()),
            "AUTO_SOURCE_MANIFEST")
    assert_host_sources(meta)
    resume = comparison.validate_plan(Path(meta["resume_plan_path"]), meta["resume_plan_sha256"])
    assert_host_sources(meta)
    require(device_of(resume) == meta["device"], "AUTO_DEVICE_PLAN_BINDING")
    resume["_external_sha256"] = meta["resume_plan_sha256"]
    require(resume["budgets"]["stage_max_wall_seconds"] == 10800
            and resume["budgets"]["stage_max_retained_bytes"] == 24 * GIB
            and resume["budgets"]["per_operation_executor_wall_seconds"] == 300
            and resume["budgets"]["per_operation_host_status_timeout_seconds"] == 480
            and resume["budgets"]["per_operation_max_output_bytes"] == 8 * GIB,
            "AUTO_FROZEN_BUDGETS")
    require(not Path(resume["host_probe_root"]).exists(), "AUTO_STAGE_EXISTS_STATUS_ONLY")
    resume_prior_scope(meta, resume, Path(meta["run_directory"]))
    for profile in resume["profiles"]:
        for role in ROLES:
            command = command_for(resume, profile, role)
            require(command["cwd"] == meta["source_root"]
                    and command["argv"][0] == str(Path(meta["deployment_root"]) / ".venv/bin/python")
                    and command.get("environment") == {"PYTHONDONTWRITEBYTECODE": "1",
                                                       "PYTHONPATH": meta["source_root"]}, "AUTO_COMMAND_SOURCE")
    meta.update(_resume=resume, _plan_path=str(path), _plan_sha256=expected)
    if meta["device"] == 0:
        require(not any(key in meta for key in ("recovery_plan_path", "recovery_plan_sha256", "_recovery")),
                "AUTO_GPU0_NO_GPU4_RECOVERY")
        meta["_idle_hold"] = validate_idle_hold(meta)
        require(resume["gpu_uuid"] == meta["_idle_hold"]["gpu_uuid"], "AUTO_IDLE_HOLD_UUID")
    else:
        require(not any(key in meta for key in ("idle_hold_plan_path", "idle_hold_plan_sha256")),
                "AUTO_GPU4_NO_IDLE_HOLD")
        from infra.gpu import ltx_probe_recovery as recovery
        meta["_recovery"] = recovery.validate_plan(Path(meta["recovery_plan_path"]), meta["recovery_plan_sha256"])
    if "resource_plan_path" in meta:
        resource = validate_resource_plan(meta)
        meta["_resource"] = resource
    return meta


def validate_idle_hold(meta):
    """Only private pause metadata is read; no service/control is changed."""
    hold = checked_json(meta["idle_hold_plan_path"], meta["idle_hold_plan_sha256"])
    fields = {"schema_version", "deployment_root", "device", "gpu_uuid", "research_profile", "research_record",
              "pause_intent_path", "pause_intent_sha256", "pause_receipt_path", "pause_receipt_sha256",
              "pause_control_path", "pause_control_sha256", "keep_paused_until_explicit_resume",
              "native_prior_profile", "native_prior_record", "old_gpu4_recovery_required"}
    require(type(hold) is dict and set(hold) == fields
            and hold["schema_version"] == IDLE_HOLD_SCHEMA
            and type(hold["device"]) is int and hold["device"] == 0
            and hold["deployment_root"] == meta["deployment_root"]
            and hold["gpu_uuid"] == GPU0_UUID and hold["research_profile"] == GPU0_PROFILE
            and hold["keep_paused_until_explicit_resume"] is True
            and hold["native_prior_profile"] is None and hold["native_prior_record"] is None
            and hold["old_gpu4_recovery_required"] is False, "AUTO_IDLE_HOLD_PLAN")
    evidence = {}
    for name in ("intent", "receipt", "control"):
        path = Path(hold["pause_" + name + "_path"])
        require(path.is_absolute() and path.resolve() == path
                and not any(item.is_symlink() for item in (path, *path.parents)), "AUTO_IDLE_HOLD_PATH")
        private_dir(path.parent)
        evidence[name] = checked_json(path, hold["pause_" + name + "_sha256"])
    intent, receipt, control = (evidence[name] for name in ("intent", "receipt", "control"))
    require(intent["profile"] == receipt["profile"] == GPU0_PROFILE
            and type(intent["device"]) is int and type(receipt["device"]) is int
            and intent["device"] == receipt["device"] == 0
            and intent["gpu_uuid"] == receipt["gpu_uuid"] == GPU0_UUID
            and intent["prior_record"] == hold["research_record"]
            and intent.get("prior_running") is True and intent.get("configuration_preserved") is True
            and intent["capability_id"] == GPU0_CAPABILITY
            and receipt["container_id"] == hold["research_record"]["id"]
            and type(hold["research_record"]["assigned_device"]) is int
            and hold["research_record"]["assigned_device"] == 0
            and all(re.fullmatch(r"[a-f0-9]{64}", str(hold["research_record"].get(key)))
                    for key in ("id", "fingerprint"))
            and all(receipt.get(key) is True for key in ("container_stopped", "configuration_fingerprint_unchanged",
                                                        "cuda_drained", "route_paused"))
            and type(receipt["physical_compute_processes"]) is int
            and receipt["physical_compute_processes"] == 0
            and receipt["route_pause_expires_at"] is None, "AUTO_IDLE_HOLD_PAUSE_PROOF")
    require(set(control) == {"scope", "resource_id", "paused", "unsafe", "reason_code", "expires_at", "updated_at"}
            and control["scope"] == "capability" and control["resource_id"] == GPU0_CAPABILITY
            and control["paused"] is True and control["unsafe"] is False
            and control["reason_code"] == "maintenance" and control["expires_at"] is None
            and type(control["updated_at"]) is str and bool(control["updated_at"]), "AUTO_IDLE_HOLD_CONTROL")
    return {**hold, "_control": control}


def verify_resource_config_identity(case, old_case, device):
    """Require fresh device-bound config bytes and unchanged original semantics."""
    config = case["config"]
    require(type(device) is int and device in {0, 4}
            and config["steps"] == 2 and config["max_wall_seconds"] == 300
            and type(config["physical_device"]) is int and config["physical_device"] == device
            and case["config_digest"] == config["config_digest"]
            and config["config_digest"] == comparison.digest({key: value for key, value in config.items()
                                                              if key != "config_digest"})
            and all(case[key] == config[key] == old_case[key]
                    for key in ["recipe_digest", "matrix_digest"]), "AUTO_RESOURCE_CONFIG")
    if device == 4:
        require(config["config_digest"] == old_case["config_digest"], "AUTO_RESOURCE_CONFIG")
    else:
        # Old GPU4 data is provenance only. This comparison never substitutes
        # for the new GPU0 container, updates, output and custody evidence.
        legacy_config = {**config, "physical_device": 4}
        legacy_digest = comparison.digest({key: value for key, value in legacy_config.items()
                                           if key != "config_digest"})
        require(legacy_digest == old_case["config_digest"]
                and case.get("original_case_config_digest") == old_case["config_digest"]
                and case.get("new_guard_engineering_operation") is True
                and case.get("replaces_or_retries_original_s07_intent") is False,
                "AUTO_RESOURCE_GPU0_SEMANTICS")


def validate_resource_plan(meta):
    resource = checked_json(meta["resource_plan_path"], meta["resource_plan_sha256"])
    device = device_of(meta)
    require(resource.get("schema_version") == "ltx-resource-continuation-plan-v2"
            and type(resource.get("physical_device")) is int
            and resource.get("physical_device") == device and resource.get("case_count") == 13
            and resource.get("native_request_ceiling") == 13
            and resource.get("new_optimizer_update_ceiling") == 26
            and resource.get("stage_wall_ceiling_seconds") == 10800
            and resource.get("stage_output_cap_bytes") == 20 * GIB
            and resource.get("per_case_output_cap_bytes") == 8 * GIB, "AUTO_RESOURCE_PLAN")
    resume = meta["_resume"]
    require(all(resource[k] == resume[k] for k in ["source_commit", "image_digest", "image_record_sha256",
                "image_record_path", "executor_digest", "engine_digest", "source_manifest_digest", "gpu_uuid"]),
            "AUTO_RESOURCE_SOURCE")
    if device == 4:
        require(resource["original_s07"]["native_action_id"] == meta["_recovery"]["native_action_id"]
                and resource["original_s07"]["restoration_record"] == meta["_recovery"]["prior_record"]
                and resource["original_s07"]["reconciliation_receipt_path"] == str(
                    Path(meta["_recovery"]["recovery_root"]) / "restore-receipt.json"), "AUTO_RESOURCE_RECOVERY")
    else:
        require("original_s07" not in resource
                and resource.get("idle_hold_plan_sha256") == meta["idle_hold_plan_sha256"],
                "AUTO_RESOURCE_IDLE_HOLD")
    original = checked_json(resource["source_plan_path"], resource["source_plan_sha256"])
    old_cases = {row["trial_id"]: row for row in original["cases"]}
    base_values, _ = parsed_command(resume["profiles"][0]["commands"]["fresh"])
    base_values.pop("--training-seed")
    records = checked_json(resource["frozen_records_path"], resource["records_sha256"])
    require(comparison.digest(records) == resource["records_digest"], "AUTO_RESOURCE_RECORDS")
    scope = checked_json(resource["authenticated_scope_path"], resource["authenticated_scope_sha256"])
    require(scope["selected_input_digest"] == resource["selected_input_digest"], "AUTO_RESOURCE_INPUT_SCOPE")
    from ml.ltx_lab import campaign
    identities = []
    for case in resource["cases"]:
        config = case["config"]
        campaign.validate_run(config, records)
        verify_resource_config_identity(case, old_cases[case["trial_id"]], device)
        command = case["command"]
        argv = command["argv"]
        values, flags = parsed_command(command)
        expected_values = {**base_values, "--trial": config["trial_id"], "--steps": "2",
                           "--max-wall-seconds": "300", "--output": str(Path(resource["host_probe_root"]) / case["operation_name"])}
        require(values == expected_values and not flags, "AUTO_RESOURCE_COMMAND_CONFIG")
        require(argv[:5] == [str(Path(meta["deployment_root"]) / ".venv/bin/python"), "-B", "-m", "infra.gpu.ltx_campaign_probe", "run"]
                and command["cwd"] == meta["source_root"]
                and command["environment"] == {"PYTHONDONTWRITEBYTECODE": "1", "PYTHONPATH": meta["source_root"]}
                and Path(argv[argv.index("--output") + 1]) == Path(resource["host_probe_root"]) / case["operation_name"]
                and not any(option in argv for option in ["--stop-after-checkpoint", "--resume-from", "--deterministic", "--training-seed"]),
                "AUTO_RESOURCE_COMMAND")
        identities.append(case["trial_id"])
    require(set(identities) == {"S07", "S08", "S09", "S10", "S11", "S12", "S17", "S18", "S19", "S20", "S21", "S22", "S23"}
            and len(identities) == len(set(identities)) == 13, "AUTO_RESOURCE_CASES")
    require(not Path(resource["host_probe_root"]).exists(), "AUTO_STAGE_EXISTS_STATUS_ONLY")
    accounting = resource["stage_accounting"]
    old_root = str(Path(resource["frozen_records_path"]).parents[2])
    require(accounting["counted_retained_roots"] == [old_root, resource["host_probe_root"]]
            and accounting["case_log_directory"] == str(Path(resource["host_probe_root"]) / "logs")
            and accounting["per_admission_total_reservation_bytes"] == 9 * GIB
            and accounting["combined_retained_and_reserved_ceiling_bytes"] == 20 * GIB
            and accounting["all_case_logs_must_remain_inside_counted_roots"] is True,
            "AUTO_RESOURCE_ACCOUNTING")
    reserved = meta.get("original_resource_wall_reserve_seconds", 0)
    active_limit = meta.get("resource_active_wall_seconds", resource["stage_wall_ceiling_seconds"])
    require(type(reserved) is int and reserved >= 0 and type(active_limit) is int
            and 480 <= active_limit and active_limit + reserved <= resource["stage_wall_ceiling_seconds"],
            "AUTO_RESOURCE_ACTIVE_BUDGET")
    for previous in resource["prior_successful_cases_required"]:
        receipt = checked_json(previous["receipt_path"], previous["receipt_sha256"])
        require(receipt["status"] == "completed" and receipt["result_sha256"] == previous["result_sha256"]
                and comparison.file_sha(Path(previous["receipt_path"]).parent / "output/training/result.json") == previous["result_sha256"]
                and receipt["qualification"]["new_updates"] == 2
                and all(receipt["custody"].get(k) is True for k in ["drain_confirmed", "prior_profile_restored"]),
                "AUTO_PRIOR_RESOURCE_CHANGED")
    resource["_external_sha256"] = meta["resource_plan_sha256"]
    return resource


class Runtime:
    """Live effects are centralized here; tests supply an inert fake runtime."""
    def __init__(self, meta, run_dir):
        self.device = device_of(meta)
        self.recovery = None
        if self.device == 4:
            from infra.gpu import ltx_probe_recovery as recovery
            self.recovery = recovery
        self.meta = meta
        self.plan = meta["_resume"]
        self.run_dir = run_dir

    def verify_sources(self):
        assert_host_sources(self.meta)
        resume_prior_scope(self.meta, self.plan, self.run_dir)
        require(checked_json(self.meta["_plan_path"], self.meta["_plan_sha256"])["schema_version"] == SCHEMA,
                "AUTO_PLAN_CHANGED")
        checked_json(self.meta["resume_plan_path"], self.meta["resume_plan_sha256"])
        if device_of(self.meta) == 0:
            require(validate_idle_hold(self.meta) == self.meta["_idle_hold"], "AUTO_IDLE_HOLD_CHANGED")
        if "resource_plan_path" in self.meta:
            checked_json(self.meta["resource_plan_path"], self.meta["resource_plan_sha256"])
            for previous in self.meta["_resource"]["prior_successful_cases_required"]:
                checked_json(previous["receipt_path"], previous["receipt_sha256"])
        for filename, expected in self.meta.get("required_proofs", {}).items():
            checked_json(filename, expected)
        deployment_root = Path(self.meta["deployment_root"])
        checked_json(deployment_root / ".data/runtime-env.json", self.meta["runtime_environment_sha256"])
        checked_json(deployment_root / ".data/two-a100/applied.json", self.meta["applied_deployment_sha256"])
        for relative, expected in self.meta["sources"].items():
            require(not Path(relative).is_absolute() and ".." not in Path(relative).parts, "AUTO_SOURCE_PATH")
            path = Path(self.meta["source_root"] if device_of(self.meta) == 0
                        else self.meta["deployment_root"]) / relative
            require(not path.is_symlink() and probe.file_sha(path) == expected, "AUTO_SOURCE_CHANGED")
        record = checked_json(self.plan["image_record_path"], self.plan["image_record_sha256"])
        require(record["image_digest"] == self.plan["image_digest"], "AUTO_IMAGE_PIN")
        source_root = Path(self.meta["source_root"])
        commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=source_root, text=True, timeout=15).strip()
        clean = subprocess.check_output(["git", "status", "--porcelain=v1", "--untracked-files=normal"],
                                        cwd=source_root, text=True, timeout=15)
        require(commit == self.plan["source_commit"] and not clean, "AUTO_FROZEN_CHECKOUT")
        for relative, expected in record["sources"].items():
            require(probe.file_sha(source_root / relative) == expected, "AUTO_NATIVE_SOURCE_CHANGED")
        require(probe.file_sha(source_root / "infra/gpu/ltx_resume_compare.py") == self.plan["comparator_sha256"],
                "AUTO_COMPARATOR_CHANGED")

    def recovery_status(self):
        require(device_of(self.meta) == 4, "AUTO_GPU0_NO_GPU4_RECOVERY")
        return self.recovery.check(self.meta["_recovery"])

    def restore(self, attempt_dir):
        require(device_of(self.meta) == 4, "AUTO_GPU0_NO_GPU4_RECOVERY")
        return self.recovery.reconcile(self.meta["_recovery"], attempt_dir)

    def current_pause_control(self):
        # The pause remains an operator-owned policy. The scheduler reads it and
        # never resumes, replaces or extends the control.
        from services.api import db, config
        source = Path(self.meta["source_root"])
        require(Path(db.__file__).resolve() == source / "services/api/db.py"
                and Path(config.__file__).resolve() == source / "services/api/config.py"
                and config.DATA_ROOT == Path(self.meta["deployment_root"]) / ".data",
                "AUTO_API_DEPLOYMENT_BINDING")
        with db.transaction() as conn:
            conn.execute("SET TRANSACTION READ ONLY")
            row = conn.execute("SELECT scope,resource_id,paused,unsafe,reason_code,expires_at,updated_at "
                               "FROM operations_controls WHERE scope=%s AND resource_id=%s",
                               ("capability", GPU0_CAPABILITY)).fetchone()
        require(row is not None, "AUTO_IDLE_HOLD_CURRENT_CONTROL")
        return {key: str(value) if key == "updated_at" else value for key, value in dict(row).items()}

    def assert_idle_hold(self, gpu, docker, deployed):
        hold = validate_idle_hold(self.meta)
        require(hold == self.meta["_idle_hold"], "AUTO_IDLE_HOLD_CHANGED")
        require(self.current_pause_control() == hold["_control"], "AUTO_IDLE_HOLD_CURRENT_CONTROL")
        record = deployed["cells"].get(GPU0_PROFILE)
        require(record == hold["research_record"], "AUTO_IDLE_HOLD_RESEARCH_CHANGED")
        gpu.attest_clone(GPU0_PROFILE, docker.inspect(record["id"]), record)
        require(all(gpu.CELLS[key].device != 0 or docker.inspect(value["id"])["State"]["Running"] is False
                    for key, value in deployed["cells"].items()), "AUTO_GPU0_NOT_COLD")
        uuid = subprocess.check_output(["nvidia-smi", "-i", "0", "--query-gpu=uuid",
                    "--format=csv,noheader"], text=True, timeout=10).strip()
        require(uuid == hold["gpu_uuid"], "AUTO_IDLE_HOLD_PHYSICAL_UUID")
        guard = probe.assert_pre_eviction_contexts(docker, None, device=0)
        require(guard["device"] == 0 and type(guard["device"]) is int
                and guard["local_proc_namespace_used"] is False, "AUTO_IDLE_HOLD_PHYSICAL_GUARD")
        gpu.drained(0)
        require(gpu.hardware(0) >= 73728, "AUTO_IDLE_HOLD_FREE_MEMORY")
        gpu.idle(0)

    def idle_hold_status(self):
        require(device_of(self.meta) == 0, "AUTO_IDLE_HOLD_DEVICE")
        return {"status": "ready" if self.native_ready() else "blocked_foreign",
                "device": 0, "gpu4_recovery_required": False, "dispatch": False}

    def native_ready(self):
        assert_host_sources(self.meta)
        device = device_of(self.meta)
        if device == 0:
            require(validate_idle_hold(self.meta) == self.meta["_idle_hold"], "AUTO_IDLE_HOLD_CHANGED")
        gpu = probe._deployment(Path(self.meta["deployment_root"]))
        assert_host_sources(self.meta, gpu)
        docker = gpu.Docker()
        try:
            with gpu.exclusive():
                image_record = checked_json(self.plan["image_record_path"], self.plan["image_record_sha256"])
                image = docker.call("GET", "/images/" + self.plan["image_digest"] + "/json")
                require(image["Id"] == self.plan["image_digest"]
                        and image["Config"]["Labels"].get(probe.LABEL) == image_record["recipe_digest"],
                        "AUTO_NATIVE_IMAGE_UNAVAILABLE")
                deployed = gpu.applied(docker)
                gpu.assert_activation_faults_clear(device)
                require(not gpu.foreign_allocations(docker, device, {r["id"] for r in deployed["cells"].values()}),
                        "AUTO_FOREIGN_ALLOCATION")
                if device == 0:
                    self.assert_idle_hold(gpu, docker, deployed)
                    return True
                active = [(key, value) for key, value in deployed["cells"].items()
                          if gpu.CELLS[key].device == 4 and docker.inspect(value["id"])["State"]["Running"]]
                original = self.meta["_recovery"]
                require(len(active) == 1 and active[0][0] == original["prior_profile"]
                        and active[0][1] == original["prior_record"], "AUTO_PRIOR_PROFILE_CHANGED")
                gpu.attest_clone(active[0][0], docker.inspect(active[0][1]["id"]), active[0][1])
                probe.assert_pre_eviction_contexts(docker, active[0][1]["id"])
                gpu.idle(4)
            return True
        except (BlockingIOError, RuntimeError, ValueError, AutoBlocked) as error:
            code = str(error)
            waitable = {"AUTO_FOREIGN_ALLOCATION", "PROBE_FOREIGN_PHYSICAL_CONTEXT_BEFORE_EVICTION"}
            if isinstance(error, BlockingIOError) or code in waitable or code.startswith("Drain "):
                return False
            raise
        finally:
            docker.client.close()

    def execute(self, command, dispatch, log, timeout):
        return run_native_once(command, dispatch, log, timeout)

    def inspect_operation(self, profile, role):
        self.assert_host_custody(Path(self.plan["host_probe_root"]) / profile["operations"][role], role == "interrupted")
        return comparison.inspect_operation(Path(self.plan["host_probe_root"]), profile["operations"][role],
                                            role, profile, self.plan)

    def assert_host_custody(self, directory, interrupted=False):
        assert_host_sources(self.meta)
        custody = probe.load(directory / "custody-intent.json")
        intent = probe.load(directory / "inputs/intent.json")
        device = device_of(self.meta)
        expected = self.meta["_recovery"] if device == 4 else {
            "prior_profile": None, "prior_record": None}
        require(custody["prior_profile"] == expected["prior_profile"]
                and custody["prior_record"] == expected["prior_record"]
                and custody["native_action_id"] == intent["native_action_id"]
                and type(intent["device"]) is int and intent["device"] == device
                and custody["intent_sha256"] == probe.file_sha(directory / "inputs/intent.json")
                and type(custody["physical_context_guard"]["device"]) is int
                and custody["physical_context_guard"]["device"] == device
                and custody["physical_context_guard"]["local_proc_namespace_used"] is False,
                "AUTO_ORIGINAL_PROFILE_CUSTODY")
        if device == 0:
            require(type(custody.get("device")) is int and custody["device"] == 0,
                    "AUTO_GPU0_CUSTODY_DEVICE")
        gpu = probe._deployment(Path(self.meta["deployment_root"]))
        assert_host_sources(self.meta, gpu)
        docker = gpu.Docker()
        try:
            ident = probe.load(directory / "container.json")
            row = docker.inspect(ident["id"])
            require(ident["native_action_id"] == intent["native_action_id"]
                    and row["Image"] == self.plan["image_digest"] and row["State"]["Running"] is False
                    and row["State"]["ExitCode"] == (2 if interrupted else 0)
                    and row["Config"]["Labels"].get(probe.LABEL) == ident["native_action_id"]
                    and len(row["HostConfig"]["DeviceRequests"]) == 1, "AUTO_NATIVE_CONTAINER")
            request = row["HostConfig"]["DeviceRequests"][0]
            require(request["Driver"] == "nvidia" and request["DeviceIDs"] == [str(device)]
                    and type(request["Count"]) is int and request["Count"] == 0
                    and request["Capabilities"] == [["gpu"]]
                    and request.get("Options") in (None, {}), "AUTO_NATIVE_CONTAINER")
            if device == 0:
                require(type(ident.get("device")) is int and ident["device"] == 0,
                        "AUTO_GPU0_CONTAINER_DEVICE")
                self.assert_idle_hold(gpu, docker, gpu.applied(docker))
        finally:
            docker.client.close()

    def inspect_resource(self, case):
        resource = self.meta["_resource"]
        directory = Path(resource["host_probe_root"]) / case["operation_name"]
        self.assert_host_custody(directory)
        config_raw = comparison.private_bytes(directory / "inputs/config.json")
        require(config_raw == probe.packed(case["config"]), "AUTO_RESOURCE_CONFIG_BYTES")
        receipt = probe.load(directory / "receipt.json")
        intent = probe.load(directory / "inputs/intent.json")
        child = probe.load(directory / "output/child-receipt.json")
        native = probe.load(directory / "output/container-receipt.json")
        intent_sha = probe.file_sha(directory / "inputs/intent.json")
        require(receipt["status"] == child["state"] == native["state"] == "completed"
                and receipt["intent_sha256"] == child["intent_sha256"] == native["intent_sha256"] == intent_sha
                and all(native[k] is True for k in ["child_reaped", "cuda_synchronized_before_exit", "mutex_held_through_cuda_drain"])
                and native["forced_termination"] is False, "AUTO_RESOURCE_CUDA_CUSTODY")
        require(all(intent[k] == resource[k] == receipt[k] for k in ["image_digest", "executor_digest", "engine_digest", "gpu_uuid"])
                and type(intent["device"]) is int and type(receipt["device"]) is int
                and intent["device"] == receipt["device"] == device_of(self.meta)
                and intent["source_manifest_digest"] == resource["source_manifest_digest"]
                and all(intent[k] == receipt[k] == case[k] for k in ["config_digest", "recipe_digest", "matrix_digest", "trial_id", "steps"])
                and intent.get("resume_checkpoint") is None and intent.get("stop_after_checkpoint") is False,
                "AUTO_RESOURCE_RECEIPT_PINS")
        scope = probe.load(directory / "inputs/dataset-input-scope.json")
        cleanup = probe.load(directory / "dataset-input-cleanup.json")
        require(scope["selected_input_digest"] == resource["selected_input_digest"]
                and scope["snapshot_video_files"] == 4 and scope["test_records_opened"] is False
                and scope["sealed_test_media_accessed"] is False and scope["archive_opened"] is False
                and scope["pose_files_opened"] == scope["reference_images_opened"] == 0
                and cleanup["snapshot_removed"] is True and cleanup["original_drain_confirmed"] is True,
                "AUTO_RESOURCE_INPUT_CLEANUP")
        require(all(receipt["custody"].get(k) is True for k in ["mutex_held_through_cuda_drain", "drain_confirmed", "prior_profile_restored"]),
                "AUTO_RESOURCE_RESTORATION")
        result_path = directory / "output/training/result.json"
        result = probe.load(result_path)
        training = result["training"]
        require(probe.file_sha(result_path) == receipt["result_sha256"]
                and child.get("result_sha256") == receipt["result_sha256"]
                and result["config_digest"] == case["config_digest"]
                and result["dataset_digest"] == resource["dataset_manifest_digest"]
                and type(result["physical_device"]) is int
                and result["physical_device"] == device_of(self.meta)
                and result["physical_uuid"] == resource["gpu_uuid"]
                and training["updates"] == training["optimizer_steps"] == training["new_updates"] == 2
                and len(training["grad_norms"]) == 2
                and all(type(v) is float and math.isfinite(v) and v > 0 for v in training["grad_norms"])
                and type(training["adapter_delta_l2"]) is float
                and math.isfinite(training["adapter_delta_l2"]) and training["adapter_delta_l2"] > 0
                and result["adapter_sha256"] == probe.file_sha(directory / "output/training/adapter_model.safetensors")
                and receipt["qualification"]["all_finite"] is True
                and receipt["qualification"]["adapter_sha256"] == result["adapter_sha256"]
                and all(probe.packed(receipt["qualification"][k]) == probe.packed(training[k])
                        for k in ["updates", "new_updates", "grad_norms", "adapter_delta_l2", "trainable_parameters"])
                and receipt["quality_qualified"] is receipt["techniques_completed"] is False,
                "AUTO_RESOURCE_REAL_UPDATES")
        return {"trial_id": case["trial_id"], "config_digest": case["config_digest"], "new_updates": 2,
                "receipt_sha256": probe.file_sha(directory / "receipt.json"), "adapter_sha256": result["adapter_sha256"]}

    def compare(self, profile, log):
        output = self.run_dir / (profile["id"] + "-comparison.json")
        name = "tulshe-ltx-cpu-" + self.meta["_plan_sha256"][:12] + "-" + profile["id"]
        argv = ["docker", "run", "--rm", "--name", name,
                "--label", "com.tulshe.ltx-qualification-auto=" + self.meta["_plan_sha256"],
                "--network", "none", "--read-only", "--cap-drop", "ALL",
                "--security-opt", "no-new-privileges", "--pids-limit", "128", "--memory", "8g", "--cpus", "2",
                "--user", f"{os.getuid()}:{os.getgid()}", "--env", "NVIDIA_VISIBLE_DEVICES=void",
                "--env", "CUDA_VISIBLE_DEVICES=", "--env", "PYTHONPATH=/checks", "--env", "PYTHONDONTWRITEBYTECODE=1",
                "--tmpfs", f"/tmp:rw,noexec,nosuid,nodev,size=1g,mode=0700,uid={os.getuid()},gid={os.getgid()}",
                "--mount", f"type=bind,source={self.meta['source_root']},target=/checks,readonly",
                "--mount", f"type=bind,source={self.plan['host_probe_root']},target=/operations,readonly",
                "--mount", f"type=bind,source={self.meta['resume_plan_path']},target=/plan.json,readonly",
                "--mount", f"type=bind,source={self.run_dir},target=/results",
                "--workdir", "/checks", "--entrypoint", "/opt/ltx/bin/python", self.plan["image_digest"],
                "-B", "-m", "infra.gpu.ltx_resume_compare", "--root", "/operations", "--plan", "/plan.json",
                "--expected-plan-sha256", self.meta["resume_plan_sha256"], "--profile", profile["id"],
                "--output", "/results/" + output.name]
        probe.write(self.run_dir / (profile["id"] + "-comparison-dispatch.json"),
                    {"command": argv, "gpu_device_requests": 0})
        with log.open("xb") as stream:
            # This CPU-only process never takes a GPU lease. Its immutable
            # dispatch is retained; a coordinator restart cannot submit it again.
            process = subprocess.Popen(argv, stdout=stream, stderr=subprocess.STDOUT, start_new_session=True)
            started = time.monotonic()
            while process.poll() is None:
                require(time.monotonic() - started < 180, "AUTO_CPU_COMPARISON_TIMEOUT_STATUS_ONLY")
                time.sleep(1)
        require(process.returncode == 0, "AUTO_CPU_COMPARISON_FAILED")
        return probe.load(output)


class Runner:
    def __init__(self, plan, run_dir, runtime, *, clock=time.monotonic, sleep=time.sleep,
                 wall_clock=time.time):
        self.plan = plan
        self.device = device_of(plan)
        self.resume = plan["_resume"]
        self.run_dir = Path(run_dir)
        self.prior_resume_roots, self.prior_resume_wall = resume_prior_scope(plan, self.resume, self.run_dir)
        self.runtime = runtime
        self.clock = clock
        self.wall_clock = wall_clock
        self.sleep = sleep
        self.started = clock()
        self.ops = 0
        self.interrupted = 0
        self.qualified_profiles = []
        self.resources = []

    def status(self, status, **extra):
        atomic_status(self.run_dir, {"schema_version": "ltx-qualification-autorun-status-v1", "status": status,
                      "physical_device": self.device,
                      "updated_at": now(), "native_operations_finished": self.ops,
                      "expected_failed_interruptions_verified": self.interrupted,
                      "broader_profiles_verified": self.qualified_profiles,
                      "resource_cases_verified": self.resources,
                      "human_reviews_supplied": 0, "T0_T9_completed_by_runner": 0,
                      "main_app_resume_qualified": False, "release_qualified": False, **extra})

    def remaining(self):
        remaining = self.plan["max_watch_seconds"] - (self.clock() - self.started)
        if "absolute_deadline_epoch" in self.plan:
            deadline = self.plan["absolute_deadline_epoch"]
            require(type(deadline) in {int, float} and math.isfinite(deadline) and deadline > 0,
                    "AUTO_ABSOLUTE_DEADLINE")
            remaining = min(remaining, deadline - self.wall_clock())
        return remaining

    def resume_elapsed(self, stage_started):
        return self.prior_resume_wall + self.clock() - stage_started

    def wait(self, status):
        require(self.remaining() > 0, "AUTO_WATCH_WINDOW_EXPIRED")
        require(not (self.run_dir / "STOP").exists(), "AUTO_STOP_REQUESTED")
        self.status(status)
        self.sleep(min(self.plan["poll_seconds"], self.remaining()))

    def run(self):
        require(not (self.run_dir / "started.json").exists(), "AUTO_RUN_EXISTS_STATUS_ONLY")
        probe.write(self.run_dir / "started.json", {"plan_sha256": self.plan["_plan_sha256"],
                    "started_at": now(), "max_watch_seconds": self.plan["max_watch_seconds"],
                    "restart_policy": "status-only; no automatic resubmission"})
        try:
            require(self.remaining() > 0, "AUTO_WATCH_WINDOW_EXPIRED")
            if self.device == 4:
                while True:
                    require(self.remaining() > 0, "AUTO_WATCH_WINDOW_EXPIRED")
                    self.runtime.verify_sources()
                    state = self.runtime.recovery_status()
                    if state["status"] == "already_restored":
                        break
                    if state["status"] == "ready":
                        attempts = Path(self.plan["_recovery"]["recovery_root"]) / "attempts"
                        result = self.runtime.restore(attempts / self.run_dir.name)
                        require(result.get("original_profile_restored") is True, "AUTO_RESTORATION_UNCONFIRMED")
                        break
                    require(state["status"] == "blocked_foreign", "AUTO_RECOVERY_STATUS_ONLY")
                    self.wait("waiting_for_original_story_restoration")
            else:
                require("_idle_hold" in self.plan and "_recovery" not in self.plan,
                        "AUTO_GPU0_NO_GPU4_RECOVERY")
                self.runtime.verify_sources()
            while not self.runtime.native_ready():
                self.wait("waiting_for_owned_gpu" + str(self.device))
            require(self.remaining() >= 480, "AUTO_TIME_CEILING")
            require(not (self.run_dir / "STOP").exists(), "AUTO_STOP_REQUESTED")
            self.runtime.verify_sources()
            parent = Path(self.resume["host_probe_root"])
            resume_roots = [parent, self.run_dir, *self.prior_resume_roots]
            require_capacity(used_bytes(resume_roots), self.prior_resume_wall, self.remaining(), self.resume)
            private_dir(parent, create=True)
            probe.write(parent / "autorun-stage-intent.json", {
                "plan_sha256": self.resume["_external_sha256"], "execution_plan_sha256": self.plan["_plan_sha256"],
                "physical_device": self.device,
                "started_at": now(), "maximum_native_operations": self.resume["maximum_native_operations"],
                "expected_new_updates": self.resume["expected_new_updates"], "budgets": self.resume["budgets"],
                **({"prior_retained_roots_counted": [str(path) for path in self.prior_resume_roots],
                    "prior_stage_wall_seconds_counted": self.prior_resume_wall}
                   if self.prior_resume_roots else {})})
            stage_started = self.clock()
            for profile in self.resume["profiles"]:
                for role in ROLES:
                    while not self.runtime.native_ready():
                        require_capacity(used_bytes(resume_roots), self.resume_elapsed(stage_started), self.remaining(), self.resume)
                        self.wait("waiting_for_owned_gpu" + str(self.device))
                    self.runtime.verify_sources()
                    require(not (self.run_dir / "STOP").exists(), "AUTO_STOP_REQUESTED")
                    require_capacity(used_bytes(resume_roots), self.resume_elapsed(stage_started), self.remaining(), self.resume)
                    require(self.ops < self.resume["maximum_native_operations"], "AUTO_OPERATION_CEILING")
                    name = profile["operations"][role]
                    self.status("native_operation_running", profile=profile["id"], role=role)
                    code = self.runtime.execute(command_for(self.resume, profile, role),
                        self.run_dir / (name + "-dispatch.json"), self.run_dir / (name + ".log"), 480)
                    require((code != 0) if role == "interrupted" else code == 0, "AUTO_UNEXPECTED_NATIVE_EXIT")
                    # Actual committed evidence, not stdout or the exit code,
                    # establishes a planned interruption and restored custody.
                    self.runtime.inspect_operation(profile, role)
                    self.ops += 1
                    self.interrupted += int(role == "interrupted")
                self.runtime.verify_sources()
                require(self.resume_elapsed(stage_started) + 180 <= self.resume["budgets"]["stage_max_wall_seconds"]
                        and self.remaining() >= 180, "AUTO_TIME_CEILING")
                result = self.runtime.compare(profile, self.run_dir / (profile["id"] + "-comparison.log"))
                require(self.resume_elapsed(stage_started) <= self.resume["budgets"]["stage_max_wall_seconds"]
                        and self.remaining() >= 0, "AUTO_TIME_CEILING")
                verify_comparison(result, self.resume, profile)
                self.qualified_profiles.append(profile["id"])
                require(used_bytes(resume_roots) <= self.resume["budgets"]["stage_max_retained_bytes"], "AUTO_STORAGE_CEILING")
            require(self.ops == self.resume["maximum_native_operations"], "AUTO_OPERATION_COUNT")
            require(self.remaining() >= 0, "AUTO_TIME_CEILING")
            if "_resource" in self.plan:
                self.run_resources()
            require(self.remaining() >= 0, "AUTO_TIME_CEILING")
            remaining_gates = ["independent_source_timing_reviews", "qualified_camera_metric", "powered_cohort",
                               "campaign_runner_and_T0_T9", "blinded_review_and_distribution"]
            if "_resource" not in self.plan:
                remaining_gates.insert(3, "resource_continuation")
            self.status("engineering_sequence_complete_other_gates_pending",
                        **({"gpu4_recovery_modified": False, "research_automatically_resumed": False}
                           if self.device == 0 else {}),
                        native_completed_operations=self.ops - self.interrupted,
                        new_updates_verified=8 * len(self.qualified_profiles) + 2 * len(self.resources),
                        remaining_gates=remaining_gates)
        except BaseException as error:
            code = str(error)
            if not re.fullmatch(r"[A-Z][A-Z0-9_]{0,99}", code):
                code = "AUTO_INVALID_EVIDENCE_OR_RUNTIME"
            self.status("stopped_without_automatic_retry", error_code=code, original_operations_status_only=True)
            raise

    def run_resources(self):
        resource = self.plan["_resource"]
        parent = Path(resource["host_probe_root"])
        require(not (self.run_dir / "STOP").exists(), "AUTO_STOP_REQUESTED")
        private_dir(parent, create=True)
        log_directory = Path(resource.get("stage_accounting", {}).get("case_log_directory", str(parent / "logs")))
        require(log_directory == parent / "logs", "AUTO_RESOURCE_LOG_SCOPE")
        private_dir(log_directory, create=True)
        probe.write(parent / "autorun-stage-intent.json", {"plan_sha256": resource["_external_sha256"],
                    "execution_plan_sha256": self.plan["_plan_sha256"], "started_at": now(),
                    "physical_device": self.device,
                    "maximum_native_operations": 13, "expected_new_updates": 26})
        stage_started = self.clock()
        budget = {"budgets": {"stage_max_retained_bytes": resource["stage_output_cap_bytes"],
                               "stage_max_wall_seconds": self.plan.get("resource_active_wall_seconds", resource["stage_wall_ceiling_seconds"])}}
        # Count the previous successful/failed resource records as well as this
        # continuation and coordinator logs under the original resource ceiling.
        roots = [Path(resource["frozen_records_path"]).parents[2], parent, self.run_dir,
                 *self.prior_resume_roots]
        for case in resource["cases"]:
            while not self.runtime.native_ready():
                require_capacity(used_bytes(roots), self.clock() - stage_started, self.remaining(), budget)
                self.wait("waiting_for_owned_gpu" + str(self.device))
            self.runtime.verify_sources()
            require(not (self.run_dir / "STOP").exists(), "AUTO_STOP_REQUESTED")
            require_capacity(used_bytes(roots), self.clock() - stage_started, self.remaining(), budget)
            name = case["operation_name"]
            self.status("resource_operation_running", trial_id=case["trial_id"])
            code = self.runtime.execute(case["command"], self.run_dir / (name + "-dispatch.json"),
                                        log_directory / (name + ".log"), 480)
            require(code == 0, "AUTO_RESOURCE_NATIVE_EXIT")
            evidence = self.runtime.inspect_resource(case)
            probe.write(self.run_dir / (name + "-verification.json"), evidence)
            self.ops += 1
            self.resources.append(case["trial_id"])
            require(used_bytes(roots) <= resource["stage_output_cap_bytes"]
                    and self.clock() - stage_started <= budget["budgets"]["stage_max_wall_seconds"]
                    and self.remaining() >= 0, "AUTO_RESOURCE_CEILING")
        require(len(self.resources) == resource["native_request_ceiling"], "AUTO_RESOURCE_COUNT")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--expected-plan-sha256", required=True)
    parser.add_argument("--check-only", action="store_true")
    args = parser.parse_args(argv)
    os.umask(0o077)
    plan = load_plan(args.plan, args.expected_plan_sha256)
    run_dir = Path(plan["run_directory"])
    if args.check_only:
        runtime = Runtime(plan, run_dir)
        runtime.verify_sources()
        readiness = {"idle_hold": runtime.idle_hold_status()} if device_of(plan) == 0 else {
            "recovery": runtime.recovery_status()}
        print(json.dumps({"plan_valid": True, "device": device_of(plan), **readiness, "dispatch": False}))
        return 0
    private_dir(run_dir, create=True)
    runner = Runner(plan, run_dir, Runtime(plan, run_dir))
    try:
        runner.run()
    except Exception as error:
        print(json.dumps({"status": "stopped_without_automatic_retry", "error_class": type(error).__name__}))
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
