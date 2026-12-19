# LTX-2.5 sequential dataset and release plan

Status: execution started with Kubric-5D Tiny. The checksum-verified import,
campaign registry and external-data training building blocks are implemented;
native prerequisite qualification is in progress. No dataset's full technique
matrix or new model release is complete. Later datasets remain locked.

Automatic engineering queue, 2026-12-19: an eight-hour bounded worker now waits
for safe original Story restoration, then can execute five interruption/resume
triples and thirteen separately planned resource cases. These are 28 planned
operations/66 new updates, not full-technique comparisons. Source/CPU tests and
the private envelope passed verification; initial native admissions remain zero
because three foreign physical GPU4 contexts persist. The full application
campaign dispatcher and typed scientific completion registrars remain engineering
work, alongside human review, camera qualification and powered cohorts. See the
[automatic-queue report](../verification/ltx-autorun-20261219.md).

Execution checkpoint, 2026-12-19: the new temporal camera diagnostic completed
960 development observations on 240 validation videos, but did not establish
improvement or qualify a camera-command metric. Cohort planning is implemented
and independently checked; its outputs remain drafts. Four additional native
resource profiles completed eight real optimizer updates on A100 4 and were
registered in the dashboard, bringing resource profiles to eleven. A fifth
preparation encountered foreign physical CUDA processes and stopped before
native admission; its original restoration remains a separate guarded operation.
The runner now checks host GPU process ownership before evicting a service.
Broader durable-interruption/resume verification is implemented and CPU-tested;
its native execution is still pending. Source/timing human reviews remain zero.
See the [qualification report](../verification/ltx-qualification-20261219.md)
for current outcomes, failures, restoration state and dependencies.

Previous checkpoint, 2026-12-18: the original S00 adapter and matched base have
now completed real production MP4 generation through the web dashboard, using
nine model calls across seven roles on GPU 0 and two sequential videos on GPU 4.
Actual adapter application in both LTX stages, retained video playback and
recorded pipeline measurements passed verification. The training package also
includes a trusted-manifest, validation-only input guard. These finish serving
and data-isolation prerequisites, not camera-quality qualification or T0–T9.
See the [execution report](../verification/ltx-private-production-20261218.md).

The immediate blockers are independent source/caption/timing review, a qualified
camera evaluator and a powered frozen evaluation design. Kubric remains open;
Multiface, DL3DV and FineVideo have not been started.

## Operating rules

1. Work on **one dataset at a time**: Kubric-5D Tiny, Multiface, selected DL3DV
   scenes, then FineVideo. Planning later stages is allowed; downloading,
   inspecting their media, preprocessing and training wait for stage closure.
2. Before training, freeze the current dataset's technique matrix, splits,
   metrics, thresholds, run limits and compute budget. Complete every required
   technique, evaluation and combination before opening the next dataset.
   Blocked or untested required techniques keep the current stage open.
3. After **each** dataset, release its specialized version if it demonstrates
   the declared improvement over LTX-2.5 and passes quality, runtime,
   human-review and distribution checks. Do not wait for all four datasets
   before releasing a successful first adapter.
4. If all required experiments finish without sufficient improvement, publish a
   reproducible no-release report and close the stage. Inconclusive evidence is
   not improvement. A passing candidate awaiting reviews or rights remains
   `release_blocked`; the next dataset stays closed.
5. Start each dataset's independent trials from the **same frozen LTX-2.5 base**.
   Release separate camera, identity, real-camera and action adapters initially.
   Sequential training and merging are later experiments with separate controls.
6. Use only physical **A100 80GB GPUs 0 and 4**, preserving the existing service
   custody, cancellation/drain and restoration controls.

"All techniques" means the finite, applicable matrix below, rather than every
method in the research literature. Full-model fine-tuning, reinforcement
learning, distillation, merging and new numerical-camera conditioning networks
are outside this initial LoRA campaign. Scope changes require a new plan and
matrix version before another campaign starts; they cannot erase required work
after results are known.

## Prerequisites

At planning time, the [existing model lab](ltx-model-lab.md) had seven application
agents, immutable experiments, native training and authenticated artifacts. Its
original pilot accepts only the six-scene original synthetic dataset,
rank 2/4, one to four updates,
320x320 and 17 frames. Its engineering GIF previews and two-scene measurements
do not qualify a release; previous pilots did not establish a conclusive gain.

Complete these prerequisites before the first Kubric training campaign:

- Add a reviewed external-dataset registry/importer and rights manifests to
  replace built-in-only admission. Preserve the original pilot for regressions.
- Store source revisions/URLs, archive checksums, attribution, license snapshots,
  source IDs and removal/revocation records in private dataset storage. Raw
  media, face crops and credentials stay out of the public Git repository.
- Validate decoding, timestamps, duration, frame rate, cuts, captions and poses;
  quarantine corrupt or contradictory records and retain exclusion reasons.
- Assign grouped train/validation/sealed-test splits **before** making crops,
  views, windows, references or embeddings. Audit hashes and perceptual
  near-duplicates across splits.
- Produce JSONL records containing media, caption, reference, source/group/split,
  timestamps, labels and transformation/provenance history. Cache embeddings
  and latents using the matching pinned LTX-packed encoder and VAE. The
  [pinned upstream preparation guide](https://github.com/Lightricks/LTX-2/blob/f0f2f8607189c78a72420b2b63cb1975b5eca179/packages/ltx-trainer/docs/dataset-preparation.md)
  is a starting format, not application qualification for all upstream modes.
- Qualify larger bounded recipes, checkpoint integrity and interrupted-run
  recovery. Full-state resume remains unavailable until interrupted versus
  uninterrupted controls establish the declared equivalence. Otherwise restart
  a new identified trial, without relabeling it as a resumed run.
- Add paired evaluation through the **actual web video generation path**, with
  MP4 outputs and the same production sampler/profile for base and candidate.
- Extend the dashboard with dataset-stage locks, technique completion, frozen
  recipes, paired videos, uncertainty, independent reviews, release eligibility
  and rollback.

Freeze base revision `49b093a39c19169a8a81721dcc541e07e945232f`, upstream
`f0f2f8607189c78a72420b2b63cb1975b5eca179`, all component hashes, encoder, VAE,
distilled-adapter policy, precision and generation settings. Establish a matched
baseline for every distinct inference/conditioning profile.

## Sequential dataset stages

| Stage | Source and initial scope | Split and preparation | Conditional release |
| --- | --- | --- | --- |
| 1 | [Kubric-5D Tiny](https://github.com/TRI-ML/Kubric-5D): published 100-scene, approximately 2.2GB training archive | Provisional 70/15/15 scene split for development, stratified by motion availability; all cameras/windows stay together. Freeze the release split only after the power check below. Audit recurring assets before claiming unseen-object generalization. | `Tulshe-Camera-K5D-v0.1.0`: requested camera type/direction with stable content |
| 2 | [Multiface](https://github.com/facebookresearch/multiface): inventory mini/partial assets and select sufficient identities/sequences | Prefer 6 training, 3 validation and 4 test identities if obtainable; keep complete identity/session groups together. Narrow claims or hold release if independent coverage is inadequate. | `Tulshe-Identity-Multiface-v0.1.0`: identity across expressions/viewpoints |
| 3 | [DL3DV](https://github.com/DL3DV-10K/Dataset): initially 100 accessible, pose-qualified real scenes | 70/15/15 scene groups, combining repeated locations/near-duplicates before splitting. First assess the frozen Kubric adapter's transfer; then train the independent DL3DV adapter from the original base. | `Tulshe-Camera-Real-v0.1.0`: camera commands on real scenes |
| 4 | [FineVideo](https://huggingface.co/datasets/HuggingFaceFV/finevideo): initially up to 1,000 source videos from declared action categories | 80/10/10 source-video groups, extended to duplicate sources/series where needed; make coherent scene cuts and aligned captions after splitting. | `Tulshe-Actions-FineVideo-v0.1.0`: actions, order and scene adherence |

Counts are engineering targets, not evidence of sufficient statistical power.
Use validation-only variability and a power calculation to freeze release
cohorts before training. If insufficient, expand the **current** dataset selection
where possible or restrict the claim. Frames and repeated seeds do not replace
independent scenes, identities or source videos. Do not silently expand Kubric
Tiny into the full training dataset.

In particular, 15 independent Tiny test scenes will generally be inadequate for
the stringent release bounds below. Before training, either predeclare a
powered reallocation/limited claim, or version the campaign as **Tiny training
plus official Kubric validation/test evaluation**. The official validation and
test archives are approximately 4.32GB and 4.25GB respectively; this expands
evaluation within the same dataset stage, not training into the full corpus.
Inventory overlap and preserve official scene separation. If no powered design
is feasible, the Tiny stage remains an engineering study with release held.

Preparation specific to each dataset:

- **Kubric:** derive captions from calibrated poses, separating pan/orbit/dolly/
  zoom, direction, speed and focal-length changes. Verify against images and
  distinguish object motion from camera motion. Include visible subject/action
  and setting without invented content.
- **Multiface:** prepare aligned clips, face-preserving crops, expressions and
  reference-target pairs. Test first-frame references and separate same-identity
  references from another allowed view/sequence after that input path is
  qualified. Future target frames must never become reference inputs.
- **DL3DV:** validate COLMAP conventions, timestamps and confidence. Preserve
  enough background for camera recovery; label actual observed movement.
- **FineVideo:** cut at scene boundaries, ground captions in the retained
  timestamps, label action order, and remove narration that contradicts visible
  content. Start video-only; audio and lip-sync require separate qualification.

Preserve original timing and record resampling explicitly, including camera
timestamps. Profile VAE-compatible 17/49-frame windows and approximately 480x320
at 24fps, with source-aspect-preserving alternatives. Qualify higher buckets
before use. Short low-resolution results do not establish long-video, 720p or
1080p improvements.

## Required technique matrix

Freeze exact recipes after inventory and resource profiling, before training
selection. Each row needs executed comparisons, raw receipts, validation results
and an independent verifier decision. Use controlled ablations rather than an
exhaustive Cartesian product.

| ID | Technique | Required comparisons |
| --- | --- | --- |
| T0 | Baseline and prompt controls | Original LTX-2.5 with literal/structured prompts; matched reference-conditioned base for corresponding candidates. Report planner-only gains separately. |
| T1 | Caption quality | Minimal factual versus structured subject/action/context/camera captions; audit corrections and freeze captioner version. |
| T2 | LoRA capacity | Rank 4, 8 and 16 at matched example/update budgets; rank 2 remains a smoke control. Qualify new ranks first. |
| T3 | Trainable modules | Existing attention q/v scope versus expanded attention projections and selected temporal/deeper blocks. Record exact modules/parameter counts and validate compatibility. |
| T4 | Optimization/regularization | Bounded learning-rate sweep, constant versus warmup/decay, and caption/adapter dropout or weight decay. Separate ablations must support each claimed effect. |
| T5 | Sampling/curriculum | Natural versus balanced camera/expression/action sampling; easy-to-complex versus shuffled training at matched examples. |
| T6 | Temporal/spatial context | Short versus longer windows and qualified lower/higher resolution buckets, with explicit crop/frame-rate effects. |
| T7 | Native reference conditioning | Plain text and native first-frame/reference LoRA against their own matched bases. Multiface also requires the separately qualified same-identity reference path. |
| T8 | Objective/noise sampling | Current control versus one reviewed upstream-compatible timestep/noise-sampling or weighting strategy; verify the exact LTX-2.5 parameterization. |
| T9 | Combination/reproducibility | Combine supported changes, ablate each retained change, and repeat the final recipe with two additional training seeds; do not select the best seed. |

Initially budget **up to 24 distinct screening configurations plus two final
training-seed repetitions per dataset**, sharing compatible controls. Before
admission, enumerate configurations proving all comparisons and combination
ablations fit. Otherwise revise the budget before training; do not delete
required comparisons after results. Select checkpoints on validation only under
a fixed evaluation schedule and checkpoint count.

Exact updates, epoch/example limits, GPU-hour ceiling, disk cap and deadline
follow measured profiling and must be frozen before the campaign. No unbounded
agent retries or automatic budget increases. A required configuration that
cannot fit or run correctly stays `blocked`; a correctly executed technique
with no improvement is a valid completed negative result.

Numerical camera poses support captions and evaluation in this campaign. Text
LoRA does **not** introduce a trajectory-input API. Ray/pose embeddings and added
conditioning networks need a separate architecture, matched conditioned baseline
and browser interface. This plan's camera releases claim text-command behavior.

## Evaluation and release gates

Register one primary endpoint for each dataset before training:

| Dataset | Primary success measure | Independent corroboration |
| --- | --- | --- |
| Kubric | Clips satisfying requested camera type and direction | Camera recovery calibrated on known poses; recoverable trajectory consistency; blinded motion review |
| Multiface | Clips retaining reference identity across declared expression/view changes, using a qualified metric/threshold | Blinded identity review, expression compliance and drift over time |
| DL3DV | Clips satisfying real-scene camera commands | Pose/background-motion checks, blinded review, frozen synthetic camera regressions |
| FineVideo | Clips satisfying all required actions and ordering relations | Timestamp-grounded blinded review, subject/scene adherence and temporal coherence |

Qualify scorer licenses, weights, code and calibration. Validate pose recovery
against known camera motion, accounting for moving objects and focal changes.
Calibrate identity thresholds on independent allowed identity data. Automated
judge opinions or visual similarity alone are insufficient.

Proposed defaults, frozen after baseline-only validation calibration:

- Aim for a 10 percentage-point primary success gain; require the **lower bound
  of the paired grouped 95% confidence interval to exceed a 5 percentage-point
  gain**. If a baseline ceiling makes that inappropriate, register a justified
  error-reduction endpoint before training.
- Independent blinded preference, ties counting as half a win, needs a grouped
  95% lower bound above 50%. Use at least three reviewers per judged pair and
  report agreement and cohort limitations.
- Prompt adherence, temporal stability and overall visual-quality success each
  need a 95% lower bound on candidate-minus-base above -5 percentage points.
  Keep these separate gates rather than averaging away regressions.
- Playable output rate must be at least 98%; the 95% upper bound on additional
  candidate failures must be no more than 1 percentage point. Size the cohort
  accordingly. Predeclare a p95 latency ceiling, initially 1.25 times base at
  equal inference settings, plus deployment memory/resource limits.

Power operational reliability separately: declare a sufficiently large matched
request cohort, covering normal and concurrent operation, independently of the
small semantic evaluation cohort. Repeated requests can measure operational
failure but cannot create new independent identities/scenes for quality claims.
Account for clustering by workload/run when computing reliability uncertainty;
use valid zero-event bounds rather than a zero-variance bootstrap that would
mistake no observed failures for certainty. The 1 percentage-point failure
bound typically needs hundreds or more requests, with the final size derived
from the registered design.

Match prompts, references, seeds, dimensions, duration, sampler, steps, guidance,
precision, postprocessing and compute allowance. Group uncertainty by scene,
identity or original source video. Views, frames, reviewers and repeated seeds
are correlated. Include predeclared generation, decoding, face-detection and
pose-recovery failures in denominators, with a frozen handling policy.

Select one recipe on validation. Confirm across registered training seeds;
choose the release checkpoint by a predeclared rule. Open the sealed test once
for the selected candidate. No unreported retries, prompt edits or test peeking.
A failed/inconclusive final test gets a report; further optimization requires a
new campaign and fresh untouched test groups. If those are unavailable, hold
release. Loss, CLIP similarity, first-latent equality and selected attractive
examples remain diagnostics, not sufficient release evidence.

## Seven agents and two GPUs

Retain the existing [separate role skill files](../../agents/model_lab/):

| Agent | Responsibility |
| --- | --- |
| Data developer | Current importer, captions, references, transforms and split manifests |
| Training developer | Finite recipes, profiling, checkpoints and technique runs |
| Evaluation developer | Frozen cohorts/metrics, paired generation and dashboard |
| Data verifier | Rights/provenance, caption accuracy, leakage and reference isolation |
| Training verifier | Real updates, gradients, checkpoints, resume, budgets and GPU custody |
| Evaluation verifier | Metric calibration, comparisons, intervals and review records |
| Master | Dependency ordering, bounded feedback, dataset lock and final evidence-based decision |

Developer/verifier waves may run in parallel **within the current dataset**.
Schedule their model calls and CUDA work through the existing controller.
Initially GPU 4 handles training/inference, GPU 0 agent calls or qualified
evaluators; serialize when necessary. Two-device training requires a separately
qualified recipe and restoration of both previous profiles. Record physical
UUIDs, measured GPU time, latency, memory and failures. Credits are not USD cost.

The master cannot waive executed failures, fabricate human sign-off or grant
distribution rights. Recipe changes create immutable experiments; reviewed
source changes require renewed runtime attestations before admission.

## Release package and stage closure

For every passing dataset, prepare:

- Adapter/hash, exact base requirements, recipe/runtime pins, training seeds and
  data/preparation/split manifest digests.
- Model card with the narrow improvement claim, uncertainty, negative results,
  unsupported use cases and intended noncommercial scope.
- Rebuild/import/train/evaluate commands and pinned dependencies/hardware;
  licensed weights and credentials remain separate operator inputs.
- Sanitized evaluation tables and permitted paired samples, attribution/notices
  and applicable distribution terms.
- Private web activation, artifact integrity, base fallback and rollback tests.

Private qualification and public publication are distinct states. Publish an
adapter and annotated repository version only when their distribution is
permitted; do not bundle base weights or unapproved datasets/face samples in the
public repository.

Stage progression:

`planned -> data_ready -> baseline_frozen -> matrix_running -> matrix_complete`

Then either:

- `final_test -> review_complete -> release_qualified -> released -> closed`, or
- `final_test -> no_gain_or_inconclusive_report -> closed_no_release`.

Missing required work yields `blocked`; passing results awaiting rights/reviews
yield `release_blocked`. Neither opens the next dataset. No-release closure also
requires the complete technique matrix and final report.

## Dependencies and scheduling

The user specified noncommercial use. Record access and distribution scope
separately for every source/component:

| Dependency | Requirement |
| --- | --- |
| Kubric | Published data CC BY 4.0; generation code CC BY-NC 4.0, with separate bundled-component notices. Preserve attribution. [Official source](https://github.com/TRI-ML/Kubric-5D). |
| Multiface | CC BY-NC 4.0; archived repository means downloader availability needs testing. Keep face data private and check release scope. [Official source](https://github.com/facebookresearch/multiface). |
| DL3DV | Approved access under custom terms and CC BY-NC 4.0; record sharing/removal obligations. [Official terms](https://github.com/DL3DV-10K/Dataset/blob/main/License.md). |
| FineVideo | Approved gated access; original-video licenses, attribution, removal/version and sharing rules apply. Access shares account contact information with maintainers. [Official terms](https://huggingface.co/datasets/HuggingFaceFV/finevideo). |
| LTX/components | Verify the accepted exact-version terms cover the proposed adapter distribution; access/noncommercial purpose alone does not establish that. [Pinned upstream terms](https://github.com/Lightricks/LTX-2/blob/f0f2f8607189c78a72420b2b63cb1975b5eca179/LICENSE-2_x). |
| Humans | User previously agreed to arrange independent reviewers. Provide blinded clips/rubrics; pending review blocks release. Agents cannot sign for humans. |
| Metrics/resources | Qualify evaluator rights/calibration, storage and measured runtime on 0/4. Report missing actual operating costs as unknown. |

First profile data preparation, training and production evaluation. Then publish
a per-stage estimate for all technique trials, final evaluation, GPU hours and
human review. The short smoke pilot does not justify a release deadline;
improvement, reviewer turnaround and gated access cannot be guaranteed by date.

## First implementation batch

1. Add dataset/stage registry and enforced predecessor/technique gates.
2. Implement checksum-verified Kubric Tiny import and provisional grouped
   manifests; establish a powered release split before freezing it.
3. Add pose-derived captions, references and leakage/label checks.
4. Qualify larger LoRA recipes and paired production MP4 evaluation on 0/4.
5. Validate the camera scorer, freeze the baseline, power the cohort, enumerate
   all technique trials and publish the measured compute estimate.
6. Execute the complete Kubric campaign and issue its release or final no-release
   report before opening Multiface.
