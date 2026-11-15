# Native audio and performer staging

The image-conditioned route's existing immutable runtime remains unchanged.
Native audio and Wan are separate releases. Native audio is loaded on GPU1 with
an explicit 180-credit local engineering staging profile; its first public
generation is pending. Wan has a prepared 225-credit manual engineering profile
but remains blocked until exact loaded health. Neither has human quality,
lip-sync, load or production qualification.

## Kandinsky native audio

The [exact native source](https://github.com/kandinskylab/kandinsky-6/tree/73b892b730885e02ab58fbf7fc5cb10b78e1e3da)
supports `audio=` with the audio-VAE encoder enabled. Its explicit
[`a100-80gb` preset](https://github.com/kandinskylab/kandinsky-6/blob/73b892b730885e02ab58fbf7fc5cb10b78e1e3da/kandinsky/configs/devices/a100-80gb.yaml)
selects Sage and module offload. Combining it with `lite-distill` reuses the
already verified 26.7 GB checkpoint; no second model download is needed. The
checkpoint contains the required audio encoder, decoder and vocoder.

The exact upstream consumer lock was installed in an isolated Python 3.13.9
environment under `.data/conditioned-analysis`, including torch 2.14.1+cu130,
torchvision 0.29.1+cu130, Diffusers 0.42.0 and Transformers 5.18.0. The API's shared
`.venv` was not changed. Sage 2.2.0 at `eb615cf6cf4d221338033340ee2de1c37fbdba4a`
was compiled for SM80 in a 4 CPU / 24 GiB, no-network container without GPU attachment.
The initial build failed because upstream Sage's C++17 defaults conflict with
Torch 2.14's C++20 requirement, and the compiler image needed the staged CUDA
wheel header paths. The corrected build uses the upstream-supported append
flags and explicit include paths; it changes no upstream source or attention
engine. A 4.15 MB set of checksummed Ubuntu Git prerequisites enables the exact
clean-source gate inside the final offline-built image.

The final runtime image is
`sha256:9251f41d02ac6ad92f10a449bab0ee4216d157da72bbd1e98ed436c70e52670a`.
Actual no-GPU package/kernel/config/service imports passed in 19.65 s; full
checkpoint rehash and clean pinned native-source checks passed in 19.62 s.
[cpu-readiness.json](evidence/conditioned-audio/cpu-readiness.json) records the
exact lock, compiled wheel, source and package hashes and retained failure
digests. These checks loaded no model and performed no inference.

The later authorized worker startup loaded the actual native model in 95.49 s.
GPU1 device usage rose from 16113 MiB to 16635 MiB at idle, leaving 64518 MiB free.
The container reports 44.16 GiB / 64 GiB and 17 PIDs. The 108 memory samples cover the
last 64 s of startup; they do not establish the complete startup or generation
peak. [loaded-worker.json](evidence/conditioned-audio/loaded-worker.json) records
the actual health, exact pins and zero inference calls. The approved manual
profile is 180 local engineering credits under `price_2026_11_v3`; Auto excludes
it. The old image target remains unchanged in the atomically merged private
configuration, with a durable backup of its original bytes.

`conditioned_audio.py` explicitly chooses A100, Sage, module offload, the audio
encoder, and no cache/compile/beautifier. Actual DiT forward hooks check the
caller's cancellation/accepted-source expiry without patching native source.
The private server reuses durable one-attempt receipts, scoped authorization,
status recovery, cancellation, purge tombstones and full sandbox output decode.
The accepted five-second master excerpt conditions the model. Upstream converts
it to 44100 Hz mono and permits at most one frame of zero padding for alignment;
AAC output is not claimed byte-identical. P2 retains the original master.

Reproduction uses the fixed source revisions above and the retained exact
`.data/conditioned-analysis/{python,native-venv,sage-source,native-wheels,git-debs}`
prerequisites. The upstream `uv.lock` SHA is
`aa14c58a1fd546b60f098505478ba3712871cb312fbf4424bbcfea80d8731ddb`.
The initial dependency command was:

```sh
UV_PYTHON_INSTALL_DIR=/raid/arup/tulshe/.data/conditioned-analysis/python \
UV_PROJECT_ENVIRONMENT=/raid/arup/tulshe/.data/conditioned-analysis/native-venv \
UV_CACHE_DIR=/raid/arup/tulshe/.data/conditioned-analysis/uv-cache \
.data/conditioned-analysis/build-tools/bin/uv sync \
  --directory .data/conditioned-analysis/kandinsky-source \
  --frozen --extra consumer --python 3.13.9
```

Then the bounded executable build lanes are:

```sh
.venv/bin/python infra/gpu/conditioned-native-build.py compile
.venv/bin/python infra/gpu/conditioned-native-build.py build
.venv/bin/python -m pytest -q services/workers/media/native/test_conditioned_audio.py
```

The guarded load command is **not part of the CPU proof**:

```sh
.venv/bin/python infra/gpu/conditioned-audio-runtime.py --gpu 1 --load-approved
```

After loaded health is verified, the operator merge is:

```sh
.venv/bin/python -m services.workers.media.native.conditioned_activation \
  --current .data/conditioned-runtime/runtime.json \
  --candidate .data/conditioned-audio/runtime.json
```

Run only in a coordinated reserved window
after cache retirement and FLUX proof. The launcher requires 52 GiB currently free,
has a 300 s startup bound and 2 GiB memory watchdog, and does no generation. These
guards do not prove peak-memory safety. The private endpoint is port 18109, with
separate service token/output storage and no-egress network. Configuration is
`.data/conditioned-audio/runtime.json`; the operator merge preserves the existing
image target in `.data/conditioned-runtime/runtime.json`.
GPU1 uses `resource_pool_id:gpu-image` and must share server
admission with FLUX before public activation. GPU4 uses `gpu-media`. New targets
require an explicit matching trusted config/health pool. The legacy image
runtime defaults to `gpu-media` without changing its adapter digest.
The merge helper also accepts explicit `--target wan22-performer`, preserving
both image and audio entries. It refuses an unapproved target or missing exact
healthy worker. Wan's private configuration has not been merged at this stage.
GPU1 also mounts the same `.data/gpu1-shared` directory as FLUX and holds
`/shared/gpu1.lock`, including while a cancelled native kernel drains. The
shared device helper synchronizes loaded CUDA before physical unlock and
persists a poison marker after drain failure. Broken-symlink markers also
fence the route; no participant clears that marker automatically. The final
helper SHA is `231aeff4e8be28807e4c6270d59984ec1586906d8c01cb3de6ad397e39916e60`,
bound into each native adapter digest. The old GPU4 image core is unchanged.
Before imports, each new cell caps OMP/MKL/OpenBLAS/NumExpr/Numba/Rayon at 4
threads, with explicit Torch intra-op 4 / inter-op 2 and 1024 PIDs under 8 CPU quota.
The actual CPU preflights assert both Torch getter values. This prevents the
host CPU count from silently determining cold-start thread pools.

## Wan2.2 S2V

The full ungated [public checkpoint](https://huggingface.co/Wan-AI/Wan2.2-S2V-14B/tree/dab4e9c55bbe4c8c4d03db1c2c98c7f0ac9c454b)
is staged at immutable revision `dab4e9c55bbe4c8c4d03db1c2c98c7f0ac9c454b`:
49 files, 49,148,820,007 bytes, checkpoint digest
`bf8c28cad9bf25401a3faf449ed0038476f402830beaee67b74c36d58373c260`.
The manifest covers all files, including redundant wav2vec formats and examples;
no selective snapshot is described as complete. Every LFS/gitblob and a separate
full readback passed. An initial connection reset is retained; the successful
20.73 s resume duration is not the full download time. The Apache 2 model card and
bundled wav2vec card are recorded as upstream license evidence.

```sh
.venv/bin/python infra/gpu/conditioned-stage.py
```

[staging.json](evidence/conditioned-wan/staging.json) records all exact file hashes.
No Wan model has been loaded or executed. The
[native source](https://github.com/Wan-Video/Wan2.2/tree/1ea34ff48f87168174e12956e200b1d908b1c5ff)
documents one 80 GB GPU with CPU offload, including 480p and 720p S2V. That is an
upstream support statement, not a measured co-resident fit on this host.

Its isolated runtime uses the exact Python 3.12.13 / Torch 2.10+cu130 base with
NumPy 1.26.4, Transformers 4.51.3, Diffusers 0.35.1 and FlashAttention 2.8.3. The
official CP312/CUDA13/Torch2.10/CXX11ABItrue wheel has SHA
`910d8db9def162de5b7c15474b933e7e2371e93733b980e9d3c07cd3bf2f568e`.
The explicit overlay lock excludes Torch/CUDA/Triton and installs with
`--no-deps`, preserving the exact base instead of resolving newer engines.
An initial isolated resolver upgrade was removed before the final image;
the shared environment was unchanged.

The final image is
`sha256:b5e45d9555fdc87799dcf724aa676df0502a83ae259a702a6e1f36d81ec42bd7`.
Actual no-GPU package/kernel/service imports passed in 2.82 s and the complete
49 GB checkpoint plus clean native-source gate passed in 35.29 s. Full native
source import intentionally waits for GPU authorization: upstream T5's class
default argument initializes `torch.cuda.current_device()` at import. This
is recorded separately from package readiness, with zero model loads/inference.

```sh
.venv/bin/python infra/gpu/conditioned-wan-build.py stage
.venv/bin/python infra/gpu/conditioned-wan-build.py build
.venv/bin/python infra/gpu/conditioned-audio-runtime.py --target wan22-performer --gpu 1 --load-approved
```

The last command is reserved GPU loading, not a CPU check or generation. It
requires 60 GiB currently free and 128 GiB CPU memory, keeps the private cell on
port 18110, and uses the same 300 s / 2 GiB startup guards and physical GPU1 fence.
It is held until FLUX's verification window is released.

[cpu-readiness.json](evidence/conditioned-wan/cpu-readiness.json) records the
exact source/helper/overlay/wheel pins and CPU results. The private native
binding preloads only its exact model; it passes the accepted reference and
audio directly to native `WanS2V.generate`, then assembles the output audio.
Bundled UMT5, VAE and wav2vec components are present; CosyVoice/TTS, cloud prompt
extension, pose inputs and remote downloads must remain disabled. An explicit
single clip, T5 CPU offload and `start_from_ref` avoid upstream's default
first-clip three-frame removal and keep the declared 80-frame profile. The
initial reference must be exactly 1024x704; no hidden crop or shape switch occurs.

A later bounded mechanics run may use only an original procedural avatar and
original synthetic audio, with purpose-specific scoped ownership/permission
records. It cannot establish human performer consent or lip-sync quality. The
runtime requires a measured free-memory guard and shared GPU1 admission with
FLUX; the cache cell's temporary memory inventory is not its final headroom.

## LTX

LTX 2.5 remains gated with a custom community license. No license acceptance or
weights access/download is performed. The existing guarded adapter source and
component requirements remain available without advertising an enabled route.

The combined conditioned source/service/native-audio/Wan/activation suite passes 50 CPU
tests, including scoped inputs, exact pins/geometry, no attention substitution,
cancellation, one-attempt ambiguity recovery, GPU1 drain/fence and thread bounds.
These tests perform no model inference. Native-audio GPU evidence is a weight
load, with no generated result yet. Wan's 225-credit engineering override is
prepared in price v3 but has no loaded GPU worker or generated result,
and neither profile claims human performer consent or quality.

## Wan still-image boundary correction

The first public Wan job failed during image preparation before model dispatch;
all225 credits were released. A temporal media probe incorrectly rejected the
normalized PNG because a still image has no container duration. The Wan-only
adapter now uses the isolated image scan recipe with normalized SHA/size and
exact1024x704 geometry. The common image core is unchanged.

The original mannequin and tone passed the exact checkpoint/source gate and
five-second excerpt check. The old temporal probe failed while the same PNG's
full image scan passed. The corrected method produces identical normalized
PNG bytes and passes the real CPU decoder regression. Both diagnostic runs
had CUDA hidden, no model loading and no generation. Before/after evidence is
retained in `evidence/conditioned-wan/png-preparation-*.json`; no failed request
is replayed. A separate replacement runtime/fresh public job is required.
