# GPU attribution and observed text qualification

[`summary.json`](summary.json) records the actual bounded CUDA measurement proof:
two synthetic 512×512 matrix/relu attempts in one separate process, one completed
and one deliberately failed after executing kernels. Each trace contains nine
CUDA kernel events. The sampled process-memory peak was 540 MiB; the process
exited and the canonical vLLM process remained unchanged. No model calls, image
rebuilds or service restarts were used for this proof.

The raw Kineto traces remain in ignored private runtime storage, with their file
hashes and paths indexed in the summary. Their actual capture-helper digest and
the final timestamp-analysis-helper digest are separate: a Decimal arithmetic
correction was applied when reprocessing the same captured CUDA events. This
preserves the execution footprint rather than relabeling it as a later run.

The process observer has a separate real idle-cell proof. It reports sampled
process memory and uncertainty; its kernel time stays null. The cost example
uses an expressly illustrative $1/GPU-hour rate. Actual hardware fiat is unknown.
These records establish instrumentation mechanics, not representative model
quality, serving accuracy, latency or cost qualification.

[`run-text-campaign.py`](run-text-campaign.py) is the bounded operator-only
qualification source for the optional process observer wired into the existing
private text-load harness. Plan-only invocation performs no service/DB changes:

```sh
.venv/bin/python artifacts/verification/gpu-attribution/run-text-campaign.py \
  --output-dir .data/attribution-plan
```

Actual execution adds `--run` and requires the existing private canonical vLLM
cell, configuration, key, database and GPU0 allocation. The harness holds the
existing maintenance scheduling lock, pauses new model admission with an audited
owner-tagged control, drains public text jobs and restores the exact prior control
in `finally`. It refuses an existing run receipt or cohort output, verifies the
canonical image/device assignment and retains unchanged configuration bytes.

The two campaigns use eight requests each at client concurrency one and two,
with separately named 128/512, standard4000/512 and extended8000/2000 cohorts and
one explicitly cancelled extended request per campaign. Their combined output
ceilings are 14,144 tokens, with a global 900-second generation deadline and no
automatic request retries. The concurrency-two profile is an in-memory private
experiment supported by the engine's existing max-num-seqs=2; public wallet/pool
admission and the canonical runtime file are unchanged.

Client timings include observer setup overhead. Finalization time is recorded
separately and occurs before the harness releases its client slot. Process
sampling can include concurrent batches and never supplies remote per-request
kernel time or exact peak memory. Cancelled/partial/unknown usage remains in its
original denominator. Small samples do not qualify release tails or full-quality
outputs. Any unused campaign after the global deadline is explicitly skipped.

The [actual observed text summary](text-load-summary.json) records all 16 private
adapter submissions: 14 completed and two explicit-cancellation partials, with
zero failures, timeouts, backpressure or observer errors. The two campaigns took
108.34 and 53.84 seconds at observed concurrency one and two. Authoritative
completed usage totals 40,768 input and 6,181 output tokens; the two partials retain
unknown final usage and 4,000 aggregate output-token ceilings. All 16 process
observations keep remote kernel time null. The owned admission control and exact
canonical configuration were restored. The source/unit packet passes 55 CPU tests.

Source API details and remaining integration limits are in
[the GPU attribution runbook](../../../docs/dev/gpu-attribution.md).
