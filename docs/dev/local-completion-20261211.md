# Local implementation and acceptance — December 11, 2026

This continues the [December 10 record](local-completion-20261210.md). Native
verification remains restricted to physical A100s 0 and 4.

The Maya observer now has a portable [source and rebuild package](../../tools/cupti_maya/README.md),
including the physical GPU 0 source-overlay generator, process boundary,
source/creator indexing, late diagnostic witness and independent verifier.
Its 430 CPU tests and fresh compile-only rebuild passed. Four output binaries
were built without execution; their maximum GLIBC requirement is 2.34. The
source map records 159 trailing-space bytes removed from three C files.
These new binaries inherit no native qualification.

The first actual private Maya attempt failed with `PermissionError` and produced
no audio. Its process exited zero after a confirmed CUDA drain; the independent
acceptance check correctly refused a model pass. The preserved partial trace
contains 993 kernels, including one late diagnostic witness, with zero drops or
collector errors. Both owned observer references were released, Driver shutdown
was observed and the text service was restored. The original error has no
recorded errno or traceback, so its precise cause remains unproved. See the
[failure evidence](../../artifacts/verification/local-completion-20261211/maya-permission-failure.json).

Installed Triton source inspection identified a subprocess-based driver lookup
before the compiled-module cache check. A separate controlled configuration
supplies the driver-library path explicitly. It retains the same fixed workload
and preserves the failed original. A preparation was never dispatched because
an unrelated GPU 4 service was externally replaced. A new bounded namespace
observation confirmed GPU 0 was inaccessible to that replacement; canonical
recovery restored the text service and retired only the original owned markers.
The external service change is recorded explicitly.

The subsequent actual explicit-path experiment also failed with `PermissionError`
and no audio. Its separate 993-kernel trace had zero drops and a 16,205,160 ns
interval union. It did not resolve the model failure. Both actual attempts remain
failed; the interrupted preparation contributed no inference. The text service,
then-current foreign services and financial bookends were reconciled after each
restoration.

A third, separate diagnostic attempt recorded errno 1 and 24 hashed frames,
with no audio. Joining those frames to the authenticated installed source
identified PTXAS version discovery: Triton resolves its tool descriptor, invokes
`subprocess.check_output([path, '--version'])`, and CPython's `_fork_exec` raises
`PermissionError` under the retained process restriction. This establishes the
third attempt's fault location; it does not retrospectively establish the first
two failures' causes or prove a compiler-cache miss. Its 993-kernel partial trace
has a 16,231,202 ns union and zero drops. The original text service was restored;
the video and foreign service configurations and epochs, financial counts and
wallet remained unchanged. See the
[diagnostic outcome](../../artifacts/verification/local-completion-20261211/maya-diagnostic-failure.json).

The [optional diagnostic source](../../tools/cupti_maya/diagnostic-option/README.md)
is rebuildable separately. Its 54 additional CPU tests and fresh compile-only
rebuild passed. It emits bounded errno and hashed code metadata without exception
messages, arguments, locals, paths or prompt content. The 430-test baseline remains
unchanged. Authentic tool metadata must be obtained before testing a version-query
cache; subprocess and compiler restrictions remain in force.

Completed model output and kernel timing remain pending their own native
result. Actual costs, independent human evaluations, broader approved training
data, LTX access and authentic integrations retain the
[existing external dependencies](external-acceptance-inputs.md).
