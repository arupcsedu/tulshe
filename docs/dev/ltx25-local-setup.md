CURRENT — December 12, 2026: the [current video profiles](video-scene-coverage-20261212.md) use one Create, optional sources and 1–30 seconds. Follow [current setup](video-prompt-duration-setup.md) for prompt-first LTX2.5/Wan2.2; the audio-required profile documented below retains its historical scope. Quality remains `qualified:false`.

# Rebuild the local LTX2.5 audio-conditioned profile

This runbook stages the exact LTX release supported by Tulshe's guarded
`video-ltx25-audio` integration. It separates account/license access, immutable
model files, a CPU-checked runtime image, stopped-cell installation, application
activation and actual native/browser verification. Image import or healthy
metadata alone does not establish a completed native generation or quality
acceptance.

The current deployment policy uses only physical **A100 80GB devices 0 and 4**.
LTX runs on **physical4**, exposed as logical CUDA0 inside its container. GPU0
remains available for its independently admitted workload. A different host's
device numbering needs a coherently reviewed controller/accounting mapping.
See [GPU rebuild prerequisites](GPU_REBUILD.md) for restoring existing exact
base images and the distinction between image config IDs and registry digests.

## Fixed release

| Setting | Value |
| --- | --- |
| Public capability / cold profile | `video-ltx25-audio` / `ltx25-audio-v1` |
| Model | `Lightricks/LTX-2.5` |
| Model revision | `49b093a39c19169a8a81721dcc541e07e945232f` |
| Upstream Python source | `Lightricks/LTX-2@f0f2f8607189c78a72420b2b63cb1975b5eca179` |
| Release | `ltx25-a2v-49b093a3-native-v1` |
| Native input | Prompt plus an authorized original PCM16 WAV master |
| Accepted master excerpt | Exactly 5 seconds; explicit offset; no replacement or padding of the original |
| Output profile | 768 × 512; 121 frames; 24 fps; H.264/AAC MP4; container duration bounded to 5.1 seconds |
| Native inference | BF16 dev transformer, matching distilled LoRA, 30 stage-one steps, CPU offload, batch 1 |
| Device / controller key / private port | Physical 4 / `ltx25` / `18119` |
| Resource pool / physical lock | `gpu-image` / `/shared/gpu4.lock` |
| Host-memory / CPU / process limits | 192 GiB; 8 CPUs; 512 PIDs; 2 GiB private `/tmp`; 4 GiB shared memory |
| Activation headroom / startup window | At least 73,728 MiB free VRAM; 1,200 seconds |
| Per-job execution ceiling | 3,000 seconds; this is a bound, not a latency promise |
| Engineering price / Auto / quality | 225 credits maximum; explicit selection only; `qualified:false` |

This application profile requires master audio. It does not expose plain
text-to-video, reference-image inputs, optional prompt enhancement, arbitrary
resolutions/durations, automatic duration prediction, ComfyUI quantized packs
or Blackwell NVFP4. Its output audio is not asserted to preserve the master
byte-for-byte or to meet human lip-sync/quality acceptance. The original master
remains immutable for editing/composition.

In the pinned A2V pipeline, encoded source audio conditions video denoising and
stays frozen in both stages. The output audio track uses the decoded source
audio and is encoded as AAC. This is native audio-conditioned video generation;
this profile does not claim newly generated music or speech.

## Account access and exact model files

Request access in your own account on the [official model page](https://huggingface.co/Lightricks/LTX-2.5).
Retain the applicable license approval/acceptance record for the entity and use.
The [model license](https://github.com/Lightricks/LTX-2/blob/main/LICENSE-2_x)
and component terms remain separate from the Apache-licensed inference code.
Use a dedicated read-only Hugging Face credential profile to stage files.
Credentials are never copied into Git, the build context, runtime image or
inference container. The deployed runtime has no network model resolver.

The default local directory is
`/raid/arup/.cache/tulshe-models/LTX-2.5-49b093a3`. The six files below total
80,014,806,972 bytes, approximately 80.0 GB/74.5 GiB. Reserve additional disk space
for downloads and build artifacts; this disk total is not a VRAM requirement.
The packaged text encoder includes its Gemma4 tokenizer/configuration assets;
this path does not require a separate Gemma3 download.

| Component path relative to the model directory | Bytes | SHA256 |
| --- | ---: | --- |
| `diffusion_models/ltx-2.5-22b-dev-transformer-bf16.safetensors` | 42018190584 | `792a2bad501ca03262c0bc2ce7a2949e85b142ce18e30894aad5bc849c8e7584` |
| `text_encoders/gemma4-12b-with-proj-ltx-2.5-bf16.safetensors` | 26263858182 | `ef7243612fdae7a75cb4d5cee9433e81380675fb6c213bd98ae74a9cd16561d1` |
| `vae/ltx-2.5-video-vae-bf16.safetensors` | 1472223346 | `847e14ca7f3355debca0cea4eaa24ac0fbcdf0061da054ac89ca638a869ddba3` |
| `vae/ltx-2.5-audio-vae-bf16.safetensors` | 364866540 | `c52733d37f6a7fb7949c3dc0fb468c6cb2169e4d836983a73babb9f0d54837a5` |
| `latent_upscale_models/ltx-2.5-latent-spatial-upscaler-x2-bf16-1.0.safetensors` | 995778752 | `eb5a71fe4068ee87ccdb1c3aa635e547ca76bd2d30ae20ae889f2c325c0677e8` |
| `loras/ltx-2.5-22b-distilled-lora-450-bf16.safetensors` | 8899889568 | `86370bbf79a9eb4edaa158907e2b48a5188fe4c5dc8ce30c7eb8f2f131a9bbf5` |

The tracked authority is
[conditioned_ltx_profile.py](../../services/workers/media/native/conditioned_ltx_profile.py).
It binds each component role to its exact path, size and hash. Download the
six paths at the pinned revision with the approved credential profile. A
repository-wide download containing different variants is not a substitute.

Before creating a new `snapshot-manifest.json`, hash every file. This command
does not start a model and refuses an existing manifest:

```bash
export TULSHE_LTX_WEIGHTS=/raid/arup/.cache/tulshe-models/LTX-2.5-49b093a3
.venv/bin/python - <<'PY'
import hashlib, json, os, stat
from pathlib import Path
from services.workers.media.native.conditioned_ltx_profile import FILES, snapshot_manifest
root = Path(os.environ['TULSHE_LTX_WEIGHTS'])
assert root.is_absolute() and root.resolve() == root
for row in FILES:
    path = root / row['path']
    assert path.resolve() == path
    with path.open('rb') as stream:
        info = os.fstat(stream.fileno())
        assert stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid()
        assert info.st_nlink == 1 and info.st_size == row['size_bytes']
        assert hashlib.file_digest(stream, 'sha256').hexdigest() == row['sha256']
os.umask(0o077)
with (root / 'snapshot-manifest.json').open('x') as output:
    json.dump(snapshot_manifest(), output, sort_keys=True, indent=2)
    output.write('\n')
print('Exact six-file manifest created; no model execution.')
PY
```

The installer and runtime independently recheck the full manifest and files.
They require regular canonical owner-controlled files, and reject role swaps,
changed hashes and files outside the model directory. Preserve an existing
manifest and investigate a mismatch instead of replacing its recorded identity.

## Stage an isolated CPU dependency overlay

The immutable base is local image config ID
`sha256:5836d58ce84de96b2881d0595c170223ba412953f910e5d9a98d827fbe119db1`,
tagged `tulshe-media:kandinsky6-d043`. Restore that exact base using the GPU
release procedure. A similarly named image or a newer Torch environment is
insufficient. The base supplies CPython3.12, Torch2.10.0+cu130, matching vision
and audio libraries, Triton3.6.0 and NumPy2.2.6.

The seven-package overlay is fixed by
[requirements](../../services/workers/media/native/conditioned-ltx-requirements.txt)
and its [distribution hash lock](../../services/workers/media/native/conditioned-ltx-overlay.lock):
Transformers5.14.1, Tokenizers0.22.2, Hugging Face Hub1.33.0, SciPy1.15.3,
colour-science0.4.6, OpenImageIO3.0.6.1 and cloudpickle3.1.2. The remaining
dependencies come from the exact base. This route uses PyTorch SDPA and the
upstream DiffVAE fallback; it does not install the optional NATTEN/CUDA13.2
stack or compile Blackwell kernels.

Use a new private build directory and a host-staged approved `uv` binary. Record
the tool's version/hash in the operator build receipt. The commands below
download only public overlay wheels, without installing into the app `.venv`:

```bash
export TULSHE_LTX_WORK=/raid/arup/tulshe/.data/ltx25-rebuild-new
export TULSHE_LTX_UV=/path/to/approved/uv
umask 077
mkdir -m 700 "$TULSHE_LTX_WORK"
mkdir -m 700 "$TULSHE_LTX_WORK/wheels" "$TULSHE_LTX_WORK/env"

.venv/bin/python -m pip download \
  --only-binary=:all: --no-deps --require-hashes \
  --implementation cp --python-version 312 --abi cp312 --abi abi3 --abi none \
  --platform manylinux_2_28_x86_64 --platform manylinux2014_x86_64 \
  -r services/workers/media/native/conditioned-ltx-overlay.lock \
  --dest "$TULSHE_LTX_WORK/wheels"

docker run --rm --network none --user "$(id -u):$(id -g)" \
  --cpus 4 --memory 8g --pids-limit 256 --read-only \
  --cap-drop ALL --security-opt no-new-privileges \
  --tmpfs /tmp:rw,nosuid,size=2g,mode=1777 \
  -e NVIDIA_VISIBLE_DEVICES=void -e CUDA_VISIBLE_DEVICES= \
  -e UV_LINK_MODE=copy -e UV_PYTHON_DOWNLOADS=never \
  -v "$TULSHE_LTX_WORK/env:/opt/ltx:rw" \
  -v "$TULSHE_LTX_WORK/wheels:/wheels:ro" \
  -v "$TULSHE_LTX_UV:/uv:ro" \
  -v "$PWD/services/workers/media/native/conditioned-ltx-overlay.lock:/overlay.lock:ro" \
  --entrypoint /bin/bash tulshe-media:kandinsky6-d043 -c \
  '/uv venv --system-site-packages --python /usr/bin/python3 /opt/ltx && /uv pip install --python /opt/ltx/bin/python --no-index --find-links /wheels --no-deps --require-hashes -r /overlay.lock'
```

No GPU is attached to this container. Its owner UID/GID is explicit because
private directories on NFS may reject a root-squashed process. The final image
normalizes only public package/code permissions and sets a safe username/cache
location for nonroot Torch imports; credentials and model files are excluded
from its context.

## Build and CPU-check the runtime image

Clone a clean exact upstream checkout into the build area:

```bash
git clone --filter=blob:none --no-checkout \
  https://github.com/Lightricks/LTX-2.git "$TULSHE_LTX_WORK/source"
git -C "$TULSHE_LTX_WORK/source" checkout --detach \
  f0f2f8607189c78a72420b2b63cb1975b5eca179
```

Stage the three exact Git runtime `.deb` files listed with SHA256 values in
[conditioned-ltx-build.py](../../infra/gpu/conditioned-ltx-build.py). Supply their
directory as `--git-debs`; no unpinned system package install occurs in the
offline image build. The image base and these public build dependencies must
be restored/staged separately from licensed model files.

```bash
export TULSHE_LTX_GIT_DEBS=/path/to/verified/git-debs
.venv/bin/python infra/gpu/conditioned-ltx-build.py \
  --area "$TULSHE_LTX_WORK/build" \
  --source "$TULSHE_LTX_WORK/source" \
  --env "$TULSHE_LTX_WORK/env" \
  --git-debs "$TULSHE_LTX_GIT_DEBS" \
  --models "$TULSHE_LTX_WEIGHTS"
```

The builder uses an offline Docker build, verifies the base layer chain, runs
nonroot CPU package imports and the pinned audio-to-video CLI `--help`, and
checks the full model/source hash gate without attaching a GPU or running
inference. It records source-bound image labels and a new private
`image-readiness.json`. Rebuilding may produce a different image ID; retain its
own source/readiness proof. Source changes after a build invalidate that proof.

## Install one stopped cell, then configure the application

The [LTX installer](../../infra/gpu/ltx25.py) requires an existing owned two-A100
controller deployment and its WAN template's read-only decoder broker mounts.
Its `plan` is read-only. `stage` creates one stopped LTX container and publishes
its exact controller identity; it starts no model and changes no app flags:

```bash
.venv/bin/python -m infra.gpu.ltx25 plan \
  --weights-root "$TULSHE_LTX_WEIGHTS" \
  --image-readiness "$TULSHE_LTX_WORK/build/image-readiness.json"

.venv/bin/python -m infra.gpu.ltx25 stage \
  --weights-root "$TULSHE_LTX_WEIGHTS" \
  --image-readiness "$TULSHE_LTX_WORK/build/image-readiness.json"
```

The stopped cell is `tulshe-conditioned-ltx25-gpu4`. Its image contains source
and packages; `/models` is a read-only host mount. Private token, profile,
runtime-directory and device-lock mounts remain outside Git. It has no Hugging
Face credential mount. The installer journals original create/publication
intents; retry observes the same identity. A different image cannot silently
replace a failed or partially published cell. Preserve the old journal and
reconcile its recorded state before any reviewed replacement.

For application activation, an operator must apply migration
`044_model_preparations_ltx25.sql`, merge the exact LTX target into the existing
private `TULSHE_CONDITIONED_RUNTIME_FILE` without losing other targets, and set
`TULSHE_LTX_PREPARATION_ENABLED=1` consistently in private canonical settings and
service environments. The installer-created `.data/conditioned-ltx25/runtime.json`
starts with its target disabled. Retain that original receipt; publish a new
reviewed aggregate configuration containing the enabled target. Generate a new
source-bound inventory with the trusted main-environment wrapper:

```bash
TULSHE_MODEL_PREPARATION_OPERATOR=1 .venv/bin/python tools/model-preparation.py \
  --write-inventory /raid/arup/tulshe/.data/model-preparation/inventory-ltx25-new.json
```

The new inventory must have the exact canonical parent `ROOT/.data/model-preparation`
for the current project root; arbitrary private directories are rejected. Choose
a fresh filename and preserve all earlier inventories. This operation requires
the existing operator mode and canonical main environment; see
[cold model preparation](cold-model-preparation.md). Publish
the new inventory pointer atomically and refresh API/preparation/worker services
coherently during a quiescent window. Preserve active/uncertain attempts, pending
runtime deletion acknowledgements and existing user jobs. The browser's explicit
**Prepare model** flow is the ordinary way to load this cold profile. Preparation
creates no quote, generation job or credit hold.

The controller attests Docker's device request as physical 4. Some NVIDIA CDI
engines normalize `NVIDIA_VISIBLE_DEVICES` to `void`; that string alone is not
physical-placement proof. The runtime accepts only literal4/void with its other
fixed placement/offline/lock gates, and the actual native worker requires exactly
one namespace-visible A100 SM80 at logical CUDA0. No other physical device is
approved by that compatibility exception.

## Verify through the web client

Select **Videos → LTX2.5 native audio-driven video** using the explicit model
choice, provide an original authorized master WAV, select an in-bounds offset,
enter a bounded prompt and prepare/create using the displayed terms. The master
must be PCM16, mono or stereo, 24 kHz/44.1 kHz/48 kHz, no longer than 120 seconds,
and contain the whole accepted five-second excerpt. Reference images are
unsupported by this release.

Qualification must observe one original native request through completion,
fresh exact health/pins, source-audio conditioning, the correct geometry/frame
count/two streams, complete isolated decode, browser playback, a matching
download hash, original-master integrity, correct settlement and acknowledged
private-payload deletion. Test cancellation and recovery without repeating an
uncertain accepted inference. Per-request native models are instantiated inside
an offline subprocess; health reports `model_loaded:false` and does not claim
resident weights or a completed forward pass. Native stderr is discarded; only
closed, bounded exception-class/code-location diagnostics reach private logs.

Keep actual timing, peak memory, representative load, perceptual quality,
lyric fidelity, lip-sync and human accessibility results separate. This runbook
defines the reproducible procedure and fixed bounds; final campaign evidence
must establish which actual native/browser checks passed on a particular host.
