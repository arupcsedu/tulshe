CURRENT — December 12, 2026: the [V4 scene-coverage follow-up](video-scene-coverage-20261212.md) fixes and natively verifies grouped Wan source-scene retention. The report below preserves the V3 source, five-case matrix, limitations and counts. V4 adds two one-second canaries and does not repeat a 30-second forward run. Timing clarification: LTX `native_completion_seconds` measures binding wall time, including native execution and postprocessing; it is not an isolated subprocess interval.

# Prompt-first video — December 12, 2026

The five scoped native video cases completed through the ordinary web client on
physical **A100 4**, with one Create, one quote, one job and a 225-credit charge
per video. Each file passed independent full decode, browser playback/download
hash matching, original-source checks and acknowledged private-payload purge.
A supporting Auto text request completed on **A100 0**. These are bounded local
engineering checks; quality and broader production acceptance remain open.
A known V3 omission of oversubscribed explicit Wan scenes requires a verified
follow-up before final feature publication; see the limitation below.

The [sanitized verification summary](../../artifacts/verification/video-prompt-duration-20261212/summary.json)
records exact output/pin/timing/accounting fields and private receipt hashes.
The [source map](../../artifacts/verification/video-prompt-duration-20261212/source-map.json)
records public source bytes against baseline `4443920`. Its Git-blob verification
instructions must be run after the final commit/push; this report embeds no
self-referential publication commit hash.

## Implemented behavior
Videos now use one **Create** action. Selecting a cold registered video model
starts its original preparation request, waits for fresh exact readiness and
continues with the accepted draft and model terms. Preparation creates no quote,
generation or credit hold. Video controls expose **Create**, **Preparing…** and
recovery through the original request; they have no manual **Prepare model**
step. Reload resumes readiness without restoring permission to generate.
Changed source, duration, draft, model or price terms require a fresh Create.

The configured ordinary video catalog shows **LTX2.5** and **Wan2.2**. Each
accepts a prompt with optional image and master audio, and a prominent selector
for **1–30 whole seconds**, default 5. Empty optional sources select native
prompt-driven generation. Auto permits these exact optional-source profiles;
Simple/Standard prefer ready Wan and Advanced prefers ready LTX. Readiness can
select a compatible alternative before a cold preferred profile. Explicit
selection keeps its model. Historical exact releases remain addressable for
accepted jobs and source history.

| Property | LTX2.5 | Wan2.2 |
| --- | --- | --- |
| Capability / preparation | `video-ltx25` / `ltx25-story-v1` | `video-wan22` / `wan22-ti2v-story-v1` |
| Model | `Lightricks/LTX-2.5` | `Wan-AI/Wan2.2-TI2V-5B` |
| Model revision | `49b093a39c19169a8a81721dcc541e07e945232f` | `921dbaf3f1674a56f47e83fb80a34bac8a8f203e` |
| Native source revision | `f0f2f8607189c78a72420b2b63cb1975b5eca179` | `1ea34ff48f87168174e12956e200b1d908b1c5ff` |
| Exact files / bytes | 6 / 80,014,806,972 | 12 / 34,201,521,212 |
| Declared native geometry / frame rate | 768 × 512 / 24 fps | 1280 × 704 / 24 fps |
| Final frame count | `24 × selected seconds` | Same |
| Native steps | 30 stage-one steps | 50 steps |
| Controller / service port | `story-ltx` / `18122` | `story-wan` / `18121` |
| Placement / pool | Physical A100 4, namespace CUDA0 / `gpu-media` | Same |
| Execution ceiling / test price | 10,800 seconds / flat 225 credits | Same |
| Quality status | `qualified:false` | `qualified:false` |

LTX uses native temporal video/audio latent carry and retains the original
prompt. Prompt-only LTX generates video and audio; a selected master WAV
conditions generation. Wan generates fresh shots of at most five seconds,
using the previous final frame as subsequent image conditioning, and composes
those retained frames. This does not establish one uninterrupted thirty-second
Wan forward pass or seamless transitions. Wan has no audio stream without a
master; a selected excerpt is composed as AAC and does not condition its video
model. Originals remain unchanged; AAC is not lossless source identity.

The source-bound planner uses explicit Scene/Shot lines and preserves shared
negations, camera and style instructions. Its visible activity row describes the
selected timeline and discloses zero planner model calls. It does not expose
private reasoning or establish semantic/perceptual fidelity.

Optional sources require current workspace/project authority, ready state,
unexpired immutable receipts, original hashes and actual file validation. Images
must be static PNG/JPEG with sides 32–2048 pixels. Masters must be PCM16 WAV,
24/44.1/48 kHz, mono/stereo, at most 120 seconds, with the complete selected
duration available at the accepted offset. Each source has a 20 MiB limit.
Imagined-scene profiles do not require performer-consent fields; the separate
historical performer release retains its own consent/source rules.

## Completed CPU and control-flow evidence
| Recorded scope | Passed | Boundary |
| --- | ---: | --- |
| Focused API/catalog/preparation/routing CPU suite | 262 | Source/policy/parameter validation and closed configuration controls |
| Fresh disposable PostgreSQL API/preparation suite | 100 | Actual SQL, source bytes, ownership, encryption, holds, settlement, revocation, safety retention and cleanup control flow |
| Focused frontend unit suite | 83 | Draft/source/duration/model selection and continuation checks |
| Actual-App browser suite with intercepted HTTP | 30 | One Create, cold loading, Auto, optional sources, duration, retry/reload and changed-term guards |
| Earlier intercepted activity/picker browser scope | 4 | Existing activity, picker and required-safety UI behavior |
| Current frozen-source native/installer/controller CPU suite | 479 | Native validation/client/LTX/Wan bindings and placement; fake-Docker installer/controller controls |
| Production frontend build | Passed | TypeScript and production bundling |
| Contract validation | Passed | 130 schemas, 14 fixtures, 157 snapshots and 4 price vectors |
| Both current V3 image gates | Passed | Offline package imports, exact source closure and full source/weight hash checks; no GPU pipeline load |

These scopes overlap and are not a unique-test aggregate. Native generation and
moderation facts in the owned database tests are explicit fixtures; intercepted
browser responses are synthetic. Those checks establish application boundaries,
not real generation, qualified moderation or media quality. All owned test
database containers, volumes and networks were removed; their main-database
touch flag is false.

The owned source-revocation regression uses the real client with an intercepted
native HTTP service. It observes health, one generation POST, cancellation of
that original request and its purge DELETE. Queued deletion prevents dispatch;
running/held source withdrawal releases the hold without a second generation.
Publication checks run across native return, output scan, persistence and the
settlement lock boundary. Canonical source arrays retain reference/master order
even when PostgreSQL JSONB returns master before reference.

The current 479-test receipt records zero failures, errors or skips and an
unchanged frozen V3 source closure. It performs no genuine GPU inference,
database lifecycle or container lifecycle. Its scope overlaps other checks and
must not be added to them as unique coverage. The preceding 290-test native
receipt remains retained as earlier-source history.

Both current images bind source closure
`5837fe6fe189e64705bd9a3f766cc8286b45d750cfcbc17b027d39b895bd2162`.
Their exact image IDs and checkpoint digests are in the progress summary.
Prepared health reports `model_loaded:false`; native pipelines are instantiated
per accepted subprocess. Healthy setup metadata does not establish resident
weights or a completed forward pass.

## Completed native browser matrix

| Ordinary-web case | Seconds / frames | Geometry / audio | Bytes | Native subprocess seconds | Endpoint seconds | Charge |
| --- | --- | --- | ---: | ---: | ---: | ---: |
| LTX prompt only | 30 / 720 | 768 × 512 / H.264 + AAC | 2,349,695 | 2180.030 | 2242.613 | 225 |
| Wan prompt only | 30 / 720 | 1280 × 704 / H.264, no audio | 2,051,298 | Not recorded | 2831.860 | 225 |
| LTX image + WAV | 5 / 120 | 768 × 512 / H.264 + AAC | 359,326 | 310.163 | 370.693 | 225 |
| Wan image + WAV | 1 / 24 | 1280 × 704 / H.264 + AAC | 293,536 | Not recorded | 234.700 | 225 |
| Auto → Wan | 1 / 24 | 1280 × 704 / H.264, no audio | 97,354 | Not recorded | 236.569 | 225 |

The summary records each output SHA256, actual container duration and 24 fps
frame count. Native subprocess timing is copied only from
`native_completion_seconds` when present. The separate `completion_seconds`
field measures the runtime/endpoint path, which includes surrounding setup and
validation; it is not relabelled native subprocess time. Neither measure is GPU
kernel time or a latency/SLO qualification.

The observation coordinator exited with code143 during the LTX reference-case
automatic load. Its original preparation reached ready; a retained read-only
receipt found no quote, job or inference attempt in that original interval and
no held credits. The completed reference case uses a fresh browser observation
of the already-ready cell. No native generation was interrupted or retried.

Durable inference-attempt timestamps establish 0.436854
seconds of overlap between the text0 and LTX4 attempts. These are attempt
lifetimes, including setup, validation and settlement; they do not establish
simultaneous GPU kernels, representative throughput or operating cost.

Five videos spent 1,125 test credits and the text request spent 20: **1,145 in
total**, with **56,645 available and zero held** at final postflight. Six jobs,
six quotes, twelve journals and twenty-four postings were added; fiat-event
delta was zero. All fourteen main invariants were zero, private purges were
acknowledged, all seventeen development services were healthy, migration045
was present among forty-four migrations, and eleven inventory profiles matched.
The final preferred service state is text on0 and story Wan on4, with the other
managed cells stopped and the unrelated listener preserved.

Native cancellation/source-revocation was not exercised in this GPU matrix;
its CPU/owned-fixture coverage remains separate. No perceptual quality,
lip-sync, human accessibility, load or fiat-cost acceptance follows from these
successful bounded cases.

## Known V3 scene coverage limitation

V3 allocates `ceil(duration_seconds / 5)` Wan timeline slots. When the prompt
contains more explicit Scene/Shot lines than slots, its selection can omit some
of those lines. Shared negations, camera and style remain attached to selected
shots; retention of every explicit scene is not established by this version.
The five successful prompt/reference cases above do not qualify this
oversubscribed-scene edge case.

A contiguous grouping fix, coherent native activation and separate scene-coverage
native canaries are required as a follow-up before final feature publication.
Preparing or CPU-checking a candidate fix does not establish main-app activation
or completed native verification. This report records the bounded V3 evidence;
the follow-up must carry its own source, images, results and acceptance record.

## Failures retained and corrected
Original development and activation refusals remain preserved:

- The first owned database run recorded 70 passes and 20 failures. A duplicated
  comparison used a capability before assignment, and preparation expiry was
  changed after its receipt became immutable. Both were corrected; expiry is
  recorded in the original INSERT and fresh owned v3 passed all 100 cases.
- Frontend lost-acknowledgement recovery initially retained a Create label.
  The recovery action now shows Retry creation and preserves the original key.
- Explicit Scene/Shot splitting initially dropped shared source instructions.
  The planner now carries global negations, camera and style into each shot.
- Stopped-cell attestation initially refused Docker's appended image environment
  defaults. Exact effective-environment comparison preserves those defaults and
  the original create identities; the refused cells were never started.
- The first automatic LTX preparation refused because the controller's private
  health token selector lacked `TULSHE_STORY_TOKEN_FILE`. The original uncertain
  receipt and activation were preserved and reconciled with an audit record.
- The next LTX preparation encountered an occupied host port. Its existing
  retrieval listener was preserved. LTX moved to 18122, both new source-bound
  images were rebuilt, and application configuration and inventory were
  refreshed coherently. Both preparation refusals preceded story quotes, jobs
  and accepted native inference; they spent no generation credits.
- Cross-boundary review found source deletion could prevent publication while
  leaving an in-flight native request running. Additive story-source cancellation
  now covers original queued/running/held jobs, with the owned cancel/purge
  regressions described above.

## Rebuild portability and open acceptance
The [setup guide](video-prompt-duration-setup.md) provides the pinned snapshots,
base-image requirements, offline image builds, stopped installation, canonical
18-field runtime targets and 11-field launch files, two enablement flags,+migration 045, controller token support and source-bound inventory procedure.
The fully configured reference deployment has eleven preparation profiles;
another host must attest its own genuinely installed/configured set.

Git carries source, manifests, locks and instructions. Exact base-image configs
and layers, licensed model files, private host identities/configuration and
database recovery assets remain explicit external prerequisites. A tag or image
import does not qualify a new host. Credentials, private prompts/identifiers,
runtime configuration, original media and model weights are excluded from this
public report and summary.

Independent visual/semantic quality, listening and lyric-order evaluation where
applicable, lip-sync and human screen-reader review remain open. Representative
concurrent workloads, actual GPU-time/fiat-cost validation, authentic external
services/cloud recovery and fleet acceptance remain separate project gates.
