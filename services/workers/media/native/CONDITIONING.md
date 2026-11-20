# Conditioned video source adapters

## Current evidence and availability as of November20

The initial checkpoint below predates later native audio and Wan integration.
Actual public-web image conditioning, native Kandinsky audio conditioning and
Wan performer generation all have accepted November15 output evidence. The Wan
proof retains40 steps/80 native forwards,80frames/16fps,1024×704 and both tracks
5s with0ms packaging drift, plus one225-credit settlement and acknowledged purge.
See [the canonical output](evidence/conditioned-wan/fixed-mux-canonical-output.json)
and [the refreshed native audio proof](../../../../artifacts/verification/web-backend/native-audio-budget-real.json).
The original failed admissions remain separate and refunded. Human lip-sync,
quality and fast-video performance are unqualified; the successful Wan run took
approximately45 minutes.

All three conditioned model containers are among the ten GPU cells deliberately
stopped on November16. Their preserved historical output passes do not imply
current route readiness. Resume the exact approved cells and check authenticated
health/pins before new use. LTX remains separately unavailable pending its gated
license, exact approved components/runtime and actual output qualification. None
of these engineering profiles is enabled for Auto or qualified for production.
The [current requirement matrix](../../../../artifacts/verification/requirements/current-requirements.md)
keeps these dimensions separate.

## Historical initial source and image checkpoint

`conditioned.py` implements four distinct native call boundaries. The separately configured Kandinsky image route is now available in GPU staging after the public-web single-sample proof below. Audio-driven and performer targets remain blocked; none is added to Auto. The default profile refuses inference before importing a model. CPU tests use synthetic assets, injected model boundaries and actual FFmpeg encode/decode; they are not model or human quality qualification.

| Target | Exact source binding | Present blocker |
| --- | --- | --- |
| `ltx25-audio` | `Lightricks/LTX-2.5@49b093a39c19169a8a81721dcc541e07e945232f`; native `ltx_pipelines.a2vid_two_stage` at Git `f0f2f8607189c78a72420b2b63cb1975b5eca179` | Gated weights/custom license acceptance, exact selected transformer/text encoder/AV VAEs/upsampler/distilled LoRA file manifest, separate runtime image and bounded GPU qualification |
| `wan22-performer` | `Wan-AI/Wan2.2-S2V-14B@dab4e9c55bbe4c8c4d03db1c2c98c7f0ac9c454b`; native `generate.py --task s2v-14B` at Git `1ea34ff48f87168174e12956e200b1d908b1c5ff` | Exact 49.15GB snapshot not staged; separate native runtime, performer/reference consent and bounded GPU/AV qualification |
| `kandinsky6-image` | The existing pinned Lite-distilled Diffusers checkpoint and actual `image=` conditioning API | One real public-web image-conditioned clip completed through the private runtime, strict decoder and artifact service; GPU-staging available with qualified:false. Human quality/load and720p/1080p remain unqualified |
| `kandinsky6-master-audio` | Same Lite-distilled checkpoint with native Kandinsky Git `73b892b730885e02ab58fbf7fc5cb10b78e1e3da`; native `audio=` input, audio-VAE encoder enabled | Separate native Python3.13+/kernel runtime and audio-conditioning GPU/AV qualification; the current Diffusers text profile cannot stand in for it |

LTX's [official pinned audio pipeline](https://github.com/Lightricks/LTX-2/blob/f0f2f8607189c78a72420b2b63cb1975b5eca179/packages/ltx-pipelines/src/ltx_pipelines/a2vid_two_stage.py) freezes conditioning audio during video generation and exposes explicit audio paths and offsets. The wrapper supplies an already bounded five-second excerpt and exact frame/geometry caps, without a prompt enhancer or alternate model. All six required components must belong to a verified immutable snapshot manifest. The [exact model card](https://huggingface.co/Lightricks/LTX-2.5/tree/49b093a39c19169a8a81721dcc541e07e945232f) remains gated and carries a custom community license; no acceptance or weights access is claimed.

Wan's [pinned native entry point](https://github.com/Wan-Video/Wan2.2/blob/1ea34ff48f87168174e12956e200b1d908b1c5ff/generate.py) passes reference image and source audio to `WanS2V.generate`. The wrapper never enables CosyVoice/TTS, pose inputs, cloud prompt extension or model substitution. This target requires an exact boolean consent record bound to the reference asset, subject, performer-animation purpose and consent evidence before loading. It does not infer consent from owning an image.

Kandinsky's [pinned native generation modes](https://github.com/kandinskylab/kandinsky-6/blob/73b892b730885e02ab58fbf7fc5cb10b78e1e3da/docs/generation_modes.md) document image and audio conditioning as separate modes. They cannot be combined in this native profile. Source audio must be passed to the model's audio input; an unconditioned generation followed by muxing is not substituted. The native factory binds all component paths to the already verified local checkpoint, enables the audio VAE encoder, and disables prompt beautification and cache. No mutable Hub branch lookup is needed.

`NativeConditionedAdapter.generate(prompt, output_path, *, workspace_id, job_id, master=None, reference=None, master_offset_ms=0, duration_ms=5000, seed=42, performer_consent=None, cancelled=...)` returns a quarantined MP4 manifest. Master/reference assets are typed `LocalAsset` values with workspace, immutable SHA, local canonical path and MIME. The adapter rejects cross-workspace assets, symlinks, mismatched SHA/MIME/pixels, truncated PCM, out-of-bounds excerpts, incompatible references and undeclared duration. Excerpts are private temporary files and disappear after completion or failure. The original master is rehashed after inference and stays unchanged; the manifest returns its ID, offset and SHA so P2 can use the original master in final composition. This states preservation of the source asset, not bit-identical AAC compression of a shot's audio track.

Enabling a private cell requires explicit license/access approval, an asserted exact runtime image, offline Hub flags, clean exact upstream source, a verified complete weight manifest and approved exact GPU profile. The wrapper performs one inference attempt, kills its subprocess group on cancellation/deadline, has no retries, and removes output after cancellation or validation failure. Image normalization and output FFprobe/frame/geometry/codec/AV-sync/full-decode checks run through the pinned no-egress decoder container with no host fallback. The model receives only that sanitized canonical image. These checks precede the quarantined result. The image route now has shared server/API/worker integration and the actual web proof below; LTX, Wan and native-audio candidates retain their explicit availability gates.

```sh
.venv/bin/python -m unittest services.workers.media.native.test_conditioned -q
```

Initial source-boundary evidence:13 CPU tests, with13 additional private-service/client tests below (26 total). There have been zero LTX/Wan/native-audio GPU generations and no gated downloads. The separate actual image-conditioned web job is recorded below.


## Public app and private worker boundary

`conditioned_registry.capabilities(plan, retention_days)` advertises exact targets,
required reference/master roles, performer permission scope, parameter bounds,
source limits, pins and availability. Only `video-kandinsky6-image` has a priced
active profile:180 provisional local engineering credits. Other candidates are
blocked/unpriced; zero is never a purchasable quote. Auto retains its existing
route. Images are PNG/JPEG32..2048pixels/side (20MiB); masters are PCM16 WAV at
24/44.1/48kHz, mono/stereo, up to120s/20MiB, with an exact five-second excerpt.

Public quote input uses `reference_asset_id`, optional `master_asset_id` and
integer `master_offset_ms`, with `asset_ids:[]`. Performer routes additionally
require literal accepted=true, performer-animation purpose/version, subject,
exact reference ID, evidence ID and acceptance date. The API owns authorization,
ready/safety state, same-project scope, frozen reference SHA/MIME/size/expiry and
quote/dispatch/publication rechecks. Output expiry cannot outlive its sources.
Source deletion revokes descendant output. These are native-worker boundaries;
clients never receive the private origin or service token.

`conditioned_client.generate_conditioned(...)` takes root-resolved `LocalAsset`
values plus accepted `conditioning_refs` and component pins. It sends one
submission only, then status recovery after an ambiguous acknowledgement. The
private authenticated `/v1/conditioned/*` service stores durable hash/identity/
state receipts before inference; restarts never replay recorded attempts.
Cancellation propagates through the shared GPU lock and native denoising callback.
Purge creates a tombstone even before submit and cannot be undone by a late result.
Private source files are removed; completed output/metadata are removed after
canonical publication, leaving the immutable receipt. No browser token enters
this service.

The image-conditioned model receives `image=` and generates its own audio. An
optional master is only validated editorial lineage for P2, not native audio
conditioning. `master_source_unchanged:true` and `master_audio_preserved:false`
are deliberately distinct. The original asset stays byte-identical for P2's
accepted composition/export; muxing is never called model conditioning.

## Reproduction and exact evidence

```sh
.venv/bin/python -m pytest -q services/workers/media/native/test_conditioned_service.py services/workers/media/native/test_conditioned.py
.venv/bin/python infra/gpu/conditioned-runtime.py build
.venv/bin/python infra/gpu/conditioned-runtime.py start
```

The launcher requires the exact already-installed5836d58c dependency image and
builds a source layer with no network/dependency install. Its new private cell
shares the GPU4 mutex, has an internal no-egress network, read-only code/weights,
bounded CPU/RAM/processes and only a decoder UDS/token mount (no Docker socket).
A fixed loopback proxy makes the internal cell reachable to trusted API workers.
Enable `TULSHE_CONDITIONED_RUNTIME_FILE=.data/conditioned-runtime/runtime.json`
only for the intended API/worker environment. No canonical cell is replaced.
The optional `smoke` command is an actual one-output GPU call requiring a reserved
window; it was **not** used for the accepted web proof, to avoid duplicate runs.

`evidence/conditioned-image/web-job-smoke.json` records public job
`job_d889a65b17f7465ba6aa8a7cb98586db`: one submit, one completed/settled180-credit
job,129.714s model/worker completion,864×480/121frames,5.042s container and20ms
structural AV-duration drift. It used the original CC0 procedural PNG under
`fixtures/` and an original synthetic8s PCM master for editor-only lineage.
Private input/output purge passed. Independent Chromium/Firefox/WebKit playback,
checksum download and source-deletion revocation are recorded separately in
`artifacts/verification/web-backend/conditioned-real.json`. This is desktop web
mechanics, not Apple/Android, human fidelity, lip-sync, throughput or SLO evidence.

The exact source-layer image is
`sha256:b840363e26e4fe5c68e567b8548600b87e13679fb00da532868251200d4cfa5d`,
Diffusers0.43.0/Transformers5.23.0/Torch2.10.0+cu130, with accepted adapter digest
`366a2a94a91029b309793e1fc5432e6b9984c7ef82887a606fdacbd620a0d08c`.
Observed device peak was79,383MiB including idle canonical cells; the conditioned
process peaked43,900MiB and returned to1,132MiB idle. The narrow~1.7GiB remaining
usable headroom is not a general co-residency or larger-profile guarantee.
The existing offload-v2 plain-video profile has a distinct prior23,796MiB Torch
peak; all shared-GPU work remains serialized. Runtime/preset changes require a
separate measured window and admission/headroom assessment.
