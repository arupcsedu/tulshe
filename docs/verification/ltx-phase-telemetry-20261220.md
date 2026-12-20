# Prospective execution timing deployment — 2026-12-20

This supplements the [native verification checkpoint](ltx-native-followup-20261220.md).
It records the deployment at `9e31f16384fa4466f7d35136484e67f86cb5d9fc`.
Scientific runs, qualified T0–T9 families, held-out evaluations and model
releases remain **zero**. This is engineering verification, not a completed
release or no-release evaluation.

## Implemented and deployed

ModelLab now supports prospective media and agent wall-time collection. A
private, finite, source-pinned profile binds one original experiment or attempt.
Durable intents precede admission, and authenticated original-worker receipts
confirm lease identity and cleanup. Media timing includes ordinary moderation,
queueing, generation, publication and acknowledged native cleanup. Agent timing
includes admission, queueing, the canonical call, decision parsing and cleanup.
Missing or interrupted intervals remain unavailable; a later process cannot
reconstruct them. A profiled baseline needs confirmed cleanup before candidate
admission, including after a restart or removal of the profile environment.

The dashboard shows recorded, pending and unavailable intervals with their
actual scopes. Missing time is never displayed as zero. Existing experiments
explicitly show that no prospective timing was collected. These wall clocks
include CPU and queue time; they do not measure GPU busy time, USD cost or
model quality. The stricter budget exporter separately authenticates original
receipts, retention and workload coverage.

Migration `060_model_lab_phase_timing.sql` is applied. The key-lifecycle inventory
includes the new encrypted records and prevents retirement while active
ModelLab parents could still reference the key. Existing operator writer
quiescence requirements remain. The GPU 0 reference-withdrawal path also now
uses the canonical experiment device instead of assuming GPU 4.

See [the activation and measurement runbook](../dev/ltx-prospective-phase-wall.md).
The collector is deployed **unarmed**: no phase profile is installed and all
three phase tables contain zero records. No native request was submitted to
create this report.

## Verification

On the merged implementation, 567 CPU checks and 42 nonce-owned disposable
PostgreSQL checks pass. The database test container, volume and network were
removed. The web client passes 1,294 unit tests, its production build and all
64 browser regression cases. Independent backend review also passed its own
261 CPU and 99 disposable-database checks. These scopes overlap and are not
summed into a model-qualification claim.

All 19 enabled application services are running; API health and the web client
respond successfully. An authenticated browser using the actual backend and no
HTTP fixtures opened an existing failed private experiment, verified its empty
timing summary and explicit uncollected message, and displayed both negative v4
camera diagnostics. It submitted zero writes or generation requests. The local
development session is not authentic external-identity qualification.

An independent 32-check deployed audit confirms 19 scientific records, all 17
earlier records unchanged, one current inventory and two new source-versioned
metadata records. The authority still permits only official import and
inventory metadata. Human submissions, cohorts, held-out exposures, scientific
runs, canonical measurements and safety batches are zero. Scientific and
safety execution remain disabled. Private evidence digests are retained in
`artifacts/verification/ltx-phase-telemetry-20261220.json`.

## Native work and remaining gates

At the recorded hardware observation, five workers owned by the separate
Lantern project occupied GPU 0: 52,145 MiB and 100% utilization. No foreign
process was signalled. The exact stopped private cell, pre-send intent,
configuration and GPU 0 reconciliation fences remain unchanged. The research
service is stopped and indefinitely route-paused. GPU 4's historical fault is
unchanged. Both current image manifests match their 34 and 82 source files;
the two-update training plan passes its metadata-only check and remains
undispatched. No unattended native dispatch is running.

An available GPU 0 window is needed to reconcile the retained pre-send
operation, stage the current private cell, run a fresh web video pair with
prospective timing and execute the separate metered two-update training probe.
The current images have CPU import verification; a completed native video and
fresh training telemetry are still required.

The camera diagnostic improves published-axis, known-intrinsics rotation
recovery from 55/480 to 116/480, with 116/116 accepted estimates within five
degrees. Alternate-axis accuracy is 78/116, and unknown-intrinsics cases
abstain. This leaves the primary generated-video camera-command method
technically unqualified.

Remaining software includes evaluator, scanner and whole-comparison/standalone-
case coordinator timing producers. Actual full-input calibration, measured
scene variance, independent design review and a finite funded budget are
required before freezing the powered cohort. The existing scientific
dispatcher, result registrars, final-evaluation and release paths still need
their real accepted inputs and end-to-end execution.

All 30 T0–T9 comparisons, final training seeds, held-out evaluation and blinded
quality reviews remain. Genuine independent source/caption/timing reviews,
approved moderation and safety inputs, actual operating-cost evidence and
applicable redistribution approval are also absent. Multiface, DL3DV and
FineVideo remain locked until Kubric genuinely closes with a verified release
or complete evidence-based no-release report.
