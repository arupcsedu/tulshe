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

Local implementation checks passed: 644 web tests, a production web build,
440 focused CPU tests (four Torch-dependent tests were skipped on the host),
and all four actual PyTorch checkpoint tests in the pinned CPU-only image.
Database/publication verification and native browser qualification are recorded
separately. Native browser qualification is pending in this implementation commit.

These small mechanics fixtures do not establish useful response, musical or image
quality. Human quality/safety gates and production eligibility remain false.
Kandinsky's selected training path remains unsupported, and LTX training remains
blocked by unavailable gated weights; neither is represented as a successful run.
