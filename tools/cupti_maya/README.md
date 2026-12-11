# Maya source-graph observer

This directory contains the isolated physical GPU 0 Maya observer, its ordinary-atexit diagnostic witness, source-overlay generator, and independent numeric verifier. It does not change the application's default physical GPU 4 Maya route.

The latest [extended-launch/memset option](extended-launch-option/README.md) passed a separate bounded native GPU0 run with completed audio, closed source/creator/clone joins and zero reported drops. Its [report](../../docs/dev/maya-extended-native-20261211.md) records the exact scope and remaining acceptance. Start with that option for the current tested source; prior versions remain preserved.

The baseline public build is **compile-only**. Its outputs have not been executed. The CPU corpus covers 192 producer/helper methods, 200 independent-verifier methods, 28 placement-overlay methods and 10 portability methods (430 total). The already published installed-input helper tests add 11 separate methods. CPU success does not qualify a Maya model result, whole-process GPU work, operating costs or a new installation.

The observer admits closed captured Driver 307 kernel and 281 DtoD creator frames, source-graph membership and historical clone lineage. Every observed kernel must join a supported enqueue and exact execution budget. Raw resource node types and opaque handles do not supply type authority. Unassigned resources remain untyped; an actual kernel using one is refused. Copy activity is not collected and copy intervals are excluded from kernel time. Unsupported callbacks, alias patterns, missing activities, drops, source mutations, lifecycle failures and unproved finalization invalidate the measurement.

The 23 C/H algorithms derive from the private source-reviewed candidate. 159 trailing-space bytes on 159 lines in three C files were removed for the public copy; [native-source-map.json](native-source-map.json) records every original and public digest. The private originals are retained. Fresh public source/build identities are independent of the historical private build and inherit no native authority.

## Compiler inputs

Use an already stopped container of the exact image pinned by the approved extractors. These GET-only commands accept a new full container ID when the immutable image and installed payloads match. They do not create, start, stop or modify a container. No model weights, SDKs, shared libraries, caches, input requests, raw traces or generated audio are included in Git.

```bash
umask 077
mkdir -m 700 "$WORK"
python3 tools/cupti_control/extract_sdk.py \
  --container-id "$STOPPED_CONTAINER_ID" --output "$WORK/sdk"
python3 tools/cupti_request/extract_inputs.py \
  --container-id "$STOPPED_CONTAINER_ID" --output "$WORK/installed"
```

The first extractor authenticates the installed CUPTI 12.8.90, Runtime 12.8 and Triton CRT header/library closure. The second authenticates 192 installed CPython files, the image's OpenSSL library and its two Maya runtime manifests. Payloads are authenticated against the approved installed-input catalog; another host's historical extraction-receipt hash is not required. Preserve the extraction provenance and 0600 file permissions.

## Rebuild

Run from the repository root. `DRIVER_LIBRARY` must name a root-owned, immutable host NVIDIA Driver API library. `GPU0_UUID` must identify the separately approved physical GPU 0; no real device UUID is embedded in these public sources.

```bash
python3 tools/cupti_maya/build.py \
  --sdk "$WORK/sdk" \
  --python-sdk "$WORK/installed/python" \
  --crypto-library "$WORK/installed/crypto/libcrypto.so.3" \
  --manifest-root "$WORK/installed/manifests" \
  --project-root "$PWD" --gpu0-uuid "$GPU0_UUID" \
  --driver-library "$DRIVER_LIBRARY" --output "$WORK/maya-build"
```

The builder verifies the exact 26 original application-source pins in [stock-source-inputs.json](stock-source-inputs.json), generates the placement-only engine derivative, and snapshots all 26 files privately. It never writes the original application files. The one changed engine uses `/shared/gpu0.lock`, reports physical GPU 0, and requires the explicit benchmark opt-in. The 25 other source files remain byte-for-byte unchanged. AST comparison removes exactly the three added scope calls, scope function and placement constants to prove the original remaining logic is identical.

`build.json` records fresh source/build/input/compiler/output identities and passive ELF dependency/version information. The early observer links Driver+CUPTI+OpenSSL, the late witness depends explicitly on the early observer, and neither DSO has a Runtime dependency. The entry and source preflight are 0700; libraries and source snapshots are 0600. No compiled output or extracted library is loaded by the build.

To generate just the source overlay:

```bash
python3 tools/cupti_maya/prepare_overlay.py \
  --project-root "$PWD" --gpu0-uuid "$GPU0_UUID" \
  --output-root "$WORK/maya-overlay"
```

The generated adapter digest includes the supplied UUID guard. A different host UUID therefore creates a different adapter digest. The generator was separately checked to reproduce the original reviewed adapter 457ccd when supplied that installation's original UUID; no original UUID is published here.

## CPU tests

These execute only inspected fake-API executables with libc-only dependencies, plus the inspected host OpenSSL substitute for input-custody tests. They never execute an extracted target library, import Torch/Maya, or contact Docker, a database, the application or a GPU.

```bash
export TULSHE_CUPTI_TEST_SDK="$WORK/sdk"
export PYTHONDONTWRITEBYTECODE=1
for test in \
  test_collector_cpu.py test_creator_provenance.py test_source_authority.py \
  fixtures/test_late_witness.py input-cpu/test_input_custody.py \
  independent/test_maya_verification.py test_overlay.py test_portability.py; do
  python3 "tools/cupti_maya/$test" || exit 1
done
```

The synthetic numeric fixture is generated inside Python source. It has a fake all-zero UUID and synthetic process/namespace/clock metadata; it is not a captured request or native proof. The independent verifier's CLI accepts externally pinned 0600 receipt/expectation/outcome/input-expectation files. Git source files may be 0644; evidence remains private and output creation is exclusive.

## Native boundary

The [optional failure diagnostic](diagnostic-option/README.md) adds bounded errno
and hashed traceback metadata to the existing child-error result. Its 54 CPU
tests are separate from the unchanged 430-method baseline. Its source generator
and compile-only builder retain fresh identities and no inherited native pass.

A new native campaign requires separate review of source calibration, actual hardware identity, exclusive physical-device custody, canonical admission/controller/poison handoff, immutable code/input/assets, approved read-only weights, a private writable cache clone, finite resource limits and original one-shot acknowledgements. The child acquires its own canonical GPU 0 lock after the parent releases its OFD; the parent retains controller/admission/poison custody and may reacquire only after a known terminal state and GPU drain. Preserve GPU 4 and unrelated workloads throughout. No resource-lifecycle operator is included in this public package.

The model-associated union includes initialization and cleanup enqueues and separately identifies the diagnostic witness. It does not establish whole-process or total physical GPU work. A valid numeric receipt alone does not establish audio quality, deployment acceptance, invoices, PUE or actual cost. Model-native outcome acceptance remains separate from this CPU rebuild summary. The first actual private model attempt failed with `PermissionError` and produced no audio; its clean partial kernel trace does not qualify a completed model request. See the [preserved failure evidence](../../artifacts/verification/local-completion-20261211/maya-permission-failure.json).
