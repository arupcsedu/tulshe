# Source-typed kernel and copy graph control

This control captures a fixed source graph with two kernels and one device copy,
then replays it four times. Driver queries of the three owned source nodes
crosscheck the captured kernel/copy creator bindings. Historical clone IDs remain
usable after their host handles are destroyed. Unassigned resource observations
stay untyped and cannot contribute an execution budget. Every executed kernel
and copy must join a known source role and replay; copy intervals are reported
separately from the kernel interval union.

The original A100 0 control passed with eight kernels, eight memory copies,
zero drops and readbacks 4/5. Its kernel union was 986,906 ns; the separate copy
union was 20,064 ns. The original text service was restored and A100 4's video
and foreign services retained their configurations and process epochs. See the
[scoped native evidence](../../artifacts/verification/local-completion-20261210/cupti-source-graph.json).
The previous failed attempts remain preserved. This fixed control establishes
no whole model request, representative concurrent workload, human quality,
actual operating cost or fleet acceptance.

All 13 calibrated C/header files are byte-exact copies. The portable build uses
the existing authenticated SDK helper; its new source and build identities are
distinct from the original native control. The independent verifier uses the
public source-custody reader and requires private evidence separately. See the
[source map](native-source-map.json) and [CPU rebuild summary](cpu-rebuild-summary.json).
Every new build requires its own native qualification.

## Extract compiler inputs and compile

Use an already stopped container from the exact image
`sha256:b310712323d662b4e64ff4e9954635787067ee8c508f656553279c389196a4e6`,
provisioned through the project's approved image-bundle workflow. The existing
extractor uses only Docker GET operations and authenticates the installed CUDA
12.8.90 CUPTI/runtime and Triton CRT payloads. It starts no container and loads
no CUDA library. Create an owned private `0700` parent and use fresh paths:

```sh
python3 tools/cupti_control/extract_sdk.py --container-id FULL_STOPPED_ID --output /private/work/sdk
python3 tools/cupti_source_graph/build.py --sdk /private/work/sdk --driver-library /usr/lib/x86_64-linux-gnu/libcuda.so.1 --output /private/work/build
```

The link input must be the root-owned, non-writable installed Driver library.
Compilation records source, compiler, SDK and output hashes plus passive ELF
metadata. It never runs the output. Repository source can be `0644`; extracted
inputs and evidence stay private. SDKs, binaries, raw receipts, host-specific
operators and credentials are excluded from Git.

## CPU checks and saved evidence

```sh
export TULSHE_CUPTI_TEST_SDK=/private/work/sdk
python3 -m pytest -q tools/cupti_source_graph
```

The 363 methods cover 127 producer/fake-Driver cases, 232 independent semantic
checks and four portable custody/privacy cases. Fake ELF dependency checks
precede test execution; the extracted target libraries are never executed.

`independent/mixed_verification.py` accepts `--receipt`, `--expected`,
`--root-run`, each with a corresponding `--…-sha256`, and a fresh `--output`.
Inputs must be canonical owner-private `0600` evidence. The verifier requires
source/build/SDK pins and an independently established native root outcome.
It performs CPU/file reads only and supplies no cryptographic origin proof.

Actual GPU execution requires a separately reviewed operator with the physical
GPU 0 UUID, canonical device/controller locks, admission and fault custody,
strict foreign-workload checks, a finite deadline, terminal/drain evidence and
explicit service restoration. The physical GPU 4 profiles retain their separate
qualification. This directory supplies compile and verification tools only.
