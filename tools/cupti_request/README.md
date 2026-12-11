# Indexed Torch observer: ordinary atexit lifecycle control

This directory rebuilds the V4 TinyTorch lifecycle observer and its independent numeric verifier. The late GPU witness now registers its own ordinary `atexit` callback after Python returns. It performs its synchronized device readback and releases only its two owned observer references before CUDA Driver shutdown. The later ELF finalizer audits CPU state; the early observer records Driver status 4 and closes only CUPTI activity, loss and numeric ledgers. It does not synchronize or reset a dead Driver or release Runtime-owned references.

The [sanitized V4 native summary](native-control-summary-v4.json) records one actual A100 4 fixture: 32 indexed kernel activities, 92,831 ns interval union, zero drops, readbacks 16/17/0/12/1 and successful restoration preserving A100 0. The known workload has 29 Torch add operations plus one late increment. Two additional ordinary enqueues were retained and independently joined; they are not identified by guessed kernel names or discarded to force a total 30. Capture-time graph definitions are not executions.

This closes the fixed TinyTorch ordinary-atexit lifecycle gate. It establishes no whole stock-model request, Maya, useful model quality, representative throughput, operating cost or fleet acceptance. Full-request and model qualification remain false. The [earlier source rebuild artifact](../../artifacts/verification/local-completion-20261210/cupti-request-source-rebuild.json) and commit 8116b573 preserve the failed V3 Driver 4 attempt. V4 does not rewrite that failure. The [source map](native-v4-source-map.json) records all calibrated pins and whitespace-only public normalization; every fresh public build and machine still needs its own native qualification.

Source, tests and hash catalogs belong in Git. SDK files, extracted Python/OpenSSL libraries, build outputs, model weights, runtime caches, prompts, recordings and private receipts do not.

## Obtain exact compiler inputs without executing the image

The installed image must be `sha256:b310712323d662b4e64ff4e9954635787067ee8c508f656553279c389196a4e6`. Provision it through the project's approved image-bundle workflow, and supply the full ID of an already stopped container from that image. The extractors implement only Docker GET inspection/archive calls. They do not create, start, stop, remove or execute containers. A different container ID is valid when its exact image and stable stopped state/configuration match. Historical container-specific receipt hashes are not build authority.

Create a private `0700` parent directory and use fresh output paths:

```sh
python3 tools/cupti_control/extract_sdk.py --container-id FULL_STOPPED_ID --output /private/work/sdk
python3 tools/cupti_request/extract_inputs.py --container-id FULL_STOPPED_ID --output /private/work/inputs
```

The SDK extractor verifies installed CUDA 12.8.90 CUPTI/runtime RECORD hashes and the authenticated Triton 3.4.0 CRT header subset. The second extractor verifies the installed-image catalog: 192 Python/Torch/Conda payloads, OpenSSL's existing shared library, and two runtime manifests. The catalog describes exact installed bytes; it does not establish an upstream reproducible build or grant redistribution rights. Extracted files are private `0600` snapshots. The original image files are unchanged, including permissive original manifest modes.

## Compile without loading CUDA

Supply a root-owned, non-writable host NVIDIA Driver library for linking. Compilation uses authenticated 12.8 headers/libraries, never the host CUDA 13 toolkit. It records compiler, driver-link input, all source and payload hashes, commands, output modes and ELF metadata. It never runs the outputs.

```sh
python3 tools/cupti_request/build.py --sdk /private/work/sdk --python-sdk /private/work/inputs/python --driver-library /usr/lib/x86_64-linux-gnu/libcuda.so.1 --output /private/work/build
```

The executable is `0700`; shared libraries are `0600`. Source files may be normal Git `0644` files owned by the current user; group/world-writable source and substituted extracted payloads are refused. The build does not enable any application feature or create GPU authority.

## CPU checks

These tests compile and execute fake Driver/CUPTI collectors only after checking their ELF dependency closure. They never execute the extracted target libraries. Install pytest in the project's normal development environment, then run:

```sh
export TULSHE_CUPTI_SDK=/private/work/sdk
python3 -m pytest -q tools/cupti_request
```

The independent numeric journal reader accepts saved private receipts and never establishes successful native capture by itself. The separate `independent/torch_shutdown_verification.py` CLI joins the V4 receipt, external source/build/SDK expectations, actual root outcome and known-workload fixture. It requires owner-private 0600 evidence with explicit SHA256 inputs; normal 0644 source uses separate source custody checks. Unknown aliases, unmatched or duplicated kernel/graph activities, loss, reference drift, missing lifecycle phases, failed exits/signals/timeouts or source changes refuse acceptance. There is no magic total 30 kernel rule. Actual GPU execution requires a separately reviewed, owned operator with exact UUID/device checks, admission/fault custody, a finite external watchdog and recovery evidence. This directory supplies no automatic GPU execution command.

The [current CPU rebuild summary](cpu-rebuild-summary-v4.json) records317 methods:147 producer/fixture methods,11 existing installed-input/build IO methods,21 journal reader methods and138 independent V4 numeric/full verifier methods. A separate CLI control checks0644 source versus0600 evidence and no-overwrite behavior from another working directory. The current public source compiled without running outputs; its maximum recorded GLIBC requirement is2.34.
