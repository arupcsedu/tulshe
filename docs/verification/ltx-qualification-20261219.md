# Kubric qualification work, 2026-12-19

This is a historical batch snapshot. The later
[campaign implementation and verification report](ltx-campaign-completion-20261219.md)
records the completed GPU0 queue, actual database registration and subsequent
application work. Preserve the failures and original qualification boundaries
below when comparing the two reports.

Work continued on the [sequential dataset plan](../dev/ltx25-dataset-curriculum-plan.md).
This batch adds a temporal camera diagnostic, cohort/workload planner, isolated
resource inputs, physical GPU ownership checks, durable checkpoint interruption
and a state comparator. Four additional bounded native training profiles passed.
**No T0–T9 technique, dataset closure, camera-quality gain or model release is
qualified.** Later datasets remain locked.

The [public evidence index](../../artifacts/verification/ltx-qualification-20261219/README.md)
links the sanitized records, their scope and the exact source commits needed to
rebuild each probe image. Raw clips, weights, optimizer state, secrets and private
operator receipts remain outside Git.

## Source and timing review

The actual database still contains zero source-review records. The pinned
18,624,403-byte review ZIP was checksum-verified; its 24 human assessment rows
are blank and rejected by the intake validator. No media/pose members were
decompressed by this readiness audit and no agent supplied human judgments.
The packet's pinned identity and metadata were checked; this is not a new
visual review of every media file.

Independent reviewers need their own authorized accounts and must submit their
own completed assessments. The campaign operator cannot self-review. See the
[packet and submission instructions](../dev/kubric-camera-evaluation.md#concrete-human-source-review-packet)
and [readiness evidence](../../artifacts/verification/ltx-qualification-20261219/source-review-status.json).
These source reviews precede the later blinded comparisons of trained outputs.

## Camera evaluator: implemented, not qualified

The opt-in v2 estimator tracks grid-balanced corners through every intervening
frame with forward/backward consistency checks. It evaluates a fixed four-frame
segment schedule, both-frame support, static bearings, rotation and conditional
essential geometry. It composes rotations and retains segment directions; it
never sums unit translations into a metric trajectory or fabricates world-axis
orbit labels. Returning motion, focal changes and ambiguous geometry have
explicit handling. Thirty-three synthetic controls and the existing forty-four
camera/input regressions passed, with independent additional geometry checks.

A frozen, independently reviewed driver then assessed all 240 already-exposed
validation videos: 17/49-frame windows and known/assumed intrinsics, totaling
960 observations across fifteen scene groups. It used hash-verified private
snapshots, opened no training/test media or reference images, and removed
307,173,316 snapshot bytes before report publication. CPU wall time was 356.88s;
the evaluator dispatched no GPU work. An independent reaggregation passed
13,648 record, denominator and source-pin checks without reopening the corpus.

| Known-intrinsics diagnostic | Original endpoint estimator | Temporal v2 |
| --- | --- | --- |
| Whole-window recovery observations | 273/480 | 234/480 |
| Rotation within 5° under published-c2w interpretation, all windows | 217/480 | 207/480 |
| Rotation within 5° under fixed Blender-to-optical hypothesis, all windows | 165/480 | 94/480 |

The coverage contracts differ: the old method checks endpoints; v2 requires
every scheduled segment. These numbers do not establish an improvement.
Under assumed intrinsics, v2 explicitly abstained on all 480 windows. Its
conditional segment directions are retained as diagnostics, not independent
samples or a camera-command score. Neither source-axis interpretation was
selected for scoring advantage.

The publisher documents archive extrinsics as camera-to-world but does not
establish their optical-axis conversion in the retained archive description.
Raw generator camera matrices and the separate positive-depth unprojection
helper do not identify the unpublished archive conversion. Both fixed axis
hypotheses remain conditional. See the
[pinned dataset description](https://raw.githubusercontent.com/TRI-ML/Kubric-5D/9272f3620382908d294516f24114dafb7dbeff7d/README.md),
[generator camera definitions](https://github.com/TRI-ML/Kubric-5D/blob/9272f3620382908d294516f24114dafb7dbeff7d/data-gen/kubric_custom/kubric/core/cameras.py)
and [unprojection helper](https://github.com/TRI-ML/Kubric-5D/blob/9272f3620382908d294516f24114dafb7dbeff7d/data-gen/data_utils.py).

Moving foreground, unknown intrinsics, missing real focal-change coverage,
subject/world anchors and independent assessment remain unresolved. The old
failed report is unchanged. [Development evidence](../../artifacts/verification/ltx-qualification-20261219/camera-development.json)
and the [v2 runbook](../dev/kubric-temporal-camera-diagnostic-v2.md) state these limits.

## Powered cohorts: checked planning, no freeze

The [offline planner](../dev/ltx-cohort-power-planning.md) separates independent
scene-level quality from operational request reliability. It supplies a
conditional normal approximation, conservative bounded-score sensitivity,
joint-power accounting and exact zero-event binomial endpoints. Views, frames,
training/generation seeds and reviewer votes do not multiply independent scenes.
Thirty-two independent numerical/provenance checks passed.

For one binary pair per independent scene, assumed discordance 0.10 and expected
gain 0.10 give difference variance 0.09. Requiring a central-95 lower bound above
0.05 gives approximately **283 groups for 80% power or 379 for 90%** under the
stated normal assumptions. Those are hypothetical planning inputs, not measured
Kubric outcomes or universal minimum sample sizes. The current fifteen-scene
selection does not satisfy that particular design. Conservative sufficient
bounds alone cannot prove every smaller or narrower design impossible.

Separately, zero candidate-only failures need 368 independent matched requests
for the central-95 upper endpoint to be at most 1%; a one-sided-95 endpoint
needs 299. Repeated correlated requests are not independent binomial trials.
Three reviewers per pair support validity but do not triple the scene count.

A fifteen-scene, 26-candidate/checkpoint scenario with one prompt/seed/profile
per scene estimates 390 pairs, 780 videos, 95.60 pipeline hours and 245,700
virtual credits using the one measured S00 serving pair. Standalone prompt and
conditioning controls, operational cohorts, training, queueing and restoration
need separate accounting. These are conditional estimates, not GPU occupancy,
USD costs, approved ceilings or evidence that the complete T0–T9 schedule fits.
No ceiling was raised and no cohort was sealed. See the
[actual draft](../../artifacts/verification/ltx-qualification-20261219/cohort-draft.json).

Only bounded publisher metadata was fetched for possible **current-dataset**
evaluation expansion. The official validation and test archives each declare
200 scenes, with index/sidecar agreement. Their archive bytes and actual scene
overlap were not inspected. The current publisher index omits Tiny; its separate
checksum matches the existing pin. The importer remains Tiny-only; official
evaluation archives need a separate versioned ingestion path. No archive was
downloaded, no official split was pooled to reach a target count, and no later
dataset was accessed. [Inventory](../../artifacts/verification/ltx-qualification-20261219/official-evaluation-inventory.json).

## Native resource progress and the stopped preparation

The resource runner now authenticates the registered manifest before selection,
hashes training/validation metadata and copies only four predetermined MP4s:
one view from each of two training and two validation groups. The native child
sees only that read-only snapshot, verifies all four videos before CUDA and
retains source hashes/config identity. No pose, reference, archive or sealed
test file is opened. Snapshot retention follows original CUDA custody; uncertain
started operations cannot lose their input mount. A live CPU scope check and
76 focused tests passed. [Input evidence](../../artifacts/verification/ltx-qualification-20261219/probe-input-isolation.json).

Seventeen additional two-update resource probes were preregistered, bounded to
physical A100 4, 300 executor seconds per case, 34 new updates total, three hours
and 20 GiB overall. Earlier foreign-container preflights failed and remain
recorded. A later actual preflight found no foreign allocation or physical GPU4
compute process, so the original bounded batch began.

Four cases completed: S01 minimal captions, S02 rank 8, S04 expanded outer
attention projections and S06 lower learning rate. All eight updates had finite
positive gradients and changed adapters. Executor wall times were approximately
29–31 seconds and training-stage Torch peak allocated memory approximately
38.3 GB. These exclude host weight verification, controller startup and
restoration, and are not physical GPU-time or cost measurements. Independent
checks verified actual adapter/checkpoint bytes, selected mounts, GPU4 UUID,
child synchronization/reaping, CUDA drain and original-profile restoration for
each completed case.

The four independently checked profiles were registered through the trusted
local bridge: **eleven resource profiles and thirteen receipts** now exist.
The original nine receipts, campaign head/epoch and prior experiment snapshots
remain unchanged. All T0–T9 techniques remain pending and the failed metric
continues to block campaign training. No source/human review was fabricated.

S07 stopped before native-container creation. Its Docker allocation precheck
missed three CUDA processes outside Docker; after the owned Story peer stopped,
physical drain correctly refused to proceed. No S07 optimizer update or native
container exists. Its input snapshot was removed safely before CUDA admission,
and the original operation/fault remains immutable. The batch stopped after
four completed cases; thirteen requested profiles remain unexecuted.
[Partial results](../../artifacts/verification/ltx-qualification-20261219/resource-screen-status.json)
and [canonical registration](../../artifacts/verification/ltx-qualification-20261219/canonical-resource-registration.json)
preserve the distinction between resource engineering and full-technique completion.

The corrected runner now compares two physical GPU PID snapshots with PID-only
Docker `top` output for the exact attested prior container **before** any peer
eviction. Unknown, malformed or unavailable ownership fails before stopping a
service. Local `/proc` absence is not GPU clearance. A live test detected the
three foreign contexts and changed neither service state nor the existing fault.
The strict post-stop drain remains mandatory for a later race.

Original Story restoration requires actual physical GPU4 emptiness, exact
original operation/container absence and unchanged prior identity under the
existing controller lock. The restoration-only watcher never signals foreign
workers, resets a GPU, retries S07 or admits training. Its fault removal and
restoration are protected by re-fencing on failure. **Restoration remains
pending while the three foreign contexts occupy GPU4.** Host APIs/web are
healthy; native Story availability is not claimed during that fence.
[Restoration state](../../artifacts/verification/ltx-qualification-20261219/recovery-state.json).

## Broader interrupted-resume implementation

The operator runner now supports bounded seeds 42/43/44 and an explicit durable
midpoint interruption. It verifies the committed checkpoint, flushes payloads
and directories, writes an intent-bound trigger and cooperatively interrupts
the unchanged engine. The original native operation stays failed; verified
drain/restoration and a new, explicitly identified resume operation are required.
The resume intent/mount binds the interrupted source path, not merely a hash
that could also belong to a fresh run.

The CPU comparator verifies private plan/source/image/config/custody bindings,
individual file hashes before weights-only loading, and exact decoded weights,
optimizer, RNG and loss/gradient history. Cross-arm serialization equality is a
diagnostic, not a requirement for equal decoded state. Seven actual Torch cases
passed in an isolated CPU image, alongside metadata/fault controls. The proposed
five-profile experiment has fifteen original operations and forty new updates;
**none of those broader native resume operations has run**. Main-app automatic
resume remains unavailable. Its private plan is frozen against external SHA-256
`27095db7ad654df8d02c4c123cddd8669874a8281a6c6cef67d02b9559f77bf7`.
An independent review passed 97 checks on its exact configs, commands, input
scope, source/image pins, interrupted-source lineage and budgets.
S17 uses seed 43 to exercise actual caption-dropout control flow, not to select a
better quality result. [Protocol evidence](../../artifacts/verification/ltx-qualification-20261219/checkpoint-protocol.json)
and [runbook](../dev/ltx-interrupted-resume-qualification.md).

## Deployment, web behavior and remaining gates

The CPU training package was rebuilt and its stopped owned cell replaced while
preserving the old image/container. The new cell remains stopped and never
started. Original private purpose/rights records and all twelve preparation
profiles are byte-equivalent. All nineteen application processes restarted
healthy. This CPU package refresh is separate from the later native probes and
does not establish GPU qualification for the new installed image.
[Historical refresh snapshot](../../artifacts/verification/ltx-qualification-20261219/runtime-refresh.json).

The browser confirmed the refreshed pilot schema and seven historical agent
cards. Old private videos correctly expired under their one-day child retention:
job content is redacted and previews unavailable. A misleading waiting message
for these completed records was fixed; retained rows remain independently
verified when available. Seven focused browser cases, 1,258 web unit tests and
the production build passed. A live GET-only browser check verified the new
message, expiry/redaction and absence of preview/generation requests. Earlier
failed observer expectations and one private Fetch scripting error are retained.
[Web evidence](../../artifacts/verification/ltx-qualification-20261219/web-retention.json).

The final merged CPU suite passed 260 cases with seven host-Torch skips; the
separate native-image CPU run executed all seven tensor cases among eighteen
passing cases with zero skips. These are distinct test runs, not a claim of one
all-green host run or of native interrupted-resume qualification.
[CPU controls](../../artifacts/verification/ltx-qualification-20261219/cpu-controls.json).

The final independent read-only host/database audit passed eighteen preservation
assertions: the original nine receipts remain unchanged within thirteen, the
wallet remains 50,415 available/zero held, canonical job/accounting counts are
unchanged, GPU0 research is unchanged and all nineteen host processes are healthy.
The four stopped probe containers account for the increase from 139 to 143
containers after the CPU refresh. Its separate **GPU4 operational readiness is
false**, with Story still stopped/fenced and three foreign physical contexts.
[Preservation audit](../../artifacts/verification/ltx-qualification-20261219/final-preservation-audit.json).

A separate historical inventory discrepancy predates this task's mutations:
the earlier 139-container phase included foreign `/dgx86_qwen`, which was absent
from this task's initial 138-container baseline. Its caller/cause is unknown;
this task did not stop or remove it. The later CPU refresh added one stopped
owned cell, followed by four stopped probe containers. Later transient foreign
Gemma/Qwen preflight changes are separate observations and do not explain that
earlier disappearance. [Historical disclosure](../../artifacts/verification/ltx-qualification-20261219/historical-host-disclosure.json).

Next work is ordered: restore the exact prior GPU service after foreign CUDA
drains; run the remaining guarded resource profiles and actual interruption
controls; obtain independent source/timing decisions; qualify a camera-command
evaluator; freeze a powered cohort and complete finite budgets; qualify the
remaining serving profiles and main-app campaign activation; execute every
T0–T9 comparison, final seeds and sealed evaluation; then complete blinded review,
distribution-scope checks and a release or complete no-release report. No later
dataset opens before current-stage closure.
[Release readiness](../../artifacts/verification/ltx-qualification-20261219/release-evaluation-readiness.json)
records these as unfinished gates, not a release decision or completed stage.
