# Custom private Tulshe video comparisons

The implemented **Private video comparison** panel accepts your own scene prompt
and an integer duration from **20 to 30 seconds**. One request generates the
scene with the pinned LTX-2.5 baseline and the approved private Tulshe adapter.
The matching implementation is deployed for private testing. Completed native
outputs and a successful parent workflow are different observations: the
earlier 20-second parent failed after both videos were delivered. Its packet-size
correction is deployed, and a fresh full 20-second comparison has now completed
with all nine agent calls, native delivery, browser and cleanup checks verified.
Measured results and source pins belong in the separate verification report.

## Open the portal

From your local machine, forward the existing private application ports:

```bash
ssh -N -L 5173:127.0.0.1:5173 -L 8000:127.0.0.1:8000 arup@73.251.38.252
```

Keep the connection open and visit **http://localhost:5173/#/model-lab**. Use
`localhost` consistently for the session and browser checksum verification.
The development login is for private local testing, not public hosting.

1. Sign in as **Local operator** and choose the Alpha workspace.
2. Open **Staff → Verify local staff identity**, then return to **Model Lab**.
3. In the primary **Private video comparison** panel, choose **Private candidate**.
4. Write your **Scene prompt**. Describe the subjects, setting, action, camera
   movement and lighting. The limit is 2,000 characters. Outer whitespace is
   trimmed consistently; the text inside the prompt is preserved.
5. Set **Comparison duration (seconds)** using the horizontal slider, the
   decrease/increase buttons or its editable text field. Use a whole number
   from 20 to 30; the initial duration is 20 seconds.
6. Review the displayed limits and check **Use this prompt and duration for both
   models within the displayed credit, execution and storage limits**.
7. Click **Generate baseline and candidate** once. Follow the resulting
   experiment's **Video generation status** and agent activity.

Changing the prompt, duration, candidate or refreshed profile requires new
confirmation. Invalid duration text prevents submission rather than silently
using a previous valid duration. If the session cannot remain valid for the
complete execution ceiling, the panel shows sign-in guidance: sign out, sign in
again, verify the local staff identity and refresh the comparison profiles.

The separate **Fixed five-second verification** panel retains the historical
approved fixed-prompt operation. It does not submit the custom prompt above.

### Timed comparisons

With the timeline-capable private runtime installed, write the setting and
details that apply throughout the video above the first beat. Use consecutive
time ranges that cover the entire selected duration. For example, select 30
seconds and enter:

```text
One continuous tracking shot of a blue toy rover in a white studio.
The same green arch and three red cubes stay fixed on the floor.
[0:00–0:08] The rover waits beside the arch. The camera moves alongside it.
[0:08–0:17] The rover drives slowly under the arch.
[0:17–0:25] The rover continues past the arch and slows to a stop.
[0:25–0:30] Hold on the parked rover as the camera comes to rest.
```

Review the shared timeline and confirm it before generating. For an explicit
duration conflict, gap, or overlap, the form shows the affected control. The
server then validates and freezes the same timeline digest and window prompts
for both jobs. The worker preserves each window's overlap with its predecessor
and records which text context it used in both native stages. Model Lab shows
the approved timeline and the number of generation windows that used it.

To assess the rendered story, review each full video in the order assigned by
the comparison and record what happened and when. The
[timeline review module](../../services/model_lab/ltx_timeline_review.py)
compares those observations with the expected events, including order, timing,
unwanted cuts, and continuity across windows. It supports paired review with
model labels hidden. Use those results to decide whether to test a temporal
continuation adapter.

## Verification status

The first live 30-second comparison remains **blocked**:

- Parent: `lab_6518b8213a374381a252680d79071a55`.
- Request: `88df7a9e-521e-467d-a1d1-f839a02861f0`.
- Terminal observation: December 21, 2026, 18:14:24 UTC;
  `MODEL_LAB_MASTER_BLOCKED`.
- Five real agent calls completed: master plan, three developers and the
  master execution decision. The compatibility developer interpreted the
  inference request as new training because of its required false scope flags.
  The coordinator honored that veto.
- Zero native actions and zero media jobs were created. The run settled
  100 test credits and left zero holds. It produced no 30-second video.

The correction introduces the inference-specific `private-preview-v1` role
scope described below. It keeps the required production, quality, release and
training flags false and preserves all genuine vetoes and execution checks.
Any subsequent comparison needs a fresh request and parent; the original
blocked verdict is retained unchanged.

A later 30-second parent, `lab_ea3870994caf4b6fbccc8fcfa27a378e`, generated
both native videos successfully: each has 720 frames over 30 seconds, and the
retained outputs were decoded and made playable. All nine text-agent jobs
completed. That parent nevertheless remains **blocked** with
`MODEL_LAB_PRODUCTION_VERIFICATION_BLOCKED`: the closing verifiers and master
accepted but returned `next_task:execute` where their phase required `complete`.
The coordinator retained the original decisions and enforced its gate. Neither
blocked parent is reinterpreted, reparsed into success or resubmitted.

The prospective correction requires the two phase-specific registered JSON
formats described below. Actual GPU 0 mechanical verification passed 32 native
text probes: 24 role/phase/verdict fixtures, two wrong-phase adversarial controls,
four retained-format probes and two calculator model calls. The corresponding
30 full JSON and two fixed-tool tokenizer/proxy requests matched the original
native token vectors/usage, hashes and profile bindings, with no extra generation.
These are protocol checks, not video-quality or scientific qualification.

The updated application source `8cb9c08` admitted one fresh **20-second** request
through the portal, with exactly one POST returning 201:

- Parent: `lab_2c23d82c5fb84ac69e8693148d38004a`.
- Request: `c907b7c6-9c91-4a67-a5e9-9e8705065260`.
- Profile: `tulshe_rank8_custom_preview_20261221_v3`.

This parent remains **failed** with
`MODEL_LAB_PRODUCTION_AGENT_PACKET_TOO_LARGE`. Both 20-second native videos
completed at 480 frames and passed decode and browser-delivery checks. Eight
agent jobs completed, including all three closing verifiers with their original
`accept`/`complete` decisions and passing deterministic checks. The master-final
request exceeded the unchanged 12,000-byte prompt bound and was never admitted.
The ten jobs settled 610 test credits with zero holds; original lease/outbox
closures, both native purges and planning-lane drain passed their audit.

Prospective source `25ba397` fixes that projection without changing these
original records. The exact failed packet reproduced 12,181 bytes; its new
projection is 11,294 bytes with the same original full-packet digest. The
source-bounded prospective failure shapes fit within 12,000 bytes, and the
operator's grouped 441 CPU controls passed, including the authorized original
metadata regression. These CPU observations do not establish model acceptance.

Native verification of all nine updated real phase packets **passed**: five
execution and four closing responses accepted with their correct phase actions.
Exact CPU/native full-request token counts agreed, with zero prefix-cache use.
These operator probes created no customer jobs or credit charges, preserved all
original records, and finished with GPU 0 stopped and drained. They qualify the
tested mechanical phase contract, not an original parent or video quality.

An initial operator verification helper
stopped before any generation intent when it applied a 1,024-item model-output
array cap to a genuine 3,273-token tokenizer vector. That zero-generation
failure is retained. Its successor uses the separate strict tokenizer-response
contract and supplied the successful nine-stage proof above.

Source `25ba397` is now deployed, with API and portal responding successfully.
One fresh 20-second browser submission returned 201 from exactly one POST:

- Parent: `lab_b941e2a9e257434d874e0472f8d6daee`.
- Request: `fb74fae5-e7da-4d49-88ae-af5263005bea`.
- Profile: `tulshe_rank8_custom_preview_20261221_v4`.

**This fresh parent completed successfully at
2026-12-21T22:41:31.549755Z.** It was created at
2026-12-21T21:47:17.602010Z and took 3,253.947745 seconds, approximately
**54 minutes 14 seconds**, end to end under source `25ba397`.

| Verified result | Baseline | Tulshe candidate |
| --- | --- | --- |
| Delivered video | 20 seconds; 480 frames; 24 fps; 854 × 480; H.264 + AAC | Same accepted controls |
| Native pipeline wall time | 1,501.695476 seconds | 1,498.361415 seconds |
| Additional private adapter | None | Approved adapter, strength 1.0, observed in both stages |
| Complete isolated decode | Passed | Passed |

All nine actual canonical structured agent calls passed: five execution and
four closing decisions accepted with the correct actions, completing all seven
roles. Their selected profiles, original text/value identity, authoritative
usage and zero cache reuse were checked. The largest admitted prompt was the
11,294-byte master-final view. Both preflight events were audited: nine exact
CPU tokenizer checks before agent spending and four more before media spending.

The eleven jobs had their original outboxes and one-claim leases closed. Both
native purge acknowledgments and both planning-cycle cleanup/drain checks
passed. GPU 0 was empty afterward; the original GPU 4 fault and research pause
were preserved, along with all 94 tracked prior row hashes. Accounting settled
630 test credits, released zero and left zero held.

Read-only browser verification passed two whole-video end playbacks and two
authenticated downloads with matching byte counts and hashes. Independent full
CPU audio/video decode and all 480 video timestamps passed; temporary decode
scratch was removed. Playback/download verification made no mutations or
additional generation requests.

The earlier 30-second and 20-second outputs establish their actual rendering
and delivery observations while their parents retain blocked or failed states.
The new completed parent establishes the corrected workflow's technical
acceptance for this tested 20-second profile. It does not rewrite either earlier
parent, prove improved video quality, complete a T0–T9 family or authorize a
release. Pipeline wall time includes loading/verification/encoding; it is not
measured GPU kernel time, USD cost or a guaranteed future completion time.

## What both models receive

| Control | Custom comparison |
| --- | --- |
| Prompt | The same accepted custom text for baseline and candidate |
| Duration | The same selected integer, 20–30 seconds |
| Delivered format | 480p, 16:9, 854 × 480, 24 fps |
| Seed and first-stage steps | Seed 42; 30 joint audio/video steps |
| Native generation | LTX temporal carry across the long stream |
| Second stage | Video refinement with first-stage audio preserved |
| Candidate adapter strength | 1.0, applied in both native generation stages |
| Conditioning | Prompt only; this panel does not accept image or voice uploads |
| Physical execution profile | Explicit A100 0 and its pinned UUID |
| Credit ceiling | 630 test credits for the complete paired request |
| Parent execution ceiling | 18,000 seconds, or five hours |
| Native ceiling per variant | 7,200 seconds, or two hours |
| Storage ceiling | 536,870,912 bytes, or 512 MiB |

The native pipeline uses its pinned 121-frame temporal windows, 25-frame carry
and blending. It does not generate independent five-second clips and concatenate
them. Delivered frame counts follow the selected duration: 20 seconds produces
480 frames, 25 seconds 600 frames and 30 seconds 720 frames. Native output still
requires complete codec, frame-count, duration, geometry and integrity checks.

The baseline job runs first. The candidate is admitted after the baseline's
original completion, decode, retained publication, native drain and restoration.
Seven application roles participate through nine bounded text-agent calls, around
the two video jobs. The only intended model difference is the additional private
adapter in the candidate; prompt, seed and generation controls remain matched.

The **five-hour value is an execution ceiling, not a completion-time estimate**.
Model loading, temporal windows, encoding, policy checks and cleanup affect
elapsed time. A long comparison can take much longer than its playback length.

The 630-credit ceiling consists of 225 credits per video and 180 credits for
nine bounded agent calls. These are the application's local test accounting
units, not measured GPU kernel time, an actual operating-cost invoice or USD.
Admission checks the complete ceiling, available credits and workspace/member
spending controls. Each child also checks its current controls when admitted.

## Seven inference agents

Custom comparisons use the versioned **`private-preview-v1`** agent scope and
the explicit task kind `paired_private_video_inference`. Each role has its own
repository instruction file. The application runs master planning, the three
developer calls, the master's execution decision, the three verifier calls and
the master's final decision: nine calls across seven roles. Developer and
verifier waves each permit parallel requests; normal admission controls actual
model execution concurrency.

| Role and instruction file | Responsibility in this inference request |
| --- | --- |
| [Data developer](../../agents/model_lab_private_preview_v1/data_developer/SKILL.md) | Check the accepted prompt and immutable request/profile/source/rights bindings; preserve the same scene and controls for both models. |
| [Adapter compatibility developer](../../agents/model_lab_private_preview_v1/training_developer/SKILL.md) | Check the existing approved adapter against the pinned base, runtime, device and generation controls. |
| [Evaluation developer](../../agents/model_lab_private_preview_v1/evaluation_developer/SKILL.md) | Plan matching-control, output-grid, credit/time/storage and delivery checks. |
| [Data verifier](../../agents/model_lab_private_preview_v1/data_verifier/SKILL.md) | Independently check original prompt/source bindings and the supplied safety/rights evidence. |
| [Adapter and execution verifier](../../agents/model_lab_private_preview_v1/training_verifier/SKILL.md) | Verify both original inference jobs, approved adapter application evidence and acknowledged native/GPU cleanup. |
| [Evaluation verifier](../../agents/model_lab_private_preview_v1/evaluation_verifier/SKILL.md) | Check actual completion, requested duration/frame grid, retained MP4 integrity/decode and deterministic delivery tests. |
| [Master coordinator](../../agents/model_lab_private_preview_v1/master/SKILL.md) | Coordinate the bounded request, retain every genuine developer/verifier veto and complete it only after actual delivery and required checks pass. |

The compatibility roles retain the stable IDs `training_developer` and
`training_verifier`. In this scope their tasks concern existing-adapter
compatibility and inference custody. No optimizer, new gradients/checkpoint,
training run, adapter selection or model release is requested.

The required flags `production_eligible:false`, `quality_qualified:false`,
`release_qualified:false`, `training_executed:false` and
`primary_metric_qualified:false` limit the actions and claims. Separately
authorized private inference remains the requested task. Human ratings and
qualified quality metrics stay unavailable unless genuine evidence is supplied;
successful rendering selects no quality winner.

A stale approval, incompatible adapter/runtime, changed prompt or controls,
safety or budget failure, failed deterministic check, uncertain original
acknowledgment or unclosed custody can still stop execution. Developer
`revise`/`block` decisions prevent native admission, and every verifier must
accept its applicable checks. A master acceptance cannot override them. Agent
plans, metadata digests and computed temporal layouts do not prove inspection
of pixels/tensors or individual native windows.

## Mandatory phase-specific decisions

Future custom-preview agent jobs select a server-owned registered output format
automatically. Execution phases use
`registered-json-4fefa01b7beb63b96b74af043817fe8b452104ca36a512af729e5c3111fd2d14`;
closing phases use
`registered-json-d42bc1ea6dabc7c22d86f041183ca87f35f93bcc9fcf748e02e8ea6efcbe7f17`.
Both exact schemas and their current Qwen3.5-9B native parser/tokenizer bindings
have the mechanical probe evidence noted above. Registration alone grants no
qualification, and changed runtime/profile pins require current proof.

Both formats retain `accept`, `revise` and `block`. For an accept, the execution
format permits `next_task:execute` and the closing format permits
`next_task:complete`. A revise still requires `next_task:revise`; a block requires
`next_task:block`. The local parser checks the exact role and verdict/action
pair as well. It never converts a genuine veto or a wrong-phase response into
an accept.

Before a new request can spend credits or dispatch work, the server requires
both registrations and both current native output profiles. Their preset,
schema, tokenizer-policy and full output-profile digests are frozen in
`config.private_video_preview_decision_profiles`. Source/profile changes stop
new authority rather than silently falling back to plain text. The existing
seven skill files and historical manifests retain their original bytes.

The client consumes only the original selected preset's published structured
result. Its accepted native profile must match the public structured profile,
and `output_text`, `result.text` and the canonical JSON serialization of
`result.structured_output.value` must agree. Missing, expired, withdrawn or
mismatched structured output fails; plain text and an `output_json` alias are
not fallback decisions. No retained decision is rewritten.

The [operator stage-format runbook](../runbooks/ltx-private-preview-stage-formats.md)
records reproducible definitions, probe limits and activation prerequisites.

## Packet and token limits before rendering

Prospective source `25ba397` retains the 12,000-byte agent-prompt limit. Its
preview-only projection references original decision text, repeated goal/stage
prose and post-generation scene text explicitly by digest; it never silently
slices text. The concrete role action, false scope flags, verdict/action pairs,
original receipt identities, deterministic pass/fail/count and every failed
check name remain visible. The coordinator retains full authoritative checks.
Direct verifier packets retain complete `role_tests`, which the client stores
with the original task evidence. Historical skill files and legacy projections
keep their original contracts.

Before planning starts or an agent is admitted, the coordinator checks all nine
prospective packet shapes, including source-bounded IDs and worst-case
deterministic failures. After the five real preparation decisions, it checks
the four closing shapes again with the actual developer receipts, before
either video can be admitted. These sizing shapes are hypothetical controls,
not evidence that future jobs completed or future agents accepted.

All 13 checks also use exact CPU tokenization of the complete registered JSON
request, including its system schema/template. The byte check alone does not
establish compliance with the 8,000-input/512-output token envelope. A request
passing both rounds records two `projection_budget_checked` events with the
sizing proof, measured input/output counts, request and output-profile hashes
and tokenizer method.
These checks create no quote, hold or model generation. A failure stops work
before media rather than increasing a bound or replacing an original attempt.

## Inspect outputs and recover the original request

The experiment shows each original video's recorded state. A waiting candidate
is not yet generating; active video states have the existing circular activity
indicator. Failed, cancelled or unresolved work must not be presented as a
completed video.

After both accepted artifacts are available, use **Load baseline preview** and
**Load candidate preview** to inspect the actual MP4s side by side. Open
**Verified downloadable files** to download them. The application checks current
workspace access, retained source rights, declared byte counts and checksums.
The browser verifies the bytes before displaying or saving them. Previews and
downloads do not create another generation request. Recorded video measurements
show actual pipeline wall time, duration, frame count, dimensions and codec when
the original completed job proof is available.

If the submission response is lost, keep its original identity. Reload the
page if needed and choose **Check original custom comparison**. That action
reads the original request; it does not repeat generation. The browser saves
only its request/account/workspace receipt, not the prompt, in the pending
submission record. While its status is unconfirmed, another submission is
blocked. Do not repeatedly click Generate, create replacement request IDs or
try the fixed five-second panel to recover it.

## Operator installation contract

This is an explicitly scoped private noncommercial preview. It requires an
actual approved adapter, licensed base components and matching current runtime,
source, workspace, campaign head, retention and rights records. Local test
authentication does not qualify an external identity provider. Completed media
does not establish improved quality, identity preservation, scientific camera
evaluation, distribution rights or a model release. Scientific and engineering
qualification controls retain their separate five-second contracts.

The operator setting is **`TULSHE_MODEL_LAB_PRIVATE_PREVIEW_CONFIG`**. Its value
is the absolute path of an owner-private JSON file read by
[model_lab_private_video_preview.py](../../services/api/model_lab_private_video_preview.py).
The following is an **unready template**, not an installed profile or approval.
Replace every `REPLACE_…` value with the actual reviewed source/registered
workspace metadata before enabling it. Keep the file outside Git.

```json
{
  "schema_version": "ltx-private-video-preview-authority-v1",
  "enabled": true,
  "authority_source_digest": "REPLACE_CURRENT_PRIVATE_PREVIEW_SOURCE_DIGEST",
  "profiles": [
    {
      "id": "REPLACE_OPAQUE_PROFILE_ID",
      "label": "Tulshe candidate · private experimental",
      "workspace_id": "REPLACE_EXISTING_WORKSPACE_ID",
      "source_approved_pair_id": "REPLACE_CURRENT_REGISTERED_GPU0_PAIR_ID",
      "limits": {
        "min_duration_seconds": 20,
        "max_duration_seconds": 30,
        "max_prompt_characters": 2000,
        "max_execution_seconds": 18000,
        "max_storage_bytes": 536870912
      }
    }
  ]
}
```

The source digest comes from the current frozen checkout's
`services.api.model_lab_private_video_preview.source_digest()`. It includes the
preview module and migration 068. The file contains one to sixteen uniquely
identified profiles and the exact limits above. Its complete original-file
SHA-256 is the `profile_digest` returned by the schema endpoint, and is the
`profile_sha256` bound into accepted parent/native scope. It is distinct from
the document's `authority_source_digest`.

Each profile refers to an already registered ordinary private-serving pair in
the same workspace. The source must use `private-serving-v1` agents,
`text-qwen35-9b`, explicit physical GPU 0 plus UUID, no reference image and no
scientific/evaluation scope. Each fresh custom parent selects the separate
`private-preview-v1` manifest and binds its exact digest into the immutable
configuration. This does not rewrite the source pair's original agent scope.
Merely choosing an adapter name or adding a model
catalog label does not grant this authority. Existing settings
`TULSHE_PRIVATE_LTX_RUNTIME_FILE` and `TULSHE_MODEL_LAB_PRODUCTION_CONFIG` must
also resolve to their matching current staged runtime and serving authority.
Both mandatory decision formats must also pass the current qualification check;
having a usable adapter alone does not enable a new custom request.

The source-defined HTTP contract is:

- `GET /v1/model-lab/private-video-preview/schema` returns installed,
  source-validated profiles, display controls, limits and authorization. A short
  session can leave profiles listed while `can_create` remains false.
- `POST /v1/model-lab/private-video-previews` accepts exactly six fields:
  `request_id`, `profile_id`, `expected_head_epoch`,
  `expected_profile_sha256`, `prompt` and `duration_seconds`. The portal uses
  the original request ID as its `Idempotency-Key`, with normal workspace,
  session-cookie and CSRF protection. Clients supply no paths, commands, native
  credentials or runtime overrides.
- A changed policy SHA is rejected before admission. Repeated original
  identities resolve only to the same immutable request, including after a
  later profile change; a changed body cannot reuse the key.
- Existing `GET /v1/model-lab/experiments/by-request/{request_id}` provides
  original-request status recovery. Completed artifact reads do not authorize
  a fresh generation.

Before agents or native dispatch can start, one database transaction records
the immutable parent, fresh paired prompt/command identity, normal serving
binding and
[migration 068](../../services/api/migrations/068_private_video_previews.sql)'s
`model_lab_private_video_previews` record. Its update/delete trigger preserves
the original profile, source-pair, new-pair and request digests. New prompts do
not append to or rewrite the singleton fixed-pair serving authority. Current
authority is rechecked throughout the original operation; replacing that
authority during active work can stop it and must not be used as a retry path.
The new parent also freezes the two current stage-format descriptors before
the worker can observe it. The historical configurations without these new
descriptors remain their original records; they gain no new execution authority.

## Rebuild and activation requirements

Use the [private comparison setup](ltx-private-production-evaluation.md),
[explicit GPU 0 serving guide](ltx-expanded-private-serving.md),
[licensed LTX setup](ltx25-local-setup.md) and [GPU rebuild guide](GPU_REBUILD.md)
with actual operator-selected private paths and source pins.

The changed native profile, client, executor and signed preview transport need
a matching source-pinned private runtime image. The existing build entrypoint
is `python -m infra.gpu.private_ltx_evaluation build`; its `plan`/`stage` commands
must use the explicit `--device 0` profile and actual GPU UUID. Inspect the
current CLI help for its required inputs. Stage creates a stopped cell; it is
not evidence of generation or improved quality. Do not simply relabel or edit
the old image's digests.

After a change to `TULSHE_TEXT_RUNTIME_FILE`, refresh model-preparation inventory
with the supported operator writer and a fresh inventory filename. The runtime
path is part of the planner's installed identity. Use
`TULSHE_MODEL_PREPARATION_OPERATOR=1`, `tools/model-preparation.py
--write-inventory NEW_PATH --allow-unavailable-optional` under the actual managed
operator environment. This records installation metadata without starting a
model; the observed refresh preserved all 12 registered profiles. Full command
and identity checks are in the
[stage-format runbook](../runbooks/ltx-private-preview-stage-formats.md#refresh-planner-inventory).

Re-establish the approved adapter/runtime binding from the real retained
training intent, result and cleanup evidence with the existing
`infra.gpu.private_ltx_approval` workflow. Register a fresh immutable source pair
for changed runtime meaning. Preserve older admitted configurations and their
historical receipts. Refresh the actual dependent source-pinned deployment
records instead of weakening source checks or reusing consumed work areas.

Apply migration 068 through the normal project migration workflow, configure
the new private preview policy, and deploy the matching API, model-lab/media
workers and web client. All current activation, ownership, foreign-workload,
drain, safety, credit and session checks still apply. This preview uses GPU 0;
it does not clear GPU 4 faults, move the public Story route or resume research
services. Record actual native 20–30-second outputs, original job/lease and
cleanup evidence, browser playback/download results, settlement and measured
timings separately before describing a deployed setup as verified.
