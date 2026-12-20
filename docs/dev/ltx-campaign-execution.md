# Portable native campaign setup

The campaign runtime has a separate CPU custody parent, CUDA child and signed
host receipt. The host adapter verifies the actual exported
`training/adapter_model.safetensors`, complete recipe, input hashes, device UUID,
finite training history and physical drain. Engineering execution and scientific
campaign admission have separate entry points.

## Restore the prerequisites

Use Linux amd64, a compatible NVIDIA driver and the existing two-A100 controller
with selected physical index **0 or 4**. Restore the normal application/database
configuration, the pinned offline native base image, approved local LTX-2.5
weights/source and the recorded FFmpeg binary using the
[GPU rebuild guide](GPU_REBUILD.md), [LTX setup](ltx25-local-setup.md) and
[model-lab setup](ltx-model-lab.md). The fixed image ID in
`infra.gpu.ltx_campaign_probe.BASE_IMAGE` must be available locally. The CPU image
builder uses `--pull=false` and disables network access.

Git supplies the implementation and recipes. Licensed weights/runtime archives,
private database state, signing keys and approved datasets are separate operator
inputs. The current dataset adapter accepts the registered Kubric Tiny format.
Use its authenticated import ID and manifest digest; a later dataset needs its
own import and scientific acceptance.

From a checkout on the new machine, prepare the host Python environment:

```bash
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.lock
```

Obtain the selected card's actual UUID with a read-only query such as
`nvidia-smi -i 0 --query-gpu=uuid --format=csv,noheader`. A UUID from another host
does not establish local placement.

## Build the source-pinned CPU image

Choose a fresh operator-private work directory and run from the checkout that
will execute the campaign:

```bash
mkdir -m 700 /absolute/private/campaign-setup-new
.venv/bin/python -B -m infra.gpu.ltx_campaign_probe build \
  --output /absolute/private/campaign-setup-new/cpu-build
```

The builder requests no GPU. Its JSON result names a private image record.
Preserve that record, its SHA256 from `sha256sum`, the CPU-import log and the
source commit. Supply the independently captured record hash below. The record
must match the current complete native source closure and frozen base image.
Source changes require a new build and a fresh profile.

## Create fresh keys and a profile

The portable creator accepts explicit local paths and resource ceilings:

```bash
.venv/bin/python -B -m infra.gpu.ltx_campaign_profile create \
  --output /absolute/private/campaign-setup-new/runtime \
  --deployment-root /absolute/application-checkout \
  --dataset-root /absolute/registered-kubric-store \
  --import-id TRUSTED_IMPORT_SHA256 \
  --expected-manifest-digest TRUSTED_MANIFEST_SHA256 \
  --weights /absolute/approved-ltx25-snapshot \
  --ffmpeg /absolute/approved-ffmpeg \
  --image-record /absolute/private/campaign-setup-new/cpu-build/image-RECIPE.json \
  --expected-image-record-sha256 TRUSTED_CPU_IMAGE_RECORD_SHA256 \
  --device 0 \
  --gpu-uuid GPU-ACTUAL-UUID
```

Replace each placeholder with a real protected record or canonical local path.
The output directory must not exist. The command creates `0700` directories,
`0600` profile/receipt files, a new `0600` PEM private key and a `0600` **raw
32-byte public key**. Its operations directory begins empty. Existing shared
parents retain their permissions. It opens no dataset records/media, starts no
container, and changes no deployment settings.

Default per-operation ceilings permit two updates, 600 executor seconds, 8GiB output and
64MiB input snapshots. Explicit `--max-steps`, `--max-wall-seconds`,
`--max-output-bytes` and `--max-snapshot-bytes` can narrow or raise these bounds
within the implementation limits: 2,000 updates, 7,200 seconds and 256GiB for
each byte ceiling. The seven-role coordinator's fixed ceiling is sixteen agent
calls per attempt. Creating a larger ceiling is metadata, with no native
execution or scientific qualification attached.

Verify immutable metadata without dispatch:

```bash
.venv/bin/python -B -m infra.gpu.ltx_campaign_profile verify \
  --profile /absolute/private/campaign-setup-new/runtime/profile.json
```

Keep the private key outside Git and release bundles. Only its raw public key
is mounted read-only in a campaign container. If creation fails after making a
namespace, retain its failure record and choose a new namespace after inspecting
the cause. The creator never overwrites partial profiles or keys.

## Execute the intended scope

For the web/API scientific coordinator, configure
`TULSHE_MODEL_LAB_CAMPAIGN_RUNTIME_FILE` to the new `profile.json` in the
operator's application configuration. Its separately managed consumer uses
`TULSHE_MODEL_LAB_CAMPAIGN_ENABLED=1`. The API continues to require actual
independent source/timing reviews, a qualified primary camera metric, a powered
cohort, frozen full comparison matrix and qualified signed activation. Creating
this profile does not supply those records.

The trusted coordinator calls:

```python
from services.model_lab.campaign_native import execute, verify_host_receipt

result = execute(server_run, server_attempt, renew_authority, progress=record_progress)
authenticated = verify_host_receipt(result, server_run, server_attempt)
```

The verifier reopens the exact original signed receipt, intent, configuration,
records, child/container proofs, adapter and custody files. It checks returned
private paths and every returned signed claim before canonical persistence.

For an explicitly local engineering test, prepare a frozen configuration with
`ml.ltx_lab.campaign.freeze_run` from the authenticated
`infra.gpu.ltx_probe_inputs.prepare` selection. This helper selects one view from
each of two training and two validation scene groups, hashes only the four
videos, and removes its temporary snapshot before admission. Preserve the
configuration, selected IDs and external manifest pin in a private plan. Then
the operator can invoke:

```python
from services.model_lab.campaign_native import execute_engineering

result = execute_engineering(
    "/absolute/private/campaign-setup-new/runtime/profile.json",
    frozen_config,
    approved_record_ids=four_authenticated_sample_ids,
    native_action_id="one_explicitly_planned_unique_action",
)
```

The configuration's record digest must match that exact four-record selection.
It has no caller-supplied rows or media paths. Scientific execution uses the
complete frozen train/validation set. An engineering receipt has
`qualification_only: true` and is rejected by scientific receipt registration.
It does not execute the seven model-agent roles or the full T0–T9 campaign.

Each actual operation repeats physical UUID, owned-context, memory, source,
input and controller checks. GPU0 requires every owned GPU0 profile cold and
does not evict research. GPU4 retains its original prior-profile restoration
path and cannot bypass an existing fault. The CUDA child inherits the selected
mutex until drain; revocation sends the original cancellation marker. Any
existing operation namespace is status-only. An uncertain start/drain retains
the input snapshot and fence for reconciliation, with no automatic resubmission.

The retained host receipt includes full hashes and finite updates, executor
wall time, peak VRAM and adapter/custody identities. Executor wall time does not
measure allocated GPU time. Scientific comparison, independent human quality
review and release approval require their own evidence.

## Verification

```bash
.venv/bin/python -B -m pytest -q -p no:cacheprovider \
  infra/gpu/test_ltx_campaign_profile.py \
  services/model_lab/test_campaign_native.py
```

These CPU controls cover profile portability, source/image/key pins, resource
limits, permissions, preserved partial namespaces and native failure/receipt
handling. A separate bounded native GPU0 test completed two rank-8 updates on
four authenticated Tiny records, with signed actual artifacts and confirmed
CUDA drain. That evidence qualifies this small engineering path only; the
camera v3 development candidate still failed primary-metric qualification.
