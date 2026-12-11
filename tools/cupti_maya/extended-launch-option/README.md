# Extended CUDA launch observation

This separate option extends the published [authenticated tool-metadata option](../toolmetadata-option/README.md). The earlier observer and all original failures remain unchanged. Building produces a new observer identity and a separate tiny native calibration executable; neither inherits native qualification from an earlier build or from synthetic CPU tests.

The latest tested source is `build_v5.py`, with the [independent v5 verifier](independent/README_v5.md). The [December 11 native report](../../../docs/dev/maya-extended-native-20261211.md) records its bounded GPU0 result and remaining limits. Earlier versions below retain their original policies and outcomes.

## Latest rebuild and CPU checks

Set `WORK`, `DRIVER_LIBRARY` and `GPU0_UUID` using the [parent instructions](../README.md). The output parent must be private and the output directory must be new.

```bash
export PYTHONDONTWRITEBYTECODE=1
python3 tools/cupti_maya/extended-launch-option/build_v5.py \
  --sdk "$WORK/sdk" --python-sdk "$WORK/installed/python" \
  --crypto-library "$WORK/installed/crypto/libcrypto.so.3" \
  --manifest-root "$WORK/installed/manifests" \
  --driver-library "$DRIVER_LIBRARY" --project-root "$PWD" \
  --gpu0-uuid "$GPU0_UUID" --output "$WORK/extended-v5"

export TULSHE_CUPTI_TEST_SDK="$WORK/sdk"
python3 tools/cupti_maya/extended-launch-option/test_collector_v5.py
python3 tools/cupti_maya/extended-launch-option/test_native_control_v5.py
python3 tools/cupti_maya/extended-launch-option/test_writer_schema_v5.py
python3 -m unittest discover \
  -s tools/cupti_maya/extended-launch-option/independent -p 'test_*.py'
```

This records 40 source inputs and builds four observer outputs plus a separate control without executing them. It substitutes the collector, creator, source-authority implementation and source-authority header; the request index is unchanged. The C writer/schema test compares actual libc-only fake-API output with the independent closed schema in three supported variants.

For a control-only rebuild, `build_control_v5.py` accepts `--sdk`, `--driver-library`, `--observer-build`, `--observer-build-sha256` and a fresh `--output`. The pinned observer manifest supplies authenticated compiler/SDK/Driver input identities; no observer or model is compiled or executed by this helper. The resulting control exposes `paired`, `captured_driver`, `captured_runtime` and `captured_memset_kernel`; each fresh build requires its own bounded native observations and matching independent proofs.

Licensed SDKs, generated binaries, model weights, private request/output data and raw captures stay outside Git. Compilation and CPU checks do not authorize a native resource lifecycle. The controller, admission fence, exact device ownership and restoration checks described below remain required.

## Preserved original option

The following original policy and `build.py` remain rebuildable. The additive `build_v3.py` policy described at the end adds separately calibrated captured Driver 652 sources.

The model observer admits ordinary Driver `cuLaunchKernelEx` (callback 652) only with a non-null configuration/function, positive grid/block dimensions, at most 1024 threads per block and zero launch attributes. CUDA specifies that the attribute pointer is ignored when its count is zero; a non-null pointer therefore remains admissible in that case. Nonzero attributes, per-thread stream variants and captured extended launches are refused. No cooperative, cluster or programmatic launch policy is inferred.

Driver entry/exit must match context, correlation, stream, configuration, function and argument-vector identities. Opaque pointers are compared only inside the process and never exported. Runtime `cudaLaunchKernelExC` (callback 430) additionally requires one closed nested Driver 652 frame with the same context, stream, configuration, correlation and successful returns. This is a narrow policy awaiting its own external native calibration. An actual different Runtime/Driver pattern must be preserved and independently qualified before changing the policy.

The distinct receipt schema is `tulshe-cupti-indexed-maya-source-gpu0-extended-v1`. Every launch retains the original 17 fields and adds `launch_config`, `runtime_result` and `driver_entry_sequence`. Legacy launch configurations are null and their new Driver-entry sequence is zero. Every kernel adds its actual CUPTI `execution_config` geometry. An ordinary extended launch's grid, block and dynamic shared-memory values must agree with its actual activity. The signed CUPTI dynamic shared-memory field is preserved; any negative value is refused, including on a legacy launch. A bounded numeric index performs this join; there is no quadratic scan over launch and kernel ledgers.

Unrecognized activity kinds still refuse acceptance. Their numeric values are retained in the receipt and in technical diagnostic 4401, once per distinct kind, within the existing quotas. Diagnostic 4402 records a refused nonzero attribute count. No new activity-kind whitelist is introduced. In particular, CUPTI 12.8's internal-launch API kind 48 remains distinct from a supported public Driver callback.

## Build and CPU controls

Use the authenticated SDK, installed CPython/OpenSSL/runtime manifests and host Driver inputs from the [parent build instructions](../README.md). The build wrapper snapshots the parent source closure privately, substitutes only the collector, retains the authenticated PTXAS version-cache overlay and records all option inputs. Target outputs are linked and inspected, never loaded or run by the builder.

```bash
python3 tools/cupti_maya/extended-launch-option/build.py \
  --sdk "$WORK/sdk" \
  --python-sdk "$WORK/installed/python" \
  --crypto-library "$WORK/installed/crypto/libcrypto.so.3" \
  --manifest-root "$WORK/installed/manifests" \
  --driver-library "$DRIVER_LIBRARY" \
  --project-root "$PWD" --gpu0-uuid "$GPU0_UUID" \
  --output "$WORK/extended-build"
```

The four observer outputs retain their original dependency boundary; the early observer has no CUDA Runtime dependency. The separate `extended_launch_control` executable intentionally links the pinned Runtime, CUPTI and Driver libraries. It uses documented `cudaLibraryLoadData` / `cudaLibraryGetKernel` APIs and the documented `cudaKernel_t` conversion for `cudaLaunchKernelExC`; it needs neither NVCC nor undocumented kernel registration.

```bash
export PYTHONDONTWRITEBYTECODE=1
export TULSHE_CUPTI_TEST_SDK="$WORK/sdk"
python3 tools/cupti_maya/extended-launch-option/test_extended_collector.py
python3 tools/cupti_maya/extended-launch-option/test_native_control_source.py
python3 tools/cupti_maya/extended-launch-option/test_build.py
```

The 12 collector and five control-helper methods compile only owned fake-API/helper executables with libc as their sole shared-library dependency. The control-helper linker discards all unused native functions. Tests do not load a target GPU library, start a native calibration or import a model. Separate independent controls live in `independent/`.

## Native calibration boundary

The root operator must establish a fresh finite hardware/controller/admission/namespace/input scope before executing any target binary. This source package supplies no resource-lifecycle operator or blanket native authority. Only physical A100 0 is eligible for this control; physical A100 4 and other services must remain unchanged.

The control's exact arguments are:

```text
--route paired|captured_driver --expected-uuid FULL_GPU0_UUID --output /out/control.json
```

It also requires private PID 1, `TULSHE_EXTENDED_CALIBRATION_GPU0=1`, `CUDA_VISIBLE_DEVICES=0`, one exposed A100 SM80 device and an exact Driver UUID match. The output directory must be owned by the container user and mode 0700. Output creation is exclusive, mode 0600, without following a final symlink. The control does not acquire the GPU lock itself; the independently reviewed host keeper must retain its owned exclusive lock for the whole control lifecycle.

`paired` executes one original tiny PTX Driver extended launch, then one Runtime extended launch, synchronizes and reads back the exact scalar values 11 and 22. `captured_driver` records a captured extended launch, independently queries the resulting node type after capture, instantiates and replays the graph once, and reads back 33. That latter route supplies observations for a future creator policy; the current model observer still refuses captured extended launches.

The raw schema `tulshe-cupti-extended-launch-control-raw-v1` exports bounded pointer-free callback, activity, resource, node-query, call-result, readback, drop and closure ledgers. Driver 307/652 and Runtime 211/430 configurations remain their actual numeric IDs. Callback sites retain CUPTI's native values, enter 0 and exit 1. Unknown Runtime return types remain null rather than exposing a pointer; known launch returns and explicitly invoked API results retain actual statuses. API activities of internal kind 48 are recorded separately with no public callback authority. The recorder emits no `passed` assertion; source, binary, SDK, image and actual run identities must be joined externally.

Calibration closes its subscription and buffers before receipt output. It releases only its own primary-context reference and never resets a context. It does not claim full-process GPU measurement: Runtime destructors can still run after the control's recorded scope. Whole-request Maya acceptance still requires the full early/late observer lifecycle, successful stock output and independent receipt verification after an accepted native calibration.

## Additive captured Driver policy

`build_v3.py` creates a fresh 39-file source closure, substituting only `collector_v3.c`, `creator_provenance_v3.c` and `source_authority_v3.c` for their corresponding original compilation units. Its other compilation, authentication and dependency checks match `build.py`. Use the same arguments with a fresh output directory; no target output is executed during compilation.

This policy has receipt schema `tulshe-cupti-indexed-maya-source-gpu0-extended-v2` and creator policy `captured_driver_307_652_kernel_281_memcpy`. The 20 launch fields and 10 kernel fields retain the original extended shape. Captured Driver 652 is admitted only with zero attributes, one exact closed creator frame and its Created resource strictly inside that frame. Creator context, stream, correlation, thread and entry/exit sequences must match the recorded launch. Historical graph clones retain that original source; replay activity geometry must match the source launch configuration even though replay and creator correlations differ. The source-authority derivative adds only Driver 652 to the kernel-creator predicate and preserves the original graph, clone and ordering rules.

The separate native controls establish the ordinary Runtime 430 / nested Driver 652 pattern and the captured Driver 652 kernel-node pattern. Native CUPTI exports the outer Runtime API activity for the nested pair; its closed numeric callbacks remain required even when no separate nested Driver API activity is exported. Independent model verification must pin both accepted calibration proofs to the actual SDK, hardware, runtime and source/build closure. CPU fixtures alone supply no native acceptance.

Captured Runtime 430 is still refused: the captured control exercises Driver 652 directly and does not qualify that additional composition. Nonzero attributes, unsupported callback variants, unknown activity kinds and incomplete resource or callback lifecycles retain their refusal behavior. Runtime 430 entry/exit additionally compares context UID and its internal opaque context handle, without exporting pointers or adding CUPTI queries.

`test_collector_v3.py` adds nine CPU-only methods covering the captured source/launch join, historical-clone geometry, a Created resource outside its creator frame, missing or failed closure, Runtime context mutations and the unsupported captured Runtime combination. Its fake-API binary has only libc as a shared dependency and performs no GPU calls. Keep the original collector/control tests for the preserved original build alongside these additive controls.

## Separate captured Runtime control

`native_control_v4.c` preserves the original control and adds the `captured_runtime` route. It uses the same exact CLI, native placement opt-in and raw-v1 field shape. The new route loads the original PTX through the documented Runtime library APIs before capture, captures one Runtime 430 launch, independently queries the resulting node type, instantiates and replays it once, then reads back 33. Its original `paired` and `captured_driver` routes remain available in the new source; the original control source remains unchanged.

`test_native_control_v4.py` exercises this capture helper through fake API implementations linked only against libc. Its nine methods check operation order, zero-attribute configuration, one launch, original Driver behavior, early refusal on each failed return, raw writer custody and existing helper checks. These CPU controls do not qualify the new native Runtime/Driver pairing. Native observation and a separate independent proof are required before a model observer can admit captured Runtime 430.

## Additive Runtime capture and copy-kind diagnostics

`collector_v4.c` uses receipt schema `tulshe-cupti-indexed-maya-source-gpu0-extended-v3`. It retains the captured Driver policy, launch/kernel row shapes and all closed source and geometry joins. Captured Runtime 430 additionally requires its own accepted native calibration proof, which establishes the nested Driver 652, Created resource, independently queried kernel node, historical clone, replay and readback. The independently checked callback OS thread IDs and CUPTI API thread IDs belong to separate namespaces.

The receipt adds only `excluded_memcpy_activity_records`, a diagnostic count bounded at 524288. The observer reads CUPTI's base kind for incidental kind-1 memory-copy records and excludes them from kernel timing. It reads no copy payload, retains no copy interval, enables no additional activity and grants no copy-role or complete-copy-coverage authority. Therefore `copy_activity_collected` remains false and `copy_intervals_excluded_from_kernel_union` remains true. Other unknown kinds, including internal-launch API kind 48, still cause refusal.

`test_collector_v4.py` provides 14 CPU methods. A guard-page fixture exposes only the base activity kind, while exact-bound and overflow fixtures check the diagnostic quota. These controls also check unchanged kernel union/source roles, the newly calibrated captured Runtime frame and the retained refusal of unknown kinds. Native model acceptance still needs a fresh build, full observer lifecycle and independent verification bound to all three calibration proofs.

## Captured memset sources

`native_control_v5.c` adds the separate `captured_memset_kernel` control. It captures one Driver 216 byte fill and one original PTX kernel into separate owned four-byte allocations, queries both source node types after capture, replays the graph once and independently reads back 33 and `0x21212121`. The raw-v1 shape remains unchanged. Driver 216 records retain their actual stream and successful return while their kernel-launch configuration stays null. Its 15 CPU helper methods test the new operation sequence, separate destinations, query failures and callback fields without GPU libraries.

The additive model files `collector_v5.c`, `creator_provenance_v5.c` and `source_authority_v5.c` / `.h` use receipt schema `tulshe-cupti-indexed-maya-source-gpu0-extended-v4` and creator policy `captured_driver_307_652_kernel_281_memcpy_216_memset`. A separately accepted native query control establishes captured Driver 216 as source node type 2. That role remains explicit through historical clones and is excluded from the kernel budget. Source-graph counts distinguish kernels, copies and memsets; the unchanged request index receives its existing kernel boolean. Raw Created callback types supply no type authority.

The 19 methods in `test_collector_v5.py` check type-2 source/clone provenance, unchanged kernel timing and budget, missing or incorrect creator frames, and rejection of kernel activity targeting a memset source. Activity kind 2 still causes refusal: source-node qualification adds no activity whitelist or memory-operation timing. All prior sources and receipt schemas remain preserved. Native model acceptance requires all four independently pinned calibration proofs and a fresh complete observer run.
