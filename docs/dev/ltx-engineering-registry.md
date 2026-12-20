# Native engineering evidence registry

The local operator bridge `services.api.model_lab_engineering.register_queue_from_file`
projects retained original engineering receipts. Its private external-hash-bound
index schema is `ltx-engineering-queue-registration-v1` with exact fields
`schema_version`, `device`, `completed`, and `resumes`. Each completed entry has
`intent_path`, `intent_sha256`, `receipt_path`, and `receipt_sha256`. Each resume
entry has `plan_path`, `plan_sha256`, `comparison_path`, `comparison_sha256`,
and `profile_id`. Paths are server-private regular files, never HTTP inputs.

Completed actions receive distinct physical-device/action slots even when a
fresh and resumed action shares the same configuration. Historical GPU4 slots
and their content remain unchanged. The full resume comparator is rerun from
hash-checked checkpoints with CPU Torch and `weights_only=True`; it must match
the retained exact-state comparison. Expected durable-checkpoint interruptions
are separate expected-failed records, never completed model runs. Qualification
is restricted to the exact config/seed/recipe/deterministic policy and cooperative
interruption. It does not establish crash recovery, global resume, T0–T9, model
quality, scientific admission, or release.

Run this local bridge with the reviewed CPU training image containing Torch and
safetensors, adding the pinned PostgreSQL/cryptography dependencies if absent.
Mount source and original evidence read-only, request no GPU devices, set
`NVIDIA_VISIBLE_DEVICES=void` and empty `CUDA_VISIBLE_DEVICES`, and supply only
the approved private DB connection profile. The normal API virtual environment
does not include Torch. Use the existing operator transaction and exact current
campaign/workspace/operator IDs. Do not print connection credentials or mount
provider credentials. The bridge has no model-start or container-control call.

`register_camera_diagnostic_from_file` recomputes the typed camera report and
keeps failed diagnostics visible. A diagnostic record never satisfies primary
metric qualification. Its local file is externally SHA-pinned before reading.

Workspace-authorized `GET /v1/model-lab/curriculum/campaigns/{id}/engineering`
returns `actions`, exact `resume_scopes`, `metric_diagnostics`, and per-device
counts. It includes native action IDs, config/recipe hashes, new optimizer
updates and expected-failure state, without filesystem paths, raw media, weights
or credentials. The completed GPU0 queue projects 23 completed resource actions
and 5 expected interruptions: 28 native actions and 66 new updates. Separate
new-backend smoke tests remain distinct evidence. The same projection is reused
by the full execution readiness endpoint.

Migration 056 is additive. It creates immutable scientific/engineering records
and dormant bounded campaign tables; it does not enable scientific training.
Full campaign dispatch requires separate authenticated human, evaluator, cohort,
source/runtime and budget gates plus explicit operator activation.

If an unrelated optional profile fails current cold configuration checks, create
a fresh preparation snapshot with explicit isolation of that failed profile:

```sh
TULSHE_MODEL_PREPARATION_OPERATOR=1 .venv/bin/python tools/model-preparation.py \
  --write-inventory /absolute/application/.data/model-preparation/inventory-new.json \
  --allow-unavailable-optional
```

The default writer still rejects any such failure. This explicit mode records
known optional configuration failures as unavailable; it preserves all required
base-profile checks and actual installed-container attestation. Failed optional
profiles stay inadmissible, including after their configuration recovers, until
another operator snapshot verifies them. The command uses Docker reads and SQL
reads, with no model start, peer eviction, route-control update or GPU4 recovery.
Retain the old inventory, then point the private operator environment at the new
file and restart its consumers. This can restore the verified GPU0 planning
profile while an unqualified GPU4 Story configuration remains unavailable.
