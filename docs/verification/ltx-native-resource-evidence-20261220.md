# Actual LTX native resource evidence — 2026-12-20

The full private-serving workflow now passes on physical A100 0: two original
native videos, nine actual model calls across seven roles, eleven measured
phase clocks, genuine verifier/master acceptance and terminal cleanup.
Browser playback/download checks and strict full CPU decoding also pass.
Two signed training engineering operations and their dashboard resource records
remain verified. Earlier failed and blocked runs, including v6, are preserved.

The powered cohort and complete resource budget remain unfrozen. Qualified
T0–T9 families, scientific campaign runs, human review submissions and adapter
releases remain **zero**. Multiface, DL3DV and FineVideo remain locked.

The deployed v7 source is `da1e78776181e59d123f5848eccfd51987d968bc`.
Earlier tests and native outcomes retain their exact source attribution. Exact
measurements, scopes and original proof digests are in the [sanitized JSON artifact](../../artifacts/verification/ltx-native-resource-evidence-20261220.json).
Earlier dated checkpoints remain unchanged.

## Completed training resource checks

Both operations used the pinned LTX-2.5 revision
`49b093a39c19169a8a81721dcc541e07e945232f`: S02, rank 8, `outer_qv`, seed 42,
320×320, 17 frames and two fresh optimizer updates.

| Input scope | New updates | Executor wall | Whole host pipeline | Controller GPU reservation | Peak allocated GPU memory |
| --- | ---: | ---: | ---: | ---: | ---: |
| Four records: two training, two validation | 2 | 23.2781 s | 118.8302 s | 31.6359 s | 38,497,799,168 bytes |
| Complete 1,360-record training/validation input snapshot | 2 | 30.9182 s | 209.0484 s | 38.2388 s | 38,343,693,824 bytes |

Whole host pipeline runs from host entry through input preparation, controller
wait, execution, drain, restoration and input cleanup. It excludes final
telemetry signing and persistence. GPU reservation is the authenticated
controller/admission interval and includes CPU and idle work. These intervals
overlap and must not be summed. They do not measure CUDA kernel busy time,
hardware-exclusive utilization or actual USD cost.

The complete-input operation copied and checked **1,120 training plus 240
validation records**, spanning 70 training and 15 validation scenes. Its
reported snapshot size was 1,860,793,015 bytes; the exact retained snapshot
mount was independently checked absent after cleanup. It cached at most two
sampled training clips and two selected internal validation clips on GPU.
Its eight before/after velocity-MSE observations are engineering measurements,
not an evaluation of every input clip or a powered quality cohort.

The full-input run used the default native kernel policy. It does not inherit
the earlier pilot's explicit deterministic policy or establish full-state
resume qualification. A midpoint checkpoint exists; no final deterministic
checkpoint or resume acceptance is inferred. Two updates do not complete an
epoch or calibrate a longer training run, other recipes, repeat seeds or the
72 possible configuration alternatives.

Public-key-only independent audits passed 185 checks for the four-record run
and 216 for the complete-input run. They authenticated the original signed
host/intent metadata and, for the latter, the prospective admission and full
retained plan. Gradient norms, finite losses, nonzero adapter change and
memory peaks are authenticated executor reports. The independent audits did
not read tensor or media payloads or make fresh hardware observations.

The original host receipt digests are `2b6859f9…` and `7af791a9…`. Full
configuration, input, runtime, adapter and audit digests are retained in the
JSON artifact. No weights, prompts, credentials or private storage paths are
published.

## Main application and actual dashboard

The local typed registrar appended two distinct `resource_profile` records
with `source_kind=signed_host_engineering_result`. Registration receipt
`87611e86…` records 36 prior curriculum receipt rows retained and 38 after the
append, with all original rows, phase records and 23 existing records in the
scientific-evidence table preserved. Registration dispatched no native work. These records grant no
scientific calibration, funding, quality or release approval.

An authenticated browser used the actual backend without HTTP fixtures and
matched **all 36 resource-table rows** to the API: the two new signed interval
profiles and 34 older profiles whose pipeline/reservation cells remain
**Unmeasured**. Browser cleanup completed. Proof `581c1076…` establishes this
API/UI agreement; it does not independently attest a deployed Git commit.

The resource-dashboard checkpoint used metadata authority v7. The current
v11 authority uses source `80427dff…` and authority-document digest `d3a5850c…`,
under deployed source `da1e787`. It permits only `official_evaluation_import`
and `official_evaluation_inventory`. Two new source-versioned metadata records
retain the previous 29, giving 31 scientific-table records. These are not
scientific campaign runs. All 38 curriculum rows, all five phase tables and
five earlier failed/blocked parent rows were preserved. No human approval or
broader scientific/native authority was added by this metadata rotation.

## Earlier web pair: videos pass, parent remains failed

The video comparisons serve the previously authenticated four-update rank-8
adapter `e61c53f7…`. Neither newly trained two-update resource-probe adapter was
activated for these videos; training resource checks and adapter serving are
separate evidence.

Experiment `lab_6d165904c308457c8963388c24f5347e` remains failed with
`input_limit_exceeded`. Both original canonical video jobs completed. Their
prospective media-phase clocks are:

| Variant | Media-phase wall | Output verification |
| --- | ---: | --- |
| Baseline | 463.432128191 s | Actual browser playback/download and full CPU decode passed |
| Candidate adapter | 487.288006176 s | Actual browser playback/download and full CPU decode passed |

These are `one_video_request_with_ordinary_moderation_and_cleanup` intervals,
covering moderation, admission/queue, original worker completion and acknowledged
cleanup. They are not GPU executor or reservation durations. Each output is a
five-second 854×480 H.264/AAC video with 120 decoded video frames at 24 fps.
Authenticated UI downloads matched the original output checksums.

The native pair proof is `a3f79b20…`; browser playback/download proof is
`7b6ae959…`; CPU decode proof is `b3eac7f3…`; independent metadata linkage is
`b34e5881…`. The later actual read-only browser still shows six measured
historical phase records and four unavailable records (`e67e4a1e…`). Unknown
durations remain null. No failed parent or incomplete clock was repaired by
backfilling evidence.

Source `fcf7c31` adds bounded production-agent metadata packets for the 9B
model while preserving the full original CPU verifier checks, canonical
identities, nine slots and unchanged exact-token admission guard. It uses
explicit digest references for omitted text. The original failed experiment
is preserved; this change requires a new authorized experiment.

## V3 observation failure preserved

Experiment `lab_9355b45f3cd9449189cbc60ac5a0e69b`, configuration
`ba48aa4cb1f5f45c7b8a7abc973d9f7251a0b1a66ad8e1aa30d629456a4864af`,
was admitted once through the actual web client without HTTP fixtures. Its
five planning model jobs completed and their five planning clocks were
measured. The baseline completed and drained, but the parent failed with
`PHASE_PRIOR_VARIANT_STATUS_ONLY`; the candidate was never admitted. The
reported charge was 325 application credits, which is not a USD cost.

The original baseline worker receipt is completed, with a 444.38354196-second
worker interval. That narrower interval does not replace the full parent
media-phase clock: the latter remains unavailable with
`PHASE_PARENT_INTERRUPTED`. The retained diagnosis shows a completed worker
receipt and a failed persisted phase guard. Controlled source interleavings
reproduce a stale-observation race consistent with that failure; the exact
live thread schedule was not recorded. No retrospective timing was added.

Authenticated HTTP GET and full CPU decoding of the baseline passed
(`e3166288…`), with the same `36e60351…` checksum as the earlier baseline.
This was **not a browser UI test**. Terminal observation `51f00248…`, drain
proof `f1a26794…` and diagnosis `e26ab01a…` retain the actual failed outcome,
completed baseline, absent candidate and original cleanup. No native action
was replayed.

The eight-line coordinator fix in `793c34b` finishes the original local media
ticket before any new admission read. A still-pending ticket causes another
observation loop; failed/cancelled children fail promptly. Worker heartbeat,
lease rules, SQL fences and genuine cleanup-failure checks are unchanged.
Missing local tickets still encounter the strict persisted status-only gate.
The original failed v3 and its unavailable clock remain immutable.

## V4 cleanup timeout and v5 planning block preserved

V4, `lab_442817924d2c451dbbcb718e56b2958f`, completed five planning jobs
and its baseline. The candidate was never admitted; the parent failed with
`PHASE_MEDIA_CLEANUP_NOT_ACKNOWLEDGED`. The narrower original worker receipt
is completed at 443.959475787 seconds, while the full parent media clock
remains null with `PHASE_CLEANUP_ACK_TIMEOUT`. Authenticated HTTP retrieval
and full CPU decoding of the retained baseline passed (`01a704c3…`).

Its durable purge acknowledgement arrived 61.973626 seconds after completed-job
update, 1.04582 seconds after the parent had failed. Later read-only validation
authenticated the original cleanup facts; it did not repair the failed parent
or backfill its unavailable timer. The new supervised purge worker runs the
existing canonical cleanup one row at a time every five seconds, independently
of slow generic lifecycle work. Generic cleanup retains a one-row fallback.
The original identity, acknowledgement, SQL and 60-second guards are unchanged.
This scheduling change is not a loaded-queue or fleet latency guarantee.

V5, `lab_7c2280d8238647daad51dc6060da21c3`, completed five planning calls
and clocks but was **blocked** by `MODEL_LAB_MASTER_BLOCKED`, charging 100
application credits and admitting zero videos. The compact agent packet omitted
its operation enum and original task context; the evaluation developer treated
false quality/deployment flags as prohibiting private serving. The coordinator
correctly honored that developer veto. That result remains blocked.

Source `ca03552` restores the exact operation, task goal, stage request,
accepted budgets and delivery metadata. It preserves false qualification flags,
the original skills, developer vetoes, full CPU verification and token limits.
The independently rendered controls cover all nine slots. Twelve exact pinned
tokenizer reconstructions fit within 8,000 tokens, with a maximum of 3,442.
These include three genuine historical verifier reconstructions and nine
explicit counterfactual maximum envelopes. No inference ran in that tokenizer
check. Private native images are unchanged.

## V6 native mechanics verified; model decision remains blocked

`private_gpu0_rank8_20261220_v6` was admitted once through the actual browser as
`lab_259a73235ea3423082785bdbfe1b470e`, configuration `f58b9dac…`.
Both original video requests, all nine model jobs and all seven role tasks
completed. All eleven original phase clocks are measured, with zero unavailable
clocks. The settled charge is 630 application credits and zero held; actual
USD cost remains unavailable. Source and services were frozen during execution.

| Variant | Full media/moderation/cleanup wall | Delivery checks |
| --- | ---: | --- |
| Baseline | 452.835076036 s | Browser playback/download, checksum and strict full CPU decode pass |
| Candidate | 443.314101093 s | Browser playback/download, checksum and strict full CPU decode pass |

Each video is five seconds, 854×480 and 120 decoded frames at 24 fps. Canonical
receipts identify physical GPU 0, actual adapter/base binding, original drain
and restoration. Actual UI timing rows match all eleven API records. Request
intervals include CPU/queue/idle time, and concurrent agent intervals overlap;
they are not GPU busy time and must not be summed as campaign elapsed time.

All three deterministic verifier receipts were recomputed and matched the
accepted verifier inputs and final-master packet. Every serving check passes.
The data verifier nevertheless returned **revise** and evaluation verifier
**block**, requiring primary metrics, human review and release qualification.
The training verifier accepted; the master correctly honored the veto. Parent
status remains `MODEL_LAB_PRODUCTION_VERIFICATION_BLOCKED`. No accepted
workflow or retroactive decision replacement is claimed.

The canonical blocked-outcome proof is `f2d1fdb1…`; live observation `633e7cb8…`;
actual browser playback/download `12e18e4e…`; timing UI `7cd48f60…`;
strict CPU decoding/observation `73af8256…`. The latter verified original
bytes, all 120 presentation timestamps and 147,571,200 RGB bytes per video
without crop, scaling or resampling. No adjacent frames are byte-identical.
These are photometric/timing facts. Unknown camera intrinsics cause abstention;
primary, semantic prompt and temporal-quality endpoints remain null/unqualified.

After original planning-lane release and GPU 0 drain, the normal consumer was
restored with process-local collectors removed; all 20 enabled services run.
Research stays stopped and indefinitely route-paused; GPU 4's fault is unchanged.
A repeatable-read audit (`c1ed5cc4…`) retained all 27 prior scientific-table rows,
38 curriculum rows, original phase rows and four older failed/blocked parents.
The current authority still grants only the same two metadata kinds. V7 is verified separately below; the blocked v6 stays immutable.

## V7 private-serving workflow verified

`private_gpu0_rank8_20261220_v7`, experiment
`lab_de091ae96c534d9e883fced682f5b926`, configuration `c67bdc3d…`,
completed its original workflow. All nine actual model verdicts accepted.
The three deterministic verifier receipts were recomputed and matched the
original accepted inputs, persisted role evidence and final-master packet.
The final master accepted with `complete`; no veto was ignored or replaced.

The new seven skills under `agents/model_lab_private_serving_v1/` apply only
through an explicitly approved new pair with scope `private-serving-v1` and
manifest digest `6ab9f4ba…`. The server freezes and rechecks that scope/manifest.
HTTP callers cannot choose them; legacy and campaign skills remain unchanged.
False quality, primary, production and release flags stay required limitations.
A completed private serving check does not close the scientific campaign.

| Variant | Full media/moderation/cleanup wall | Delivery checks |
| --- | ---: | --- |
| Baseline | 445.674108787 s | Actual browser playback/download, checksum and strict full CPU decode pass |
| Candidate | 443.390268043 s | Actual browser playback/download, checksum and strict full CPU decode pass |

Both outputs are five seconds, 854×480, with 120 decoded frames at 24 fps.
All nine original agent jobs, seven role tasks and eleven phase clocks are
completed/measured; zero clocks are unavailable. The actual timing UI matches
all eleven API records. Both canonical receipts bind the existing four-update
adapter/base controls and physical GPU 0. The settled charge is 630 application
credits with zero held; actual USD cost and GPU busy time remain unavailable.
These intervals include CPU/queue/cleanup work and overlap where calls run
concurrently. One matched pair establishes neither a speedup nor reliability
or quality statistics, full resource coverage or a funded campaign budget.

The positive canonical proof is `726da457…`; live observation `33a13173…`;
actual browser playback/download `57aa6fee…`; timing UI `15d50ed0…`;
strict CPU decode/frame-PTS observations `ab9374d8…`. The separately pinned
CPU input plan verifies the original downloaded bytes, complete presentation
timestamps and all 147,571,200 RGB bytes per clip without crop/resampling.
Unknown camera intrinsics cause abstention. Primary, prompt and temporal-quality
scores remain null/unqualified. No new training or model-quality claim is made.

Original prepare/verify planning lanes released, GPU 0 drained, and the normal
consumer was restored with all scoped collector variables removed. All 20
enabled services run. Research remains stopped and indefinitely paused;
GPU 4's original fault is unchanged. The post-run repeatable-read audit
`38a9fab3…` preserves all 29 prior scientific-table records, 38 curriculum rows,
original phase rows and five prior failed/blocked parent rows. Genuine human
reviews, scientific runs, frozen final cohorts and releases remain zero.

The merged scope implementation passed 283 CPU controls and seven nonce-owned
PostgreSQL controls, with no skips and all temporary SQL resources removed.
Independent review repeated 283 CPU cases plus 47 additional controls. Twelve
counterfactual exact-token checks fit at 2,035–3,168 tokens under the unchanged
8,000 limit. The invalid first observer's mapping-key count and one failed
preparation path check are retained; neither admitted a model/job. See the
[scope runbook and source evidence](../dev/ltx-private-serving-role-scope.md).

## Source checks and remaining work

The earlier `fcf7c31` merged-source proof (`e9e08416…`) records 165 backend CPU controls, seven
nonce-owned PostgreSQL controls, eight web unit controls, one HTTP-fixture
browser regression and a successful web build. All pass with zero skipped
backend/SQL cases; the exact owned container, volume and network were removed.
Tests did not use the application database or GPU. These scopes overlap and
are not a count of model-quality qualifications. The actual-browser evidence
above is separate from the fixture regression.

The deployed `793c34b` race fix additionally passed 173 targeted CPU controls
with zero skips (`82dc1482…`). Independent review repeated 171 CPU controls
and four before/after interleaving checks: the old source reproduced the
failure, and the fixed source completed the original timing ticket before
candidate admission. This is source/control verification. The merged source with the purge scheduler
passed 195 CPU controls and 11 owned PostgreSQL controls with zero skips; all
owned SQL resources were removed. The operation-context fix passed 225 merged
CPU controls, while independent review passed 226 plus 54 rendering/contract
checks. These overlapping suites must not be summed.

Camera v4's published-axis, known-intrinsics conditional result improves from
55/480 to 116/480 on already-exposed clips. It remains **unqualified** as a
primary camera-command metric. The missing capabilities are independently
identified background, verified archive axes, world/subject anchors and fresh
generated-video assessment with unknown intrinsics. See the [camera artifact](../../artifacts/verification/ltx-camera-v4-20261220.json).

Two new offline tools advance the automatic work without granting qualification.
The [decoded-frame producer](../dev/ltx-decoded-video-observations.md) records
actual frame hashes, duplicates, photometric differences and presentation-time
cadence; missing intrinsics cause camera abstention. It passed 47 merged and
47 independently repeated CPU controls, plus 15 independent scalar/hash checks.
The producer ran on both original v6 and v7 outputs through the verified CPU
input chains above. Primary, semantic prompt and temporal-quality endpoints
remain null and unqualified.

The [campaign sensitivity tool](../dev/ltx-campaign-sensitivity.md) passed 134
merged CPU controls, independently repeated. Its actual metadata-only CLI run
reproduced the 4,089,260-credit scenario quote floor and kept all seven required
wall-phase ranges unknown. Credits are neither USD nor approved funding. Under
the explicit hypothetical primary variance 0.09, 200 independent scenes give
about 65.4% normal-approximation power; 283/379 scenes meet the corresponding
80%/90% conditional targets. Those assumptions are not measured Kubric variance
or a universal statement that smaller designs cannot work. The cohort and budget
remain unfrozen. These tools change no critical source closures or runtime pins.

The remaining work includes implementable software and scientific work:

1. Implement and independently qualify a primary generated-video method and
   its typed registration adapter. The current v3/v4 adapters remain negative
   diagnostics. A closed camera/prompt/temporal scoring producer is still
   needed; authenticating supplied numerical reports does not execute that
   evaluation bundle.
2. Implement inclusive whole-comparison and standalone-case coordinator
   clocks with their exact workload boundaries. Carry the bounded private media/agent measurements into legitimately scoped
   calibration and finish matching full-configuration resource coverage.
3. Complete a bounded engineering scanner bootstrap before initial scientific
   funding. Existing scoped critical-scanner timing is limited to F01 and does
   not resolve first-campaign budget admission. Measure required scanner,
   evaluator, reliability and safety overhead instead of assigning labels to
   historical durations.
4. Build the finite full-phase compute/storage budget from genuine measured
   units. This one complete-input two-update S02 point cannot fund the other
   alternatives or later training. Actual invoice-backed pricing/usage,
   qualified moderation and distribution-rights evidence remain separate
   requirements.
5. Obtain genuine independent source/timing/source-independence, statistical
   and blinded quality reviews. There are zero human submissions. Qualified
   endpoints and measured independent-scene variance must precede powered
   cohort/protocol freezing; seeds, views and reviewers do not multiply scene
   groups.
6. Execute the full 30-comparison T0–T9 campaign: four baseline-only controls,
   24 screenings and two validation-selected repeat runs. Then perform the
   final held-out evaluation, required safety and independent review, and a
   justified adapter release or complete evidence-based no-release decision.

Later datasets stay locked until the current dataset genuinely closes. This
resource evidence does not constitute a scientific release evaluation.
