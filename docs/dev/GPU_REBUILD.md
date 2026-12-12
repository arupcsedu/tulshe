# Restore the qualified GPU runtimes on another host

The tracked recipes explain how the runtimes were assembled. The release images
preserve the qualified historical binaries. Rebuilding a recipe can produce a
new binary; it does not reproduce an old image ID merely because the Dockerfile
or direct package versions match. Neither an image load nor a metadata checksum
qualifies a new host for public generation.

This kit supports Linux amd64 with **two A100 80GB cards at physical indices 0
and 4**. It starts no models and changes no controller state. A two-card host
numbered 0/1 needs coherent controller, lease and worker qualification; changing
only Docker's device list would break the current physical accounting policy.

## Artifacts and complete image closure

`infra/gpu/rebuild/images-v1.json` records 21 configured cold cells and 18 distinct
runtime image config IDs, all derived from source and sanitized controller
metadata. The audit made no Docker calls. Five additional local base image IDs
are listed separately for source rebuilding. Every installed image is required
in a runtime release; optional bases must be explicitly listed when present.
A Docker-save archive needs each required image's config record as well as its
layers. A base layer occurring in a child image does not by itself restore that
base image's config ID.

The root inventory's current 22-image archive covers all 18 runtimes and four
extra bases. The fifth optional historical base is
`sha256:5836d58ce84de96b2881d0595c170223ba412953f910e5d9a98d827fbe119db1`.
Its availability is unverified. Missing it prevents the old conditioned overlay
build path, while restoring the existing final conditioned images remains
possible. Registry manifest digests and local config IDs are separate identities.
Docker load may not recreate registry `RepoDigests`; launchers using
`name@manifest-digest` still need a genuine registry pull or a newly reviewed
identity path. Never fabricate a RepoDigest, approval seal or old ContainerID.

| Runtime family | Source chain | Rebuild limitation or prerequisite |
| --- | --- | --- |
| Qwen 9B, schema/tools/reasoning/cache | `text-runtime.py`, `qualify_cache.py`, pinned vLLM/SGLang registry manifests | Model revision and tokenizer/template/cache modes remain exact; a cache result does not approve all modes. |
| Qwen 27B / FP8 / long context | `text-runtime-qwen38.py`, `qualify_fp8_recovery.py`, pinned SGLang/vLLM | Public exact model revision and original snapshot records required. Do not infer 64K acceptance from a 32K launch. |
| Image / reference / pair / Z | image Dockerfiles, `advanced_media.py`, `image_pair.py`, resident source wrapper | Local image base chain; pair source and pipeline hashes are recorded. Installer presently expects UID1006. Fresh installer must generate local custody rather than copy an old token or cell. |
| Native 720 / 1088 crop | Kandinsky Dockerfile, `video720_runtime.py`, `advanced_media.py`, resident wrapper | Base + VSR snapshots required. 1088 crop is a separate bounded profile, not a general 1080p claim. |
| Qwen stock speech / ACE music | speech/acestep Dockerfiles, `music120_runtime.py`, resident wrapper | Exact source/model pins; resolver transitive wheels are not fully locked. ACE source commit is recorded in Dockerfile. |
| Conditioned Kandinsky / Wan | conditioned Dockerfiles, conditioned build scripts and overlay lock | Ignored prebuilt CPython3.13, virtualenv, native source, git debs, UV cache and compiled wheels are not reproduced by Git. Restore exact archive images, or implement a new deterministic source build and qualify it. |
| Maya Bengali | packages -> toolchain -> runtime Dockerfiles, `maya.py`, `maya_assets.json` | Package and system manifest hashes are recorded. Historical apt versions/transitive wheels are not fully pinned. Exact Maya/Mimi/code file lists and licenses are tracked. Main feature remains off pending human acceptance. |
| Private Qwen / ACE / FLUX training | `native_training.py`, `ml/native/profiles.py`, exact base images | Public model files plus PEFT0.18.1 wheel SHA recorded in image inventory. Private datasets/adapters/checkpoints are deliberately absent. Generate new private models locally. |

The source wrappers use explicit closed source contexts; do not replace these
with `COPY .`, which could include local keys, uploads, model weights or `.git`.

## Exact image release workflow

A publisher obtains the image IDs from the versioned inventory, exports exactly
those images with `docker image save`, then compresses with `gzip -n`. Those are
operator actions; the tools here never call Docker. Scan the exact compressed
bytes using `tools/scan_image_archive.py`. A PASS is bounded static detection,
not a complete privacy or licensing guarantee. Review redistribution and the
actual scanner findings before passing `--redistribution-reviewed`.

The published archive has an exact reviewed-public-file manifest at
`infra/gpu/rebuild/public-image-files-v1.json`. Its 61 matches are bound to the
whole archive, layer/file hashes and immutable upstream provenance. These cover
public package PEM markers/test fixtures and the upstream SGLang image's SSH
host keys; Tulshe starts inference entrypoints, not an SSH daemon. No key bytes
are in the Git review metadata. Pass that file with `--reviewed-public-files`
when rescanning this exact release. Unknown or changed findings still reject;
the scanner defaults to no exclusions. See [the scanner guide](../IMAGE_ARCHIVE_SCAN.md).

The pack command streams 4MiB buffers into ordered 1,800,000,000-byte chunks;
this operational size is not a statement about hosting-service limits. It
requires a new output directory. The scanner report, scanner source SHA,
compressed archive SHA/size, exact config IDs, source revision and inventory
SHA are bound into the release manifest. A partially filled template fails.

```sh
python3 tools/gpu_rebuild_assets.py pack \
  --inventory infra/gpu/rebuild/images-v1.json \
  --archive "$RELEASE_WORK/native-images.tar.gz" \
  --scan-report "$RELEASE_WORK/archive-scan.json" \
  --scanner-source tools/scan_image_archive.py \
  --source-revision "$RELEASE_SOURCE_REVISION" --release-tag "$RELEASE_TAG" \
  --output-dir "$RELEASE_WORK/published-parts" --redistribution-reviewed
```

Repeat `--build-dependency sha256:...` for only the optional base config IDs
actually in this archive, or use `--include-build-dependencies` if all five are
present. Publish the generated manifest, scan report and exact part bytes. Pin
the manifest/inventory/scanner to the trusted source revision; checksums supplied
alongside an untrusted download do not establish publisher authenticity.

For an already streamed split export, `seal-parts` verifies existing canonical
chunks and writes only the small manifest/scan report; it does not duplicate the
archive. Use the same publisher flags plus `--parts-dir "$ASSET_DIR"` and the
exact `--part-count`, omitting `--archive`. The `--part-format root4` option
accepts the original exporter names `native-images.tar.gz.part0000` onward; the
default is canonical `.part-000000`. A manifest must use one exact format
consistently. Extra stale parts refuse sealing.

On the receiving host, obtain the release assets using its authenticated GitHub
client or browser and verify/reassemble into a **new** private directory:

```sh
python3 tools/gpu_rebuild_assets.py restore \
  --inventory infra/gpu/rebuild/images-v1.json \
  --manifest "$ASSET_DIR/native-images.release.json" \
  --parts-dir "$ASSET_DIR" --scanner-source tools/scan_image_archive.py \
  --output-dir "$RESTORE_ROOT/verified-images"
```

The result prints `load_argv` and per-ID `inspect_argv`. Run the verified load
command separately, inspect every resulting config ID, and record that local
observation. Loading does not start a container. The restore tool rejects
missing/reordered/changed parts, symlinks, pending review/scans and existing
output paths. It does not repair an unknown partial output or invoke a model.

## Public model files and relocatable paths

`models-v1.json` lists exact public model IDs/revisions/license records and
known checkpoint digests. No weight or credential is in Git or an image
release by policy. Current availability/access is rechecked at download time.
The historical `models-v1.json` release excludes LTX2.5. Licensed LTX access is
now supplied for this deployment; the newer LTX2.5 and Wan2.2 TI2V prompt-video
profiles use their separate [source-layer build and setup procedure](video-prompt-duration-setup.md).

The versioned `public-model-metadata.release.json` includes 15 published metadata
records. Twelve retain exact original public snapshot-manifest bytes; the three
Maya projections retain the original tracked component file records and digests.
`model-manifests/` contains metadata only, with no weights or host paths. The
provenance receipt records the exact root projection V3 index SHA. Source/model
rights are historical pins; the downloader checks public access again at use.
The added FP8 metadata preserves its exact original 80 file records,
30,890,040,135-byte total and checkpoint digest at the fixed revision.
`download --profile all` downloads all 15 profiles, including FP8. The stopped
native template still mounts only the original 14 profiles and 334 files; FP8
is stored separately and is not installed or activated by this metadata addon.
LTX remains outside this historical metadata bundle; use the separate procedure
above for its authorized components and the newer Wan TI2V snapshot.

Maya code is fetched from its confirmed GitHub origin at the fixed commit;
Maya/Mimi weights use Hugging Face. Maya's exact runtime inventories forbid
extra files: their synthetic manifests and downloader state remain outside the
three asset roots. Other 12 profiles receive the exact original manifest bytes
under the filename required by their native verifier.

The offline `gpu_model_manifest.py` tool checks the published index and exact
original manifest bytes, original full-record checkpoint digest, approved model
revision/license identity, total size and safe relative paths. It emits public
file URLs without downloading. `verify` hashes relocated local files against
those records. This verifies declared file bytes only; the native installer must
separately enforce its complete inventory/source rules. Plan/verify do not
recheck current network access or enable a model:

```sh
python3 tools/gpu_model_manifest.py plan \
  --pins infra/gpu/rebuild/models-v1.json \
  --index "$MODEL_METADATA_DIR/public-model-metadata.release.json" \
  --metadata-dir "$MODEL_METADATA_DIR" --profile flux-klein
python3 tools/gpu_model_manifest.py verify \
  --pins infra/gpu/rebuild/models-v1.json \
  --index "$MODEL_METADATA_DIR/public-model-metadata.release.json" \
  --metadata-dir "$MODEL_METADATA_DIR" --profile flux-klein \
  --model-root "$MODEL_ROOT/FLUX.2-klein-4B/e7b7dc27f91deacad38e78976d1f2b499d76a294"
```

The explicit `download` action fetches all published files automatically. It
uses fixed public HTTPS origins, no ambient Hugging Face token, cookies or
proxy credentials, fresh anonymous access checks, a fixed revision and each
file's SHA/length. It streams at most 2MiB at a time and enforces byte/deadline
bounds. The per-model deadline begins before HTTP preflight; bounded `read1` receives
refresh the remaining socket timeout and recheck elapsed time after every read.
An unknown HTTP transport refuses an unbounded fallback. It never imports a
model or changes a controller/feature flag.

```sh
umask 077
MODEL_ROOT="${XDG_CACHE_HOME:-$HOME/.cache}/tulshe-models"
DOWNLOAD_STATE_ROOT="${XDG_STATE_HOME:-$HOME/.local/state}/tulshe-model-downloads"
mkdir -p "$MODEL_ROOT" "$DOWNLOAD_STATE_ROOT"
python3 tools/gpu_model_manifest.py download \
  --pins infra/gpu/rebuild/models-v1.json \
  --index infra/gpu/rebuild/public-model-metadata.release.json \
  --metadata-dir infra/gpu/rebuild --profile all \
  --cache-root "$MODEL_ROOT" --state-root "$DOWNLOAD_STATE_ROOT" \
  --deadline-seconds 21600
```

Repeat the same command to recover an interrupted download. Only complete
files matching the pinned bytes are reused; a known incomplete temporary file
restarts from byte zero. Existing conflicting targets, changed state/root
identities, symlinks and unowned nonempty destinations refuse modification.
Durable intent, lock and root custody files stay in DOWNLOAD_STATE_ROOT. Keep
this state and immutable metadata revision until all downloads complete. Model
files are owner-private; the fresh installer must deliberately configure their
ownership/read-only mounts for its actual runtime UID. Download completion is
not native hardware qualification or human acceptance.

The all-profile hydration command above is the portable entry point. Legacy
staging helpers retain their original server-oriented defaults. FP8 is now in
the public hydration set while remaining separate from the current 14 mounted
profiles. Use `--profile qwen38-fp8` to fetch only this fixed checkpoint. Do not
replace any pin with a mutable `main` revision.

| Existing host-specific input | Fresh-host requirement |
| --- | --- |
| `/raid/arup/tulshe`, `/raid/arup/.cache/tulshe-models` | Use explicit PROJECT_ROOT/MODEL_ROOT/STATE_ROOT through the public hydration CLI. |
| Existing `.data/two-a100/applied.json` and historical baseline cells | Generate a new inventory using exact locally created cells. Existing `apply`/optional installers clone known cells and are not an empty-host bootstrap. |
| UID1006 image reference/pair template | Match the current qualified UID constraint, or implement and qualify a coherent UID change. |
| Decoder broker, cell tokens, signing/encryption keys, operator DB DSN | Generate local private credentials and global authority; never copy original secrets. |
| Absolute paths embedded in a copied Python virtualenv | Run local CPU import/path checks after load; repair by a new reviewed build if relocation fails. |
| Old GPU UUIDs, image approvals and signatures | Observe actual physical0/4 UUIDs, source/image/model identities and fresh health; create new local custody and qualified release records. |

`bootstrap.template.json` preserves the earlier inert input contract. The
executable fresh-host path is now documented in [NATIVE_BOOTSTRAP.md](../NATIVE_BOOTSTRAP.md),
using the complete sanitized `native-template-v1.json`. Its preparation and
stopped-cell creation have CPU/fake-Docker coverage, including the actual public
template and all 190 source pins; a separate new physical host has not been
qualified. Keep feature flags off until exact live health, leases, credit
accounting and normal web-client canaries pass on that host. External
identity/payment/KMS/moderation, qualified human reviews and fleet acceptance
are separate dependencies, not image-restoration outcomes.
