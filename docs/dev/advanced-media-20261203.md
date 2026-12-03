# Advanced media implementation and verification — 2026-12-03

Five native main-web cases and the final custody audit passed. All 15 services are healthy; the normal 9B text service is active on A100 0 and the verified native 720p CPU parent is active on A100 4. The original 193-requirement brief remains incomplete. This report qualifies the stated engineering cases only.

FLUX image generation, FLUX reference editing and Z-Image generation completed
through the main web client on physical A100 0. Native 720p video and native
1088p video cropped to 1080p both completed through the main web client on
physical A100 4. Each successful case used one
admission request, reached completed/settled state, displayed a browser preview
and downloaded bytes matching the published asset checksum. These were native
outputs with synthetic:false. All profiles retain qualified:false; these runs
establish the tested functionality, not a general image-quality or production
reliability rating.

| Feature | Completed evidence | Current limit |
| --- | --- | --- |
| FLUX.2 Klein generation | Main-client 256×256 PNG, four inference steps | One tested generation case |
| FLUX.2 Klein reference editing | Main-client 256×256 PNG conditioned on one existing project image, four steps | One reference; no masks or multiple references |
| Z-Image Turbo | Main-client 512×512 PNG, nine steps | Text-to-image; no reference-edit claim |
| Native 720p engineering profile | Main-client native output, complete audiovisual decode, finished browser playback and matching download | 1280×720 directly; 121 frames at 24 fps; about 5.042 seconds; one verified engineering run |
| Native 1088p cropped to 1080p engineering profile | Main-client native output, complete audiovisual decode, finished browser playback and matching download | Generate 1920×1088, remove four top and four bottom rows, output 1920×1080; one verified engineering run |
| LTX audio-conditioned video | Guarded source integration and pinned CLI audit | Weight access returned HTTP 401; not enabled or native verified |

The successful FLUX base case comes from its individual completed receipt. An
earlier combined browser report also contained a failed edit-preparation case;
that combined report is not presented as an overall pass. The separately
completed reference-edit browser run supplies the edit evidence.

Reference editing is an explicit model choice. Its accepted request freezes one
authorized project/workspace image, its original hash, MIME type, size,
dimensions and expiry, plus the model, checkpoint, runtime image and adapter
pins. Native FLUX receives the decoded RGB reference. Source dimensions must be
multiples of 32 between 32 and 1024 pixels per side, at most 1,048,576 pixels and
20 MiB, in PNG or JPEG format. No spatial crop or resize is applied to the
reference. The completed browser edit retained the original source checksum,
recorded one bound reference and excluded the input from training. Its output
expiry did not exceed source expiry.

The application rechecks accepted sources before dispatch, publication,
settlement and release of retained output. Invalid, expired, withdrawn or
unsafe sources cannot release the derived result. Results held for a safety
decision recover from the original retained artifact; they do not generate a
replacement. If publication eligibility changes during recovery, the output is
withdrawn and the hold is released once. Transient worker inputs/results have
cleanup paths for completion, cancellation, failure, restart and withdrawal;
retrying cleanup does not repeat inference. Existing text-only image request
hashes and legacy purge proofs remain compatible.

A separate actual browser source-lifecycle test deleted the original image
once. Both the source and edited child then returned HTTP 404 for metadata, new
download links and links issued before deletion. The test made exactly one
source DELETE and created no new quote or generation job. This verifies source
withdrawal through the normal UI/API and previously issued download access.

HD video uses an isolated CUDA child on physical A100 4, a shared device lock
and fault fence, bounded allocation/free-memory checks, CPU offload, tiled VAE
decode, fixed generation controls and complete audiovisual decode admission.
Its metadata binds raw/final geometry, frame hashes and transformer evaluations.
There is no super-resolution model or spatial interpolation in these new HD
profiles. The 1088-to-1080 option is explicitly a crop; it is not exact native
1920×1080 generation. Neither profile supplies a six-second result. The existing
upscaled 720p option remains separately labelled.

The first HD720 browser attempt failed before transformer evaluation because
the progress initialization passed a duplicated keyword. No valid
video was published, no credits were charged and the complete 225-credit hold
was released. The progress fix is incorporated in the rebuilt native HD
runtime. The second actual HD720 attempt completed and settled its 225-credit
quote. Its child receipt records ten base-transformer evaluations, zero SR
forwards and one generation chain. Both the raw float32 frames and final uint8
encoder frames have shape [121,720,1280,3]; native_720_generation is true,
spatial_resampling is false and final_resize is none. The physical-GPU process
receipt binds the CUDA child to A100 4. The child synchronized CUDA before exit.

The completed video passed the broker's full audiovisual decode: H264 with AAC,
44.1 kHz stereo audio, 121 frames at 24 fps, video duration 5.042 seconds and
20 ms AV drift. Browser playback reached its ended event and the downloaded
checksum matched the published asset and native child receipt. The private
runtime receipt confirms the result payload was purged after publication.

This run recorded 349.543863 seconds of generation wall time, peak Torch
allocation of 17,250,410,496 bytes (about 16.07 GiB) and peak Torch reservation of
17,265,852,416 bytes (about 16.08 GiB). These are measurements of one engineering
run, not a production latency or memory guarantee. Visual quality remains
qualified:false.

The separate 1088-crop test also completed and settled its 500-credit quote.
Its raw native float32 frame tensor was [121,1088,1920,3]; the final uint8 tensor
was [121,1080,1920,3] after removing exactly four rows at the top and bottom.
It recorded ten base-transformer evaluations, zero SR forwards, one generation
chain and no spatial resampling. native_1080_generation remains false: exact
1920×1080 was not generated directly.

The crop output passed full broker audiovisual decode, finished browser playback
and matched the download/native-child checksum. Its 44.1 kHz stereo H264/AAC
output contained 121 frames at 24 fps, a 5.042-second video track and 20 ms AV
drift. The child synchronized CUDA before exit and its private payload was
purged. Physical-GPU namespace receipts bind both video children to A100 4.

The 1088-crop run recorded 1295.474797 seconds of generation wall time,
20,675,939,328 bytes of peak Torch allocation and 24,033,361,920 bytes of peak
Torch reservation. These remain single-run engineering measurements; they do
not establish a production latency, capacity or visual-quality guarantee.

Current HD runtime image:
sha256:a74c33d2f22e35c5b63d07ba7fd98686deed99cf3ab46c208ce8737a827dc2fb.
Current HD adapter:
680b5a52f761d083b4c6121b0594775f9c8824af86babbfb486daf763d5b1e35.
These pins match the two completed native video receipts. Each profile has its
own output, decode, browser, settlement, CUDA-exit and cleanup proof. Both retain
qualified:false.

LTX remains blocked by actual weight access and the applicable custom license.
Its source adapter selects the real audio-to-video pipeline with six explicit
components, rather than treating audio composition as model conditioning.
Before activation it needs authorized access, a complete immutable component
manifest, an exact runtime/checkpoint pin, component checks before readiness, a
separate port from music120 and an explicit physical-4 resource pool. Native
fit, audio/video alignment, quality and main-client publication still need
verification. No license acceptance or weight-access bypass was performed.

Latest validation batches passed:

- 264 combined focused CPU checks.
- 219 checks in the final isolated owned PostgreSQL/API environment.
- 637 web checks.

Related targeted runs included 163 installer/controller/launch checks, including
14 new installer checks, 85 HD checks and 64 Temporal execution-policy checks.
The 85-check HD run supersedes an earlier 84-check run. These batches overlap;
do not add them into a unique test total. Fixture tests do not replace the
five completed native browser cases.

The actual main-web native tests used the ordinary durable local dispatcher,
real worker leases, the application ledger and native cells. The orchestrator
flag remained unset; the HD dispatch observation had no Temporal workflow ID or
Temporal dispatch timestamp. Running Temporal worker processes did not make
these tests Temporal workflows. No main-app native Temporal qualification is
claimed, and existing orchestrator flags were preserved.

Separately, 64 pure tests verify the future orchestrated native budgets of
900 seconds for 720p and 1800 seconds for 1088-crop, with one inference attempt.
Activity start-to-close limits include a 60-second completion allowance (960 and
1860 seconds). These tests validate policy/workflow options and perform no
native model execution.

GPU placement is restricted to physical A100s 0 and 4. Cold profiles share one
active owner per device; installation does not start a model automatically.
Staging receipts record preservation of the original 75 container configuration
fingerprints and 12 base-cell seals; the final root audit confirms their preservation.
The final ledger audit reconciles five completed native jobs and one pre-denoising failure: 785 engineering credits charged, 225 released and zero held. All private inference payload purges completed. The private-model DENY signature verifies and the policy remains DENY and the existing Git stash is preserved. There are 81 containers, including two retained archived HD cells. All four new
optional profiles are installed. The normal 9B text profile is restored on
physical 0 and the verified 720p CPU parent is restored and healthy on physical
4. The 1088-crop and image profiles are cold. Physical 4 has no CUDA context
between video jobs.

The public advanced-media installer provides a read-only plan and an explicit
stage operation. Stage builds offline and creates missing stopped cells only;
it never starts, upgrades, stops or removes a runtime, downloads checkpoints or
changes feature flags. Existing cells are attested and skipped. The actual plan
found all four profiles installed, and the actual stage call was a no-op with
zero starts or generation calls.

Run these public repository commands as the existing non-root runtime owner
from the repository root to inspect/install missing cold profiles and select
a resident profile:

```sh
.venv/bin/python -m infra.gpu.advanced_media plan
.venv/bin/python -m infra.gpu.advanced_media stage
.venv/bin/python -m infra.gpu.two_a100 status
.venv/bin/python -m infra.gpu.two_a100 activate image-reference
.venv/bin/python -m infra.gpu.two_a100 activate zimage
.venv/bin/python -m infra.gpu.two_a100 activate video-native720
.venv/bin/python -m infra.gpu.two_a100 activate video-native1080
.venv/bin/python -m infra.gpu.two_a100 activate text
```

Run one activation command for the intended session. The controller validates
ownership and admission, drains the current owned peer on that device and
preserves the other device. Availability follows the exact enabled runtime and
health. The verified engineering profiles remain explicitly selected and
qualified:false; selecting a browser mode does not automatically load a cold
model.

In the normal web client, select Images from the mode dropdown, select an
available image model, enter the prompt and choose Create. For reference
editing, select the FLUX reference-edit model and one authorized image from the
current project before generating. Completed outputs support preview and
download. For an available HD profile, select Videos and its explicit engineering
model; its geometry, frame count, steps and seed are fixed. No separate review
button is part of this flow.

For a new installation, the installer requires the existing sealed two-A100 base deployment, its private credentials/decode broker, exact local base images and verified public checkpoint snapshots. It performs no checkpoint download. `--cache-root` selects an existing checkpoint cache. Stage leaves generation disabled: enable the intended private HD runtime JSON and its matching `TULSHE_VIDEO_HD_720_ENABLED` or `TULSHE_VIDEO_HD_1080_ENABLED` catalog flag before controlled native verification. Apply environment changes while no jobs are active. The verified deployment already has these settings. Images use `TULSHE_IMAGE_ENABLED`, the existing private image token and the per-model origins described by the registry.

The current browser exposes the verified 720p model as available. Image/reference and Z-Image sessions require their corresponding cold profile on GPU 0; activate `text` afterward to restore the normal text service. A 1088-crop session uses `video-native1080` on GPU 4; activate `video-native720` afterward for the verified 720p default. Current health and entitlements still control availability.

Primary model references: [FLUX.2 Klein](https://huggingface.co/black-forest-labs/FLUX.2-klein-4B), [Z-Image Turbo](https://huggingface.co/Tongyi-MAI/Z-Image-Turbo), [Kandinsky6 Lite](https://huggingface.co/kandinskylab/Kandinsky-6.0-Lite-distill-5s-Diffusers), [LTX2.5 access/license](https://huggingface.co/Lightricks/LTX-2.5). Measured geometry, timing, memory and browser outcomes above come from this application's actual runs.
