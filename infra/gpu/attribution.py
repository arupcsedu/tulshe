"""Bounded process observations and opt-in, process-local CUDA kernel tracing.

Sampling is never reported as kernel time. Kernel tracing is intended for one
exclusive native attempt, not individual requests in a batching engine. No model
is imported and no GPU work is started by importing this module or observing.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from contextlib import AbstractContextManager
import csv
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation, ROUND_CEILING
import hashlib
import json
import math
import os
from pathlib import Path
import re
import subprocess
import tempfile
import threading
import time
import uuid


class AttributionError(ValueError):
    pass


def require(condition, code):
    if not condition:
        raise AttributionError(code)


def finite(value, minimum=0, maximum=1e18):
    return type(value) in {int, float} and math.isfinite(value) and minimum <= value <= maximum


def gpu_uuid(value):
    require(isinstance(value, str) and value.startswith("GPU-"), "PHYSICAL_GPU_UUID_REQUIRED")
    try:
        normalized = "GPU-" + str(uuid.UUID(value[4:]))
    except ValueError:
        raise AttributionError("PHYSICAL_GPU_UUID_REQUIRED") from None
    require(value == normalized, "PHYSICAL_GPU_UUID_REQUIRED")
    return normalized


def attempt_id(value):
    require(isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,128}", value), "ATTEMPT_ID")
    return value


def host_clock_id():
    value = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
    require(str(uuid.UUID(value)) == value, "HOST_CLOCK_ID")
    return value


@dataclass(frozen=True)
class ProcessIdentity:
    pid: int
    start_ticks: int


def process_identity(pid, proc_root=Path("/proc")):
    """Read kernel identity without inspecting command lines or environment."""
    require(type(pid) is int and pid > 0, "PROCESS_ID")
    try:
        text = (Path(proc_root) / str(pid) / "stat").read_text()
        fields = text[text.rindex(")") + 2:].split()
        if fields[0] == "Z":
            return None
        return ProcessIdentity(pid, int(fields[19]))
    except (FileNotFoundError, ProcessLookupError):
        return None
    except (ValueError, IndexError, PermissionError):
        raise AttributionError("PROCESS_IDENTITY_UNAVAILABLE") from None


def process_tree(root, proc_root=Path("/proc")):
    require(process_identity(root.pid, proc_root) == root, "PROCESS_IDENTITY_CHANGED")
    entries = list(Path(proc_root).glob("[0-9]*"))
    require(len(entries) <= 32768, "PROCESS_SCAN_LIMIT")
    processes = {}
    for entry in entries:
        try:
            text = (entry / "stat").read_text()
            fields = text[text.rindex(")") + 2:].split()
            if fields[0] != "Z":
                processes[int(entry.name)] = (int(fields[1]), ProcessIdentity(int(entry.name), int(fields[19])))
        except (FileNotFoundError, ProcessLookupError):
            continue
        except (PermissionError, ValueError, IndexError):
            raise AttributionError("PROCESS_TREE_INCOMPLETE") from None
    selected = {root.pid: root}
    changed = True
    while changed:
        changed = False
        for pid, (parent, identity) in processes.items():
            if pid not in selected and parent in selected:
                selected[pid] = identity
                changed = True
    require(process_identity(root.pid, proc_root) == root, "PROCESS_IDENTITY_CHANGED")
    return selected


def union_seconds(intervals):
    """Union intervals; overlapping streams/windows must not be charged twice."""
    converted = []
    for start, end in intervals:
        valid = lambda value: value.is_finite() and 0 <= value <= Decimal("1e18") if isinstance(value, Decimal) else finite(value)
        require(valid(start) and valid(end) and end >= start, "INTERVAL")
        converted.append((Decimal(str(start)), Decimal(str(end))))
    intervals = sorted(converted)
    total = Decimal(0)
    current = None
    for start, end in intervals:
        if current is None:
            current = [start, end]
        elif start <= current[1]:
            current[1] = max(current[1], end)
        else:
            total += current[1] - current[0]
            current = [start, end]
    if current:
        total += current[1] - current[0]
    return float(total)


def nvidia_snapshot(devices):
    """Read-only nvidia-smi queries. Missing values remain unknown, never zero."""
    devices = {gpu_uuid(value) for value in devices}
    def query(fields):
        result = subprocess.run(["nvidia-smi", fields, "--format=csv,noheader,nounits"],
                                capture_output=True, text=True, check=True, timeout=3)
        require(len(result.stdout) <= 1048576, "TELEMETRY_SIZE")
        return list(csv.reader(result.stdout.splitlines(), skipinitialspace=True))
    def number(value):
        if value.strip() in {"N/A", "[N/A]", "[Not Supported]"}:
            return None
        result = float(value)
        require(finite(result), "TELEMETRY_VALUE")
        return result
    readings = {}
    for row in query("--query-gpu=uuid,memory.used,memory.total,power.draw,utilization.gpu"):
        require(len(row) == 5, "TELEMETRY_FORMAT")
        if row[0] in devices:
            readings[row[0]] = dict(zip(["used_mib", "total_mib", "power_watts", "device_utilization_percent"], map(number, row[1:])))
            utilization = readings[row[0]]["device_utilization_percent"]
            require(utilization is None or utilization <= 100, "TELEMETRY_VALUE")
    require(set(readings) == devices, "GPU_IDENTITY_MISSING")
    processes = []
    for row in query("--query-compute-apps=gpu_uuid,pid,used_memory"):
        require(len(row) == 3, "TELEMETRY_FORMAT")
        if row[0] in devices:
            processes.append({"gpu_uuid": row[0], "pid": int(row[1]), "used_mib": number(row[2])})
    return {"devices": readings, "processes": processes}


class Observation(AbstractContextManager):
    """Monitor a host PID tree during an externally controlled attempt window.

    Process VRAM is attributed only to identity-verified target processes. Other
    compute PIDs are counted without collecting their names. A process can serve
    multiple requests, so these samples alone never prove per-request work.
    """
    def __init__(self, ident, devices, root_process, *, interval=0.5, max_seconds=1800,
                 probe=nvidia_snapshot, tree=process_tree, identity=process_identity, clock=time.monotonic):
        self.attempt_id = attempt_id(ident)
        self.devices = tuple(gpu_uuid(value) for value in devices)
        require(self.devices and len(set(self.devices)) == len(self.devices) <= 8, "GPU_SET")
        require(isinstance(root_process, ProcessIdentity), "PROCESS_IDENTITY")
        require(finite(interval, 0.1, 10) and finite(max_seconds, interval, 7200), "OBSERVATION_BOUND")
        require(max_seconds / interval <= 20000, "OBSERVATION_SAMPLE_LIMIT")
        self.root = root_process
        self.interval, self.max_seconds = interval, max_seconds
        self.probe, self.tree, self.identity, self.clock = probe, tree, identity, clock
        self.samples, self.errors = [], Counter()
        self.outcome = "success"
        self.stop = threading.Event()
        self.result = None

    def sample(self):
        require(self.identity(self.root.pid) == self.root, "PROCESS_IDENTITY_CHANGED")
        before = self.tree(self.root)
        reading = self.probe(self.devices)
        require(set(reading["devices"]) == set(self.devices), "GPU_IDENTITY_MISSING")
        require(self.identity(self.root.pid) == self.root, "PROCESS_IDENTITY_CHANGED")
        target, other = [], set()
        for row in reading["processes"]:
            require(row["gpu_uuid"] in self.devices and type(row["pid"]) is int, "TELEMETRY_IDENTITY")
            expected = before.get(row["pid"])
            if expected is not None:
                require(self.identity(row["pid"]) == expected, "PROCESS_IDENTITY_CHANGED")
                target.append(row)
            else:
                other.add(row["pid"])
        self.samples.append({"elapsed_seconds": self.clock() - self.started, "devices": reading["devices"],
                             "target_processes": target, "other_compute_process_count": len(other)})

    def __enter__(self):
        self.started = self.clock()
        self.sample()
        def poll():
            while not self.stop.wait(self.interval):
                if self.clock() - self.started >= self.max_seconds:
                    self.errors["OBSERVATION_DEADLINE"] += 1
                    break
                try:
                    self.sample()
                except Exception as error:
                    self.errors[error.args[0] if isinstance(error, AttributionError) else type(error).__name__] += 1
                    if isinstance(error, AttributionError) and error.args[0] == "PROCESS_IDENTITY_CHANGED":
                        break
        self.thread = threading.Thread(target=poll, daemon=True, name="gpu-attribution")
        self.thread.start()
        return self

    def __exit__(self, kind, value, traceback):
        self.stop.set()
        self.thread.join(timeout=7)
        if self.thread.is_alive():
            self.errors["OBSERVER_JOIN_TIMEOUT"] += 1
        ended = self.clock()
        samples = list(self.samples)
        timestamps = [0.0, *[sample["elapsed_seconds"] for sample in samples], ended - self.started]
        gaps = [later - earlier for earlier, later in zip(timestamps, timestamps[1:])]
        peaks = {}
        for device in self.devices:
            totals = []
            for sample in samples:
                values = [p["used_mib"] for p in sample["target_processes"] if p["gpu_uuid"] == device]
                if values and all(v is not None for v in values):
                    totals.append(sum(values))
            peaks[device] = max(totals, default=None)
        self.result = {
            "schema_version": "1.0.0", "attempt_id": self.attempt_id,
            "outcome": "failed" if kind else self.outcome, "gpu_uuids": list(self.devices),
            "clock_id": host_clock_id(),
            "root_process": {"pid": self.root.pid, "start_ticks": self.root.start_ticks},
            "started_monotonic": self.started, "finished_monotonic": ended,
            "window_seconds": ended - self.started, "sample_count": len(samples),
            "coverage": {"status": "partial" if self.errors else "sampled",
                         "maximum_gap_seconds": max(gaps, default=None),
                         "configured_interval_seconds": self.interval,
                         "no_kernel_coverage_claim": True},
            "sample_errors": dict(self.errors), "sampled_peak_target_process_reported_mib": peaks,
            "other_compute_processes_observed": any(s["other_compute_process_count"] for s in samples),
            "kernel_gpu_seconds": None, "kernel_time_status": "unsupported_by_sampling",
            "sample_scope": "Identity-verified PID tree; process scope may include batched/shared requests. Peaks sum process-reported VRAM at sample instants; shared/IPC allocations may overlap. Device power/utilization are not attributed to the attempt.",
            "samples": samples, "production_qualified": False,
        }
        return False


def summarize_kernel_trace(trace, device_map, ident):
    """Aggregate actual Kineto kernel events; the caller binds an exclusive span."""
    ident = attempt_id(ident)
    require(isinstance(trace, dict) and isinstance(trace.get("traceEvents"), list), "TRACE_FORMAT")
    events = trace["traceEvents"]
    require(len(events) <= 500000, "TRACE_EVENT_LIMIT")
    require(all(isinstance(event, dict) for event in events), "TRACE_FORMAT")
    require(device_map and all(type(index) is int and index >= 0 for index in device_map), "TRACE_DEVICE_MAP")
    require(len(set(device_map.values())) == len(device_map), "TRACE_DEVICE_MAP")
    for value in device_map.values():
        gpu_uuid(value)
    spans = [e for e in events if e.get("cat") == "user_annotation" and e.get("name") == "tulshe.attempt." + ident and e.get("ph") == "X"]
    require(len(spans) == 1, "TRACE_ATTEMPT_SPAN")
    span = spans[0]
    require(finite(span.get("ts")) and finite(span.get("dur")), "TRACE_TIME")
    begin = Decimal(str(span["ts"]))
    end = begin + Decimal(str(span["dur"]))
    intervals = defaultdict(list)
    total = Decimal(0)
    kernels = 0
    for event in events:
        if event.get("cat") != "kernel":
            continue
        require(event.get("ph") == "X" and finite(event.get("ts")) and finite(event.get("dur")), "TRACE_KERNEL_TIME")
        args = event.get("args", {})
        require(type(args.get("device")) is int and args["device"] in device_map, "TRACE_KERNEL_DEVICE")
        start = Decimal(str(event["ts"]))
        finish = start + Decimal(str(event["dur"]))
        require(begin <= start <= finish <= end, "TRACE_KERNEL_OUTSIDE_ATTEMPT")
        intervals[args["device"]].append(((start - begin) / Decimal(1000000), (finish - begin) / Decimal(1000000)))
        total += Decimal(str(event["dur"])) / Decimal(1000000)
        kernels += 1
    require(kernels > 0, "TRACE_HAS_NO_CUDA_KERNELS")
    per_device = {device_map[index]: union_seconds(values) for index, values in intervals.items()}
    return {"kernel_gpu_seconds": sum(per_device.values()), "kernel_duration_sum_seconds": float(total),
            "per_device_kernel_active_seconds": per_device, "kernel_events": kernels,
            "method": "CUPTI/Kineto CUDA kernel interval union per physical GPU, summed across GPUs; overlapping kernels counted once per GPU. Memory copies and idle time excluded.",
            "scope": "Process-local profiler span under declared exclusive attempt; not a hardware-wide utilization meter or per-request attribution for a batching service."}


_PROFILE_LOCK = threading.Lock()


class KernelProfile(AbstractContextManager):
    """Opt-in profiling hook for an exclusive, in-process native attempt.

    Caller must hold the existing physical GPU mutex/lease and prevent all other
    inference in this process. Its model must execute in this process; subprocess
    engines and continuous batching require their own server-side instrumentation.
    """
    def __init__(self, ident, device_map, *, exclusive_process=False, torch_module=None, trace_directory=None):
        self.attempt_id = attempt_id(ident)
        require(exclusive_process is True, "EXCLUSIVE_PROCESS_WINDOW_REQUIRED")
        self.device_map = dict(device_map)
        require(self.device_map and len(self.device_map) <= 8, "TRACE_DEVICE_MAP")
        require(all(type(index) is int and index >= 0 for index in self.device_map), "TRACE_DEVICE_MAP")
        require(len(set(self.device_map.values())) == len(self.device_map), "TRACE_DEVICE_MAP")
        self.torch = torch_module
        self.trace_directory = Path(trace_directory) if trace_directory else None
        self.outcome = "success"
        self.result = None

    def __enter__(self):
        require(_PROFILE_LOCK.acquire(blocking=False), "PROFILER_ALREADY_ACTIVE")
        try:
            if self.torch is None:
                import torch
                self.torch = torch
            require(self.torch.profiler.ProfilerActivity.CUDA in self.torch.profiler.supported_activities(), "CUDA_PROFILING_UNAVAILABLE")
            for index, expected in self.device_map.items():
                gpu_uuid(expected)
                properties = self.torch.cuda.get_device_properties(index)
                actual = str(properties.uuid)
                actual = actual if actual.startswith("GPU-") else "GPU-" + actual
                require(gpu_uuid(actual) == expected, "CUDA_DEVICE_UUID_MISMATCH")
                self.torch.cuda.synchronize(index)
            self.started = time.monotonic()
            self.profiler = self.torch.profiler.profile(activities=[self.torch.profiler.ProfilerActivity.CPU, self.torch.profiler.ProfilerActivity.CUDA], record_shapes=False, profile_memory=False, with_stack=False)
            self.profiler.__enter__()
            self.profiler_entered = True
            self.marker = self.torch.profiler.record_function("tulshe.attempt." + self.attempt_id)
            self.marker.__enter__()
            self.marker_entered = True
            return self
        except BaseException:
            try:
                if getattr(self, "profiler_entered", False):
                    self.profiler.__exit__(None, None, None)
            finally:
                _PROFILE_LOCK.release()
            raise

    def __exit__(self, kind, value, traceback):
        measurement_error = None
        try:
            try:
                for index in self.device_map:
                    self.torch.cuda.synchronize(index)
            finally:
                try:
                    self.marker.__exit__(kind, value, traceback)
                finally:
                    self.profiler.__exit__(kind, value, traceback)
            ended = time.monotonic()
            directory = self.trace_directory
            if directory:
                require(not directory.is_symlink(), "TRACE_DIRECTORY")
                directory.mkdir(parents=True, exist_ok=True, mode=0o700)
            with tempfile.NamedTemporaryFile(prefix="tulshe-kernel-", suffix=".json", dir=directory, delete=False) as stream:
                path = Path(stream.name)
            try:
                self.profiler.export_chrome_trace(str(path))
                require(path.stat().st_size <= 67108864, "TRACE_SIZE_LIMIT")
                raw = path.read_bytes()
                measurement = summarize_kernel_trace(json.loads(raw), self.device_map, self.attempt_id)
                require(self.outcome in {"success", "failed", "cancelled", "partial"}, "OUTCOME")
                self.result = {"schema_version": "1.0.0", "attempt_id": self.attempt_id,
                               "outcome": "failed" if kind else self.outcome,
                               "gpu_uuids": list(self.device_map.values()),
                               "clock_id": host_clock_id(),
                               "started_monotonic": self.started, "finished_monotonic": ended,
                               "window_seconds": ended - self.started, "trace_sha256": hashlib.sha256(raw).hexdigest(),
                               "declared_exclusive_process": True, "process_pid": os.getpid(),
                               **measurement, "production_qualified": False}
                if directory:
                    self.result["private_trace_file"] = str(path)
            finally:
                if not directory:
                    path.unlink(missing_ok=True)
        except BaseException as error:
            measurement_error = error
            self.result = {"schema_version": "1.0.0", "attempt_id": self.attempt_id,
                           "outcome": "failed" if kind else self.outcome, "kernel_gpu_seconds": None,
                           "measurement_error": type(error).__name__, "production_qualified": False}
        finally:
            _PROFILE_LOCK.release()
        if measurement_error and kind is None:
            raise measurement_error
        return False


def dollars(value):
    try:
        result = Decimal(str(value))
    except InvalidOperation:
        raise AttributionError("COST_POLICY") from None
    require(result.is_finite() and 0 <= result <= 100000, "COST_POLICY")
    return result


def estimate_campaign_cost(records, hourly_rate_usd, *, fixed_cost_usd="0", max_total_usd=None):
    """Declared allocation-window estimate including failed work; never fiat proof.

    Windows share one host monotonic clock. Group separate hosts/boots into
    separate calls. Simultaneous attempt windows on a GPU are unioned, avoiding
    double charging the same allocated device interval.
    """
    require(isinstance(records, list) and 1 <= len(records) <= 10000, "COST_RECORDS")
    rate, fixed = dollars(hourly_rate_usd), dollars(fixed_cost_usd)
    windows = defaultdict(list)
    seen = set()
    outcomes = Counter()
    summed = 0.0
    clocks = set()
    for row in records:
        require(isinstance(row, dict) and {"attempt_id", "outcome", "clock_id", "started_monotonic", "finished_monotonic", "gpu_uuids"} <= set(row), "COST_RECORDS")
        require(isinstance(row["clock_id"], str), "COST_CLOCK")
        try:
            clocks.add(str(uuid.UUID(row["clock_id"])))
        except ValueError:
            raise AttributionError("COST_CLOCK") from None
        ident = attempt_id(row["attempt_id"])
        require(ident not in seen, "DUPLICATE_ATTEMPT")
        seen.add(ident)
        require(row["outcome"] in {"success", "failed", "cancelled", "partial"}, "OUTCOME")
        outcomes[row["outcome"]] += 1
        start, end = row["started_monotonic"], row["finished_monotonic"]
        require(finite(start) and finite(end) and end >= start, "COST_WINDOW")
        devices = row["gpu_uuids"]
        require(devices and len(devices) == len(set(devices)) <= 8, "GPU_SET")
        for device in devices:
            windows[gpu_uuid(device)].append((start, end))
            summed += end - start
    require(len(clocks) == 1, "COST_CLOCK_MISMATCH")
    allocated = sum(union_seconds(values) for values in windows.values())
    cost = fixed + Decimal(str(allocated)) * rate / Decimal(3600)
    rounded = cost.quantize(Decimal("0.00000001"), rounding=ROUND_CEILING)
    if max_total_usd is not None:
        require(rounded <= dollars(max_total_usd), "ESTIMATED_COST_CAP_EXCEEDED")
    successes = outcomes["success"]
    return {"estimate_only": True, "hourly_rate_usd": str(rate), "fixed_cost_usd": str(fixed),
            "allocated_window_gpu_seconds": allocated, "overlapping_windows_deduplicated": summed > allocated + 1e-9,
            "estimated_total_usd": str(rounded), "successful_results": successes,
            "outcomes": dict(outcomes), "estimated_delivered_cost_per_success_usd": None if not successes else str((cost / successes).quantize(Decimal("0.00000001"), rounding=ROUND_CEILING)),
            "basis": "Declared local allocation rate and unioned observation windows, including failed/cancelled/partial work and specified fixed cost. Actual hardware/vendor fiat, idle deployment overhead and customer credits remain separate.",
            "cap_scope": "Post-observation estimate guard; this does not authorize or pre-limit a GPU workload."}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--attempt-id", required=True)
    parser.add_argument("--gpu-uuid", action="append", required=True)
    parser.add_argument("--pid", type=int, required=True)
    parser.add_argument("--seconds", type=float, default=5)
    parser.add_argument("--interval", type=float, default=0.5)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    require(finite(args.seconds, 0.1, 7200), "OBSERVATION_BOUND")
    identity = process_identity(args.pid)
    require(identity is not None, "PROCESS_NOT_RUNNING")
    with Observation(args.attempt_id, args.gpu_uuid, identity, interval=args.interval, max_seconds=args.seconds) as observation:
        observation.stop.wait(args.seconds)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    descriptor = os.open(args.output, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(descriptor, "w") as output:
        json.dump(observation.result, output, indent=2)
        output.write("\n")
    print(json.dumps({"attempt_id": args.attempt_id, "samples": observation.result["sample_count"], "kernel_gpu_seconds": None}))


if __name__ == "__main__":
    main()
