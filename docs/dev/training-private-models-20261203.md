# Native training and private models — December 3, 2026

This development path admits only purpose-approved original CC0 fixtures. It
never trains on ordinary workspace prompts, uploaded customer media or provider
outputs. The namespace and owner are derived from the current workspace.

The closed profiles are Qwen3.5-9B text LoRA, ACE-Step 1.5 Turbo audio LoRA and
FLUX.2 Klein 4B unpaired caption/image LoRA. Each freezes its exact base weights,
uses rank-two adapters and permits at most four optimizer updates. Initial runs
can complete two or four updates; explicit resume adds two or three updates to
the saved cursor, within the same four-update limit. Reference editing training
is not enabled by the unpaired FLUX profile.

Full-state checkpoints contain named adapter and AdamW tensors, scheduler state,
Python/NumPy/CPU/CUDA/owned-generator RNG and the sampler permutation/cursor.
They use primitive JSON and safetensors, with immutable dependency digests; no
pickle, model code or training examples enter a checkpoint. Registration requires
an independent held-out evaluation and exact four-update equivalence between
uninterrupted and resumed runs, including optimizer, RNG and cursor state.

Dataset, checkpoint and adapter bundles are encrypted at rest in a separate
signed registry. Worker authorization is scoped, signed and short-lived; workers
receive only a public verification key. They cannot access the API signing or
encryption keys, application database, global registry, or unrelated namespaces.
Private serving is explicit in the normal composer. Completed SQL staff actions,
current owner/source rights and exact component pins gate every boundary.

Executors share the canonical physical A100 0/4 locks and persistent fault fences.
They keep a CPU parent and load one base/adapter in a bounded child. Admission,
training, cold switching, cancellation and publication cannot bypass device or
worker custody. Confirmed operations restore the previously active cold profile.
Unknown outcomes are not automatically replayed or declared drained.

Source withdrawal and expiry revoke dependent model/output access, including
authorized copies and held results. Held results release their existing credit
hold once; completed charge history remains intact. Request response keys and
corpus payloads are erased after purge or expired authority, leaving hash-only
replay tombstones. Cleanup runs independently of the feature enable flag.

The former `training.music_verify` launcher is retired because its separate GPU
lock and force-removal path do not satisfy canonical custody. Use the new native
ACE controls instead. Training admission pause is separate from adapter serving
controls; completed two-update checkpoints can be explicitly resumed.

The completed engineering qualification is recorded in the sanitized
[verification summary](../../artifacts/verification/training-private-20261203/summary.json).
Each profile completed a native four-update reference, a separate two-update run,
full-state resume to update four, independent held-out evaluation, registration,
native deployment canary and a normal composer job through the main web client.
The reference and resumed runs match adapter, complete checkpoint and tensor
SHA256 values. Qualification used physical A100s 0 and 4 only.

| Profile | Physical A100 | Private composer result |
| --- | --- | --- |
| `qwen35-9b-lora` | 0 | Qwen3.5-9B text, authoritative input/output token usage |
| `ace15-turbo-lora` | 4 | ACE-Step 1.5 Turbo, 10-second stereo 48 kHz PCM16 WAV, eight inference steps |
| `flux2-klein4b-lora` | 0 | FLUX.2 Klein 4B, 256×256 RGB PNG, four inference steps |

Media serving requires nonzero adapter-forward witnesses, full broker decoding,
browser preview/playback and downloaded-byte checksums. Qwen uses the declared
Torch reference kernel profile; this packet does not qualify optional fast kernels.
All three retain `quality_qualified:false` and `production_eligible:false`.

The final local checks passed 646 web tests, TypeScript/production web build,
506 focused backend/runtime tests and 63 isolated PostgreSQL integration tests.
All 64 requirement-matrix tests and the contract/snapshot checks passed. The
status generator preserves the original brief and separately verifies its exact
previously committed operational checkpoint annotation.
Eight host tests require native ML dependencies absent from the host environment;
actual pinned-image CPU probes and the separate native GPU campaign cover the
corresponding execution boundaries. The database tests use owned disposable
PostgreSQL and injected outputs, including required-safety held-result recovery;
they do not claim native required-safety or production scanner acceptance.
The main app remains in development safety mode and uses its ordinary durable
worker; native Temporal activation is not claimed by this packet.

Field probes exposed faults in arbitrary-UID cache configuration, Qwen tokenizer
return geometry, ACE tensor-cache scope and media packaging. They also exposed
a cold-worker policy delivery error and FLUX startup thread exhaustion. Affected
training and serving sequences were rerun with corrected runtime pins. Seven
failed staff actions remain recorded separately from the successful qualification.

The FLUX startup failure reached the container task limit before model loading.
Its corrected immutable image bounds numerical-library threads. Explicit operator
recovery stopped only the owned container, verified its empty cgroup and two idle
GPU-driver observations, erased that request payload and restored canonical text.
The failed action remains failed; no child CUDA receipt was fabricated and no
training request was replayed. Unconfirmed failures now preserve their original
error and leave execution custody uncertain until explicit recovery.

The main-web withdrawal test retired the earlier Qwen source and its releases,
masked its completed text and rejected saved result events while preserving its
20-credit charge and wallet balance. Explicit withdrawal retry works for already
withdrawn or expired datasets even when new training is unavailable. A fresh
Qwen source was used for the final available release. Cross-workspace browser
checks confirm that another workspace cannot discover these models or retrieve
their jobs, events or media. The final custody audit accounts for every campaign
job and confirms payload erasure, settled holds, restored canonical profiles,
original container configurations and the original retired CPU model's DENY.

To exercise the feature in the web app:

1. Connect as the local operator, choose the operator-owned training workspace,
   verify current identity in Account, and open Staff → Native model training.
2. Choose a profile, confirm original CC0 fixtures and create its dataset. Run
   four steps, then a separate two-step run and resume that checkpoint by two.
3. Select the resumed run, evaluate independently and register it. Registration
   checks the four-step reference and complete resume state; deploy the release
   only after its native canary succeeds.
4. In the normal composer choose Texts, Music or Images and explicitly select
   that workspace's private model. Inspect the result and media preview/download.
5. Use the dataset withdrawal control to retire the source and dependent access.
   Existing completed charges remain visible; do not expect downloaded local
   copies outside the hosted application to be retractable.

`TULSHE_NATIVE_TRAINING_ENABLED=1` enables the development lane. Its separate
registry requires owner-private keys and stages exact stopped runtimes with
`infra/gpu/native_training.py`; it does not install or switch arbitrary models.
Fixtures and dependent hosted outputs expire with their signed source retention
(default 24 hours); expired sources need a new fixture, training and qualification.
Training controls do not create composer billing jobs. Each private composer
canary uses the fixed 20-credit engineering quote. Measured plugin wall time and
peak allocated VRAM are not kernel-active GPU seconds or a fiat cost benchmark.

These small mechanics fixtures do not establish useful response, musical or image
quality. Human quality/safety gates and production eligibility remain false.
Kandinsky's selected training path remains unsupported, and LTX training remains
blocked by unavailable gated weights; neither is represented as a successful run.
