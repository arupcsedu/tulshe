# Kubric camera LoRA campaign implementation

This adds executable external-data training building blocks without opening the
existing six-scene native pilot's admission policy. Native runtime activation,
production-quality evaluation and release still require separate evidence.

## Finite recipes

`ml.ltx_lab.campaign.matrix()` returns a deterministic versioned matrix:

- Four original-base controls: minimal/structured prompts, each with text or
  first-frame conditioning.
- Twenty-four distinct screening recipes `S00` through `S23`, covering T1-T9.
- Two additional training seeds for the validation-selected final recipe.

The screening controls isolate captions, rank 4/8/16, outer/all-block video
attention targets, learning rates, warmup/cosine, dropout, decay, balanced
sampling, curriculum, 17/49 frames, 320x320/480x320, reference conditioning and
uniform/shifted-logit-normal timestep sampling.

S18 is a **preregistered combination hypothesis** of five changes, with five
leave-one-factor-out ablations S19-S23. It does not presume that those changes
helped individually. Validation can reject the combination. This bounded
design does not test every combination of all possible beneficial factors;
an adaptive broader combination campaign requires a newly frozen matrix and
budget before its training begins.

Exact update counts, validation samples, time and disk caps are mandatory run
inputs, not guessed operating-cost estimates. The maximum supported research
specification is 2,000 updates, 7,200 seconds and 256GiB output per run; these
are validation bounds, **not GPU qualification** or permission to expand an
already accepted native envelope. Only the existing controller can admit CUDA.

## Input contract

`campaign.freeze_run(trial_id, records, dataset_digest, steps=..., validation_ids=...,
max_wall_seconds=..., max_output_bytes=..., training_seed=...)` returns a config
with the matrix, recipe, records, dataset and config hashes. The records contain
only train and validation rows from the importer, never sealed test records.
Complete scene groups must be disjoint. Paths are relative to the private
dataset root and each video has a pinned SHA256.

The importer supplies `camera_windows['17']` and `camera_windows['49']` with
window-specific observations. Structured training captions combine the minimal
scene description with the matching window's camera caption. A full 60-frame
caption must not be substituted for a shorter window.

**Timing discrepancy:** the published videos' container reports 10fps while
official metadata specifies 24fps. Training decodes raw frame indices without
an fps filter and uses the explicit metadata 24Hz grid. A filter from 10fps to
24fps would duplicate frames and corrupt the intended pose/motion alignment.
The source bytes remain unchanged. This timeline choice needs visual review
and must be recorded in any release description.

## Executor contract

`campaign_engine.run(base, output, config, dataset_root=..., records=...,
physical_uuid=..., cancelled=..., progress=..., resume_checkpoint=None)`:

1. Revalidates the frozen config and record grouping.
2. Requires exactly one visible A100 CUDA namespace with the explicitly
   assigned device UUID; the enclosing controller attests physical device 4.
3. Verifies selected source video hashes, decodes bounded clips, and caches
   exact matching VAE/text-encoder outputs.
4. Loads the pinned base transformer frozen, attaches only selected video
   attention LoRA parameters, and executes real AdamW updates.
5. Saves adapter and manifest checksums, real finite nonzero gradient evidence,
   optimizer-step counts, dataset/config/recipe/cohort pins, cache/training/wall
   times and memory measurements.
6. Evaluates paired held-out **denoising loss only**, with the original base
   before candidate training. It does not convert that loss into camera quality.

The caller owns the signed operation, immutable private import mapping, base
file validation, cancellation process group, physical lock, deadline enforcement,
CUDA drain, artifact publication and restoration. This Python entrypoint is
not reachable from ordinary model-lab requests without that integration.

The cache is per attempt and bounded by the accepted output cap. The sample
order is reproducible, with replacement, from the frozen seed and labels.
Equal update/example counts do not imply equal wall time across ranks/windows.

## Checkpoints and resume

Midpoint checkpoints contain exact FP32 LoRA weights, optimizer state, global
step, CPU/CUDA RNG, loss/gradient history and sample-order identity, with file
checksums. Restore rejects missing/corrupt/mismatched state instead of silently
starting a fresh optimizer. Tensor state is loaded with `weights_only=True`.

Resume is an isolated qualification interface. The checkpoint identity must be
signed into its enclosing operation before dispatch. Passing a tiny CPU
interrupted/uninterrupted optimizer test does not qualify full native LTX resume.
`full_state_resume_qualified` remains false until native equivalence is checked.

## Production comparison and camera evaluator

The current application generation path uses the pinned
`ltx_pipelines.ti2vid_two_stages` pipeline: 30 first-stage steps plus distilled
second-stage refinement, BF16, matching text encoder/VAEs/upscaler, and MP4 output.
Upstream `--lora PATH STRENGTH` applies a candidate in both stages. The private
adapter registry/controller must approve that path; user-supplied filesystem
paths must never become CLI inputs.

`campaign.production_profile()` declares required fields and
`campaign.evaluation_parity()` checks matching metadata and exact base/profile
requirements. It **does not authenticate** receipts or replace a real browser
request. The enclosing application must verify canonical job receipts, frozen
reference/prompt/settings hashes, adapter identity and playable output files.

Before camera success can become a release metric:

1. Freeze a calibration cohort from allowed training/validation scenes only,
   covering stationary, radial, angular, vertical, focal and mixed movement.
2. Calibrate a separately qualified visual camera estimator on raw clips with
   known poses. Deriving a label from the same NPZ as its target is not an
   independent visual-camera test.
3. Register pose-convention conversion, image crop/intrinsics transforms,
   moving-object/background handling, failure thresholds and camera direction
   rubric. Preserve failed estimates in denominators.
4. Freeze scorer code/weight/license/version and uncertainty method before
   candidate selection. More cameras, frames or seeds do not create new scenes.
5. Compare production base/candidate outputs under matched prompts/references,
   seeds, geometry, guidance and postprocessing; obtain blinded human review.

No visual camera estimator, production MP4 pairing, human review or distribution
qualification is implied by an optimizer receipt. The dataset-stage gate must
remain open until all those independently executed requirements are satisfied.

## Verification

### Native prerequisite probe

Restore the existing application/database, two-A100 controller, licensed base
weights and pinned offline LTX runtime first, as described in
[the model-lab runbook](ltx-model-lab.md). The probe builds from the immutable
installed lab runtime; Git does not contain its licensed base image or weights.
Prepare/verify the current Kubric import using
[the importer runbook](kubric5d-import.md).

```bash
python -m infra.gpu.ltx_campaign_probe build \
  --output /ABSOLUTE/PRIVATE/native-build
python -m infra.gpu.ltx_campaign_probe run \
  --deployment-root /ABSOLUTE/tulshe \
  --dataset-root /ABSOLUTE/PRIVATE/kubric5d \
  --import-id VERIFIED_IMPORT_ID \
  --expected-manifest-digest TRUSTED_REGISTERED_MANIFEST_SHA256 \
  --image-record /ABSOLUTE/PRIVATE/native-build/image-RECIPE_PREFIX.json \
  --weights /ABSOLUTE/LICENSED/LTX-2.5 \
  --ffmpeg /ABSOLUTE/TRUSTED/ffmpeg \
  --gpu-uuid PHYSICAL_GPU_4_UUID \
  --trial S00 --steps 2 --max-wall-seconds 1200 \
  --output /ABSOLUTE/PRIVATE/probe-s00
```

Use a new empty private output directory per deliberately admitted probe. The
runner pins FFmpeg bytes, verifies the exact weights/data/code, blocks ordinary
GPU4 admissions for the whole attempt, inherits its device mutex into the CUDA
child, and restores the exact previous managed profile after verified drain.
Only physical GPU4 is assigned; the existing GPU0 service stays in place.
Full controller start/restoration time is separate from executor measurements.
The probe does not admit campaign training or complete any T0-T9 comparison.

The trusted manifest pin is required. The runner selects two training and two
validation groups before copying only their selected videos into a private
read-only native mount; it does not revalidate sealed media or the archive.
Physical GPU process ownership is checked before peer eviction, including
processes outside Docker. See the [input guard](ltx-resource-probe-inputs.md)
and [checkpoint/ownership controls](ltx-interrupted-resume-qualification.md).

After an uncertain acknowledgement, inspect the original attempt only:

```bash
python -m infra.gpu.ltx_campaign_probe status \
  --output /ABSOLUTE/PRIVATE/probe-s00
```

Retain original intent/container/receipt files. Do not rerun the same attempted
operation under a fresh name to work around uncertainty, or clear CUDA fences
without independently verifying its original completion/drain.

For isolated numerical-continuation qualification, the runner also accepts
`--resume-from /ABSOLUTE/PRIVATE/checkpoints/step-NNNNN`. It checks the original
configuration, sample order and all checkpoint hashes before admission, freezes
that identity in the new intent, mounts the checkpoint read-only and verifies it
again before CUDA initialization/restoration. The output records total historical
updates separately from newly executed updates. Compare against an uninterrupted
control using the same full configuration; this does not enable automatic
main-application resume or qualify perceptual quality.

`--deterministic` selects the opt-in strict policy before configuration hashing:
Torch deterministic algorithms, actual masked/unmasked upstream MATH attention,
disabled TF32/reduced-precision reductions/fused attention and non-fused AdamW.
It also saves the completed full-state checkpoint before clearing optimizer
state. A completed final checkpoint cannot be resumed at the same target step.
The default recipe/configuration bytes remain unchanged.

The [four-step continuation qualification](../verification/ltx-kubric-curriculum-20261218.md)
passed only for rank-4 S00 text/dropout-zero on the recorded stack, after two
matching fresh controls and a step-2 continuation. The earlier default-kernel
comparison remains failed. Do not enable broader or automatic application
resume based on this narrow result.

### CPU controls

```bash
cd /raid/arup/tulshe
.venv/bin/python -m pytest -q ml/ltx_lab/test_campaign.py
```

The host may lack Torch/NumPy; skipped tensor/decode tests must run in the exact
native image on CPU, followed by actual GPU qualification through the controller.
Tests cover immutable recipes/group isolation, window captions, balanced
sampling/curriculum, raw-frame timing, real low-rank updates with a frozen small
backbone, strict checkpoint corruption rejection and interrupted/uninterrupted
optimizer equivalence. Their scope must not be relabeled as full LTX quality.
