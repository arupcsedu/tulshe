# Interrupted checkpoint and resume qualification

This is a standalone operator engineering experiment. It does not enable
main-application resume, complete T0–T9, qualify media quality or approve a
release. A CPU source/test result is not native qualification. Existing failed
attempts remain retained under their original identities.

## Physical GPU ownership before eviction

The resource runner now checks physical A100 **4** compute-process host PIDs
before writing its peer-stop journal or stopping its attested prior service.
Only host PIDs returned by Docker's PID-only `top` request for that exact owned
container are allowed. It takes a second physical PID snapshot before approval.
Unknown PIDs, unavailable queries and malformed PID/top results fail before any
peer eviction; local `/proc` namespace absence is never evidence of an idle GPU.
The top request is `ps_args=-eo pid`; command arguments are not collected.

Two snapshots cannot reserve the GPU against another user's future process.
The existing strict post-stop physical drain, fault fencing and original-profile
restoration controls therefore remain mandatory. A process appearing after the
precheck cannot be ignored, killed, or relabeled as an owned context. An earlier
run's foreign-context failure and controller fence require separate resolution;
the new guard does not clear a fence or authorize a replacement attempt.

## Bounded cooperative interruption

The operator runner accepts optional `--training-seed 42|43|44`. Omission retains
the exact previous seed-42 config bytes. Each exercised seed needs its own
evidence; CLI acceptance alone does not qualify seed 44.

`--stop-after-checkpoint` requests cancellation only after the engine's existing
midpoint checkpoint. It requires at least two configured updates and cannot be
combined with `--resume-from`. Invalid choices are rejected before eviction.
The stop flag is in the immutable native intent, **outside** the training config,
so fresh, interrupted and resumed operations share the same four-update config.

The callback does not use `progress('train', ...)`, which fires before checkpoint
creation. At the next engine guard it waits for the committed step directory,
validates its config, sample order and file hashes, fsyncs weights/state/manifest
and every directory through the mounted output root, then revalidates the
checkpoint. It writes exclusive, fsynced `checkpoint-interruption.json`, binding
the native intent hash, operation, step and checkpoint identity, before returning
true. The unchanged engine then raises its actual cooperative `InterruptedError`.
No random sampling is introduced into this callback.

The child records `PROBE_EXPECTED_CHECKPOINT_INTERRUPTION` only when that error
follows the verified marker. An ordinary cancellation or another error is not
accepted as the planned interruption. The original native operation remains
**failed**, with its child/container/failure receipts intact. Host CUDA drain and
prior-profile restoration occur through the existing path. There is no automatic
retry or reclassification as a completed training run.

The resume intent binds both the interrupted checkpoint identity and its canonical
host source path; the read-only `/resume` mount uses that exact path. Hash equality
alone cannot prove lineage because fresh and interrupted midpoint files may be
identical. Raw source paths stay in private operator records, not public summaries.

This is process interruption after a flush barrier. It is **not** demonstrated
power-loss, machine-crash or disaster recovery.

## Declared experiment and comparator

The proposed broader experiment uses S02 rank 8, S09 adapter dropout, S15
first-frame conditioning, S17 caption dropout and S18 combined settings. S17 uses
seed 43 to exercise an empty first caption. For each profile: fresh four updates,
an actual interruption after update two, then two resumed updates under the same
four-update config. Five profiles imply **15 original native operations and 40
new updates**. These are declared limits, not evidence that any run completed.
Root/operator must freeze exact configs, image/source hashes and wall/storage
limits before dispatch and preserve all failures. GPU availability and prior
custody must be resolved before new native work.

`infra.gpu.ltx_resume_compare` is CPU-only and separate from native image/serving
source closure. Its external `--expected-plan-sha256` authenticates the private
preregistered plan; a mutable plan's self-declared digest is insufficient.
The plan includes:

```json
{
  "schema_version": "ltx-broader-resume-plan-v1",
  "source_commit": "FULL_FROZEN_GIT_COMMIT",
  "base_revision": "49b093a39c19169a8a81721dcc541e07e945232f",
  "device": 4,
  "gpu_uuid": "EXACT_PHYSICAL_GPU4_UUID",
  "image_digest": "sha256:EXACT_NEW_PROBE_IMAGE",
  "executor_digest": "EXACT_PROBE_SOURCE_DIGEST",
  "engine_digest": "UNCHANGED_CAMPAIGN_ENGINE_SHA256",
  "source_manifest_digest": "EXACT_IMAGE_SOURCE_MAP_DIGEST",
  "comparator_sha256": "EXACT_COMPARATOR_FILE_SHA256",
  "host_probe_root": "/private/original/operation/root",
  "maximum_native_operations": 15,
  "expected_new_updates": 40,
  "profiles": [
    {
      "id": "rank8",
      "config": "REPLACE_WITH_FULL_FROZEN_CONFIG_OBJECT",
      "operations": {
        "fresh": "rank8-fresh4",
        "interrupted": "rank8-stop2",
        "resumed": "rank8-resume2"
      }
    }
  ]
}
```

The illustrated list must contain all five full profile objects for the stated
15/40 budget. One to five profiles are supported with exact `3*N` operations and
`8*N` new-update limits. The comparator requires four-update deterministic configs
and distinct original operation, native-action and container identities.

```bash
python -m infra.gpu.ltx_resume_compare \
  --root /readonly/mounted/operations \
  --plan /private/frozen-plan.json \
  --expected-plan-sha256 TRUSTED_PLAN_SHA256 \
  --profile rank8 \
  --output /private/new-comparison.json
```

The host probe root is separate from the comparator's read-only mount path so
the original resume-source lineage stays verifiable inside a CPU container.
Every arm's intent/config/records, image/source/GPU pins, cache files, custody,
snapshot cleanup and checkpoint hashes are checked before tensor deserialization.
Files are read through no-follow, bounded owner-private descriptors; FIFOs fail
without blocking. Verified byte buffers are passed to `torch.load` with
`map_location='cpu', weights_only=True` and the safetensors CPU loader. No GPU is
initialized. Checksum checks cannot be bypassed by renaming a file after hashing.

The comparison requires fresh midpoint versus interrupted midpoint equality and
fresh final versus resumed final equality: weights, optimizer, CPU/CUDA RNG,
loss/gradient histories, complete decoded state, caches and new sigma/caption
suffixes. Tensor dtype, shape and bytes matter; signed zero is preserved. Equal
decoded checkpoint state is required; equal serialized `state.pt` bytes are not.
Each serialized file still needs its own correct hash. Native adapter bytes are
checked and their decoded tensors must equal final checkpoint weights.

The interrupted arm must have the actual failed-interruption receipts and only
the midpoint checkpoint, without a final result or adapter. The resumed arm must
identify that exact interrupted source path/manifest, with the stop flag disabled.
Comparison failure writes a failed immutable report, never a new training retry.

## CPU verification

```bash
.venv/bin/python -m pytest -q \
  infra/gpu/test_ltx_probe_context_guard.py \
  infra/gpu/test_ltx_probe_checkpoint_stop.py \
  infra/gpu/test_ltx_resume_compare.py \
  infra/gpu/test_ltx_probe_inputs.py \
  infra/gpu/test_ltx_campaign_probe.py
```

Metadata and ownership/interruption fault cases need no Torch. The separate
`test_ltx_resume_compare.py` also runs with standard-library `unittest` in the
approved CPU-only Torch/safetensors image, without requiring pytest there.
Its synthetic tensor cases test exact state, changed optimizer, signed zero,
dtype/shape/scalar types and differing pickle bytes. Synthetic receipts remain
test fixtures and are never native evidence or human assessments.
