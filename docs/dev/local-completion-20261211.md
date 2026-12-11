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

The [authenticated PTXAS version-cache option](../../tools/cupti_maya/toolmetadata-option/README.md)
now resolves the observed version-query failure without permitting subprocesses
or changing global Python bindings. The authentic CPU-only query reports PTXAS
12.8 / V12.8.93. The additional 32 CPU controls and fresh compile-only rebuild
passed; rebuilding still requires the separately authenticated SDK and runtime
inputs described in the source package.

The fourth original native attempt on physical GPU 0 completed stock Maya
generation. Its WAV fully decodes to 82,560 PCM frames, 24 kHz mono, lasting
3.440 seconds within the requested 15-second limit. The text service was
restored, the video service epoch and configuration were preserved, and the
main financial bookend remained unchanged. See the
[native fix evidence](../../artifacts/verification/local-completion-20261211/maya-toolmetadata-native.json).

The observer separately exited 73 and exported no finalized capture. It first
rejected Driver `cuLaunchKernelEx` and later Runtime `cudaLaunchKernelExC`;
an unexpected activity kind was also recorded without its kind number. The
records do not establish a Runtime/Driver alias pair, CUDA API return status,
dropped-record count or full-request GPU kernel time. The keeper's combined
acceptance remained false; independent result and full-audio verification passed.
All three earlier failures remain failed and preserved. The new portable build
was not executed and inherits no native qualification.

That attempt left kernel timing pending. The subsequent
[extended-launch and memset continuation](maya-extended-native-20261211.md)
passed a separate GPU0 native run: 159,850 model-associated kernel records,
2.759826995 seconds of recorded interval union, zero reported drops and completed
3.440-second audio. Total physical GPU work and actual costs remain unqualified;
the original failed attempt above retains its outcome.

The ordinary main web client also completed a bounded concurrent text/video test
on A100s 0 and 4. The original two-wave attempt completed its first video, then
refused the first text job before the HTTP POST because the newest GPU 4 sample
briefly returned to zero. SQL reconciliation confirmed no text job or charge;
its unused quote expired and the existing retention process erased its prompt.
The second wave was never offered. Those original results remain preserved.

A separate continuation submitted only that never-offered text/video pair. Its
[reviewed browser source](../../tools/concurrent_native/README.md) waits up to ten
seconds for fresh scoped video status and device activity after the durable job
intent, then checks again before its sole POST. It retries only read-only stale
or idle observations. Both continuation jobs completed without harness errors,
unknown admissions or POST retries. The original client refusal remains a
separate unsuccessful harness result.

| Completed web job | Physical GPU | Submission to verified finish | Customer credits |
| --- | --- | --- | --- |
| Original native 720p video | 4 | 362.327 s | 225 |
| Concurrent 9B text | 0 | 17.019 s | 20 |
| Concurrent native 720p video | 4 | 360.817 s | 225 |

The text engine reported authoritative usage of 4,530 input tokens and 479 output
tokens, with zero cached tokens; the checked derived total is 5,009. First visible
text arrived 2.286 seconds after submission. Its offered-to-finished time was
42.812 seconds, including the deliberate activity wait. Browser observations
include admission, polling and verification overhead; they are not server timing
or time to first byte.

The completed pair overlapped for 17.019 seconds at the request level and
15.736064 seconds in recorded device leases. Both devices reported positive
activity in 59 of 66 sequential NVML sample rounds within that request overlap.
These samples and leases establish the bounded concurrency result; they do not
establish simultaneous kernels or exact per-request GPU time. Whole-device
energy-counter windows are recorded separately with no request attribution or
actual operating-cost claim.

Both original downloaded MP4s passed full independent CPU decoding: H.264,
1280×720, 121 frames at 24 fps, and AAC 44.1 kHz stereo. The same original prompt
and seed produced identical 3,114,704-byte files, with separate native dispatches
and completed execution claims. Human media quality and lip-sync remain
unqualified. See the [sanitized concurrent verification](../../artifacts/verification/local-completion-20261211/concurrent-native-0-4.json).

The three admitted jobs charged 470 ordinary credits through six balanced ledger
journals and twelve postings. Available credits changed from 655 to 185, with
zero held credits, grants or fiat-event changes. Accepted quote maxima totaled
490, within the original 500-credit cap. Every original stable row hash and
foreign wallet was preserved. All 17 service epochs and both canonical GPU
container epochs/configurations were preserved; all fourteen idle/accounting
invariants are zero and all three HTTP checks returned 200. Both owned NVML
sessions closed and reaped their children.

An initial strict container comparison refused Docker's reordered `Mounts`
output. A separate read-only verifier proved exact original configuration
contents by uniquely reproducing each baseline full configuration hash while
permuting only at most six complete mount records. Current raw responses and
hashes remain separate from baseline-equivalent hashes. The failed comparison,
initial CLI refusal and expired-quote assertion remain preserved; no model or
admission was replayed to correct those checks.

The [portable reconciliation and decoder sources](../../tools/concurrent_native_verification/README.md)
include explicit instance and evidence pins. Their 38 synthetic CPU controls
passed; portability edits inherit no native qualification from this run.

Actual costs, independent human evaluations, broader approved training data,
LTX access and authentic integrations retain the
[existing external dependencies](external-acceptance-inputs.md).
