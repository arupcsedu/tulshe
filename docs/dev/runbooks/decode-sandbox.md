# Isolated upload and editorial decoding

`assets.probe`, `assets.validate_content`, editorial FFmpeg stages, supplier canonicalization and native conditioning normalization use `services.asset_processing.client`. They never fall back to a host codec. Model inference subsequently consumes canonical checked inputs inside its separately isolated model cell.

The cell receives only a read-only directory of generated file names and a bounded JSON request. It has no network, application environment, secrets, Docker socket or GPU. Each invocation uses its immutable local image ID, nonroot UID, read-only root, dropped capabilities, no-new-privileges, Docker seccomp, private IPC, one CPU, 64 processes, 512 MiB decode/1 GiB encode memory with no swap, 64 descriptors and a disposable noexec/nosuid/nodev scratch tmpfs. Scratch has a byte cap (output allowance plus 8 MiB) and 128 inodes; temporary files have a separate 16 MiB/128-inode tmpfs. The worker verifies cgroup v2, seccomp, capabilities, no-new-privileges, read-only mounts and loopback-only networking before parsing. A host watchdog kills and removes the whole container on cancellation or deadline. Complete FFmpeg decoding uses `-xerror`; Pillow verifies then loads every pixel. Results omit file names and embedded tags and use a bounded structured header plus a length- and SHA-256-checked output stream. Partial output never replaces its destination.

Limits are 32 staged files/512 MiB per operation; admitted uploads remain limited to 20 MiB, 4096×4096 and 16 million image pixels, 180 seconds, four media tracks, 96 kHz/eight channels and bounded frame rates/counts. The broker permits eight accepted requests; decoder execution uses four cross-process slots by default (`TULSHE_DECODE_CONCURRENCY`, 1–8). Request deadlines include slot waiting, copying and decoding. Place the broker under the supplied service resource limits and size host tmpfs for the configured concurrency.

## Build and pin

On Linux with Docker, cgroup v2, the checked-in `.tools/ffmpeg-7.0.2-amd64-static` binaries and DejaVu Sans installed:

```sh
.venv/bin/python -m infra.sandbox.build
```

The builder verifies exact SHA-256 hashes of both static executables, font and Pillow 12.0.0 wheel, uses a digest-pinned Python base, copies only those public files plus the worker into a fresh build directory, and builds with networking disabled. The public wheel is downloaded first only if absent from its cache; no model, tenant data or application credentials enter the build context. Runtime never pulls images. The resulting immutable image ID and source hashes are stored in private `.data/decode-runtime.json`. Rebuild/repin after worker, Dockerfile or font-policy changes. The image and exact codec revisions need separate vulnerability review and update qualification before a deployment; these tests establish confinement and local functionality, not codec security or production qualification.

## Host development and private deployment

CPU development defaults to `TULSHE_DECODE_MODE=host`; it still invokes the actual container, never host FFmpeg/Pillow. Nondevelopment profiles reject host mode and require a broker. The API container must not receive a Docker socket or Docker permissions.

Generate a broker token without printing it:

```sh
.venv/bin/python -c "from pathlib import Path; import os,secrets; p=Path('.data/decode-broker-token'); fd=os.open(p,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600); os.write(fd,secrets.token_hex(32).encode()); os.close(fd)"
```

Run the broker as a separate host workload with Docker permission and only its decoder pin, public source files and broker token. It imports no application configuration. It listens only on the specified Unix socket and disables access logs:

```sh
TULSHE_DECODE_BROKER_TOKEN_FILE=/run/tulshe-decode/token \
  .venv/bin/python -m services.asset_processing.broker --socket /run/tulshe-decode/broker.sock
```

Mount only that private socket directory and a read-only token file into the API/worker container; use matching socket UID permissions and a separate secret mount for the token. Set:

```text
TULSHE_DECODE_MODE=broker
TULSHE_DECODE_BROKER_SOCKET=/run/tulshe-decode/broker.sock
TULSHE_DECODE_BROKER_TOKEN_FILE=/run/tulshe-decode/token
```

The broker accepts authenticated fixed scan/probe/transcode methods with a framed bounded byte stream; caller host paths, raw argv, arbitrary methods and test actions are rejected. Transcoding uses a typed recipe allowlist rebuilt by the broker. A separate authenticated cancellation method kills a running task. `services.asset_processing.client.readiness()` actually checks the cell policy via the host runner or private broker and returns `ready`, `mode`, `image_id`, `policy`, or a bounded error code. Gate startup/readiness on it. No deployment or shared-service restart is performed by building/testing this packet.

## Verification and recovery

```sh
.venv/bin/python -W error::ResourceWarning -m unittest services.asset_processing.test_sandbox services.asset_processing.test_broker -v
```

The actual Docker tests cover all five media MIME types, full decoding/frame counts, corrupt/mismatched/bomb inputs, memory/disk/inode exhaustion, cancellation/deadline/no orphan containers, subsequent successful work, read-only input/root, seccomp/cgroups/no credentials/no GPU/no egress, caption rendering, concatenation and unchanged master PCM. They also use a real authenticated Unix socket for transcode/scan/probe, reject raw argv and host paths, test remote cancellation and reject nondevelopment host fallback. Existing editorial export tests additionally pass in a disposable SQL schema. Missing Docker, image, source pin or broker is an unavailable processor; repair it and retry the reserved operation. Inspect only bounded error codes. Never enable a host fallback or print parser stderr (file metadata can contain tenant text). To rotate the broker token, replace its private mounted file atomically and restart/reload its clients as necessary. Containers and tmpfs invocation directories clean up on all normal error/cancel paths; after host/process failure, remove only orphan names prefixed `tulshe-decode-` and private abandoned decoder tmpfs directories once no live operation owns them.
