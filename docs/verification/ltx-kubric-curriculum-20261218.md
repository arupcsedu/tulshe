# Kubric curriculum implementation and qualification

This is the historical first-batch report. Subsequent private production serving
and validation-input isolation passed in the
[second execution report](ltx-private-production-20261218.md). Historical failed
checks below remain part of the record.

This records the first execution batch of the
[sequential dataset plan](../dev/ltx25-dataset-curriculum-plan.md). Kubric remains
the current dataset. No technique matrix, quality improvement or model release
has been completed; Multiface, DL3DV and FineVideo remain locked.

## Implemented

- Immutable workspace-scoped campaign registry, ordered dataset locks, T0-T9
  comparison gates and release/no-release derivation. A failed required metric
  is visible as a blocker. Public callers cannot submit completion flags,
  arbitrary receipts, paths or publication decisions.
- Checksum-pinned Kubric Tiny downloader/importer, safe extraction, full video
  decoding and calibrated-camera file checks; grouped provisional splits,
  first-frame references, per-window geometry captions and provenance.
- Twenty-four distinct research recipe specifications and two registered final
  training-seed repetitions; larger external-video caching, actual LoRA
  optimizer/checkpoint building blocks and explicit production-profile parity.
  These are not admitted campaign training merely because the code exists.
- Operator-only native resource probes under the two-A100 controller, full-run
  admission maintenance, inherited physical-GPU4 mutex, durable private operator
  intent, matching source/result hashes, CUDA drain and restoration.
  Uncertain operations stay fenced rather than being resubmitted.
- Private content-addressed adapter approval/resolution and matched production
  command preparation. The prospective production browser admission is not
  implemented or qualified by these helpers.
- Dashboard campaign sequence, prerequisite/technique status, same-request
  recovery and authenticated checksum-verified source-review ZIP download.
  Independent reviewers can submit their own completed 24-window source
  assessments with fresh identity verification; immutable encrypted records
  have no automatic metric, training or release side effects.
- Updated separate responsibility files for all seven application-agent roles.

## Actual dataset evidence

The official Tiny archive is 2,174,459,703 bytes with SHA256
`2c4586adb1b111d4df90ca10de7aef258866147ca4c1f862d90db9a3c8553ad6`.
Import ID is `70f3dacfcc887d292803dd4ebd7d50beb11131055ed2165df4456e7b9c2d30e3`;
manifest digest is
`1f2d07052cb9c00a66426c63aaa49ba3112a32bc63b660fb5ee4a1bd047d2b3a`.

All 1,600 MP4/NPZ pairs from 100 scenes were validated. Provisional grouped
train/validation/test counts are 70/15/15 scenes and 1,120/240/240 camera records.
All views/windows of one scene remain together. Exact MP4 cross-split duplicates
and first-frame dHash review flags were zero. That does not prove full perceptual
or unseen-object isolation: published metadata lacks object asset IDs.

Every MP4 reports 10fps while the official metadata declares 24fps. Source bytes
and both timing descriptions are retained. Training decodes ordered frame
indices at an explicit metadata24Hz grid, without a frame-duplicating fps filter.
Timing and geometry-only captions still need review. The 15-scene sealed split
is a development split, not an established powered release cohort.

## Actual camera diagnostic

The CPU-only ORB/essential-matrix camera diagnostic assessed all 240 validation
clips at 17/49 frames with known/assumed intrinsics: 960 evaluations, seven
calibration scene groups and eight independent assessment groups. No sealed test
records or GPUs were used. Failed estimates remain in denominators.

| Assessment condition | Coverage | Pose success | Coarse type/direction |
| --- | --- | --- | --- |
| Known intrinsics | 58.2% | 40.6% | 35.2% |
| Assumed intrinsics | 60.2% | 38.7% | 34.8% |

This scorer **failed qualification**. It also lacks focal-change examples in the
selected validation corpus, cannot establish generated initial world alignment,
and cannot reliably separate background camera motion from moving objects.
Its two-frame estimates do not establish full trajectory coherence. See the
[sanitized diagnostic](../../artifacts/verification/ltx-kubric-curriculum-20261218/camera-diagnostic.json)
and [method runbook](../dev/kubric-camera-evaluation.md).

## Actual native resource qualification

The initial S00 probe completed two real optimizer updates on physical A100 4.
It used rank 4 with 524,288 trainable parameters. Both gradient norms were finite
and nonzero; adapter change L2 was 0.06656618. Adapter SHA256 is
`8f98fc8cbb8f2a72953e12c2e9785878c482d71f9a6fa2e7a46590bc80eb5057`.

Executor wall time was 30.37 seconds, including 18.26 seconds cache preparation
and 5.02 seconds training; Torch peak allocated memory was 38,337,372,160 bytes.
This excludes operator preflight hashing, container startup, restoration and
other workflow time. It is not per-request GPU occupancy or actual USD cost.
The prior story-LTX service was restored after child reap and confirmed CUDA
drain. GPU0's existing research service was not switched.

All seven bounded configurations completed: control S00, rank16 S03,
all-attention-projection S05, 49-frame S13, 480x320 S14, first-frame-reference
S15 and shifted-noise S16. Every operation completed two updates with changed
adapters, finite positive gradients and verified drain/restoration. See the
[sanitized native receipts](../../artifacts/verification/ltx-kubric-curriculum-20261218/native-prerequisite-probes.json).

The exact initial S00 wrapper/source closure is retained in repository branch
[`verification/ltx-kubric-s00-20261218`](https://github.com/arupcsedu/tulshe/tree/verification/ltx-kubric-s00-20261218),
commit `3034bc9`. The six additional probes use source commit `4819c32`.
Private weights, datasets, adapters and credentials are not in either source
history. Image rebuilds are not guaranteed bit-for-bit across host/CUDA stacks.

These two-update probes are not the planned training matrix,
camera-quality comparisons, production MP4/browser acceptance or release proof.
Adapter/checkpoint files remain private and are not included in Git.

The first midpoint-continuation test executed one new update after restoring
step1. It passed checksum/configuration checks, restored the prior service and
matched scalar loss history, but failed its preregistered bitwise adapter and
gradient-history criteria. The
[failed comparison remains recorded](../../artifacts/verification/ltx-kubric-curriculum-20261218/native-continuation-verification.json).
It is not a successful resume qualification. A separately preregistered strict
deterministic-attention experiment subsequently passed for the narrow S00 recipe,
as detailed below. Main-application automatic/full-state resume remains unavailable.

A later strict control initially failed before container admission, after the
prior story service stopped. The original process and matching probe-container
absence were independently checked; the physical GPU was drained and the exact
unchanged story service was restored under controller/admission custody. The
failed attempt remains recorded with zero optimizer updates. The helper now
commits and fsyncs the prior service identity before stopping it, waits up to
30 seconds for read-only CUDA cleanup and records sanitized host failures.
Stop/drain/fault-injection tests exercise this path. The replacement controls
have new identities and a new preregistered image; they do not erase the failure.

The replacement experiment ran two fresh four-update controls and resumed the
first control's step-2 checkpoint for two new updates, on physical A100 4.
Training included a changed source record. Both fresh controls and the resumed
result matched bit-for-bit in adapter weights, loss/gradient history, cache
hashes, final optimizer state, CPU/CUDA RNG and every final-state tensor and
primitive. The resumed checkpoint's serialized file hash differs, while its
decoded state is byte-equivalent; serialization bytes were not the criterion.
An independent root CPU comparison reproduced all twelve passing checks.

This uses opt-in strict Torch determinism, MATH attention in both actual masked
and unmasked upstream paths, disabled reduced-precision/TF32/fused attention
and non-fused AdamW. All three operations drained CUDA and restored the prior
story service. The combined new work was ten optimizer updates. This establishes
four-step rank-4 text/dropout-zero continuation on this pinned stack, not broad
resume, full-matrix completion or video-quality improvement. See the
[strict design](../../artifacts/verification/ltx-kubric-curriculum-20261218/deterministic-continuation-design.json),
[result](../../artifacts/verification/ltx-kubric-curriculum-20261218/deterministic-continuation-verification-v2.json)
and [exact comparator](../../artifacts/verification/ltx-kubric-curriculum-20261218/compare-strict-continuation.py).

## Deployment and browser verification

The implementation is deployed in the main application. A real browser created
one workspace-scoped Kubric campaign, and trusted local helpers registered the
actual import, seven native profiles and failed camera diagnostic. No canonical
training job or human review was submitted. The browser verified all later
datasets locked, all T0-T9 techniques pending, operator self-review disabled,
and an actual 18,624,403-byte packet download with the expected checksum. See
the [browser receipt](../../artifacts/verification/ltx-kubric-curriculum-20261218/web-campaign-verification.json).

The existing optional model-lab cell was upgraded to the reviewed source image
while stopped. Its previous container/image remains preserved as an installer
revision. The offline CPU import/JIT checks passed; private original-synthetic
pilot attestations and the preparation inventory were renewed. Browser checks
confirmed the original pilot modes available after restart. This staging did
not start a model or admit external-data training. See the
[runtime record](../../artifacts/verification/ltx-kubric-curriculum-20261218/runtime-rollout.json).

Migration 053 adds immutable campaign revisions with a canonical head/epoch,
monotonic database transitions, scoped request recovery and stale-write/native
admission fences. New versions reset qualification instead of overwriting an
old import. Per-campaign packet archives preserve old source-review bytes.
Metadata-only final-cohort/exposure helpers prevent known train/validation or
spent source groups from becoming fresh final data across versions; they are
not an executed final evaluation. See the [revision runbook](../dev/ltx-campaign-revisions.md).

The live migration preserved the original campaign's policy, configuration and
all nine receipt identities/hashes. Its canonical version/epoch remain 1. The
explicitly pinned v3 packet was archived and served with its original checksum.
The real browser verified current-head fields, version-form bounds and exact
by-request recovery without creating a new campaign version, final cohort,
exposure or human review. See the
[rollout receipt](../../artifacts/verification/ltx-kubric-curriculum-20261218/revision-rollout.json)
and [browser checks](../../artifacts/verification/ltx-kubric-curriculum-20261218/web-revisions-verification.json).

The actual S00 adapter was copied into the private workspace/campaign-scoped
content-addressed evaluation store. Approval and subsequent live-byte resolution
passed. It remains explicitly unqualified for native serving, perceptual
quality and public release; no adapter bytes are published. See the
[custody/private approval record](../../artifacts/verification/ltx-kubric-curriculum-20261218/custody-and-private-approval.json).

The post-native audit confirmed all 19 managed processes healthy, unchanged
credits/accounting, no unresolved jobs/actions or held credits, clear GPU fault
fences and restored managed profiles. GPU0's original start epochs, the user
stash and the unrelated port18120 process were unchanged. Of 125 original host
containers, 124 remained with unchanged image/configuration/running state. One
unrelated original container was absent. Retained Docker events cannot establish
its destruction time or caller; recorded Tulshe custody intents reference only
the managed story profile. The strict whole-host preservation check therefore
remains **failed**, rather than silently excluding that difference. The failed
initial audit and corrected read-only observer reports remain private; the
[sanitized post-native audit](../../artifacts/verification/ltx-kubric-curriculum-20261218/post-native-preservation-audit.json)
retains the exception.

## Software verification

The final combined CPU regression passed 295 API/domain/production tests across
ten modules, including 30 revision and 19 cohort cases. It used one disposable
PostgreSQL campaign, removed its resources and touched neither main data nor
GPUs. Web checks passed 1,220 unit tests, all 32 browser regression cases and the
production build. The exact native image passed 71 campaign/probe CPU controls;
actual CUDA evidence is recorded separately above. Synthetic test records and
fault injections do not qualify native video serving or perceptual quality.
See the [test summary](../../artifacts/verification/ltx-kubric-curriculum-20261218/tests.json).

## Human review input

The source-review packet contains 12 examples across six validation scenes,
original 10fps videos, 24 verified 17/49-frame derivatives at metadata24Hz,
camera captions/provenance, a local HTML viewer and 24 blank assessment rows.
There are zero human verdicts. This is source camera/caption/timing review,
not a blind base-versus-candidate model evaluation.

The private v3 ZIP is 18,624,403 bytes with SHA256
`338bf9d4076fa2f766509d53867f6bf59ea386678c748fd98fbe9264ffe5a83a`.
It includes upstream attribution, license text, provenance and transformation
notices; its 68 members and 67 payload-file hashes were checked. Download through the
current campaign's **Download source review packet** action when deployed;
unzip and open `index.html`. The user previously agreed to arrange reviewers.

## Remaining gates

1. Resolve source caption/timeline review, qualify a trustworthy camera endpoint
   and establish powered grouped release cohorts. The current scorer cannot be
   used to rank candidates or authorize a release.
2. Complete safe canonical campaign training and production private-adapter
   serving/browser admission. Helper functions and resource probes do not
   substitute for the real seven-agent application workflow.
3. Freeze exact steps/budgets/cohorts, all required comparisons and a
   validation-supported combination/ablation decision rule. The implemented
   fixed combination hypothesis alone does not establish that selected changes
   improved quality.
4. Run every required technique, final seed repetitions and untouched final
   evaluation; obtain independent blinded model review and distribution scope.
5. Release a specialized adapter only if every declared gate passes; otherwise
   issue the complete no-release report. Do not open the next dataset early.

Independent reviewers are the current external input. A passing smoke test is
not grounds to invent human review, camera improvement or redistribution rights.
