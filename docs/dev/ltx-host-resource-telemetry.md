# Training-host resource telemetry

The current host emits `host_receipt_version: 2` only after successful native
execution, physical drain, original-profile restoration and private input
snapshot cleanup. The signed host receipt binds `resource-telemetry.json` by its
SHA-256. The frozen ML runtime and training image do not change.

Two independent monotonic intervals are retained:

* `host_entry_through_post_cleanup_before_telemetry_persistence` starts at entry
  to the public host operation, before profile/base/input preparation. It ends
  after controller/admission contexts, Docker client and input cleanup finish.
  Final telemetry validation, signing and persistence are explicitly excluded.
* `controller_admission_reserved_device_seconds` starts inside both the real
  controller exclusion and selected-device admission maintenance context, before
  peer preparation. It ends inside those same contexts after confirmed native
  drain, original-profile restoration and result verification. It includes CPU,
  setup and idle time while the device is reserved. It is not kernel busy time,
  a utilization integral, NVIDIA hardware exclusive mode, or USD cost.

The host verifies ownership of the exact controller flock using its own PID in
`/proc/locks` and a competing nonblocking flock. The selected-device maintenance
marker must be private, unchanged, and have the same owner and inode at both
boundaries. A missing lock, another PID, replaced marker, invalid/reversed clock,
failed drain/restore, input-cleanup failure or expired pipeline cap cannot produce
a completed resource receipt. All ambiguous original namespaces remain
status-only; they are never restarted by telemetry recovery.

The native `elapsed_seconds` field remains the signed executor measurement.
Consumers must use the authenticated resource telemetry for whole-operation or
reservation measurements. They must not rename the executor field.

## Current profiles

Execution profiles must additionally contain:

* `telemetry_source_sha256`: SHA-256 of
  `services/model_lab/campaign_telemetry.py`;
* `max_pipeline_wall_seconds`: an explicit integer between the profile's
  `max_wall_seconds` and 18,000 seconds.

The profile's `host_source_sha256` must match the current
`services/model_lab/campaign_native.py`. Reuse the existing image, ML executor,
engine, component and FFmpeg pins. Prepare a new private profile and operation
directory; preserve all previous profile bytes, action directories and receipts.
Select a pipeline cap within the already authorized execution/stage budget.
Changing a cap is not an implicit budget increase.

The portable creator supplies the new helper pin automatically:

```sh
python -m infra.gpu.ltx_campaign_profile create \
  --output /absolute/private/new-runtime \
  --deployment-root /absolute/project \
  --dataset-root /absolute/private/kubric \
  --import-id <import-sha256> --expected-manifest-digest <manifest-sha256> \
  --weights /absolute/private/weights --ffmpeg /absolute/pinned/ffmpeg \
  --image-record /absolute/private/image.json \
  --expected-image-record-sha256 <image-record-sha256> \
  --device 0 --gpu-uuid <physical-gpu-uuid> \
  --max-wall-seconds 600 --max-pipeline-wall-seconds 600
```

If `--max-pipeline-wall-seconds` is omitted, it defaults to the explicit executor
wall cap. Preparation time therefore reduces the time available for execution;
the creator never adds extra time silently. An increased pipeline cap must be
chosen explicitly within the reviewed budget. Profile creation/verification
opens metadata and generates fresh local keys; it does not dispatch work.

New scientific matrix envelopes may supply `max_pipeline_wall_seconds` alongside
the existing executor `max_wall_seconds`. An older matrix document defaults to
the executor cap. The dispatcher profile's pipeline cap must match that frozen
value. Exact calibration coverage includes the same cap; a changed profile or
larger cap cannot reuse narrower evidence. The accepted envelope is retained
in the immutable run configuration and signed native intent. This adds no field
to the frozen ML training configuration or image.

The private-engineering API verifies the original signed host, child, native,
adapter, input and custody proofs before exposing resource fields. A new
reservation measurement is accepted as `training_gpu_seconds` only when the
independently reviewed campaign budget explicitly supplies:

```json
{
  "resource_time_scopes": {
    "pipeline_wall_seconds": "host_entry_through_post_cleanup_before_telemetry_persistence",
    "training_gpu_seconds": "controller_admission_reserved_device_seconds"
  }
}
```

These scope names are also part of the statistical-design scope digest and the
human review document. Exact training configuration, records, recipe, runtime,
physical device, UUID and execution envelopes remain required. A two-update
engineering measurement does not qualify a longer or different configuration.
Kernel time and actual operating cost require their separate genuine producers.

## Historical verification

`campaign_native_v1.py` is the byte-exact historical host with SHA-256
`bddb2d870632396213d36df522c6dc64ddfe90e9553370a4a9274d6b64e546e4`.
Read-only version selection permits only that fixed archived hash or the
current host hash; an operator-supplied module name or Python path is rejected.
Current execution does not select the archive.

An operator's read-only verification may supply its original private profile
path explicitly. After a deployment-profile rollover, the optional private
`TULSHE_MODEL_LAB_CAMPAIGN_VERIFY_PROFILES_FILE` registry retains original profiles:

```json
{
  "schema_version": "ltx-campaign-verification-profiles-v1",
  "profiles": [
    {"path": "/absolute/private/original-profile.json", "sha256": "<original-profile-byte-sha256>"}
  ]
}
```

The registry and profiles must be operator-owned private regular files. At most
16 hash-pinned historical profiles are accepted. The original receipt path must
match exactly one operation namespace. Unsupported source hashes, changed
profile bytes or ambiguous namespaces fail closed. Verification never changes
the active execution environment or imports a caller-selected module.
The portable creator's `verify --profile ...` command also selects the fixed
legacy verifier and reports `historical_verification_only: true`; that does not
make an old profile executable by the current host.

The original `ac55…` engineering receipt still records **22.529646611772478
executor wall seconds**. Its whole-host pipeline and GPU reservation time stay
unknown. Archival verification never creates those missing measurements.

## Verification scope

CPU tests use synthetic signed native files and real temporary Linux file
locks. They check clock/lease/measurement tampering, failure cleanup, explicit
budget scopes and the actual retained historical `ac55…` proof when present.
They do not qualify native execution or model quality. A fresh bounded GPU0 run
with the new pinned profile is still required; a foreign allocation blocks that
run without stopping or signalling its processes.

## Historical source-glob growth

The exact v1 and v2 host archives remain unchanged. Their old source closure
predates the later CPU camera module, which today's ML image glob includes.
`campaign_history.Verifier` supports read-only verification of only the known
33-file historical map (`11ba6da7…`), ML executor (`9c0e51d5…`), engine
(`20a3ce85…`), image (`3c5c7d9b…`) and image recipe (`e47a5be3…`). It checks
every old source file still exists with its exact hash. Newly added files do
not expand the old closure; changed or missing old files fail closed. The
historical helper and both archives have fixed source hashes and module origins.

The façade exposes only verification helpers and public-key material. It has
no native execution, snapshot, Docker or signing interface. It does not open
or require the archived signing private key; the original profile still binds
that unused path. Current execution continues to require today's complete
closure and a new current profile. This compatibility path cannot turn an old
profile into current native admission or upgrade v1's missing telemetry.
