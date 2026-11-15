# Rights-gated training and executable releases

Two separate lanes are implemented. `pipeline.py` retains the small synthetic
bigram exercise. `pretrained.py` performs actual LoRA/SFT on the immutable public
Apache-2.0 `HuggingFaceTB/SmolLM2-135M` revision
`93efa2f097d58c2a74874c7e644dbc9b0cee75a2`. The composite base digest is
`41ba402c79f59abd6ae1b20f376fdc654bb6974d4eee3f435e83990aef258f81`.
The pretrained lane uses the real tokenizer, frozen causal transformer, rank-4
query/value adapters, FP32 AdamW and safetensors checkpoints. It records optimizer
and RNG state, data cursor, dataset/base/config digests and separate evaluation.

Only the repository's public synthetic, CC0 manifest is permitted. Ordinary user
prompts, private namespaces, third-party outputs, missing rights/consent, revoked
data and overlapping encoded train/evaluation sequences fail before training.
The cell has no network, GPU or application data mount. Four CPUs, 8 GiB RAM,
bounded tmpfs and a 180-second outer deadline constrain the reproducible exercise;
the trainer independently bounds steps, rank, sequence length and elapsed time.

```sh
.venv/bin/python -m ml.experiment --run-id NEW_UNIQUE_LOWERCASE_ID
.venv/bin/python -m unittest ml.test_pipeline
```

The first command requires Docker's pinned image and the previously staged exact
snapshot at `/raid/arup/.cache/tulshe-models/SmolLM2-135M`; `--base` overrides the
local directory, never the immutable digest. It downloads nothing. Reusing an
experiment ID is rejected. Results and local logs go under the new experiment
directory in `.data/pretrained-smoke/`. The actual final-source exercise is in
`evidence/pretrained-verification.json`: seven checks, identical uninterrupted
8-step and resumed 4+4-step adapter hashes, loss 7.7010 to 7.5022 on four held-out
synthetic sequences. This establishes mechanics, not useful response quality.

`Registry.register(experiment)` independently reloads the frozen base and adapter
in a separate offline evaluation container. It rejects forged metrics and
regression before signing an immutable Ed25519 manifest. The manifest binds the
base, adapter, tokenizer/template, dataset, evaluation, image and serving source
digests. Serving code is copied into each release's immutable code snapshot.
`python -m ml.launch_pretrained --help` describes private CPU serving cells.
They receive a public verification key and scoped cell token, no registry signing
key or application storage. A bounded loopback proxy reaches an isolated internal
Docker network. Model loading and execution verify the exact signed identities.

Warm health is required before sticky 1/5/25/50/100-percent canaries. Pause blocks
new discovery/admission; safe accepted jobs retain executable pins. Rollback is
idempotent and changes new routing. Dataset retirement blocks new and pinned
generation. API route `text-trained-smollm` is explicit-only and enabled by
`TULSHE_TRAINED_ENABLED=1`; it never becomes Auto. PostgreSQL inference intents
prevent ambiguous dispatch from generating twice. Cell deletion removes cached
private payloads while preserving a hash-only tombstone. `evidence/app-release-smoke.json`
records a real accepted old quote surviving promotion and rollback.

The file registry is a single-operator staging tool. Quality, production eligibility,
Qwen tuning, media training, managed signing, multi-operator deployment and GPU
training economics remain separate gates. `modality-profiles.json` records each
supported or disabled pairing; no different model is silently substituted.
