# Per-attempt GPU observation and kernel traces

`infra/gpu/attribution.py` provides two independent measurement lanes. Neither
changes job prices, wallet units, model eligibility or runtime configuration.

`Observation` samples selected physical GPU UUIDs and a host PID tree. It binds
each PID to its Linux start ticks before and after querying GPU memory, rejects
PID reuse, and counts unrelated compute processes without collecting their names.
It records sampling gaps, errors and a bounded observation deadline. Device power
and utilization stay device-wide. The reported target-memory peak sums
process-reported allocations at sample instants; shared/IPC allocations can
overlap. Sparse observations cannot establish exact peak memory or kernel time.
Consequently this lane always reports `kernel_gpu_seconds:null`.

```python
from infra.gpu.attribution import Observation, process_identity

with Observation(attempt_id, [physical_gpu_uuid], process_identity(host_pid)) as observation:
    run_the_existing_single_attempt()
    observation.outcome = "success"  # Or the canonical cancelled/partial/failed outcome.
record["gpu_observation"] = observation.result
```

A process window can contain concurrent or batched requests. Sampling that window
does not assign its activity to an individual request. For remote vLLM/SGLang,
an external observer therefore supplies process/window telemetry only. A client
timer or device-utilization integral remains a proxy, not a measured kernel meter.

`KernelProfile` is an opt-in hook for a native operation executing in the current
process. The caller must hold the existing GPU mutex/lease and prevent other
inference in that process. It refuses an undeclared exclusive window, nested
profilers, an unavailable CUDA profiler or a physical UUID mismatch. It drains
previous CUDA work before opening a named attempt span and synchronizes the
selected devices before closing it. Shape, memory-allocation and stack recording
are disabled. It traces the actual PyTorch/Kineto CUDA kernel events inside that
span and computes the union of their intervals for each physical GPU, then sums
across GPUs. Overlapping streams on one GPU count once. A separate duration sum
retains the alternative aggregate, with memory copies and idle time excluded.
Decimal timestamp arithmetic preserves short durations on large trace clocks.

```python
from infra.gpu.attribution import KernelProfile

# Inside the existing native GPU lock and single-attempt execution boundary:
profile = KernelProfile(attempt_id, {0: physical_gpu_uuid}, exclusive_process=True)
with profile:
    run_native_model_in_this_process()
record["gpu_kernel_measurement"] = profile.result
```

Subprocess engines require instrumentation in the subprocess; wrapping their
client in this hook does not capture their kernels. Continuous batching needs
engine-side request/kernel association and separate acceptance. This helper does
not assert that a caller's declared process exclusivity has been independently
verified. Use it only in the established isolated execution boundary or a bounded
qualification process. It does not enable profiling on production/customer jobs.

The profiler preserves the original workload exception while recording failed
work when its CUDA trace remains valid. Invalid/incomplete traces retain a null
kernel measurement. It closes profiler state and releases its process-local lock
even after CUDA-drain or profiler failures. A successful workload with failed
explicit qualification instrumentation raises that instrumentation error. Existing
device fault fencing remains the caller's responsibility. Raw traces are deleted
by default; an explicit private `trace_directory` retains them with a SHA256
receipt. Aggregated reports contain no model inputs, text outputs or stack traces.

`estimate_campaign_cost` calculates an **estimate** from an explicitly supplied
hourly allocation rate and optional fixed cost. It includes failed, cancelled and
partial attempts and divides by successful outputs only. Overlapping observation
windows on the same GPU are unioned. Records from different host/boot monotonic
clocks are rejected. Zero successful outputs yields a null delivered-result cost.
Its cost cap checks the completed estimate; it neither authorizes execution nor
limits a live workload. Hardware invoices, idle deployment overhead, supplier
fiat and customer-credit accounting require separate measurements and policies.
Leave actual fiat unknown when no approved rate is supplied.

The bounded [qualification record](../../artifacts/verification/gpu-attribution/summary.json)
includes two actual synthetic CUDA attempts, one successful and one deliberately
failed after executing kernels, plus a real read-only idle-process observation.
The separate profiler process peaked at a sampled 540 MiB and exited. No model
generation, paid provider call, image rebuild or service restart ran. This proves
the hook's measurement mechanics; representative model-job attribution, profiler
overhead and shared/batched-serving accuracy remain acceptance work.

Run the CPU checks with:

```sh
.venv/bin/python -m pytest -q infra/gpu/test_attribution.py
```

The CLI performs read-only observation, without starting inference:

```sh
.venv/bin/python -m infra.gpu.attribution --attempt-id bounded_observation \
  --gpu-uuid GPU-EXACT-PHYSICAL-UUID --pid HOST_PID --seconds 5 \
  --output .data/attribution/bounded_observation.json
```

The telemetry/profiling semantics follow the primary
[NVML device-query reference](https://docs.nvidia.com/deploy/nvml-api/latest/api/group__nvmlDeviceQueries.html)
and [PyTorch profiler reference](https://docs.pytorch.org/docs/stable/profiler.html).
The exact qualification uses the installed PyTorch 2.10.0/CUDA 13.0 runtime;
current documentation does not itself establish compatibility with another build.
