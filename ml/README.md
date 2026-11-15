# Rights-gated training and local release exercise

The runnable CPU lane trains a rank-4 adapter over `tulshe-tiny-bigram-v1`, a frozen 24-token synthetic text model implemented in `pipeline.py`. It uses actual softmax cross-entropy gradients and SGD, evaluates a separate text split, and preserves frozen base weights. The checkpoint stores optimizer step/rate, exact RNG state, data cursor, dataset rights manifest and content digests. Resumed and uninterrupted training produce identical weights and checkpoint digests. No customer input, ordinary prompt history or third-party output is eligible.

```sh
python3 -m unittest ml.test_pipeline -v
python3 -m ml.pipeline smoke --root /tmp/tulshe-training-smoke
python3 -m ml.pipeline train --output /tmp/tulshe-run --steps 1800
python3 -m ml.pipeline train --output /tmp/tulshe-resumed --resume /tmp/tulshe-run/checkpoint.json --steps 1000
```

`smoke` actually trains, verifies exact resume, recomputes evaluation, signs immutable local release manifests, warms/loads candidates, exercises canary stages 1/5/25/50/100, keeps a prior job's release pin, rolls back routing for new work, and writes a JSON evidence artifact. Local HMAC keys are generated in the chosen registry directory with mode 0600. Production registry signing needs a scoped managed signing service and independent approval, outside this CPU fixture's authority.

The tiny model establishes CPU training and release mechanics only. Its next-token accuracy and loss describe 18 synthetic held-out token pairs. It provides no generative quality, GPU throughput, language-support or pretrained Qwen/music/video evidence. `runtime_qualified`, `quality_qualified` and `production_eligible` stay false in these manifests. A tiny model must never silently replace a named production checkpoint. Actual text LoRA qualification requires a rights-cleared immutable pretrained checkpoint and compatible tokenizer/template/runtime/trainer build in an explicit GPU profile. No weights are downloaded.

Music/video adapters remain disabled until an approved upstream base/trainer pairing, complete component rights and a measured GPU budget are pinned. See `modality-profiles.json`. Foundation pretraining and distributed training are separate, unimplemented experiments; this repository claims neither.

The local registry refuses missing rights/consent, mixed data splits, changed base weights, altered checkpoints, forged evaluation data, invalid signatures, incompatible rank/shapes, ungated/unwarmed promotion and retired releases. A rollback changes only new routing; existing safe pins retain their immutable release. Rights withdrawal retires a release and blocks new and pinned execution rather than rerouting it invisibly. The local file registry is a single-operator development tool; a production registry needs transactional routing, RBAC, audit/approval, workload identities, data-retention enforcement and deployment-cell qualification.
