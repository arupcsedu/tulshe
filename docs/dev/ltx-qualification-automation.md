# Bounded automatic LTX prerequisite tests

`tools.ltx_qualification_autorun` automates two frozen **engineering** stages,
after checking the selected physical GPU and its approved ownership policy:

1. Five native fresh/interrupted/resumed profiles: fifteen operations, forty new
   optimizer updates and five exact CPU checkpoint-state comparisons. Ten native
   operations should complete; five should fail with the verified, planned
   midpoint interruption. These are not fifteen successful training jobs.
2. Thirteen separately planned two-update resource cases: twenty-six additional
   updates, without reopening the original failed S07 operation.

The complete engineering queue has at most twenty-eight native operations and
sixty-six new updates. An externally pinned plan selects physical A100 **0** or
**4**. It cannot select another device or switch devices during a run.

The existing GPU4 path first restores the exact original Story service and
requires that original profile before every native operation. The GPU0 path
requires the user's explicit pause of `research64k-bf16`, its exact stopped
container and the still-paused `text-qwen38-27b-64k-bf16` capability. Every owned
GPU0 profile must be cold. Native operations have no prior profile and leave
GPU0 cold; research is not restarted or unpaused automatically. Its later resume
requires the user's separate action.

GPU0 execution never invokes, requires or clears the original S07 GPU4 recovery.
The GPU4 fence and prior restoration evidence remain separate. Before moving an
unadmitted queue to GPU0, the operator must stop new admissions from the old
coordinator, prove its process has exited, and preserve its original evidence.
New GPU0 source, image, configuration and operation namespaces are required.

This does not complete T0–T9, create human reviews, qualify an unreliable metric,
seal a cohort, enable main-application resume or authorize a release. The current
application still needs a campaign dispatcher and typed successful metric,
matrix, technique, final-evaluation and release registration paths. Those are
engineering work beyond this prerequisite runner. Existing seven-agent pilot
and private-serving flows do not constitute that full campaign implementation.

## Admission and limits

An owner-private execution plan must bind the independently reviewed resume and
resource plans, the exact frozen native source/image and coordinator/helper
source hashes. GPU4 binds the [original-service recovery plan](ltx-probe-recovery.md).
GPU0 instead binds the private idle-hold plan described below; a GPU0 execution
envelope containing GPU4 recovery authority is rejected.
The CLI additionally requires an externally supplied execution-plan SHA-256.
The execution envelope is separate from preregistration; a plan describing
possible experiments does not by itself launch them.

The waiting window is capped at eight hours, including any native work. A migrated
queue also preserves its original absolute deadline using
`absolute_deadline_epoch`. Remaining time is the smaller of the monotonic watch
budget and that wall-clock deadline; migration, builds and audits do not grant
a new eight-hour window. Legacy plans may omit the absolute field. The
resume stage has its frozen three-hour/24-GiB ceiling. Resource accounting uses
the original resource outputs, new continuation outputs and coordinator logs
under the original 20-GiB ceiling. The deployed envelope reserves one hour for
the earlier resource work and gives the continuation at most two active hours,
within the frozen three-hour resource allowance. Every native admission reserves
eight GiB of output plus one GiB of transient input snapshots and 480 seconds of
host observation. Limits are checked again after comparisons and resource cases.
No automatic budget increase or evidence deletion occurs.

A separately authorized continuation can supply both `resume_prior_stage_roots`
and `resume_prior_stage_wall_seconds`. The roots must be existing private,
nonoverlapping directories beneath the same qualification directory as the new
stage and coordinator. Their bytes, including original logs and retained input
snapshots, remain inside every new resume-stage storage check. The finite
nonnegative prior wall offset is added to every stage admission and comparison
check. The original 24-GiB/10,800-second ceilings stay unchanged. This accounting
does not rerun, rewrite, clean up or qualify an earlier failed operation.
When supplied, those prior resume/coordinator roots also count conservatively
inside every resource-continuation storage check under its unchanged 20-GiB cap.

Only actual physical GPU PID ownership grants readiness. Foreign Docker
allocations and CUDA workers outside Docker block the queue. Local `/proc`
absence is never GPU clearance. The recovery helper requires physical emptiness,
the unchanged original operation/fault/profile identity and controller/admission
locks. Native operations recheck their own admission, physical drain and restore
the prior service on GPU4. On GPU0 they require no active owned profile, perform
no peer stop or restart, and preserve the cold device after confirmed drain.

GPU0 readiness repeats the pinned pause metadata and current capability control,
including its exact `updated_at` value and no expiry. An explicit resume or any
control change stops future automatic admission. It also checks the exact stopped
research record, all owned GPU0 cells stopped, foreign Docker allocations, actual
GPU0 UUID, physical process emptiness, drain, at least 73,728 MiB free, and canonical
job/native-action idleness. Read errors never count as readiness. A dispatch
already claimed retains its original cancellation/drain custody if the policy
changes while it is running.

For GPU0, `source_root` must be the isolated checkout executing this module;
`deployment_root` remains the real application root. Runtime-environment and
applied-deployment hashes come from the real root, while all source hashes,
Git identity, comparator and native image come from the frozen checkout. Host
probe/comparator/controller and loaded campaign/spec module origins are checked.
DB/config module origins and the real data root are checked before querying the
pause control. The native command uses the real deployment's Python, isolated
checkout cwd/PYTHONPATH, explicit `--device 0` and matching UUID. No `.data` symlink
or main-application source replacement is needed.

Historical GPU4 receipts remain provenance only. A new GPU0 resource config must
differ from the original GPU4 config only in `physical_device` and its resulting
`config_digest`; recipes, seeds, records, limits and steps remain frozen. Only new
actual GPU0 containers, results and custody can count as GPU0 evidence. Scientific,
release and main-application qualification gates remain false.

## GPU0 idle-hold authority

The execution envelope retains its existing schema and sets `device: 0`,
`idle_hold_plan_path` and `idle_hold_plan_sha256`. It omits the GPU4 recovery-plan
fields. Its resume plan uses device0, and the resource continuation uses
`physical_device: 0`, omits `original_s07`, and binds the same
`idle_hold_plan_sha256`. The idle-hold JSON has exactly these seventeen keys:

```json
{
  "schema_version": "ltx-gpu0-idle-hold-plan-v1",
  "deployment_root": "/approved/real-deployment",
  "device": 0,
  "gpu_uuid": "GPU-1de0ed93-2068-9ecc-ab8f-a040f14e6a9f",
  "research_profile": "research64k-bf16",
  "research_record": {},
  "pause_intent_path": "/private/pause/intent.json",
  "pause_intent_sha256": "APPROVED_SHA256",
  "pause_receipt_path": "/private/pause/receipt.json",
  "pause_receipt_sha256": "APPROVED_SHA256",
  "pause_control_path": "/private/pause/route-control.json",
  "pause_control_sha256": "APPROVED_SHA256",
  "keep_paused_until_explicit_resume": true,
  "native_prior_profile": null,
  "native_prior_record": null,
  "old_gpu4_recovery_required": false
}
```

The record and hashes are placeholders for approved private evidence, not values
to copy. The pause intent binds the complete prior research record; its receipt
must confirm preserved configuration, stopped container, zero physical contexts,
drain and a nonexpiring paused route. The pinned control must be exactly scope
`capability`, resource `text-qwen38-27b-64k-bf16`, paused true, unsafe false, reason
`maintenance`, expiry null and the current timestamp. The scheduler uses read-only
SQL and never writes a route control. Plan files remain owner private and require
an independently supplied hash; the scheduler does not generate authority.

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
`--check-only` checks source/plan bindings and selected-device readiness without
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
