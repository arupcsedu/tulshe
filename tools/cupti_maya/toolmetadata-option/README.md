# Authenticated PTXAS version cache

This option addresses two subprocess-based version queries in the exact installed
Triton package used by the Maya observer. It returns the authenticated PTXAS
`--version` bytes for those queries through two module-local bindings. The global
Python subprocess module, every other command and the observer's process
restriction remain unchanged. A genuine compiler invocation still follows the
original path and can be refused by that restriction.

The catalog applies only to the pinned Maya image, PTXAS binary and installed
Triton source hashes. Its 213-byte stdout reports release 12.8 / V12.8.93; stderr
was empty in the original CPU-only query. The helper rechecks the exact
root-owned, nonwritable binary and both installed source files before serving
the version bytes. A self-consistent replacement catalog does not qualify.

The generator extends the published [diagnostic option](../diagnostic-option/README.md).
It adds exactly 15 prefixed helper nodes, the catalog literal and one initializer
immediately before model code-path insertion in `_generate`. Whole-module AST
comparison restores the diagnostic engine after removing only those additions.
The other 25 files remain byte-for-byte identical. Existing generation arguments,
failure diagnostics, successful results, drain and cleanup logic remain intact.
Platform detection and compiler-cache selection are not changed.

The published 430-method observer baseline and 54-method diagnostic option remain
unchanged. This option adds 32 CPU methods: 8 facade controls, 8 safe probe controls,
12 overlay/custody controls and 4 build controls. The probe tests run only owned
host-Python fixtures, never the installed PTXAS executable. No test imports the
application, installed Triton, a model or CUDA.

## Source overlay and rebuild

Use an owned mode-0700 work directory outside the checkout. Supply the separately
approved full physical GPU 0 UUID explicitly; these sources contain no real UUID.

```bash
umask 077
mkdir -m 700 "$TULSHE_MAYA_WORK"
python3 tools/cupti_maya/toolmetadata-option/prepare_toolmetadata_overlay.py \
  --project-root "$PWD" --gpu0-uuid "$GPU0_UUID" \
  --output-root "$TULSHE_MAYA_WORK/toolmetadata-overlay"
```

The output is a new private 26-file project and manifest. Existing outputs are
never adopted or overwritten. With the original installation's UUID supplied
privately, the generator reproduced its reviewed D5 engine and adapter exactly.
A different UUID produces a different source adapter.

Reuse the authenticated SDK, CPython, OpenSSL, runtime manifests and host Driver
inputs described in the [parent build instructions](../README.md):

```bash
python3 tools/cupti_maya/toolmetadata-option/build.py \
  --sdk "$TULSHE_MAYA_WORK/sdk" \
  --python-sdk "$TULSHE_MAYA_WORK/installed/python" \
  --crypto-library "$TULSHE_MAYA_WORK/installed/crypto/libcrypto.so.3" \
  --manifest-root "$TULSHE_MAYA_WORK/installed/manifests" \
  --project-root "$PWD" --gpu0-uuid "$GPU0_UUID" \
  --driver-library "$DRIVER_LIBRARY" \
  --output "$TULSHE_MAYA_WORK/toolmetadata-build"
```

The wrapper requires the exact published diagnostic builder, retaining its
authenticated compiler/dependency checks. Its source map has 34 files, including
the five option inputs. The fresh compile-only rebuild passed with a maximum
GLIBC requirement of 2.34. Its four output binaries were neither loaded nor run.
Their source and build identities inherit no native qualification.

```bash
export PYTHONDONTWRITEBYTECODE=1
export TULSHE_MAYA_TEST_PROJECT_ROOT="$PWD"
for test in test_tool_version_facade.py test_probe.py \
  test_toolmetadata_overlay.py test_build.py; do
  python3 "tools/cupti_maya/toolmetadata-option/$test" || exit 1
done
```

## CPU-only catalog revalidation

The exact probe source is included for another installation to inspect and run
once in the pinned image. It authenticates the tool before and after one bounded
five-second version query, caps combined stdout/stderr at 16 KiB and reaps only
its own child on failure. It refuses GPU/injection environment settings before
creating that child. The image's libraries, tool and models are not included in Git.

Set a fresh `TULSHE_CPU_PROBE_CONTAINER` name and preserve the original output and
container for inspection. This recipe grants no GPU devices and mounts only the
read-only probe source:

```bash
docker run --name "$TULSHE_CPU_PROBE_CONTAINER" \
  --runtime runc --network none --read-only \
  --cap-drop ALL --security-opt no-new-privileges:true \
  --memory 512m --memory-swap 512m --pids-limit 16 --cpus 1 \
  --user "$(id -u):$(id -g)" \
  --env NVIDIA_VISIBLE_DEVICES=void --env CUDA_VISIBLE_DEVICES= \
  --env LD_PRELOAD= --env LD_AUDIT= \
  --env CUDA_INJECTION64_PATH= --env CUPTI_INJECTION64_PATH= \
  --mount "type=bind,source=$PWD/tools/cupti_maya/toolmetadata-option/probe.py,target=/probe.py,readonly" \
  --entrypoint /opt/conda/bin/python3 \
  sha256:b310712323d662b4e64ff4e9954635787067ee8c508f656553279c389196a4e6 \
  -I -S -B /probe.py > "$TULSHE_MAYA_WORK/ptxas-version-observation.json"
```

A successful observation must retain the binary hash and size, empty stderr and
exact stdout hash `fa907b5b2170c6af98f25e6f8e79e2d273b0985f604c905a42f2a6607a284912`.
Preserve unknown or failed operations rather than assuming the command did not
run. The catalog establishes only these tool-version facts. Another machine still
needs its own hardware, placement, source/input, custody and original native
result verification. This source package supplies no resource-lifecycle operator,
completed model result, full-request GPU-time acceptance, human evaluation or
actual operating-cost claim.
