"""Independent edge cases for GPU attribution, without model or CUDA calls."""
from copy import deepcopy
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from infra.gpu.attribution import (
    AttributionError, KernelProfile, Observation, ProcessIdentity,
    estimate_campaign_cost, gpu_uuid, nvidia_snapshot, process_identity,
    process_tree, summarize_kernel_trace, union_seconds,
)


GPU0 = "GPU-00000000-0000-0000-0000-000000000001"
GPU1 = "GPU-00000000-0000-0000-0000-000000000002"
CLOCK = "00000000-0000-0000-0000-000000000003"


def trace(ident="attempt", kernels=None):
    return {"traceEvents": [
        {"cat": "user_annotation", "name": "tulshe.attempt." + ident,
         "ph": "X", "ts": 1_000_000, "dur": 100_000},
        *(kernels if kernels is not None else [
            {"cat": "kernel", "ph": "X", "ts": 1_001_000, "dur": 20_000, "args": {"device": 0}},
            {"cat": "kernel", "ph": "X", "ts": 1_011_000, "dur": 20_000, "args": {"device": 0}},
        ]),
    ]}


def test_overlap_is_unioned_instead_of_double_counted():
    result = summarize_kernel_trace(trace(), {0: GPU0}, "attempt")
    assert result["kernel_duration_sum_seconds"] == pytest.approx(.04)
    assert result["kernel_gpu_seconds"] == pytest.approx(.03)
    assert result["kernel_events"] == 2


def test_independent_gpu_intervals_add_and_host_ops_are_excluded():
    value = trace()
    value["traceEvents"] += [
        {"cat": "kernel", "ph": "X", "ts": 1_001_000, "dur": 10_000, "args": {"device": 1}},
        {"cat": "cpu_op", "ph": "X", "ts": 1_000_000, "dur": 90_000},
        {"cat": "gpu_memcpy", "ph": "X", "ts": 1_000_000, "dur": 90_000},
    ]
    result = summarize_kernel_trace(value, {0: GPU0, 1: GPU1}, "attempt")
    assert result["kernel_gpu_seconds"] == pytest.approx(.04)
    assert result["per_device_kernel_active_seconds"][GPU1] == pytest.approx(.01)


def test_large_trace_clock_preserves_submicrosecond_durations_without_cancellation_error():
    value = {"traceEvents": [
        {"cat": "user_annotation", "name": "tulshe.attempt.attempt", "ph": "X", "ts": 1_700_000_000_000, "dur": 1000},
        {"cat": "kernel", "ph": "X", "ts": 1_700_000_000_001, "dur": .123, "args": {"device": 0}},
        {"cat": "kernel", "ph": "X", "ts": 1_700_000_000_010, "dur": .321, "args": {"device": 0}},
    ]}
    result = summarize_kernel_trace(value, {0: GPU0}, "attempt")
    assert result["kernel_gpu_seconds"] == result["kernel_duration_sum_seconds"] == .000000444


@pytest.mark.parametrize("change", ["missing_span", "duplicate_span", "wrong_attempt", "no_kernels", "foreign_device", "before_span", "after_span", "nan", "negative", "wrong_phase"])
def test_uncertain_or_malformed_kernel_assignment_is_rejected(change):
    value = trace()
    events = value["traceEvents"]
    if change == "missing_span": events.pop(0)
    elif change == "duplicate_span": events.append(dict(events[0]))
    elif change == "wrong_attempt": events[0]["name"] = "tulshe.attempt.other"
    elif change == "no_kernels": del events[1:]
    elif change == "foreign_device": events[1]["args"]["device"] = 3
    elif change == "before_span": events[1]["ts"] = 999_999
    elif change == "after_span": events[1]["dur"] = 200_000
    elif change == "nan": events[1]["dur"] = float("nan")
    elif change == "negative": events[1]["dur"] = -1
    elif change == "wrong_phase": events[1]["ph"] = "B"
    with pytest.raises(AttributionError):
        summarize_kernel_trace(value, {0: GPU0}, "attempt")


@pytest.mark.parametrize("value", ["0", "MIG-00000000-0000-0000-0000-000000000001", "GPU-AAAAAAAA-0000-0000-0000-000000000001", "GPU-not-a-uuid"])
def test_physical_gpu_identity_cannot_be_an_index_or_mig_alias(value):
    with pytest.raises(AttributionError):
        gpu_uuid(value)


def write_stat(root, pid, parent, ticks, name="worker ) with spaces", state="S"):
    directory = root / str(pid)
    directory.mkdir(exist_ok=True)
    fields = [state, str(parent), *(["0"] * 17), str(ticks)]
    (directory / "stat").write_text(f"{pid} ({name}) " + " ".join(fields))


def test_process_identity_handles_spaces_and_parentheses_and_filters_tree(tmp_path):
    write_stat(tmp_path, 10, 1, 999)
    write_stat(tmp_path, 11, 10, 1000)
    write_stat(tmp_path, 12, 11, 1001)
    write_stat(tmp_path, 13, 1, 1002)
    root = process_identity(10, tmp_path)
    assert root == ProcessIdentity(10, 999)
    assert set(process_tree(root, tmp_path)) == {10, 11, 12}
    write_stat(tmp_path, 10, 1, 777)
    with pytest.raises(AttributionError, match="PROCESS_IDENTITY_CHANGED"):
        process_tree(root, tmp_path)


def test_dead_and_zombie_processes_are_not_attributed(tmp_path):
    write_stat(tmp_path, 10, 1, 999, state="Z")
    assert process_identity(10, tmp_path) is None
    assert process_identity(11, tmp_path) is None


def fake_snapshot():
    return {"devices": {GPU0: {"used_mib": 100}}, "processes": [
        {"gpu_uuid": GPU0, "pid": 10, "used_mib": 30},
        {"gpu_uuid": GPU0, "pid": 99, "used_mib": 70},
    ]}


def test_observation_does_not_turn_utilization_or_foreign_process_vram_into_kernel_time():
    root = ProcessIdentity(10, 100)
    with Observation("bounded", [GPU0], root, probe=lambda _: fake_snapshot(),
                     tree=lambda _: {10: root}, identity=lambda pid: root if pid == 10 else None) as observer:
        observer.outcome = "cancelled"
    result = observer.result
    assert result["kernel_gpu_seconds"] is None
    assert result["sampled_peak_target_process_reported_mib"] == {GPU0: 30}
    assert result["other_compute_processes_observed"] is True
    assert result["outcome"] == "cancelled"


def test_pid_reuse_between_probe_and_assignment_rejects_sample():
    root = ProcessIdentity(10, 100)
    identities = iter([root, root, ProcessIdentity(10, 101)])
    observer = Observation("reuse", [GPU0], root, probe=lambda _: fake_snapshot(),
                           tree=lambda _: {10: root}, identity=lambda _: next(identities))
    observer.started = 0
    with pytest.raises(AttributionError, match="PROCESS_IDENTITY_CHANGED"):
        observer.sample()
    assert observer.samples == []


def test_observer_failures_do_not_replace_attempt_failure():
    root = ProcessIdentity(10, 100)
    observer = Observation("failure", [GPU0], root, probe=lambda _: fake_snapshot(),
                           tree=lambda _: {10: root}, identity=lambda _: root)
    with pytest.raises(RuntimeError, match="work failed"):
        with observer:
            raise RuntimeError("work failed")
    assert observer.result["outcome"] == "failed"
    assert observer.result["kernel_gpu_seconds"] is None


def record(ident, start, end, outcome="success", devices=None):
    return {"attempt_id": ident, "started_monotonic": start, "finished_monotonic": end,
            "outcome": outcome, "gpu_uuids": devices or [GPU0], "clock_id": CLOCK}


def test_cost_includes_failed_work_and_unions_shared_allocation_windows():
    estimate = estimate_campaign_cost([record("good", 0, 10), record("failed", 5, 15, "failed")], "3.6", fixed_cost_usd="0.1")
    assert estimate["allocated_window_gpu_seconds"] == 15
    assert estimate["overlapping_windows_deduplicated"] is True
    assert estimate["estimated_total_usd"] == "0.11500000"
    assert estimate["estimated_delivered_cost_per_success_usd"] == "0.11500000"
    assert estimate["outcomes"]["failed"] == 1
    assert estimate["estimate_only"] is True


def test_no_success_has_no_invented_delivered_result_cost():
    estimate = estimate_campaign_cost([record("bad", 0, 1, "cancelled")], "0")
    assert estimate["estimated_delivered_cost_per_success_usd"] is None


@pytest.mark.parametrize("change", ["duplicate", "different_clock", "reverse_window", "nan_rate", "negative_rate", "cost_cap"])
def test_cost_cannot_hide_invalid_identity_denominators_or_exposure(change):
    records = [record("one", 0, 3600)]
    rate = "1"
    kwargs = {}
    if change == "duplicate": records.append(deepcopy(records[0]))
    elif change == "different_clock":
        records.append(record("two", 0, 1))
        records[1]["clock_id"] = "00000000-0000-0000-0000-000000000004"
    elif change == "reverse_window": records[0]["finished_monotonic"] = -1
    elif change == "nan_rate": rate = "NaN"
    elif change == "negative_rate": rate = "-1"
    elif change == "cost_cap": kwargs["max_total_usd"] = "0.99"
    with pytest.raises(AttributionError):
        estimate_campaign_cost(records, rate, **kwargs)


class FakeTorch:
    def __init__(self, value=None, *, fail_exit=False):
        self.value = value or trace()
        self.exits = 0
        self.fail_exit = fail_exit
        self.cuda = SimpleNamespace(get_device_properties=lambda _: SimpleNamespace(uuid=GPU0), synchronize=lambda _: None)
        self.profiler = SimpleNamespace(ProfilerActivity=SimpleNamespace(CPU="cpu", CUDA="cuda"),
                                        supported_activities=lambda: {"cpu", "cuda"},
                                        profile=lambda **_: self.Profile(self), record_function=lambda _: self.Marker(self))

    class Marker:
        def __init__(self, owner): self.owner = owner
        def __enter__(self): return self
        def __exit__(self, *_): self.owner.exits += 1

    class Profile(Marker):
        def __exit__(self, *_):
            self.owner.exits += 1
            if self.owner.fail_exit: raise RuntimeError("profiler cleanup failed")
        def export_chrome_trace(self, path): Path(path).write_text(json.dumps(self.owner.value))


def test_kernel_profile_records_actual_trace_aggregation_for_failed_attempt_without_masking_it():
    fake = FakeTorch()
    profile = KernelProfile("attempt", {0: GPU0}, exclusive_process=True, torch_module=fake)
    with pytest.raises(RuntimeError, match="attempt failure"):
        with profile:
            raise RuntimeError("attempt failure")
    assert profile.result["outcome"] == "failed"
    assert profile.result["kernel_gpu_seconds"] == pytest.approx(.03)
    assert fake.exits == 2


def test_profiler_failure_preserves_original_attempt_error_and_releases_lock():
    profile = KernelProfile("attempt", {0: GPU0}, exclusive_process=True, torch_module=FakeTorch(fail_exit=True))
    with pytest.raises(RuntimeError, match="actual work failure"):
        with profile:
            raise RuntimeError("actual work failure")
    assert profile.result["kernel_gpu_seconds"] is None
    with KernelProfile("attempt", {0: GPU0}, exclusive_process=True, torch_module=FakeTorch()) as next_profile:
        pass
    assert next_profile.result["kernel_gpu_seconds"] > 0


def test_drain_failure_still_closes_profiler_and_releases_lock():
    fake = FakeTorch()
    def failed_sync(_): raise RuntimeError("CUDA drain failed")
    with pytest.raises(RuntimeError, match="CUDA drain failed"):
        with KernelProfile("attempt", {0: GPU0}, exclusive_process=True, torch_module=fake):
            fake.cuda.synchronize = failed_sync
    assert fake.exits == 2
    with KernelProfile("attempt", {0: GPU0}, exclusive_process=True, torch_module=FakeTorch()):
        pass


def test_profiler_requires_explicit_exclusive_process_and_exact_uuid_before_work():
    with pytest.raises(AttributionError, match="EXCLUSIVE"):
        KernelProfile("attempt", {0: GPU0})
    fake = FakeTorch()
    with pytest.raises(AttributionError, match="UUID_MISMATCH"):
        with KernelProfile("attempt", {0: GPU1}, exclusive_process=True, torch_module=fake):
            pytest.fail("must not run workload on a different physical GPU")


def test_nested_profiler_is_rejected_without_poisoning_outer_profile():
    with KernelProfile("attempt", {0: GPU0}, exclusive_process=True, torch_module=FakeTorch()):
        with pytest.raises(AttributionError, match="ALREADY_ACTIVE"):
            with KernelProfile("attempt", {0: GPU0}, exclusive_process=True, torch_module=FakeTorch()):
                pass


def test_nvidia_unknown_memory_stays_unknown_and_uuid_is_required(monkeypatch):
    outputs = iter([f"{GPU0}, 100, 81920, 41.4, 0\n", f"{GPU0}, 10, N/A\n"])
    monkeypatch.setattr("infra.gpu.attribution.subprocess.run", lambda *_, **__: SimpleNamespace(stdout=next(outputs)))
    value = nvidia_snapshot([GPU0])
    assert value["processes"][0]["used_mib"] is None
    outputs = iter([f"{GPU1}, 0, 81920, 40, 0\n"])
    with pytest.raises(AttributionError, match="IDENTITY_MISSING"):
        nvidia_snapshot([GPU0])


def test_union_rejects_negative_or_nonfinite_windows():
    assert union_seconds([(0, 2), (1, 3), (5, 6)]) == 4
    with pytest.raises(AttributionError): union_seconds([(2, 1)])
    with pytest.raises(AttributionError): union_seconds([(0, float("inf"))])
