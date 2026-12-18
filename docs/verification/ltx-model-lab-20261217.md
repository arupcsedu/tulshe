# LTX-2.5 model lab: native web verification

The Model lab dashboard and seven-agent workflow are deployed. Two private
noncommercial LoRA pilots completed through the actual web client on physical
**A100s 0 and 4**. An earlier setup failure is retained in history and in
[the attempt record](../../artifacts/verification/ltx-model-lab-20261217/attempts.json).

This is engineering qualification. **The pilot has not demonstrated a conclusive
quality improvement over the base model.** Both adapters remain experimental.
Neither model received human perceptual approval or a commercial release grant.

## What is available

- A separate **Model lab** navigation page with bounded training controls,
  version selection, paired per-sample metrics, uncertainty, agent decisions,
  review records and release gates.
- Three developer agents, three verifier agents and one master, with separate
  [versioned skills and responsibilities](../dev/ltx-model-lab.md#seven-application-agents).
  Their model calls use the existing native Qwen route on GPU0. Developer and
  verifier waves are submitted in parallel under normal workspace/GPU admission.
- Different executed verifier suites for data/provenance, actual training
  receipts, and paired evaluation. Failed fixed checks cannot be overridden by
  a model's accepting opinion.
- Native LTX training/evaluation on GPU4, immutable configurations and runtime
  pins, bounded credit/time/storage budgets, cancellation and original-request
  recovery. The previous GPU4 profile is restored before final verification.
- Four paired previews plus adapter/manifest downloads per completed experiment,
  authenticated and checked for size and SHA-256 before display or saving.

Use **Local operator → Alpha → Account → Verify local test identity → Model lab**
in this development installation. Ordinary workspace members can inspect the
lab; training requires the configured staff operator and editing permission.
[Setup and rebuild instructions](../dev/ltx-model-lab.md) document the private
runtime, licensed weights and operator prerequisites.

## Native results

Both runs used the original procedural geometric-character dataset: four
training scenes, two held-out scenes with disjoint character identities and
scene seeds, fixed generation seeds 42/43, rank 2, learning rate 0.0001,
320×320, 17 frames and a 24fps latent time grid. The source dataset is CC0 and
contains no people, customer uploads or external assets.

| Measurement | Plain LoRA | Reference LoRA |
| --- | ---: | ---: |
| Optimizer updates | 2 | 4 |
| Trainable parameters | 262,144 | 262,144 |
| Actual adapter delta L2 | 0.04853852 | 0.07908986 |
| Native engine wall time | 43.33 s | 48.70 s |
| Held-out base loss | 0.04856780 | 0.01400293 |
| Held-out candidate loss | 0.04863174 | 0.01405003 |
| Paired samples | 2 | 2 |
| Real agent model calls | 9 | 9 |
| All seven roles completed | Yes | Yes |

Engine wall time excludes controller cold startup, full snapshot verification,
profile restoration and agent calls. The two columns use different conditioning
and evaluation settings; their loss values are not a cross-recipe ranking.
Within each experiment the candidate-minus-base loss interval crosses zero.
Denoising loss is an engineering proxy, not a visual identity or quality score.

The reference sampler now clamps the accepted clean first latent-frame prefix
after every Euler update, including the final one. The native execution verified
**4/4 exact latent checks**: two held-out inputs for both base and candidate.
This does not establish exact pixels, human-face identity or consistency across
a long video. Each reference timing sample follows one identical untimed warmup
pass; the training peak and inference measurement intervals are recorded
separately. The disclosed preview sampler is eight-step unguided video-only
Euler. GIF timing is quantized and is not an exact 24fps video claim.

Detailed evidence:

- [Plain LoRA: 114 acceptance checks](../../artifacts/verification/ltx-model-lab-20261217/plain-lora-acceptance.json)
- [Reference LoRA: 120 acceptance checks](../../artifacts/verification/ltx-model-lab-20261217/reference-lora-acceptance.json)
- [Plain model card](../../artifacts/verification/ltx-model-lab-20261217/plain-lora-model-card.json)
  and [reference model card](../../artifacts/verification/ltx-model-lab-20261217/reference-lora-model-card.json)
- [Exact runtime and build recipe](../../artifacts/verification/ltx-model-lab-20261217/native-runtime-v3.json)
  and [six pinned base components](../../artifacts/verification/ltx-model-lab-20261217/base-components.json)

## Web, accounting and custody verification

Each of the three experiments had exactly one deliberate web admission. A
reload reopened the original experiment; observation did not repeat submission.
The initial failure exposed a non-executable temporary-directory conflict with
Triton. A CPU-only shared-library probe reproduced the failure and the corrected
private executable `/jit` mount passed before another native experiment.

Both successful runs were reopened through the real UI. Four previews per run
displayed at 320×320; adapter and manifest downloads completed. All twelve
authenticated file bodies matched their recorded size and SHA-256. These reads
created no generation, review or cancellation requests.

The three-run campaign settled **460 test credits**, with **zero holds**, under
an audited 600-credit operator ceiling. No credits were granted. USD operating
cost remains unavailable without an independently validated allocation rate.

The final read-only collector verified all 25 original container identities,
images and configuration fingerprints; the 24 unaffected start epochs; GPU0's
original text profile; restoration of GPU4's original story-LTX profile; all
19 managed app services; the unrelated port-18120 process; and the user's
existing stash. New lab revisions are stopped, with older revisions preserved.
NVML observations were limited to devices 0/4 and showed both doing native work.
Five-second sampling does not establish exact kernel occupancy or power cost.

[Real web file checks](../../artifacts/verification/ltx-model-lab-20261217/real-web-artifact-checks.json),
[GPU observations](../../artifacts/verification/ltx-model-lab-20261217/gpu-observation-summary.json)
and [test suite details](../../artifacts/verification/ltx-model-lab-20261217/test-suites.json)
are committed as sanitized metadata. Final checks include 334 targeted Python
tests, 1,193 web unit tests, TypeScript/production build and 18 isolated browser
cases. Two host Torch tests were skipped because that environment has no Torch;
the corresponding tensor paths passed inside the exact native image's CPU-only
probe, and actual training subsequently passed on GPU4.

## Remaining qualification

Independent perceptual, identity and camera/motion evaluation needs appropriate
reviewers and separately qualified metrics. Human-face consistency, lip-sync,
long-video coherence, production serving speed, broader training and full-state
optimizer/RNG/sampler resume are not established by this small silent fixture.

Git contains source, skills, deterministic dataset generation, model cards,
configuration manifests and sanitized evaluation evidence. Adapter weights are
private authenticated downloads. Gated base weights, credentials, private
database backups and licensed base-runtime archives remain separate operator
inputs. No LTX adapter or commercial service was publicly released.
