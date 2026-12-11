# Driver shutdown lifecycle control

This tool rebuilds a fixed two-kernel Driver-only control. The main routine increments a device counter to 1 and registers its own ordinary `atexit` handler after the first GPU work. That handler increments the same counter to 2, synchronizes, reads it back and releases its owned resources before Driver shutdown. The early ELF destructor observes `cuCtxGetCurrent` status 4 (`CUDA_ERROR_DEINITIALIZED`) and performs only CUPTI activity/drop/drain and receipt work afterward. It does not synchronize or reset a dead Driver, modify Runtime-owned references, or interpose global `atexit`.

The [sanitized native summary](native-control-summary.json) records one actual A100 4 control: two kernels, readbacks 1→2, 214,432 ns interval union, zero drops and successful restoration with A100 0 preserved. The [source map](calibrated-source.json) pins all original calibrated C/H bytes and the public copies. Twelve files are byte-exact; the public early ELF source removes27 spaces from otherwise blank lines, with exact old/new hashes and line numbers recorded. Its nonblank bytes and line endings are preserved. This is a narrow lifecycle control. It establishes no Torch, Maya, whole application request, model quality, throughput, operating cost or fleet acceptance. The prior TinyTorch V3 ELF-finalizer witness failed with Driver status 4; its failure is preserved. This control alone does not turn that failed request into a pass. The separately forked public builder/verifier and each new machine still need fresh native qualification.

## Rebuild without running GPU code

Use Python3, GCC, binutils and a local Docker daemon. Obtain the exact stopped runtime image `sha256:b310712323d662b4e64ff4e9954635787067ee8c508f656553279c389196a4e6` and a root-installed NVIDIA Driver API library. No SDK, libraries, model weights, containers or binaries are included here. Do not substitute CUDA13 headers for the authenticated 12.8 ABI.

From the repository root, create a private existing output parent, select a real stopped container ID from that image and extract only the authenticated installed SDK files through the existing read-only extractor. A new container ID is allowed; its image and unchanged stopped epoch are checked. The extractor issues GETs, preserves the container and does not start it.

```sh
install -d -m700 "$PWD/.data/shutdown-rebuild"
python3 tools/cupti_control/extract_sdk.py --help
```

Use the extractor's `--container-id` and `--output` arguments with your stopped container ID and a new SDK directory inside that private parent. It verifies 315 unique installed CUPTI 12.8.90, Runtime headers and Triton CRT header files against their pinned wheel RECORDs. Then compile only:

```sh
python3 tools/cupti_shutdown/build.py \
  --sdk "$PWD/.data/shutdown-rebuild/sdk" \
  --driver-library /usr/lib/x86_64-linux-gnu/libcuda.so.1 \
  --output "$PWD/.data/shutdown-rebuild/build"
```

The output directory must be new with a canonical owner-private 0700 parent. The builder hashes the current source, compiler, authenticated SDK and system Driver link input, records every command and ELF dependency/version report, emits an executable 0700 entry and 0600 library, and never runs its outputs. Generated receipts and binaries belong outside Git. Linking is CPU-only and does not establish native acceptance.

## CPU verification

The numeric/full verifier cases need no SDK. The collector and actual-ELF lifecycle tests compile fake Driver/CUPTI implementations using authenticated headers; each executable checks its `DT_NEEDED` closure before it runs. They never load the extracted CUDA/CUPTI libraries.

```sh
export TULSHE_CUPTI_SDK="$PWD/.data/shutdown-rebuild/sdk"
python3 -B -m unittest discover -s tools/cupti_shutdown/independent -p 'test_shutdown*.py'
python3 -B -m unittest discover -s tools/cupti_shutdown/calibrator-cpu-tests -p 'test_calibrator.py'
python3 -B -m unittest discover -s tools/cupti_shutdown -p 'test_*.py'
```

The synthetic cases are code-generated numeric fixtures and are never hardware evidence. They cover unknown/duplicate/unmatched launches, timestamp and integer errors, drop reset accumulation, missing buffer/context/close proof, signals, interrupted publication and both early Driver shutdown and successful ordinary-atexit ordering.

## Fresh native acceptance

There is intentionally no resource operator or automatic native execution command in this portable tree. A qualified operator must independently review an isolated exact-image plan, actual single-device namespace, original source/build/SDK pins, fixed two-kernel budget, finite watchdog and root outcome. The calibrated executable expects `--mode main_plus_atexit --gpu4-uuid <actual approved UUID> --output <private output>` and an already-held parent device lock plus owned private markers. Its explicit opt-in is a gate, not authorization or an identity proof. Never point a test at another service's lock/fence or live workload.

The independent verifier accepts only 0600 owner-private numerical receipt, external expectations and actual root-run outcome files with explicit SHA256 inputs. Run `python3 tools/cupti_shutdown/independent/shutdown_verification.py --help` for that interface. Source files may be 0644 and are checked separately. A valid JSON receipt cannot override a nonzero process exit, timeout, signal, missing fsync, source drift, loss or unclosed ledger. Preserve failed attempts and original acknowledgments; never blindly resubmit an unknown result.

The current [CPU rebuild summary](cpu-rebuild-summary.json) records 146 passing methods: 101 numeric/full verifier, 34 fake-Driver ELF lifecycle and 11 collector/portability methods. The public fork compiled against the authenticated SDK with no output execution; maximum recorded GLIBC requirement is 2.34.
