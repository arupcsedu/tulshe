# LTX-2.5 model lab

The next campaign is specified in the
[sequential dataset and release plan](ltx25-dataset-curriculum-plan.md). It keeps
one dataset open until its technique matrix and release/no-release report are
complete. Kubric import and bounded native resource probes are implemented;
the full external-data technique matrix remains unexecuted.

The separate [private production comparison](ltx-private-production-evaluation.md)
uses an already trained adapter and real canonical MP4 jobs. It has its own
server-approved pair and runtime, requires no new training, and preserves the
original pilot described below. It cannot qualify a camera metric or release.

Open **Model lab** in the web navigation (`/#/model-lab`). The lab is separate
from the chat composer. A workspace member can inspect experiments; starting
training requires a current staff operator, workspace editing permission and
fresh strong authentication. Local development supplies **Local operator** and
**Account → Verify local test identity**. Fixture authentication is not a
production identity qualification.

The initial scope is a private **noncommercial engineering pilot** using original
procedural geometric characters. Commercial hosting and public derivative or
adapter redistribution are separate rights decisions. An accepted base-model
download does not approve those uses.

## Seven application agents

| Role | Versioned instructions | Responsibility |
| --- | --- | --- |
| Data developer | [skill](../../agents/model_lab/data_developer/SKILL.md) | Characters, references, captions, isolated splits |
| Training developer | [skill](../../agents/model_lab/training_developer/SKILL.md) | Bounded LoRA recipe and checkpoint plan |
| Evaluation developer | [skill](../../agents/model_lab/evaluation_developer/SKILL.md) | Fixed paired prompts, seeds and measurements |
| Data verifier | [skill](../../agents/model_lab/data_verifier/SKILL.md) | Rights, provenance, split isolation |
| Training verifier | [skill](../../agents/model_lab/training_verifier/SKILL.md) | Actual gradients, updates, adapter pins, GPU custody |
| Evaluation verifier | [skill](../../agents/model_lab/evaluation_verifier/SKILL.md) | Raw pairs, uncertainty, quality limits |
| Master | [skill](../../agents/model_lab/master/SKILL.md) | Bounded decisions, feedback and next task |

Every admitted experiment runs real local Qwen text jobs for these roles. The
three developers are submitted as one parallel wave; the three verifiers form
another. Existing workspace and GPU admission limits determine actual model
concurrency. This does not allocate seven GPUs. The master can approve only the
fixed training/evaluation operation. Model output cannot execute shell commands,
patch source, raise budgets, modify a frozen version or qualify its own results.

The ceiling is 16 model calls, 512 output tokens per call, the accepted credit
budget, two feedback rounds and a one-hour experiment delegation. Developer
responses to verifier feedback become bounded follow-up plans; retraining creates
a new immutable experiment/version. Agent jobs use the ordinary safety, rights,
quote, admission, cancellation and credit-settlement pipeline. Summaries and
evidence are visible; private reasoning is not requested or exposed.

Each verifier also runs a different fixed test suite in the application: data
provenance/splits and deterministic rendering; actual optimizer gradients,
updates, adapter identity and drain evidence; or strict paired measurements,
timing/memory coverage and quality limits. These executed receipts are stored
beside the corresponding model-job receipt. A model's accepting opinion cannot
override a failed executed check.

## Pilot bounds and evidence

The native executor uses physical **A100 4** and the text agents use **A100 0**.
Only one managed profile runs on each device. GPU4's exact previous profile is
restored after authenticated terminal CUDA-drain evidence. Ordinary GPU4 jobs
remain fenced through restoration. Uncertain acceptance is recovered using the
original request only; it never triggers another training POST.

The dataset generator is [dataset.py](../../ml/ltx_lab/dataset.py): four training
scenes and two held-out scenes with disjoint scene seeds and character identities.
The held-out cohort uses fixed noise seeds 42/43. The bounded pilot supports rank
2/4, one to four updates, learning rate 0.00005/0.0001, batch/accumulation 1,
320×320, 17 frames at a 24fps latent time grid. The server advertises the exact
available recipes and limits; full fine-tuning and full-state resume are disabled.

The base is LTX-2.5 revision
`49b093a39c19169a8a81721dcc541e07e945232f`, upstream source
`f0f2f8607189c78a72420b2b63cb1975b5eca179`. The transformer, matching **LTX-packed
Gemma4** encoder, video/audio VAEs, latent upscaler and official distilled adapter
are pinned in [conditioned_ltx_profile.py](../../services/workers/media/native/conditioned_ltx_profile.py).
Base files are mounted read-only and never overwritten by training.

The dashboard retains per-sample paired measurements, cohort/settings hashes,
version IDs, method IDs, sample counts and paired Student-t intervals. A tiny
cohort cannot establish broad improvement. Held-out denoising loss and synthetic
pixel proxies are engineering evidence, not face identity or perceptual quality.
Identity, prompt adherence, camera/motion quality, temporal consistency, human
quality and lip-sync stay unavailable until their methods/reviews are qualified.
Run-level wall time and memory are not relabeled as per-request GPU time.
Actual cost remains unknown without an approved operating-cost source; credits
are reported separately.

Baseline/candidate engineering GIF previews and the adapter are available through
authenticated checksum-verified downloads. The preview sampler is an experimental
eight-step unguided video-only Euler sampler; it is not the public production
video profile. GIF time quantization is not an exact 24fps video guarantee.

Independent human quality, identity, motion, accessibility and release reviews
remain separate records. A successful training run never automatically deploys
an adapter or approves a public release.

## Rebuild and configure

First restore the normal application, database, two-A100 controller and the
licensed base runtime using [the local LTX setup](ltx25-local-setup.md),
[GPU rebuild guidance](GPU_REBUILD.md) and
[video runtime setup](video-prompt-duration-setup.md). Git contains code and
recipes; gated weights, private keys, the database and licensed runtime archives
are separate operator inputs. Do not commit credentials or base weights.

The lab adds a separate stopped cell; it does not replace an existing image:

```bash
cd /raid/arup/tulshe
.venv/bin/python -m infra.gpu.ltx_lab plan
.venv/bin/python -m infra.gpu.ltx_lab build
.venv/bin/python -m infra.gpu.ltx_lab stage \
  --weights /raid/arup/.cache/tulshe-models/LTX-2.5-49b093a3 \
  --gpu-uuid YOUR_PHYSICAL_GPU_4_UUID
.venv/bin/python -m services.model_lab.configure \
  --noncommercial-attested --original-synthetic-approved
```

The installer performs an offline CPU import check, hashes the complete base
snapshot and records immutable image/source/container custody before installation.
It does not start a model. The configuration command creates private purpose,
dataset-rights and runtime records; it does not grant workspace access or credits.
Provision the operator's editing membership and test balance through the existing
access/billing controls, or restore them from the private database backup.
Set `TULSHE_MODEL_LAB_ENABLED=1` and
`TULSHE_MODEL_LAB_CONFIG` to the printed configuration path in the existing
private runtime environment. Refresh the model-preparation inventory after the
controller/source change, following its existing inventory builder. Restart the
API processes, then start the opt-in coordinator:

```bash
.venv/bin/python tools/dev-services.py restart api api-s3
.venv/bin/python tools/dev-services.py start model-lab
```

The fixed native runtime needs an executable private `/jit` tmpfs for trusted
Triton/compiler modules. Tensor scratch remains on a separate non-executable
`/scratch` tmpfs. The image build tests compilation and loading of a small shared
library in this exact mount scope without GPU access. To update an already
installed lab runtime, build the reviewed new image and use
`infra.gpu.ltx_lab upgrade --expected-current-image sha256:OLD_IMAGE_ID` with the
same weights and physical-GPU4 UUID arguments. Upgrade requires the old lab cell
stopped and all native custody resolved. It preserves the old stopped revision,
credentials, original model containers and an explicit rollback journal; it
never starts a model. Create a new operator configuration directory for the new
runtime rather than modifying an admitted experiment.
If executor source also changes, additionally pass
`--expected-current-executor OLD_EXECUTOR_SHA256`. The old stage and container
must both match that explicit digest; the new stage records the reviewed new
executor and image. An unresolved native operation always blocks an upgrade.

The reference recipe preserves the accepted clean first latent-frame prefix
after every Euler update, including the final one. Native evidence verifies that
prefix separately from visual identity or perceptual consistency. Evaluation
settings freeze conditioning mode, sampler, objective, noise level and warmup;
results from different conditioning modes cannot share a comparison cohort.
Each measured sample follows one identical untimed warmup pass. Training memory
peaks are recorded separately, and optimizer state/gradients are removed before
candidate inference measurements.

The coordinator is excluded from ordinary default startup and from `all` unless
the explicit runtime flag is enabled. Each run freezes the six runtime/data/rights
digests, base components, seven skill hashes, configuration and admitted
authorization deadline. Session revocation, role changes and explicit step-up
record changes still stop new work. Natural expiry of the five-minute admission
step-up does not interrupt an already admitted bounded experiment.
The evaluation digest also binds the reviewed application orchestration and
control source, so changing that code invalidates admission readiness until the
operator configuration is reviewed and reissued.

After a restart the same request, canonical agent jobs, native action and adapter
identity are recovered. Verified terminal packets are encrypted and saved before
the lab server is stopped. Revocation/cancellation enables a narrowly scoped
cleanup lease: original status/cancel/drain/restore only, with no new training,
artifact publication or candidate promotion. Unconfirmed CUDA custody stays
fenced until the original receipt can be recovered.

## Verification

```bash
.venv/bin/python -m pytest -q services/model_lab/test_orchestrator.py \
  services/api/test_model_lab.py services/api/test_model_lab_artifacts.py \
  infra/gpu/test_model_lab_custody.py ml/ltx_lab
cd apps/web
npm test -- --run
npm run build
npx playwright test --config=tests/model-lab.config.ts
```

The isolated browser campaign intercepts HTTP to test fault and permission cases;
it is not evidence of native training. Native acceptance additionally requires a
real dashboard submission, all seven canonical model-job receipts, finite nonzero
gradients/adapter changes, paired held-out results, artifact integrity and
restoration of the original device profiles. Owned PostgreSQL tests must use
the repository's nonce-owned verification database helper, never the main DB.
