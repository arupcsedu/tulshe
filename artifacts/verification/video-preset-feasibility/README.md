# Native and upscaled video preset feasibility

This is a read-only audit of the pinned base checkpoint, installed immutable
image, public SR metadata and current residency. It made no model calls, imported
no CUDA runtime, fetched no tensor bodies, and changed no accepted app/runtime
source or controls. The [summary](summary.json) records the decision and limits;
the [CPU check](shape-checks.json) passes 11 captured validator cases without
allocating tensors or loading weights.

The installed base pipeline mechanically accepts native 1280×720, 121 frames,
24fps and ten steps: its spatial divisor is 16, and it allocates a 31×90×160
latent grid directly. This does not establish a supported checkpoint preset,
resource fit, quality or speed. Upstream defines 720p HD as base generation
followed by SR and final downsampling; its documented base SD outputs are
864×480, 480×864 or 512×512. A native 720p route must not be enabled by widening
the existing SD validators. [Upstream inference definition](https://arxiv.org/html/2610.05608v1).

The documented HD chain is 768×432 base generation, 121 frames and ten distilled
steps; SR at ×2 with six tiles and two evaluations per tile; then CPU downsampling
from 1536×864 to 1280×720 without cropping. Preserve the generated source audio:
the SR pipeline itself produces only video. This would be an honestly labelled
AI-upscaled 720p engineering route, not native 720p generation.

The public MIT, ungated SR bundle is
`kandinskylab/Kandinsky-6.0-VSR-distilled2steps-5s-Diffusers` at
`3d6672923a4dfcd387961864654e123dd53b8ee4`. Its three safetensors total
17,451,303,820 bytes (16.25GiB). Anonymous config reads and weight HEAD requests
confirmed access, sizes and matching LFS SHA256 values; this audit found no
credential, purchase or external approval requirement. No approved SR snapshot
is cached. [Pinned public model](https://huggingface.co/kandinskylab/Kandinsky-6.0-VSR-distilled2steps-5s-Diffusers/tree/3d6672923a4dfcd387961864654e123dd53b8ee4),
[exact access metadata](sr-access-and-host.json).

The current image already has Diffusers 0.43.0, Torch 2.10, Triton 3.6,
Accelerate 1.13 and the SR components. Compiled Flex/NABLA is required; the exact
installed implementation warns that its dense eager fallback does not fit at
video resolutions. The installed SR K-VAE segments time but exposes no spatial
tiling API, so another implementation's low-memory preset cannot be assumed.
Actual weight loading, A100 compilation and peak memory remain unverified.
[Versioned API documentation](https://huggingface.co/docs/diffusers/v0.43.0/en/api/pipelines/kandinsky6).

At the idle observation, all 11 native cells were running, six on GPU4. Device
totals were 44,933MiB used and 36,220MiB free, with no active admissions. Native
720p has 111,600 visual tokens versus 50,220 for SD, or 2.22× as many; dense
attention arithmetic can grow quadratically. Fixed weights, offload phases,
backend choice and decoder tiling make whole-process peak scaling unreliable.
The old SD process peak was 24,951,799,808 bytes in a different image, and is
not a memory proof for either new route. A separate capped trial can preserve
resident cells, but success under that cap cannot be promised before execution.
[Residency receipt](residency.json), [bounded proposal](proposed-upscaled720-plan.json).

Exact native 1920×1080 fails the installed spatial divisor check; 1920×1088
followed by a crop/resize is a different operation. Upstream Full HD likewise
uses SR and final resizing. Six seconds is a separate unqualified extension
of this five-second distilled checkpoint: accepting 145 frames structurally
does not verify that longer task. An upscaled 1080p five-second route would
therefore not complete an advertised 1080p six-second preset.

The installed source snapshot and every selected pinned base/config hash are
retained in [installed-source.json](installed-source.json),
[base-pins.json](base-pins.json) and [SR pinned configs](sr-pinned-configs.json).
The proposed engineering implementation and qualification attempt can be
bounded within the remaining three hours; a successful output depends on
staging, exact component compatibility and the first compiled GPU attempt.
