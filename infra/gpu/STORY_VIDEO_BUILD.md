# Build the exact prompt-video source layers

`story_video_build.py` builds source-only layers over two already restored
immutable package/source images. It installs no packages, downloads no models,
attaches no GPU and changes no running cell or application configuration.

| Capability | Immutable base image config ID | Python |
| --- | --- | --- |
| `video-ltx25` | `sha256:9cd4f8e6b28cf34fcdfb86b0717ae2335ad057654483fac60d5fb6c9673be906` | `/opt/ltx/bin/python` |
| `video-wan22` | `sha256:811797587d5dba4bf5570019f3ea0a89a6f1bfb2b770c4462ee2fe72486012ff` | `/opt/wan/bin/python` |

Restore the exact LTX/WAN base tags from their rebuild procedure before running
the builder. A matching tag without the correct image ID is refused. The base
already contains the clean upstream checkout, Python environment, CUDA kernels,
FFmpeg and safe-directory Git configuration. The only new build payload is
public `services/` code. Credentials, model snapshots and private configuration
remain outside the context and image.

Freeze all files in `story_video_spec.source_digest()` before either build.
Use a new private build directory each time; an existing area is never adopted
or overwritten. Retain failed contexts/logs and choose a fresh area for a
corrected source build.

```bash
umask 077
.venv/bin/python -B infra/gpu/story_video_build.py \
  --capability video-ltx25 \
  --area /raid/arup/tulshe/.data/story-build-new-ltx \
  --models /raid/arup/.cache/tulshe-models/LTX-2.5-49b093a3

.venv/bin/python -B infra/gpu/story_video_build.py \
  --capability video-wan22 \
  --area /raid/arup/tulshe/.data/story-build-new-wan \
  --models /raid/arup/.cache/tulshe-models/Wan2.2-TI2V-5B/921dbaf3f1674a56f47e83fb80a34bac8a8f203e
```

The builder checks the base ID, uses `docker build --pull=false --network=none`,
and verifies the resulting base-layer prefix, labels, work directory, entrypoint
and exact CPU command. Every verification container has no network, an empty
CUDA visibility setting, `NVIDIA_VISIBLE_DEVICES=void`, no GPU request or
credential mount, a read-only filesystem, four CPUs and 12 GiB RAM. The model
directory, when supplied, is the only additional read-only mount.

CPU verification checks package compatibility, the source digest inside the
built image, and optionally every component hash plus clean upstream revision.
No model is instantiated. An operator should supply `--models` for the full
source/weight gate; omitting it establishes package/source readiness only.

The output `image-readiness.json` has the closed schema
`story-video-image-readiness-v1`: capability, immutable image/base IDs, source
digest, upstream Git revision, checkpoint digest and `cpu_package_ready:true`.
This receipt authorizes no model activation or quality assertion. The separate
stopped installer, matched main configuration/inventory and actual native web
verification remain necessary.

Build the second capability only from the same frozen source closure. A source
change during a build prevents readiness publication; a later change requires
new images/receipts and a coherently refreshed inventory rather than editing an
old receipt. The original audio-only LTX and S2V WAN images remain unchanged.
