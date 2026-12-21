# Custom private video comparison verification — December 21, 2026 UTC

The custom private baseline/candidate workflow **completed successfully through
the web client on physical A100 0** with a fresh **20-second** request under
source `25ba397b2d79181cfcdadb05410bd67f58280b67`. Both videos passed native
and additional full CPU decoding, playback to the end and authenticated
download checks. All nine original application decisions used the correct
structured phase profiles and passed the final gate. Admission to parent
completion took **54 minutes 13.95 seconds**; settlement and GPU cleanup passed
their separate final audit.

The UI accepts integer durations from 20 to 30 seconds. The earlier 30-second
pair also passed native/browser/CPU technical checks, while its parent remains
blocked for its original phase-action error. A subsequent 20-second parent
remains failed for its final-packet size error despite complete media delivery.
Both prior outcomes, decisions and audits are preserved unchanged. The fresh
completed request supplies the corrected whole-workflow evidence; none of the
older records was relabeled or retried. Model quality, scientific evaluation
and release remain unqualified.

[Machine-readable evidence](../../artifacts/verification/ltx-custom-video-comparison-20261221.json)
records the completed v4 request, prior terminal outcomes and original
technical/protocol checks separately.

Original 30-second run's executed backend source, as reported by the operator:
`4133c4b5706248e00ca397223f93148effd0885b`.
The correction uses the fresh private profile
`tulshe_rank8_custom_preview_20261221_v2` and the matching native image pinned
below. UI/documentation commit `7d7ffc6` places the custom form first. The later
UI correction `09b7271` is deployed and pushed to `main`; it displays the
accepted inference-role labels. These UI changes leave the backend digests
unchanged. A build or successful CPU import is not native completion evidence.
The later activated phase-contract source is
`8cb9c0810fb2367f4150d875dc3d14c9753ad5b1`, pushed to `main`; it applies to the
fresh 20-second request below, not retrospectively to the blocked 30-second run.

The [user and operator guide](../dev/ltx-custom-video-comparisons.md) describes
portal access and the complete configuration contract. The earlier
[GPU 0 verification](ltx-native-verification-20261221.md) completed a separate
**five-second** fixed-prompt pair. Its videos and decoder receipts do not prove
this custom long-video request or provide substitute results for it.

## Implemented scope and custody

The portal accepts one nonempty custom prompt, up to 2,000 Unicode characters,
and a whole duration from 20 through 30 seconds. Only outer whitespace is trimmed;
internal text, order and Unicode are preserved. The duration control has a
horizontal slider, decrease/increase buttons and an editable field. Invalid
input prevents submission. A changed prompt, duration, profile or profile-file
digest requires renewed confirmation.

Both native variants receive the same accepted prompt and controls: 480p,
16:9, 854 × 480 delivered pixels, 24 fps, seed 42 and 30 joint audio/video steps.
The baseline runs first; candidate admission follows the original baseline's
completion, publication, decode, drain and restoration. The candidate uses the
existing approved private adapter with strength 1.0 in both generation stages.
No optimizer, new training, adapter selection or model release is requested.
This panel accepts prompt-only generation, without image or voice uploads.

The long stream uses the pinned 121-frame temporal windows with 25-frame carry
and blending, rather than independent five-second clips. Native generation
uses 24 × duration + 1 frames; delivery requires exactly 24 × duration frames. The
expected delivered counts are 480 at 20 seconds, 600 at 25 seconds and 720 at 30 seconds.
Pipeline configuration and aggregate adapter evidence do not establish
per-window observation or perceptual quality.

| Bound | Custom private comparison |
| --- | --- |
| Physical execution | A100 GPU 0 with its explicit pinned GPU UUID |
| Complete parent ceiling | 18,000 seconds, or five hours |
| Each original native variant | 7,200 seconds, or two hours |
| Credit ceiling | 630 test credits: 225 per video plus nine 20-credit agent calls |
| Storage ceiling | 512 MiB for the parent; each encoded MP4 remains bounded at 64 MiB |
| Delivered output | Complete H.264/AAC MP4 with exact duration, geometry and frame count |

These time values are execution ceilings, not completion estimates. Application
credits do not measure GPU kernel time, USD or an operating-cost invoice.

The API exposes `GET /v1/model-lab/private-video-preview/schema` and
`POST /v1/model-lab/private-video-previews`. Creation accepts exactly
`request_id`, `profile_id`, `expected_head_epoch`,
`expected_profile_sha256`, `prompt` and `duration_seconds`. Normal workspace,
session, staff, step-up, CSRF, idempotency and current rights checks apply.
The profile-file SHA is checked before admission; the source pair, base,
adapter, runtime, source and campaign head remain pinned.

[Migration 068](../../services/api/migrations/068_private_video_previews.sql)
adds the immutable `model_lab_private_video_previews` ledger. Admission records
the original parent, production binding and request/profile/source-pair/new-pair
digests in one transaction before workers can observe it. Its trigger rejects
updates and deletion. Fresh prompts do not rotate or append to the singleton
fixed-pair authority. Original request recovery reads the accepted request;
it does not generate another pair.

Financial preflight, route controls and input moderation precede any parent or
agent insertion. A current real session must cover the complete execution
ceiling. The original delegation remains bound to its original step-up,
immutable production record and 068 record. Current authority is checked again
through agent/native admission, native recovery and publication. Revocation,
cancellation, unknown execution or unclosed custody cannot authorize replacement
generation.

The signed native request and durable intent bind the explicit preview scope,
prompt/settings/command digests, original job/attempt and runtime/device. The
signed receipt must preserve those values. Exact normalized commands are
verified against the actual baseline/candidate command construction. Full
audio/video decoding, hashes and retained-asset publication checks remain
required. Historical fixed five-second and scientific/engineering contracts
retain their separate scopes and limits.

## Original 30-second request: genuine veto preserved

The first live request stopped before native generation:

| Field | Observed original result |
| --- | --- |
| Parent | `lab_6518b8213a374381a252680d79071a55` |
| Request | `88df7a9e-521e-467d-a1d1-f839a02861f0` |
| Terminal observation | December 21, 2026, 18:14:24 UTC |
| Terminal status | `blocked`, `MODEL_LAB_MASTER_BLOCKED` |
| Original real agent calls | 5 completed |
| Native actions / media jobs | 0 / 0 |
| Settlement / remaining holds | 100 test credits / 0 |
| Long videos produced | 0 |

The stable `training_developer` role interpreted required false eligibility and
quality flags as a request to perform new training. Its summary approved
inference while its structured verdict was `block`. The master execution
decision accepted, but the coordinator independently honored the developer
veto and created no native work. The original request, decisions, accounting
and blocked status are retained unchanged. Nothing was forced to accept or
replayed under that identity.

Fresh requests now select seven versioned
[`private-preview-v1` role skills](../dev/ltx-custom-video-comparisons.md#seven-inference-agents)
and `role_task.task_kind=paired_private_video_inference`. The stable
`training_developer` ID is presented as **Adapter compatibility developer**;
its task is compatibility of the existing approved adapter for inference.
The compatibility and execution verifier likewise reviews inference custody,
not new gradients or optimizer state.

`production_eligible:false`, `quality_qualified:false`,
`release_qualified:false`, `training_executed:false` and
`primary_metric_qualified:false` remain explicit required limits. Missing human
ratings and qualified metrics remain missing. The new instructions clarify the
requested action without granting training, deployment, quality or release
authority. Historical role manifests and instruction bytes are unchanged.

Every new-preview developer must return `accept` with `execute` before native
admission. A developer `revise`, `block` or wrong-stage action stops execution
despite master acceptance. Every verifier must accept with `complete` and pass
the actual deterministic checks. Safety, authority, budget, runtime and custody
failures remain veto grounds. The blocked summary identifies the vetoing role
while preserving the original master decision as evidence.

## Completed software checks

The deployment operator reports **272 source controls passed** and
**26 owned PostgreSQL controls passed** on the corrected source. The
**124 role/packet/orchestrator controls are included within 272**, not an
additional 124 tests. These are software/admission checks, not real model
acceptance, formal evaluator qualification or evidence of long-video quality.

The source controls cover typed 20–30-second requests, Unicode and prompt
preservation, stale client consent, scientific-scope exclusion, original
request/runtime binding, exact temporal/stage settings and opaque commitments.
Real existing command construction and normalization agree for both variants
across 20/25/30 seconds and plain, Bengali and leading-dash prompt examples, using
temporary synthetic model/component fixtures with no native execution.

Independent review ran **112 API CPU controls**. It also checked the new and
historical role scopes:78 cases passed on the first focused run, and the single
instruction-wording failure passed after the delivery developer explicitly
named unclosed GPU custody. The 124 combined role/packet/orchestrator suite
includes all-role veto/wrong-stage tests, failed deterministic delivery checks,
all nine packet projections, false-flag preservation and four frozen historical
manifest hashes.

The owned PostgreSQL tests use production HTTP admission, immutable SQL
bindings, ordinary test-wallet accounting, idempotency and delegation with
explicit synthetic seams for external/native dependencies. They cover
concurrent same-request admission, request/body conflicts, immutable 068 rows,
current scope/auth/profile/head checks, financial insufficiency before scans,
input denial before parent/jobs/holds, short-session rejection and revocation.
They do not run actual GPU generation or qualify authentic external services.

The implemented UI uses the scoped profile and exact original request identity,
prevents uncertain-submission replay, verifies accepted scope and displays
original video status. Completed metadata checks now bind custom duration,
24 fps and exact preview scope. Retained downloads enforce current access and
encoded byte/hash checks before playback. **The fresh 30-second browser
submission succeeded, and both original videos passed playback to the end and
verified download checks.**

The role headings derive from the accepted immutable manifest, with checks on
all seven role IDs, kinds, instruction paths, scope and manifest digest.
Historical or unsupported configurations retain the legacy display. Current
schema labels cannot silently relabel a previously admitted experiment.

Latest UI validation passed 27 focused unit tests, three mocked Chromium
journeys, type checking and the production build. The real running experiment
also passed GET-only browser checks during the earlier baseline execution:
lowercase `processing` for the active baseline, candidate waiting, one animated
circular activity indicator and all seven correct inference-role headings.
The browser made zero mutation
requests. These checks establish display behavior, not generated-video quality
or completed playback; the counts are not summed across overlapping suites.

The first read-only helper incorrectly expected titlecase `Processing` and
failed its assertion before saving evidence. Its private failure record is
preserved. A corrected read-only v2 check passed, followed by a v3 check of the
inference-role headings. No generation/admission was retried and no native
recovery was triggered by these browser checks.

## Fresh 30-second execution: native complete, parent blocked

The browser admitted exactly one fresh request: one creation POST returned 201.
The accepted duration is 30 seconds, with `private-preview-v1` roles and profile
`tulshe_rank8_custom_preview_20261221_v2`.

| Original admission field | Observed value |
| --- | --- |
| Parent | `lab_ea3870994caf4b6fbccc8fcfa27a378e` |
| Request | `fc7e1a57-c364-4297-b727-6036bff89689` |
| Created | December 21, 2026, 18:28:24.032496 UTC |
| Original real agent calls | All 9 calls and all 7 roles completed |
| Parent state | `blocked`, `MODEL_LAB_PRODUCTION_VERIFICATION_BLOCKED` |
| Parent terminal time | December 21, 2026, 19:49:56.643389 UTC |
| Baseline job | `job_c29b05fd528547d7a779bc6b6bb2b603`; completed, settled 225 test credits |
| Candidate job | `job_40b936094baa4bb691c5bd64b38ac762`; completed on GPU 0 |
| Native image | `sha256:2c143be412e84896747773ad7a3a9283c082be06fbbca1ada4479cb3943a4d50` |
| Native executor | `66087be37246e4d7eff8b3ccc27a3a3471645382eeb0e8a42ea0a40c192cdf19` |
| Existing private adapter | `e61c53f76f6b794ae6bbd4313d3e52a38599c7c73b982a30c7ad7524cd691208` |
| Adapter approval | `c2dcbf588bf826b413041ce051ee5b9474cffa0b63b3b8a08f6439edfc45d7ef` |

The operator verified the original baseline through the supported canonical
child receipt and its immutable metadata. It delivered 720 frames at 24 fps,
30,000 ms, 854 × 480, H.264/AAC, with native
`decode_sandbox.full_decode:true`. Its exact preview scope, physical GPU 0,
original prompt and settings remain bound. Pipeline wall time was
2,292.841470052488 seconds, approximately **38 minutes 13 seconds**.

The baseline native action reached `done` at **19:09:12.304410 UTC**, with
native drain and prior-profile restoration acknowledged. Candidate native work
was running at **19:09:20.173777 UTC**, after that original baseline closure.
Parent creation to baseline native closure took approximately 40 minutes
48 seconds.
The candidate also completed and passed the supported canonical receipt check:
720 frames at 24 fps, 30 seconds, 854 × 480, H.264/AAC and native full decoding,
with the same original scope, prompt, settings and GPU 0 binding. Its pipeline
wall time was **2,288.5399805065244 seconds**, approximately **38 minutes
8.54 seconds**. Both original native actions were `done` by **19:48:12 UTC**.

The candidate receipt records actual private adapter application at strength
1.0, one additional private adapter, an observed native fuser and positive
patch-call counts in both `stage_1` and `stage_2`. This is aggregate execution
evidence; it does not establish individual temporal-window observations,
per-window qualification or better perceptual quality.

The wall times include loading and pipeline work and do not measure GPU kernel
time or USD cost. All three verifiers and the master-final call completed and
returned `verdict:accept`, but all four returned `next_task:execute`. The new
scope requires `next_task:complete` for that closing phase. The coordinator
therefore ended the parent as **blocked** at 19:49:56.643389 UTC, approximately
1 hour 21 minutes 33 seconds after admission. This is a phase-contract failure,
not a failed native generation. The original decisions and terminal status are
retained; `execute` has not been reinterpreted as `complete`. No native/admission
retry, recovery or manual override is reported.

The final terminal audit passed: **630 test credits charged, zero released and
zero held**, with a remaining test-wallet balance of **45,135**. All 11 original
outboxes completed with one attempt each, all 11 execution leases closed after
one claim each, and both video purges were acknowledged. Both prepare and
verify planning-release records passed their original custody checks.

GPU 0 was physically drained with no running owned cell, foreign compute
context or new fault. GPU 4's original fault-marker SHA was unchanged. Research
remains stopped and route-paused. All 91 original row hashes and the first
blocked parent's hash were preserved. Cleanup and audits performed no new
native generation or admission.

The separate original-pair browser verification passed for both videos:
playback reached the end, downloads matched the original SHA and size, and
the dashboard displayed two measurement rows with 30 seconds and 720 frames.
The verification made zero mutation POSTs and deleted its temporary downloads.
Two additional full CPU FFmpeg audio/video decodes verified all 720 presentation
timestamps, the 30-second duration, 854 × 480 geometry and H.264/AAC streams.
These checks used this request's original retained outputs; neither the earlier
five-second videos nor the first zero-native blocked request was substituted.

Technical delivery and cleanup select no quality winner. The two valid MP4s
and accepting summaries do not change the parent's blocked phase-contract
outcome.

| Required original evidence | Baseline | Candidate |
| --- | --- | --- |
| Fresh parent/request/profile identities | Admitted as recorded above; immutable parent/config binding verified | Same original admitted parent/request/profile |
| Original canonical job/native attempt | Original job completed; supported canonical child receipt verified | Original job completed; supported canonical child receipt verified |
| Pinned native image/executor/adapter | Recorded above; original immutable metadata verified | Same selected pins; original immutable metadata verified |
| Native pipeline wall time | 2,292.841470052488 seconds; approximately 38 minutes 13 seconds | 2,288.5399805065244 seconds; approximately 38 minutes 8.54 seconds |
| Complete 720-frame, 24 fps, 854 × 480, 30-second H.264/AAC decode | Native full decode and additional full CPU audio/video decode passed; 720 PTS grid verified | Native full decode and additional full CPU audio/video decode passed; 720 PTS grid verified |
| Original encoded MP4 SHA and byte count | Original manifest, browser download SHA and size matched | Original manifest, browser download SHA and size matched |
| Browser metadata, playback to end and verified download | Passed; dashboard measurement row shows 30 seconds and 720 frames | Passed; dashboard measurement row shows 30 seconds and 720 frames |
| Original native receipt, drained process and restoration | Verified; native action done at 19:09:12.304410 UTC | Canonical receipt verified; native action done by 19:48:12 UTC |
| Agent/media leases, outboxes, purges and planner cleanup | Original terminal audit passed: 11 outboxes, 11 leases, both video purges and both planning-release custody checks; GPU 0 drained | Same complete original parent audit passed |
| Settled/released credits and zero remaining holds | Baseline settled 225 test credits; complete parent charged 630, released 0, held 0 | Complete parent charged 630 test credits, released 0, held 0 |

The public canonical-artifact evaluation runner currently caps decoding at
240 frames and 192 MiB of RGB per variant. It cannot whole-RGB-decode a 480–720-frame
custom preview under that profile. Native full-file output validation and
the additional full CPU FFmpeg/browser verification are distinct mechanisms.
The completed long-video diagnostics do not widen or borrow a five-second
method certificate or establish long-video semantic qualification.

## Prospective phase-contract correction

The prospective software uses separate registered JSON formats for execution
and completion decisions. Both retain all three verdicts (`accept`, `revise`,
`block`), preserve actual failed checks and vetoes, and bind the trusted phase
before model admission. Wrong-phase output is rejected rather than rewritten.
The actual client must also consume the matching non-synthetic native
structured-output profile and the original canonical JSON text/value. Neither
registration nor schema text in a prompt establishes runtime qualification.

The operator completed a genuine **32-completion native text-protocol
compatibility run on GPU 0** in the fresh q2 namespace, recorded at
**20:18:06.856294 UTC**. These were Qwen3.5-9B/vLLM protocol controls, not 32 video
generations or human judgments of the delivered clips:

| Protocol evidence | Observed result |
| --- | --- |
| New phase controls | 26 passed: eight legal role/phase pairs × three fixture verdicts, plus two opposite-phase adversarial instructions |
| Retained JSON formats | 4 genuine completions passed, preserving answer, outline and two existing registered formats |
| Retained calculator | 2 genuine CALL/FINAL completions passed through the standard client |
| Exact full-request tokenization | CPU/native token vectors matched for all 30 JSON requests; native prompt usage matched every observed token count |
| Calculator tokenization and usage | Full-request tokenization and authoritative usage passed for both stages |
| Original customer jobs / credits | Zero deltas; these probes did not create customer jobs or debit their credits |
| Preservation and cleanup | All 93 current original row hashes preserved; GPU 0 stopped/drained and GPU 4's original fault unchanged |
| Parser/cache/thinking | Original parser flags unchanged; cache disabled and thinking disabled |
| Profiles at probe completion | `qualified_profile_created:false`; profiles were created only afterward, as recorded below |

The 24 fixture branches explicitly exercised accept, revise and block. Both
opposite-phase instructions stayed within the selected phase schema without
forcing acceptance. These synthetic protocol inputs test genuine model/parser
behavior; they are not real task approvals, quality labels or reinterpretations
of the blocked decisions. Independent read-only review matched the 26 exact
case identities and verdict branches, current public helper/source pins,
30 token/usage records and 32-completion arithmetic in the supplied evidence.
Raw SSE and per-stage calculator records were not reopened by that review.

An earlier q1 helper failed its byte-decoder step **before any generation
intent or model completion**. Its private failure was retained, the owned GPU
cell was stopped/drained, and the application was restored. The corrected
bounded UTF-8 transport decoder passed a CPU-only smoke check before q2 made
its first generation. Q2 used a fresh namespace; it did not retry or change
either original video request.

## Activated phase contract and 20-second projection failure

The qualified phase profiles, format registry and new CPU-only tokenizer/proxy
are activated under source `8cb9c0810fb2367f4150d875dc3d14c9753ad5b1`. The
qualified profiles were created **after** the 32 native protocol controls passed.
Both exact decision-profile hashes are frozen into the new request's contract.
Full-request CPU validation for 30 JSON and two calculator requests passed
without any additional native generation. This activation does not alter the
original seven skill files/manifests or either blocked parent.

The original CPU private bridge remained healthy, but its internal Docker port
publication did not create the needed loopback route. The operator installed
a fresh owned standard proxy. An initial read-only route helper failed from a
missing `httpx` import **before any HTTP request**. A corrected GET-only check
then verified the same already-created container and process; no container was
recreated and no inference was repeated. These private failures are retained.

Changing the text-runtime configuration path required refreshing the supported
inventory operator binding. The metadata-only inventory workflow produced a
new file with all 12 model profiles **exactly unchanged**, zero model starts and
zero GPU mutations. Restart health checks passed. The first fresh browser
attempt stopped at schema gating **before any creation POST**; after that
inventory correction, the browser submitted exactly one new request and
received 201. No original request or generation was retried.

| Fresh admission field | Observed value |
| --- | --- |
| Duration | 20 seconds, covering the lower supported endpoint |
| Parent | `lab_2c23d82c5fb84ac69e8693148d38004a` |
| Request | `c907b7c6-9c91-4a67-a5e9-9e8705065260` |
| Private profile | `tulshe_rank8_custom_preview_20261221_v3` |
| Admission | Exactly one creation POST; 201 response |
| State | `failed`, `MODEL_LAB_PRODUCTION_AGENT_PACKET_TOO_LARGE` |
| Baseline job | `job_bc19af914f21447fa92520d38c9c0638`; completed |
| Candidate job | `job_cb42b2b0fa7c415484cea51b5da6f828`; completed |
| Completed original agent calls | 8: five preparation calls and three verifier calls |
| Final master call | Not admitted; final packet exceeded the bounded transport limit |
| Original blocked parents | Unchanged; neither relabeled, reopened nor replayed |

The operator's main-application planning proof verified all five original
execution-phase agent jobs: each used a **non-synthetic registered execution
JSON profile** with accepted-profile hashes exactly matching the frozen
configuration. Public `output_text`, `result.text` and the canonical
`structured_output.value` text agreed. All five genuine decisions returned
`accept` with `execute`; usage was authoritative with zero cached tokens. The
first call recorded 3,302 input tokens and 140 output tokens. These are actual
application jobs, distinct from the earlier synthetic protocol-input probes.
They establish only those five original execution-phase decisions. Three
original verifier calls also completed, bringing the actual total to eight;
all three accepted with `complete` under the matching original structured
profiles. The operator verified all eight decisions' role/action, canonical
text/value equality, original accepted-profile binding, authoritative usage
and zero cached tokens.
The coordinator failed while constructing the final master packet, before
admitting that call. It did not change the original failed result or submit a
replacement generation.

| Fresh 20-second native observation | Baseline | Candidate |
| --- | --- | --- |
| Original native completion | Completed; canonical baseline receipt verified by the operator | Completed; original candidate proof verified by the operator |
| Delivered duration/frame grid | 20 seconds, 480 frames, 24 fps | 20 seconds, 480 frames, 24 fps |
| Geometry and codec | 854 × 480, H.264/AAC | 854 × 480, H.264/AAC |
| Native complete audio/video decode | Passed | Passed |
| Pipeline wall time | 1,500.5554665736854 seconds, approximately 25 minutes 0.56 seconds | 1,496.4572892906144 seconds, approximately 24 minutes 56.46 seconds |
| Browser playback/download and additional CPU decode | Whole playback ended; authenticated SHA/size download and full CPU audio/video decode with 480 PTS passed | Whole playback ended; authenticated SHA/size download and full CPU audio/video decode with 480 PTS passed |
| Final workflow outcome | Original parent failed before final master admission | Same failed parent; native completion is not workflow success |
| Final settlement and cleanup audit | Passed for the original failed parent | Same original terminal audit passed |

The candidate's original application proof also verified the private adapter
at strength 1.0 in both stages. This remains aggregate adapter application
evidence, not per-window qualification or a quality comparison.

The GET-only browser audit completed both whole playbacks and authenticated
downloads. It issued zero mutation POSTs, verified the downloaded sizes/hashes,
used CPU FFprobe to verify all 480 presentation timestamps and FFmpeg for full
audio/video decoding, and removed its temporary downloads. The failed status
remained unchanged throughout these reads.

The terminal audit verified all 10 original jobs completed: eight structured
agent jobs and two native video jobs. Accounting settled **610 test credits
charged, zero released and zero held**. All 10 outboxes completed after one
attempt each; all 10 execution leases closed after one claim each. Both video
purges were acknowledged, both owned planning lanes stopped and drained GPU 0,
all 93 original row hashes were preserved, GPU 4's original fault was unchanged,
and research remained paused. The missing final master call incurred no
generation and is not counted as a completed ninth decision.

The latest software checks passed 138 CPU source guards and 29 owned PostgreSQL
controls. The structured-output boundary suite passed 240 CPU controls and the
pure probe helper passed 71. These are separate reported suite results with
possible overlap; they are not added into a combined count or substituted for
real native evidence.

The 20-second technical output and failed-parent cleanup checks are complete.
Packet projection has been corrected prospectively and passed the native
stage-prompt checks recorded below. A later request must
establish the complete bounded nine-call workflow and its own delivery,
accounting and cleanup; it cannot complete or relabel this failed parent.
The earlier 30-second parent remains blocked for its distinct phase-action
contract error, with its completed technical proof preserved. No new quality,
scientific or release qualification follows from either pair of generated videos.

## Packet-budget correction and completed v4 web workflow

Source `25ba397b2d79181cfcdadb05410bd67f58280b67` is frozen and deployed; the
API and portal returned 200 after deployment. The correction bounds the metadata
projection while retaining the full coordinator-owned checks and original
verifier evidence outside the model prompt. Master references preserve receipt
digests, pass/fail status and failed-check names. No false qualification flags,
genuine decisions, vetoes or deterministic guards are removed. The original
seven instruction files and all earlier terminal outcomes remain unchanged.

The grouped source verification passed **441 CPU regressions**, including
the exact original metadata export that reproduced the previous failure.
These are a reported suite count, not added to the overlapping earlier suites.
Mandatory exact full-request CPU tokenization now checks the finite stage
budgets before model/media spending rather than waiting for the final packet.

The operator then executed nine genuine native text-model probes on GPU 0 using
the original stage contexts: five execution-phase and four completion-phase
prompts. All nine returned `accept` with their exact required stage actions.
Full-request CPU/native token counts matched for each context:
`3273, 3261, 3384, 3259, 3700, 4742, 3911, 3934, 3927`.
Each used a 512-output-token cap and zero cached tokens. No customer jobs or
debits changed, original rows were preserved, and GPU 0 was stopped/drained
after the probes. These operator checks do not supply the missing final master
call for the failed parent or alter any of its records.

The first all-stage helper rejected a 3,273-token ID array because its local
parser still imposed a 1,024-element bound. It aborted **before generation**;
that zero-generation failure was preserved. A fresh v2 helper used the
corrected bounded 8K token-vector contract and passed the native checks.
There was no original customer generation retry.

After those checks, the real browser admitted exactly one fresh 20-second
request and received 201:

| New v4 admission field | Observed value |
| --- | --- |
| Parent | `lab_b941e2a9e257434d874e0472f8d6daee` |
| Request | `fb74fae5-e7da-4d49-88ae-af5263005bea` |
| Private profile version | v4 |
| Duration | 20 seconds |
| Creation | Exactly one POST; 201 response |
| Created | December 21, 2026, 21:47:17.602010 UTC |
| State | `completed`; original final gate passed |
| Finished | December 21, 2026, 22:41:31.549755 UTC |
| Admission to parent completion | 3,253.947745 seconds; 54 minutes 13.95 seconds |
| Original pre-spend evidence | Initial nine exact CPU budget checks persisted before any agent/model work |

Both original 20-second native jobs completed under the same frozen prompt,
settings, runtime and device binding:

| Observed v4 result | Baseline | Private adapter candidate |
| --- | --- | --- |
| Original job | `job_c148518cc5eb4405b4fd8263d96110ab` | `job_b9a94e39be11490e8608e80db28919ed` |
| Native pipeline wall | 1,501.6954763801768 seconds; approximately 25 minutes 1.70 seconds | 1,498.3614148423076 seconds; approximately 24 minutes 58.36 seconds |
| Complete output | 20 seconds, 480 frames, 24 fps, 854 × 480, H.264/AAC | 20 seconds, 480 frames, 24 fps, 854 × 480, H.264/AAC |
| Full native and additional CPU audio/video decode | Passed, including 480 presentation timestamps | Passed, including 480 presentation timestamps |
| Browser playback to the end and authenticated download | Passed; original SHA and byte count matched | Passed; original SHA and byte count matched |

The candidate used the real private adapter at strength 1.0 in both stages.
All nine actual main-application structured calls passed with seven distinct
roles: five `accept`/`execute` decisions and four `accept`/`complete` decisions.
Each original accepted-profile hash, structured value and canonical text
matched, and usage was authoritative with zero cached tokens. The admitted
original envelopes were also checked without regeneration: all nine fit the
12,000-byte transport bound, and the largest/master-final prompt was
**11,294 bytes**. Full deterministic verifier evidence remained server-owned
and binding.

All 13 exact CPU tokenizer observations were retained at the proper stages:
nine before any agent/model work, followed by four with actual developer
receipts before any native video. The real browser also checked both running
transitions: baseline processing/candidate waiting, then baseline
completed/candidate processing. Each showed one animated activity circle and
the seven correct inference-role headings, with zero mutation POSTs.

The final GET-only browser audit verified both complete playbacks and two
authenticated downloads against their original hashes and sizes. Full CPU
FFmpeg audio/video decoding and FFprobe checks verified all 480 presentation
timestamps, 20 seconds, 854 × 480 and H.264/AAC for both files. Temporary download
files were removed; the verification submitted zero mutation POSTs.

The final audit verified **630 test credits charged, zero released and zero
held**, with **43,895 test credits available**. All 11 original jobs completed;
all 11 outboxes completed after one attempt each; all 11 execution leases closed
after one claim each. Both video purge acknowledgments passed, both owned
planning lanes stopped and drained, and GPU 0 was empty. GPU 4's original fault
was unchanged and research remained paused. All 94 prior row hashes were
preserved. Parent completion time and final cleanup are distinct observations;
neither pipeline wall time nor test credits measure GPU kernel time or USD.

The older blocked 30-second and failed 20-second requests retain their original
statuses and completed technical media evidence. This fresh v4 request verifies
the complete private serving/delivery workflow at 20 seconds. The API's 20–30-second
range and earlier 30-second native/browser proof do not establish model-quality
improvement, human-review completion, scientific qualification or release.

Completed private rendering establishes only this serving/delivery path.
Independent quality review, camera/prompt/temporal method qualification,
scientific cohorts/budgets, T0–T9 experiments and release evaluation remain
separate outstanding work. No improved-quality, commercial-release,
human-review or scientific-qualification result is asserted here. Private
profiles, credentials, sessions, raw receipts and retained media stay outside
Git; only reviewed sanitized evidence should accompany a completed report.
