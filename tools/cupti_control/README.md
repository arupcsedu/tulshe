# CUDA12.8 control collector

The Python entrypoints rebuild and verify bounded CUPTI controls. They do not
activate a model, switch deployment profiles, launch CUDA work, or establish
production request costs. The separately invoked compiled calibrator performs
the bounded CUDA work under operator custody. Its C collector, header and
calibrator are unchanged from the
reviewed control implementation. A checkout or CPU build receives no historical
GPU qualification authority; qualify each new binary on its actual machine.

The control workload has eager16, multistream4×8, explicit graph3×4, captured
graph3×4, final-tail1, intentional record-loss32 and subscriber-conflict0 known
kernel executions. Positive controls require complete correlated records and
zero loss. Negative controls pass by refusing complete capture and kernel time.
Overlapping intervals are merged using integer nanoseconds. Whole model request
time, shared-batch attribution, power, billing and human quality remain separate.

## Obtain the pinned build inputs

Use Linux, Python3.11+, GCC13 and the exact local image below. Image loading is
covered by the repository's [rebuild handoff](../../docs/dev/rebuild-handoff-20261205.md).
No model weights or credentials are needed to extract SDK files or compile.
GPU execution additionally requires an A100, its driver and Docker GPU-device
support; these CPU tools do not install or configure them.

```text
sha256:b310712323d662b4e64ff4e9954635787067ee8c508f656553279c389196a4e6
```

Supply the full ID of an already stopped container from that exact image. A
new unused stopped source container can be created explicitly with Docker's
`create` command and `--network none --runtime runc --entrypoint /bin/true`.
Do not start it. The extractor itself implements only local Docker GET inspect
and archive operations. It refuses running containers and never starts, stops,
executes in, changes or removes one.

```bash
umask 077
mkdir -p .data/cupti-control
chmod 700 .data/cupti-control
python3 tools/cupti_control/extract_sdk.py \
  --container-id <full-stopped-container-ID> \
  --output "$PWD/.data/cupti-control/sdk"
python3 tools/cupti_control/build.py \
  --sdk "$PWD/.data/cupti-control/sdk" \
  --output "$PWD/.data/cupti-control/build"
```

Paths are explicit; another current directory works with absolute script and
argument paths. Output parents must be owned, canonical private0700 directories;
output directories must be new. An unknown or failed extraction/build preserves
its partial output for review rather than overwriting or silently retrying.

The extractor authenticates exact installed RECORD bytes and normalized RECORD
hashes for CUDA CUPTI12.8.90 and runtime12.8.90, plus the CUDA12.8 CRT header
subtree bundled with Triton3.4.0. It verifies51 CUPTI,105 runtime and160 header
entries:315 unique payloads because two records share one namespace file.
Selected paths, payload sizes and SHA256 values are checked before storage.
Archives are read as one regular file; links, device files, additional members
and traversal paths are rejected. Nothing is extracted with `extractall`.
Unselected Triton wheel script paths are never fetched.

SDK data, licenses and libraries stay in the private output. They are not
vendored into Git. The build verifies the SDK again, puts authenticated CUPTI
and runtime headers before the Triton CRT supplement, and checks CUDA12080
macros. The host CUDA13 SDK is never substituted. GCC compiles the code and
records source, compiler, SDK, binary and image hashes without loading CUDA or
executing the outputs. Local provenance changes can produce a new build ID;
this is rebuildability with explicit custody, not automatic byte identity.

## Qualification boundary

The calibrator binary accepts `--mode`, `--gpu4-uuid` and `--output`, with
`TULSHE_CUPTI_CALIBRATION_EXECUTE=GPU4_ONLY`. The UUID is supplied from the actual
physical4 observation on the target machine; no development-host UUID is in
these sources. Logical device0 must be that sole A100. Physical indices are not
assumed equal to Linux device minors.

The operator must independently hold deployment controller exclusion, close
admission to physical4, drain prior work, and retain authenticated private
lock/fault controls across the whole operation. The binary requires existing
owned regular0600 `/shared/gpu4.lock` and `/shared/gpu4.lock.poison`; it never
creates or clears them. It uses one CUPTI subscriber before its first CUDA call,
preallocated buffers, accumulated dropped-record reads, final synchronization,
flush and callback drain. Run neither Nsight nor torch/Kineto in the captured
process alongside this collector. Independent text work on physical0 may remain
running under its existing deployment custody.

Use an isolated operator-controlled execution wrapper running as the same
unprivileged UID that owns the lock and output files, with capabilities dropped.
It must pin the exact image, binary,
SDK and library, exposes only the actual physical4 UUID, disables egress, clears
preload/audit/injection variables, disables CUDA disk cache and preserves output
privacy. Only a private output directory and the exact lock file need writes.
The pinned image's CUPTI12.8 library must lead the library search; do not bind a
CUDA13 library. Confirm that the selected Docker runtime is actually installed;
this image works with GPU DeviceRequests and `runc`.

An external wrapper must enforce the reviewed finite campaign and drain budget.
The binary's180s alarm is a backstop, not an external hard watchdog. Unknown
create/start/exit/drain outcomes preserve the device fence and original evidence;
they never authorize a replay or automatic marker removal. This package does
not implement production lifecycle custody or fabricate a root-run record.

## Verify fresh private records

Freeze independent expectations from the new build manifest, actual runtime
image, actual physical4 UUID and independently observed numeric CUDA Driver API
version. The CUDA Driver API number differs from an `nvidia-smi` version string.
The separate operator custody record must bind the binary and native output
hashes, known exit0, no timeout/signal, fsynced output, physical4 pre/post UUIDs
and exclusive root custody. Its closed schema is enforced by `receipt.py`.

```bash
python3 tools/cupti_control/receipt_v2.py \
  --receipt <absolute-native-JSON> --receipt-sha256 <actual-SHA256> \
  --expected <absolute-expectations-JSON> --expected-sha256 <actual-SHA256> \
  --root-run <absolute-root-custody-JSON> --root-run-sha256 <actual-SHA256> \
  --output <new-absolute-private-verification-JSON>
```

Evidence must be owned, canonical regular0600 files and output parents0700.
Repository source may be owned0644 Git files and must not be writable by others;
its reader is deliberately separate from the evidence reader. The v2 verifier
pins the published v1 algorithm, retains its checks, and permits only an ordered
CREATED then CLONED refinement for the same authenticated resource identity.
It preserves the original record and any original v1 refusal. Graph definitions
are not execution events. Each node and replay must still join to actual
successful driver launches and numeric kernel activity.

Verifier success is unsigned technical custody evidence, not cryptographic
hardware attestation. A UUID or JSON boolean alone cannot prove a GPU run.
Every result keeps `full_request_kernel_time_established=false`; these controls
do not qualify a complete Maya or other production request.

## CPU tests

```bash
python3 -m pytest -q tools/cupti_control/test_receipt.py \
  tools/cupti_control/test_receipt_v2.py \
  tools/cupti_control/test_portability.py
```

Tests use synthetic records and ordinary temporary files. No raw captured
traces, SDK contents, compiled binaries, credentials or historical authority
files belong in this directory or Git.
