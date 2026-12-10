# Fresh native development host: physical A100s0 and4

This workflow creates a new controller and **22 stopped native cells** (the explicit V2 source template). It does
not import historical container IDs, runtime directories, tokens, app data,
training approvals or qualification receipts. The existing controller retains
its physical0/4 policy and exclusive cold-profile switching rules.

The current pinned pipeline requires Linux x86_64, a nonroot account with
**UID1006/GID1006**, Python3.12, Docker Engine on its default local socket,
NVIDIA Container Toolkit and two **A10080GB** cards at physical indices **0 and4**.
The helper observes their actual UUIDs; it never substitutes indices0/1. Match
the UID/GID before creating the new clone, model directories or keys. Other
UIDs/hardware require a separately reviewed port of the closed runtime pipeline.

Use a new clone. Do not copy `.data` from the installed server. Existing
`.data/runtime-env.json`, controller state, native bootstrap state, canonical
native container names, occupied native ports, or preexisting generated
credential directories cause refusal. The installer never evicts foreign work.
No native model is started merely by installation.

## Prerequisites and stopped installation

Run bootstrap **before** creating the host app runtime file. Bootstrap refuses
to modify a configured app checkout:

```bash
python3.12 tools/cpu_dev.py bootstrap
```

Obtain the separate release image archive and its published checksum; it is
large and is not a Git source dependency. Verify that checksum, scan the archive
with the public scanner, then load it. For example, set `TULSHE_IMAGE_ARCHIVE`
to the downloaded archive's absolute path:

```bash
TULSHE_SCAN_DIR="$(mktemp -d)"
.venv/bin/python tools/scan_image_archive.py --archive "$TULSHE_IMAGE_ARCHIVE" --report "$TULSHE_SCAN_DIR/scan.json" --reviewed-public-files infra/gpu/rebuild/public-image-files-v1.json && \
  docker load --input "$TULSHE_IMAGE_ARCHIVE"
```

The scan report must pass. Use a new report filename if that path already
exists. Image IDs in the template are immutable; the installer never pulls a
substitute image or rebuilds a native model image implicitly.

Materialize every file described by
`infra/gpu/rebuild/public-model-metadata.release.json` and its referenced manifests under
a new model root, owned by UID1006. Preserve relative directories, exact sizes
and SHA256 values. Model downloads, license/gated access and private adapter
weights are separate inputs; repository source alone does not include hundreds
of GB of model data. Keep downloaded metadata outside the model directories
unless the corresponding manifest explicitly includes that filename. Maya's
three approved asset directories have exact file lists and no added synthetic
snapshot file. Do not use symlink-based model caches. The public hydration tool
provides the executable all-profile download/resume operation:

```bash
TULSHE_WEIGHTS_ROOT="$HOME/.cache/tulshe-rebuild/models"
TULSHE_DOWNLOAD_STATE="$HOME/.local/state/tulshe-rebuild-download"
mkdir -p -m 700 "$TULSHE_WEIGHTS_ROOT" "$TULSHE_DOWNLOAD_STATE"
.venv/bin/python tools/gpu_model_manifest.py download --pins infra/gpu/rebuild/models-v1.json --index infra/gpu/rebuild/public-model-metadata.release.json --metadata-dir infra/gpu/rebuild --profile all --cache-root "$TULSHE_WEIGHTS_ROOT" --state-root "$TULSHE_DOWNLOAD_STATE" --deadline-seconds 21600
```

Download state is outside the exact model roots. Rerunning that same command
resumes verified files; see [the hydration guide](dev/GPU_REBUILD.md). The native
installer independently authenticates the final complete model file inventory.

The local CPU decoder is built independently from pinned public sources/tools.
The font is supplied by the tracked
`services/workers/media/fonts/DejaVuSans.ttf` file and verified against its pin. The following acquisition
helper obtains the pinned static FFmpeg even when an unrelated system FFmpeg
already exists; it does not run the CI pipeline:

```bash
.venv/bin/python tools/ci/ffmpeg.py
.venv/bin/python -m infra.sandbox.build
```

The build verifies FFmpeg, FFprobe, font and Pillow wheel hashes and writes a
new owner-private `.data/decode-runtime.json`. Native bootstrap reads and
validates that public constructor result and its loaded CPU image; it never
overwrites an old decoder configuration or imports a server's decoder receipt.

The V2 template uses the same released immutable image set and approved model
snapshots as V1, plus a separate stopped BF1664K GPU 0 cell, independent service key
and disabled runtime configuration. The historical `rebuild-20261205` tag retains
its exact 21-cell V1 template and source/layout pins. Current source uses V2.
The deterministic, file-only check proves the V2 source/layout hashes:

```bash
.venv/bin/python tools/native_template.py --check
```

This check creates no resource or model authority. A changed source seal requires
a separately reviewed newly generated template; no existing bootstrap plan is
rewritten. Set the absolute model-root path, then install:

```bash
TULSHE_NATIVE_TEMPLATE="$(pwd)/infra/gpu/rebuild/native-template-v2.json"
TULSHE_NATIVE_TEMPLATE_SHA=41e5a3eb477017fed3ab7290231e46bc5b1689831456677f931ee84e46fa42f3
.venv/bin/python tools/native_bootstrap.py prepare --template "$TULSHE_NATIVE_TEMPLATE" --template-sha256 "$TULSHE_NATIVE_TEMPLATE_SHA" --weights-root "$TULSHE_WEIGHTS_ROOT"
.venv/bin/python tools/native_bootstrap.py create --template "$TULSHE_NATIVE_TEMPLATE" --template-sha256 "$TULSHE_NATIVE_TEMPLATE_SHA" --weights-root "$TULSHE_WEIGHTS_ROOT"
```

Preparation authenticates the source closure and every weight file with bounded
streaming reads, refuses unlisted model files and pins file/directory custody.
It generates new per-service tokens, a fresh Ed25519 training registry key pair,
empty runtime/cache directories, shared GPU lock files and native client
configurations. The training key grants no old approval or signed history.

Create journals each original request before creating an internal network or
stopped cell, then checks exact ownership/body/image/mount/device and current
filesystem custody. After all 22 exact cells are still stopped, it publishes a
new `.data/two-a100/applied.json`. Its fresh origin markers identify this new
deployment; they do not pretend that historical containers exist.

If an acknowledgement is lost, retain all files/resources and use the same
arguments with `resume`. It observes only the exact owned pending request before
continuing unattempted work. An unconfirmed missing resource is not recreated.
Foreign resources, altered source/weights/keys and unexpected running cells
cause refusal. There is no automatic rollback, delete, rename, force or reset.

## Optional fresh V2 CPU tokenizer

The V2 GPU cell is already installed and stopped. Before activating any GPU cell,
stage its separate CPU-only 64K tokenizer companion:

```bash
.venv/bin/python -m infra.gpu.research64k fresh-tokenizer-plan
.venv/bin/python -m infra.gpu.research64k stage-fresh-tokenizer
```

This path requires the exact original V2 plan, controller nonce, source/model and
file custody. It creates one stopped `runc` container with no GPU requests,
using the installed64K cell's readonly model/key mounts. It does not adopt the
main-server installer journal, start a process, publish a port or enable 64K.
The companion journal keeps its original create/body/token/authority identity;
an unknown missing create is observed and refused rather than replayed.

Explicit CPU start/proxy setup and fresh native64K qualification are described
in [the 64K operator runbook](dev/public64k-main.md). The standard fresh plaintext
host workflow below remains usable with the optional companion stopped and 64K
disabled.

## Fresh app database and broker

Create a **new unused** CPU project named `native`; do not reuse the earlier
CPU demo project. Only its PostgreSQL service will be started:

```bash
.venv/bin/python tools/cpu_dev.py init --name native --web-port 5198 --api-port 8028 --postgres-port 55449
.venv/bin/python tools/native_host.py init-app --cpu-name native
```

The host helper checks project ownership, ordinary published-port bridge,
actual loopback PostgreSQL mapping and an empty application schema before
generating independent object/session keys. Any earlier CPU API/worker/web/key
container, artifact volume, web build history or nonempty app schema is refused.
No app DB is reset or adopted. It writes a new0600 root runtime file by merging
the native-only settings with this fresh project's local database and keys.
All native/preparation/provider/key-operation flags remain0.

In a separate terminal, start the public CPU decoder broker in the foreground:

```bash
.venv/bin/python tools/native_host.py broker
```

An existing socket is refused. Start only the ordinary local app services needed
for development, with this same new environment:

```bash
.venv/bin/python tools/native_host.py run -- .venv/bin/python tools/dev-services.py start api worker worker-media worker-image worker-short-media worker-long-media worker-research worker-provider worker-encoding cleanup admin-worker web
```

Open http://localhost:5173. The database is newly migrated/seeded with synthetic
development identities/credits. This is local development identity, not an
authentic issuer/payment/deployment qualification. Temporal and object-store
deployment exercises are separate; this initial host path uses ordinary worker
queues and local encrypted objects.

## Explicit plaintext engineering activation

Installation leaves every native feature disabled. To test the pinned9B
plaintext profile, explicitly activate its stopped cell through the existing
controller, then enable only the text engineering flag:

```bash
.venv/bin/python tools/native_host.py run -- .venv/bin/python -m infra.gpu.two_a100 activate text
.venv/bin/python tools/native_host.py enable-text
.venv/bin/python tools/native_host.py run -- .venv/bin/python tools/dev-services.py restart api worker
```

The controller uses this fresh DB's admission/drain guards and refuses foreign
GPU allocations. `enable-text` checks the exact owned running image/profile,
exclusive GPU 0, current loopback proxy process,200 health and exact9B model ID;
it changes only `TULSHE_TEXT_ENABLED`. It sends no generation request and grants
no production/quality/cache/structured-output qualification. Use the normal web
UI to submit a separate short plaintext canary and inspect its actual result.
Existing request/unknown-ack safeguards remain unchanged.

Maya and all other native/preparation/provider flags remain0. Licensed model
access, independent Bengali/media/research/accessibility review, authentic cloud
integrations and new-machine native acceptance remain separate work. Never
copy old “passed” records or enable unsupported routes to bypass these checks.

Private generated files and Docker volumes must be retained together. The new
tools provide no global cleanup/reset. Explicit app `run` commands use only the
new sealed runtime; edits to its DB/key/flag bindings are refused. If a setup or
flag-publication operation is interrupted, retain its private intent/receipt
and reconcile it before retrying rather than replacing keys or deleting data.
