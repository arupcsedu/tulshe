# Unattended native prerequisite queue, 2026-12-19

**Later update:** this original GPU4 queue was stopped without native dispatch.
The user requested moving its unfinished work to GPU0 after pausing research.
See the [GPU0 migration and current execution status](ltx-gpu0-migration-20261219.md).
The record below describes the earlier GPU4 launch.

A bounded automatic engineering worker was started from published source
`2400da3527e4c9967a2f54fd22be6df83d51107b`. Its process identity and status were
observed alive. The initial state is **waiting for original Story restoration**,
with **zero new native operations**. GPU4 still has three foreign Lantern workers;
Story is stopped behind its original controller fence. The earlier one-hour
watcher expired without restoring it, and that timeout evidence is preserved.

The worker waits for up to eight hours, including any native execution. After
actual ownership/drain and original-service recovery pass, its frozen queue is:

1. Five fresh/interrupted/resumed profiles: fifteen operations, forty new updates
   and five exact CPU state comparisons. Five deliberate midpoint interruptions
   must remain failed native operations with verified drain and restoration.
2. Thirteen new resource cases: twenty-six additional updates in a separately
   preregistered namespace. The original failed S07 is never replayed.

That is **28 planned operations / 66 planned new updates**, not completed work.
The four earlier successful resource cases/eight updates are separate. Only
physical A1004 handles these engineering tests; GPU0 research stays resident.

The resume stage retains its three-hour/24-GiB cap. Resource accounting counts
the old resource outputs, new outputs and coordinator metadata under 20 GiB.
One prior hour is conservatively reserved, leaving two active continuation hours
within the original three-hour allowance. Every admission reserves eight GiB of
output, one GiB of transient input snapshots and 480 seconds of host observation.
Unknown or failed original operations stop further admissions without retries.

The merged source suite passed **281 CPU tests, zero skips**. Independent review
repeated sixty scheduler controls and seventy-two recovery controls; these are
separate runs. The final private execution envelope passed 463 metadata checks,
including all 387 source pins, private runtime/deployment pins, frozen native
plans, exact commands, budgets and log paths. A live read-only admission check
returned `blocked_foreign`, three physical contexts and `dispatch:false`.
The operator's first check used a relative plan path and was rejected before
runtime access; the corrected absolute-path check passed validation.

The recovery helper is limited to the exact failed preparation, original fault,
GPU UUID and prior container identity. Its stable restoration intent prevents
resubmission across watcher windows. A durably padded owned maintenance marker
keeps admission closed during uncertain restoration. Only committed successful
restoration permits removal of that exact owned marker under the controller lock.
Foreign workers are untouched. The native helper retains CUDA custody when the
coordinator reaches a host-observation deadline or exits unexpectedly.

The read-only canonical observation still found zero human source reviews,
thirteen receipts/eleven resource profiles, zero sealed final cohorts and zero
held-out exposures. The queue does not write scientific completion receipts.
Camera qualification and powered cohorts remain unfinished. Source inspection
also confirmed that the application needs a full campaign dispatcher and typed
successful metric, matrix, technique, final-evaluation and release registration
paths. Its existing seven-agent pilot/private-serving flows are narrower.

**Full T0–T9 and release execution are not yet completely automated.** Actual
independent human judgments, qualified measurements, justified cohorts, the
remaining campaign implementation and distribution-scope evidence are required.
The current dataset remains open; later datasets remain locked.

See the [operator runbook](../dev/ltx-qualification-automation.md) and
[sanitized verification summary](../../artifacts/verification/ltx-autorun-20261219/verification.json).
The mutable private status is
`.data/ltx-qualification-20261219/automatic-run-v1/status.json`.
Creating `STOP` beside it stops future admissions without signalling an active
original operation. The eight-hour window does not survive a coordinator crash
by replaying work; preserved original custody must be inspected first.
