# Indexed request observer: diagnostic source

This directory contains the indexed observer, CPython entry, numeric journal and small Torch/late-work fixtures used to diagnose process shutdown. It is a diagnostic tool. The current full-process fixture completed its Torch readbacks, then failed because CUDA Driver calls in ELF finalization returned `CUDA_ERROR_DEINITIALIZED` (4). Full-request GPU time and model-request qualification remain false. Rebuilding these sources does not confer qualification. The separate Driver shutdown control investigates the required lifecycle fix.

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

The independent numeric journal reader accepts saved private receipts and never establishes successful native capture by itself. Actual GPU execution requires a separately reviewed, owned operator with exact UUID/device checks, admission/fault custody, a finite external watchdog and recovery evidence. This directory supplies no automatic GPU execution command.
