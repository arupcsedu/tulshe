# Bounded automatic LTX prerequisite tests

`tools.ltx_qualification_autorun` automates two frozen **engineering** stages,
after restoring the exact original Story service and checking GPU ownership:

1. Five native fresh/interrupted/resumed profiles: fifteen operations, forty new
   optimizer updates and five exact CPU checkpoint-state comparisons. Ten native
   operations should complete; five should fail with the verified, planned
   midpoint interruption. These are not fifteen successful training jobs.
2. Thirteen separately planned two-update resource cases: twenty-six additional
   updates, without reopening the original failed S07 operation.

The complete engineering queue therefore has at most twenty-eight native
operations and sixty-six new updates. Physical A100 **4** runs these tests;
the existing research service on **0** stays in place. No other GPU is used.

This does not complete T0–T9, create human reviews, qualify an unreliable metric,
seal a cohort, enable main-application resume or authorize a release. The current
application still needs a campaign dispatcher and typed successful metric,
matrix, technique, final-evaluation and release registration paths. Those are
engineering work beyond this prerequisite runner. Existing seven-agent pilot
and private-serving flows do not constitute that full campaign implementation.

## Admission and limits

An owner-private execution plan must bind the independently reviewed resume and
resource plans, the [original-service recovery plan](ltx-probe-recovery.md), the
exact frozen native source/image and the coordinator/helper source hashes.
The CLI additionally requires an externally supplied execution-plan SHA-256.
The execution envelope is separate from preregistration; a plan describing
possible experiments does not by itself launch them.

The waiting window is capped at eight hours, including any native work. The
resume stage has its frozen three-hour/24-GiB ceiling. Resource accounting uses
the original resource outputs, new continuation outputs and coordinator logs
under the original 20-GiB ceiling. The deployed envelope reserves one hour for
the earlier resource work and gives the continuation at most two active hours,
within the frozen three-hour resource allowance. Every native admission reserves
eight GiB of output plus one GiB of transient input snapshots and 480 seconds of
host observation. Limits are checked again after comparisons and resource cases.
No automatic budget increase or evidence deletion occurs.

Only actual physical GPU PID ownership grants readiness. Foreign Docker
allocations and CUDA workers outside Docker block the queue. Local `/proc`
absence is never GPU clearance. The recovery helper requires physical emptiness,
the unchanged original operation/fault/profile identity and controller/admission
locks. Native operations recheck their own admission, physical drain and restore
the prior service through the existing controller.

Every dispatch is fsynced before process creation. A duplicate, partially created
or uncertain original namespace is status-only. At the host-observation deadline,
the coordinator records uncertainty and stops admissions; it never kills or
resubmits a CUDA custodian. The native helper retains its own cancellation/drain
responsibility. An unexpected failure stops the queue, including later cases.
The deliberate interruption is accepted only with its actual durable checkpoint,
failed child/host receipts, confirmed CUDA drain and original-service restoration.

CPU comparisons run without GPU requests or network access. Only the pinned
source, private plan and generated engineering evidence are mounted; base weights
and dataset media are absent. All mandatory decoded-state, RNG, optimizer,
history and lineage checks must pass. A successful process exit, skipped tests
or an empty list of checks cannot qualify a comparison.

## Operator commands

From the project root, use the private execution plan and its trusted hash:

```bash
.venv/bin/python -B -m tools.ltx_qualification_autorun \
  --plan /PRIVATE/autorun-execution-plan.json \
  --expected-plan-sha256 TRUSTED_EXECUTION_PLAN_SHA256 \
  --check-only

.venv/bin/python -B -m tools.ltx_qualification_autorun \
  --plan /PRIVATE/autorun-execution-plan.json \
  --expected-plan-sha256 TRUSTED_EXECUTION_PLAN_SHA256
```

The run directory is declared in the private plan and must not already exist.
`--check-only` checks source/plan bindings and recovery readiness without
dispatching tests. It is a pre-admission check: once a native stage namespace
exists, the original plan is rejected for new admission. Read the preserved
`status.json` for an active or completed run instead. It records waiting,
running, stopped or engineering
completion; per-operation dispatch/process/verification records remain private.
The original one-hour watcher timeout is preserved as historical evidence.

Creating `STOP` in the active run directory stops future admissions. An active
original operation keeps its custody and is observed through its own deadline;
the coordinator does not signal it. A coordinator crash/restart does not replay
its queue. Inspect the original dispatch, process identity, native receipts,
faults and service state before planning another scheduling window.

## Work that remains outside automatic admission

Actual independent source/caption/timing judgments are still required from
authorized human reviewers inspecting the pinned packet. Agent assessments
cannot replace these records. This gate is separate from the current curriculum
prerequisite projection and must be explicitly enforced by a future campaign
dispatcher.

The camera evaluator remains unqualified. A justified powered design requires
qualified measurements, current-packet reviews, independent groups and complete
budgets. Full T0–T9 execution, final held-out evaluation, blinded human review and
distribution-scope verification remain gated. Later datasets stay locked until
the current dataset's complete release or no-release closure. The runner reports
these unfinished tasks rather than manufacturing successful receipts.
