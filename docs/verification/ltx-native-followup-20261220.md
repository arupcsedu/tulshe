# LTX native verification and campaign checkpoint — 2026-12-20

The campaign remains blocked. Qualified T0–T9 families, scientific experiment
runs, held-out evaluations and model releases are **zero**. This checkpoint is
an engineering progress report; it is not a completed no-release evaluation.
Multiface, DL3DV and FineVideo remain locked.

## Native video and training telemetry

GPU 0 was initially idle, but five workers owned by the separate Lantern
project occupied it before recovery could proceed. A subsequent 30-minute
read-only availability check expired without an idle window. No foreign
process was signalled and no native model was started in this batch.

The stopped private-video cell needs a source-pinned rollover. The first
attempt exposed a Docker inspect comparison bug: Mounts array order changed
without a deployment change. The corrected comparison normalizes only that
array's order. A separately reviewed recovery path authenticates the original
pre-send intent, stopped container, applied configuration and exact owned
fences before proceeding. Its live call stopped at the physical-drain check,
before claiming a recovery namespace or renaming anything. The original
intent, container and configuration remain retained. The GPU 0 fence is
retained until that exact reconciliation completes.

Both current image bundles passed CPU import checks without GPU requests or
model loading. Their source manifests are committed in
`artifacts/verification/ltx-native-training-image-20261220.json` and
`artifacts/verification/ltx-private-video-image-20261220.json`.

The prepared native training verification is one fresh four-record, rank-8,
two-update operation on physical GPU 0. Its caps are 600 executor seconds,
1,200 whole-pipeline seconds, 8 GiB output and 64 MiB input snapshot. The
separate web comparison allows two five-second 480p videos, nine agent calls,
630 quoted credits, 7,200 seconds and 256 MiB retained output. Neither test
has been dispatched. An available GPU 0 window is required.

The historical GPU 0 training receipt remains byte-identical and verifiable
after source additions. Its 22.529646611772478 seconds are executor time;
pipeline and allocated-GPU time remain unknown. Fixed historical verifiers
check the original source/image/engine bundle using public verification keys.
New execution requires the current source bundle. See
`docs/dev/ltx-host-resource-telemetry.md`.

The research64k service stays stopped and route-paused. GPU 4's historical
fault remains unchanged; this batch authorizes no GPU 4 mutation.

## Camera evaluation

The new cycle-checked multiframe LK/SIFT diagnostic retains the previous
geometry, support, foreground-conflict and parallax gates. Its 155 CPU
controls passed and were independently repeated.

Two source-frozen runs assessed the same 240 exposed validation clips, 15
scene clusters and 960 window/intrinsics observations. The original run
retains four decode failures. The separately preregistered resource correction
verified all 240 captures used one decoder thread and CPU decoding; it had
zero decode failures and completed snapshot cleanup.

Under the preregistered published-axis, known-intrinsics condition, correct
rotation estimates increased from **55/480 to 116/480**, with 116/116 accepted
estimates within five degrees. Both predefined exposed-fold goals passed.
Under the alternate axis hypothesis, only 78/116 accepted estimates were
correct. Unknown-intrinsics observations abstain. No axis hypothesis was
selected from these results.

**Primary camera-command qualification remains false.** Missing capabilities
are independent background identification, verified archive axes, world/subject
anchors and fresh generated-video assessment with unknown intrinsics. This
needs a capable measurement method and independent qualification; improved
conditional rotation results do not qualify generated-video quality.

Both actual v4 reports are registered as negative engineering diagnostics in
the main application. An authenticated live browser displayed the diagnostic
without HTTP fixtures or job submissions. Full aggregate results and exact
report/source/resource pins are in
`artifacts/verification/ltx-camera-v4-20261220.json`; the reproduction procedure
is in `docs/dev/kubric-track-evaluation.md`. No sealed-test pixels were read.

## Cohort, calibration and budget

The exact calibration planner enumerates 72 possible recipe/seed alternatives
for the 24 screening recipes and two validation-selected repeat seeds. Only
26 training actions are selected for the eventual 30-comparison campaign;
the other four comparisons are baseline-only T0 controls.

A bounded prospective engineering producer now supports complete authenticated
training/validation inputs, resolving the previous four-record bootstrap
limitation. It requires an explicit profile, plan, case and fresh action;
records durable admission before input preparation; and retains custody,
drain, storage and clock checks. It grants no scientific admission. No full-
input calibration or 72-case batch was executed here.

For 200 validation scene/camera/seed cases, the complete validation schedule
contains 11,200 video requests, 6,000 parents and at most 54,480 agent calls.
Its quoted credit requirement is 3,609,600. Adding 200 final pairs, 368
operational pairs and 300 allowed critical-safety cases produces 4,089,260
quoted credits before other resource obligations. These are derived quote
requirements, not charges, USD costs, reserved wallet balance or funding.

Complete budget acceptance still needs authenticated media, agent, evaluator,
scanner and coordinator timers with matching workload coverage, a bounded
engineering admission path for those measurements, and actual operating-cost
evidence. Whole-comparison time and single-case time require separate units.
Existing quality scores and historical executor durations cannot supply them.
Human review time and actual USD costs remain separate obligations.

The canonical budget adapter now derives these counts from the complete
30-comparison definition instead of the legacy 26-times-16 agent estimate.
Timing units must match their actual phase and workload coverage. Comparison
and standalone-case coordinators have distinct units. Code-derived quote
requirements reject an understated calibration quote. See
`docs/dev/ltx-canonical-budget-counts.md`.

No empirical qualified primary-endpoint or human scene variance is available.
The powered cohort, inference settings, full compute/storage budget and final
protocol remain unfrozen. Views, generation seeds and reviewer count do not
increase the number of independent scene groups.

## Deployed checkpoint and verification

The integrated backend controls pass **470/470**, including the original
historical receipt and new phase-scope/count/authority-rotation regressions.
Four disposable-PostgreSQL projection checks pass. The camera's 155 CPU
controls were independently repeated. These test scopes overlap and must not
be summed into a claim of model qualification.

All 19 expected application services are healthy. An actual authenticated
browser, using the real backend and no HTTP fixtures, displayed both v4
diagnostics and the prior GPU 0 engineering results with zero writes.

The metadata authority remains limited to official evaluation import and
inventory. The existing validation metadata was revalidated and registered in
two fresh source-versioned slots, retaining all 15 earlier records and both
blank review targets. The current-authority inventory is selected before
uniqueness checks, so old records remain historical rather than blocking a
new source version. No review decisions or scientific approvals were created.

The read-only deployed audit finds 17 records, three negative camera
diagnostics, zero human submissions, zero cohorts, zero held-out exposures,
zero scientific runs and zero releases. Scientific and safety campaign
execution flags remain off. Additional media/agent phase-timing implementation
is being developed separately; this checkpoint does not claim that work is
deployed or complete.

## Required next work

1. Obtain an available GPU 0 window, reconcile the exact retained pre-send
   operation, stage the current private cell and execute the new web video
   pair. Then execute the separate metered two-update training operation.
2. Implement and independently qualify a primary camera-command method for the
   generated-video domain.
3. Complete real phase-timing producers and bounded engineering calibration;
   measure exact full-input recipe/resource configurations and operating costs.
4. Collect genuine independent source/caption/timing and source-independence
   reviews. No submissions have been received. Freeze the cohort and finite
   budget using qualified measurements and independent statistical review.
5. Execute all 30 T0–T9 comparisons, both validation-selected repeat seeds,
   final selection and held-out evaluation. Conduct blinded quality reviews,
   candidate-bound moderation and distribution/cost checks.
6. Issue a verified adapter release or a complete evidence-based no-release
   report. Later datasets stay locked until this stage genuinely closes.

Approved moderation, pricing/usage evidence and redistribution-rights records
are still needed for the corresponding acceptance gates. No human approval,
provider acceptance, scientific completion or release right is inferred from
CPU controls or this checkpoint.
