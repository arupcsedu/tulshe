# Driver AutoFree and CUDA Runtime controls

This extension adds a driver captured-graph AutoFree control and two CUDA
Runtime controls. The six C/header/calibrator files are unchanged from their
reviewed implementations. The build scripts accept explicit SDK/output paths
and read ordinary owned0644 Git source; private outputs remain0600/0700.
Published wrapper verifiers pin the unchanged public base/v2 algorithms and use
their source reader for repository code while retaining strict0600 evidence.

```bash
python3 tools/cupti_control/profiles/autofree/build.py \
  --sdk "$PWD/.data/cupti-control/sdk" \
  --output "$PWD/.data/cupti-control/autofree-build"
python3 tools/cupti_control/profiles/runtime/build.py \
  --sdk "$PWD/.data/cupti-control/sdk" \
  --output "$PWD/.data/cupti-control/runtime-build"
```

Use the SDK extractor and operator custody described in the main control
README. Output parents must already be private0700 and outputs must be new.
The Python build entrypoints never execute their outputs or initialize CUDA.
The separately invoked calibrator performs GPU work under the operator wrapper.

| Profile | Binary mode | Known kernel executions | Verification entrypoint |
| --- | --- | ---: | --- |
| Driver captured AutoFree | `captured_graph` | 12 | `receipt_autofree.py` |
| Runtime eager | `eager` | 16 | `receipt_runtime.py` |
| Runtime captured AutoFree | `captured_graph` | 12 | `receipt_runtime.py` |

The wrappers retain the original closed expectations/root-run schemas and CLI:
`--receipt`, `--receipt-sha256`, `--expected`, `--expected-sha256`, `--root-run`,
`--root-run-sha256` and a new private `--output`. Root-run mode is the binary
mode in the table. An outer operator profile label never replaces that field.
AutoFree requires one successful instantiation with the named CUDA12.8 flag1.
Runtime controls additionally require exact version12080 callback budgets,
typed runtime/driver callbacks, one unambiguous context/correlation alias per
logical launch, global callback sequence checks, serial pair boundaries and a
confirmed context reset. These checks precede every original graph, loss,
drain, launch-count and independently recomputed interval-union check.

The original bounded native experiment completed12+16+12 executions on its
observed A100 with zero dropped records. All23 observed runtime enqueue API calls, including three capture-only kernel
definitions, used the nested-driver path with equal runtime/driver correlation
IDs. The
runtime-only and different-correlation alias paths have synthetic CPU tests;
they are not described as actual native coverage. All source receipts and
independent evaluations remain separate from a rebuilt checkout's authority.

A new machine/build needs fresh observed source, binary, library, image,
physical4 UUID, Driver API version, root custody and native records. Existing
published controls do not automatically qualify a new binary. No historical
host UUIDs, receipts, raw traces, SDK contents or credentials are included here.
All outputs retain `full_request_kernel_time_established=false`. These bounded
controls do not qualify Torch, Python/native teardown, a complete Maya request,
shared-batch attribution, actual operating costs or production model activation.

CPU tests generate records from source code rather than loading captured traces:

```bash
python3 -m pytest -q tools/cupti_control/test_receipt_autofree.py \
  tools/cupti_control/test_receipt_runtime.py \
  tools/cupti_control/test_profile_portability.py
```
