# Maya extended-launch native verification — December 11, 2026

Stock Maya generation and scoped host-kernel capture passed on physical A100 **0**.
The original text service was restored with its original configuration; A100 4's
video service and foreign services retained their configurations and epochs.
The [sanitized results](../../artifacts/verification/maya-extended-20261211/summary.json)
and [40-file compilation map](../../artifacts/verification/maya-extended-20261211/source-map.json)
identify the exact source, build and evidence hashes.

This was one fixed, isolated stock request through the existing Maya adapter.
It created no main-app job, quote, charge or grant. The separately published
[main-web text/video concurrency result](local-completion-20261211.md) on A100s
0 and 4 retains its own workload and financial evidence.

| Observed result | Accepted value |
| --- | --- |
| Native process | Exit 0, no OOM or timeout, confirmed GPU drain |
| Start to exit | 45.331494 seconds, including initialization and teardown |
| Audio | 3.440 seconds; 82,560 PCM16 frames; mono 24 kHz; 165,164 bytes; full decode passed |
| Recorded kernel activities | 159,851: 159,850 model-associated and one ordinary-atexit diagnostic |
| Model-associated interval union | **2.759826995 seconds**, recomputed separately from the diagnostic |
| Diagnostic interval union | 2,080 ns |
| Total recorded interval union | 2.759829075 seconds |
| Capture closure | 22 buffers returned; zero reported drops; both observer references released; Driver shutdown observed |
| Source graph evidence | 82 graphs; 27,340 kernel, 112 copy and 340 memset source nodes; 150 replays |

The model-associated union includes initialization and cleanup. Copy and memset
operations are excluded from kernel timing. The 5,600 observed copy records are
a bounded diagnostic count, with no retained copy payloads or intervals and no
complete-copy-coverage claim. Total physical GPU work, complete child-process
scope, actual operating cost, representative SLOs and production model quality
remain unqualified. The generated audio still requires independent Bengali
listening review; this benchmark performs no main-catalog activation.

## Implemented behavior

The [additive source package](../../tools/cupti_maya/extended-launch-option/README.md)
supports zero-attribute Driver `cuLaunchKernelEx` and its closed Runtime
`cudaLaunchKernelExC` wrapper, including the separately calibrated captured
composition. Entry/exit context, stream, correlation, configuration and success
must match; graph replay geometry must agree with the original captured source.
Opaque pointers are compared only inside the process.

Captured `cuMemsetD8Async` is explicitly source type 2 and supplies no kernel
budget. Its Created callback must lie inside the exact successful creator frame;
historical clones inherit that source identity. Raw callback type values remain
diagnostic. Source counts distinguish kernels, copies and memsets; the existing
request index keeps its original kernel boolean. Unknown activity kinds still
refuse acceptance, and accepted receipts require an empty numeric unknown-kind
list. A CPU integration check compares actual C writer output with the independent
closed schema in three supported variants.

Four real GPU0 controls supplied separate native roots:

| Control | Native observations |
| --- | --- |
| Ordinary Driver/Runtime pair | Two kernels; readbacks 11 and 22; exact nested Runtime/Driver callbacks |
| Captured Driver launch | Explicit postcapture kernel-node query, historical clone, one replay, readback 33 |
| Captured Runtime launch | Closed nested Runtime/Driver capture, explicit query, one replay, readback 33 |
| Captured memset plus kernel | Two queried node types `{0, 2}`, separate allocations, one kernel, readbacks 33 and `0x21212121` |

The nested Driver API activity may be suppressed when CUPTI exports its outer
Runtime activity; the exact successful nested callbacks remain mandatory.
Callback OS thread IDs and CUPTI's default POSIX activity thread IDs are verified
within their respective namespaces. These distinctions follow the authenticated
SDK and [NVIDIA's thread-ID documentation](https://docs.nvidia.com/cupti/12.8/api/group__CUPTI__ACTIVITY__API.html).
The two original verifier refusals were corrected against their original records
without GPU replay.

## Preserved trials and checks

The preserved Maya cohort contains seven native starts. The first three produced
no audio. The fourth and fifth completed audio but their observers exited 73;
the sixth exported a capture but exited 75 because captured memset creators were
unsupported. The seventh passed the complete scoped observer check. All four
completed WAVs have the same recorded content hash. Interrupted preparations
with zero starts and the four tiny control starts remain separate denominators.

Validation includes 19 fake-API C collector methods, 15 control-helper methods,
167 independent verification methods, 52 fake model-operator methods and 17 fake
control-operator methods. These are separate overlapping suites. The actual
C-writer/schema integration adds one method with three positive variants.
Fresh compile-only builds and target-container CPU source/input checks passed.
An independent verifier recomputed the original successful capture and decoded
the original audio without replay.

Main postflight passed: 17 preserved host services; three HTTP checks returned
200; 904 jobs, 1,271 quotes, 3,934 journals, 8,038 postings, 252 fiat events and
40 migrations; 185 available workspace credits, zero held and all fourteen
idle/accounting invariants zero. Maintenance, poison and fault markers are absent.
The controller is unlocked; the GPU0 lock belongs to the restored text engine
for its normal lifetime. Seven exited owned native containers were removed
without force after their evidence was preserved.

The [rebuild instructions](../../tools/cupti_maya/extended-launch-option/README.md)
include the latest builder, control-only builder, CPU controls and independent
parser. Licensed SDKs/weights, generated binaries, prompts, WAVs, raw captures,
runtime secrets and private SQL records stay outside Git. A fresh rebuild earns
its own native qualification. GitHub CI repair and hosted waits remain skipped.

## Remaining acceptance

The original requirement ledger remains incomplete. Remaining inputs are
documented in [external acceptance requirements](external-acceptance-inputs.md):

- Licensed LTX access and supported additional media profiles.
- Independent text/research/media, Bengali listening and lyric-order, lip-sync
  and human screen-reader reviews.
- Rights/consent/retention-approved broader training and held-out datasets,
  exact supported profiles, evaluation criteria and budgets.
- Authentic payment/provider/identity/moderation profiles, managed KMS/secrets,
  encrypted database deployment/recovery resources and approved finance policies.
- Genuine covered-period cost records, allocation/node/idle/failure/PUE inputs,
  representative acceptance workloads and separate large-fleet infrastructure.

Current evidence qualifies the stated fixed engineering scope. Untested model,
cache, source and safety combinations retain their existing gates.
