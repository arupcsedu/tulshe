# Two-A100 deployment

The normal deployment uses **A100 0 and A100 4 only** on this DGX. GPU3 is the
small display adapter. The reviewed layout is [two-a100.json](../../infra/gpu/two-a100.json).
The software policy defaults to `two-a100`; the local runtime environment also
selects it explicitly. The old four-device setting is reserved for historical
verification and is not the normal deployment.

| Physical device | Available cold profiles |
| --- | --- |
| A100 0 | Text9B, research27B, FLUX images |
| A100 4 | Speech,60s music,120s music, SD video, upscaled720 video, effects, image-conditioned video, audio-conditioned video, Wan |

Only **one loaded runtime per device** is permitted. These models cannot all stay
resident on two80GB cards: the original text engine reserves about56GiB and the
research engine about70GiB separately; Wan and native audio also require large
free-memory windows. Switching a profile stops its owned peer on that same
physical card, confirms the compute contexts have drained, then loads the chosen
model. Model switches add cold-start latency. Text plus music, or images plus
video, can occupy the two separate cards concurrently.

The logical `gpu-text`, `gpu-research`, `gpu-image` and `gpu-media` quotas remain
separate. Atomic claims additionally serialize the physical device across those
logical pools. Previously accepted conditioned jobs keep their immutable
`resource_pool_id` while their deployment placement maps to A1004. A maintenance
marker, installed under the same advisory lock used for wallet admission, blocks
new GPU reservations and claims during a cold switch. Existing admitted work must
finish first. CPU exports, private CPU text and CPU research do not need a GPU.

## Configure or inspect this host

Run from the project root:

```sh
.venv/bin/python -m infra.gpu.two_a100 plan
.venv/bin/python -m infra.gpu.two_a100 apply
.venv/bin/python -m infra.gpu.two_a100 status
```

`plan` validates the exact previously verified canonical identities, immutable
images, internal networks and private mounts. `apply` creates **stopped**
replacements with explicit Docker DeviceRequests for0/4, per-device lock/fence
mounts and restart policies set to `no`. It preserves the exact old stopped
containers under dated backup names and makes no model or GPU start. Private
inspection snapshots and its journal stay in ignored0600 `.data/two-a100/`.
Configuration is idempotent. Current canonical container names retain their legacy
`gpu1`/`gpu2` suffixes for API/proxy compatibility; the inspected DeviceRequests
and controller status are the physical authority.

After the two selected cards are available, activate the profiles needed:

```sh
.venv/bin/python -m infra.gpu.two_a100 activate text
.venv/bin/python -m infra.gpu.two_a100 activate music
# Switch A1000 from text to image; A1004 remains on music:
.venv/bin/python -m infra.gpu.two_a100 activate image
# Switch A1004 from music to the upscaled720 engineering profile:
.venv/bin/python -m infra.gpu.two_a100 activate video720
```

The controller refuses foreign GPU allocations, insufficient headroom, active
jobs, unexpected cells, changed pins, unowned loopback listeners and fault fences.
It never evicts a foreign workload or automatically clears a device fault. It
checks authenticated readiness before updating the owned private proxy. A failed
start stops only its exact new owned runtime; uncertain CUDA drain preserves a
fault fence. Profile availability in the web app follows the actual active,
healthy runtime. A cold profile is not advertised as ready while stopped.

Legacy host launch/recovery commands validate the same allowlist before Docker
GPU allocation or container start. Old fixed GPU1/2 recipes are retained as
historical source but reject under the normal profile. Dedicated cache
registration must also prove its actual allowed text-device assignment.

## Current native verification and capacity

The later [native browser campaign](native-web-20261125.md) passes eight
text/JSON jobs on0 and four speech jobs on4, including actual publication,
recovery/cancellation, audio playback/download, billing and complete restoration.
It uses product `ecdb6e4` with the corrected displayed-default quote parameters.
The remaining ten model profiles still need current browser campaigns.

On November25, the user approved temporarily stopping `ragbench_engine` and
restoring its original container/configuration after verification. Actual native
execution now passes eight text/JSON checks on physical A1000 and two speech
generations on physical A1004. The [native report](native-two-a100-20261125.md)
records the pinned source/models, retained failures and exact cleanup/restoration
checks. The controller's Docker false/null fingerprint correction passes 64 tests;
the original applied seals remain unchanged.

The foreign service is now restored and healthy with its original four-card
placement. That is separate from Tulshe's two-card execution. All twelve Tulshe
canonical cells are stopped; cold profiles are not advertised as ready. Another
native campaign requires controlled capacity and its own profile evidence.
These component results do not qualify every image/music/video/research profile
or production quality/capacity. November20 four-device proofs remain dated
historical evidence. GitHub CI repair and hosted-check waits remain skipped.
