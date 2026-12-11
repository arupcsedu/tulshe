# Optional hashed Maya failure diagnostic

This additive option preserves the published observer and its 430-method CPU baseline. It provides the exact pure failure helper, an independent closed DTO reader, a UUID-explicit source-overlay generator and a compile-only build wrapper. It does not include a native resource operator or modify the main application/default GPU 4 route.

The helper emits only signed 32-bit errno or null, a nullable filename SHA256, an exception-class SHA256 and up to 24 hashed code frames with numeric line numbers. It traverses at most 1024 traceback entries, marks omitted data explicitly, and never reads exception messages, args, locals, chains, source lines or files. The independent reader verifies this closed shape and externally supplied input/adapter pins. It does not infer the failure's origin, successful inference or traversal completeness from the DTO alone.

The generator starts from the pinned published `prepare_overlay.py`. It verifies all 26 original application-source pins, applies the existing explicit device 0 placement derivative, then adds exactly nine prefixed helper nodes and one assignment in the existing child-error handler. A whole-module AST comparison proves the generation path, successful result, drain, cleanup and return logic remain identical. The 25 other source files remain byte-for-byte unchanged. No real device UUID is embedded in these sources.

Generate a separate private diagnostic overlay from the repository root:

```bash
python3 tools/cupti_maya/diagnostic-option/prepare_diagnostic_overlay.py \
  --project-root "$PWD" --gpu0-uuid "$GPU0_UUID" \
  --output-root "$WORK/maya-diagnostic-overlay"
```

The new private output parent must be owned with mode 0700. The generator writes a fresh 26-file project with mode 0600 and a manifest; it does not overwrite existing output or edit the original checkout. A supplied UUID changes the adapter digest. With the original installation's UUID supplied privately, this generator reproduced its separately reviewed diagnostic engine/adapter exactly; no native authority follows from that reproduction.

Reuse the authenticated SDK, CPython, OpenSSL, manifest and host Driver inputs described in the parent README. Compile the option with the same arguments as the parent build:

```bash
python3 tools/cupti_maya/diagnostic-option/build.py \
  --sdk "$WORK/sdk" \
  --python-sdk "$WORK/installed/python" \
  --crypto-library "$WORK/installed/crypto/libcrypto.so.3" \
  --manifest-root "$WORK/installed/manifests" \
  --project-root "$PWD" --gpu0-uuid "$GPU0_UUID" \
  --driver-library "$DRIVER_LIBRARY" \
  --output "$WORK/maya-diagnostic-build"
```

The wrapper requires the exact published parent builder. It reuses its authentication/compiler/dependency checks and adds its three generator/helper/build sources to the source map, producing 29 source pins and a fresh build identity. The compiled outputs are not run or loaded. The successful CPU rebuild established a maximum GLIBC requirement of 2.34 for this build; another installation must retain and review its own passive dependency/version reports and qualify any subsequent native execution separately.

The 54 additional CPU methods comprise 19 helper privacy/bounds tests, 21 independent DTO-reader tests, 10 overlay/AST/custody tests and 4 additive-build provenance tests. They are separate from the unchanged 430-method baseline:

```bash
export PYTHONDONTWRITEBYTECODE=1
export TULSHE_MAYA_TEST_PROJECT_ROOT="$PWD"
for test in test_failure_diagnostic.py test_failure_diagnostic_verification.py \
  test_diagnostic_overlay.py test_build.py; do
  python3 "tools/cupti_maya/diagnostic-option/$test" || exit 1
done
```

The tests use only synthetic exceptions, hashes and fake metadata paths. They do not import the application/model, load an extracted library, run a compiled target or contact Docker, a database, a foreign service or a GPU.

The optional diagnostic cannot turn a failed/cancelled result into a completed one, establish a whole request's GPU time, qualify media quality or validate operating cost. New source/input/build/operator provenance and a separately approved original native execution remain required. No models, requests, raw traces, audio, credentials, SDKs, libraries or caches are included in this option.
