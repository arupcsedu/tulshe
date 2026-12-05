# Rebuild and run Tulshe on another machine

Use the private repository at https://github.com/arupcsedu/tulshe. Git contains
the application, web client, migrations, Python requirements, npm lockfile,
tool checksums, public model metadata and installation/verification tools.
Large native binaries belong to the versioned private GitHub release, rather
than normal Git history. A source checkout is the supported installation input;
installing the Python wheel alone does not include the complete deployment.

## Start with the CPU development installation

Prerequisites: Linux x86_64, Python 3.12 with venv, Docker Engine with access to
the default local context, Bash, curl, tar, xz, SHA256 utilities and ripgrep.
Internet access is needed for pinned dependencies and container bases.

```bash
umask 077
git clone --branch rebuild-20261205 https://github.com/arupcsedu/tulshe.git
cd tulshe
python3.12 tools/cpu_dev.py bootstrap
.venv/bin/python tools/cpu_dev.py init --name local
.venv/bin/python tools/cpu_dev.py build --name local
.venv/bin/python tools/cpu_dev.py decoder-build --name local
```

Keep the authenticated decoder broker running in a second terminal:

```bash
.venv/bin/python tools/cpu_dev.py broker --name local
```

Return to the first terminal:

```bash
.venv/bin/python tools/cpu_dev.py up --name local
.venv/bin/python tools/cpu_dev.py health --name local
```

Open http://localhost:5188 and sign in as Alice. This installation generates its
own keys, database and test credits. Text/media CPU fixtures exercise the web,
queue, storage and accounting paths; they do not perform GPU inference.
The [CPU guide](CPU_DEV.md) covers ports, persistence, shutdown and limitations.
Use `.venv/bin/python tools/cpu_dev.py down --name local` to stop it while retaining data.

## Restore native GPU execution

The [GPU image/model guide](dev/GPU_REBUILD.md) describes the required image IDs,
checksummed split-archive restoration and pinned public model downloads. The
[native host guide](NATIVE_BOOTSTRAP.md) describes a fresh controller installation
and newly generated credentials. Follow that order; historical runtime files
from this machine are unnecessary. The qualified configuration requires Linux
x86_64, UID/GID 1006, and A100 80GB cards at physical indices **0 and 4**. Other
device numbering or hardware requires a coherent port and new qualification.
The [observed source-host environment](../infra/gpu/rebuild/tested-environment-v1.json)
records Ubuntu 24.04, Docker 29.6.2 and NVIDIA driver 580.178.04 as reference
metadata. The text/research images declare CUDA 13.0; use a compatible driver
and NVIDIA Container Toolkit on the target host.

The 15 public download profiles declare 285,974,700,215 bytes (about 286 GB)
of model/code files before Docker images, archives and runtime caches. The CPU
installation needs none of these model downloads.

The private [rebuild-20261205 release](https://github.com/arupcsedu/tulshe/releases/tag/rebuild-20261205)
holds the image chunks, their release manifest and static scan report. Authenticate
GitHub CLI to an account allowed to read this repository, then download into a
new directory:

```bash
umask 077
mkdir -m 700 ../tulshe-release
gh release download rebuild-20261205 --repo arupcsedu/tulshe --dir ../tulshe-release
cmp infra/gpu/rebuild/native-images.release.json ../tulshe-release/native-images.release.json
cmp infra/gpu/rebuild/archive-scan-v1.json ../tulshe-release/archive-scan.json
python3 tools/gpu_rebuild_assets.py restore \
  --inventory infra/gpu/rebuild/images-v1.json \
  --manifest infra/gpu/rebuild/native-images.release.json \
  --parts-dir ../tulshe-release --scanner-source tools/scan_image_archive.py \
  --output-dir ../tulshe-verified-images
```

The small release manifest and scan report are also committed to Git so they
can be compared against the authenticated source checkout. The release records
rebuild code revision `9621c9654a7802b82a73782c2e05bcba5854a130`; the tag additionally
contains its publication metadata and guide.

Use the verified `load_argv` printed by restore to load the archive, then inspect
the expected image IDs. The restore tool itself starts no containers. Provision
the pinned public model files using the GPU guide, build the decoder from the
tracked recipe, and follow the native host guide. Fresh model cells and feature
flags default off. Run health and normal web-client canaries on the new machine
before enabling the appropriate model profile. An old qualification report does
not establish this new machine's inference quality or safety.

## Inputs that must be supplied separately

| Input | Handling |
| --- | --- |
| Public model weights | Download the exact revisions and verify the committed per-file hashes; satisfy their licenses. They are absent from Git and the image archive. |
| Encryption, session, controller and signing keys | Generate fresh private keys during installation. Keep runtime configuration outside Git. |
| Existing user data and private adapters | A separate authorized encrypted backup/migration is required if those records must move. A fresh rebuild starts with new development data. |
| Payment, identity, moderation, provider and managed cloud integrations | Supply approved accounts, configuration and secrets, and execute their acceptance tests. They stay disabled in the CPU profile. |
| LTX weights and independent human reviews | Licensed access and the previously requested reviewers remain external dependencies. |

Do not copy or commit `.data`, `.env`, `.venv`, `.tools`, databases, uploaded
media, model checkpoints or secret-store contents. The tooling recreates local
build outputs. Preserve existing installations and their private backups when
testing a fresh clone. Native image restoration preserves historical binaries;
some historical source recipes depend on unavailable local build contexts, so
bit-for-bit rebuilding every native image from source is not claimed.
