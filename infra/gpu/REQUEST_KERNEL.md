# One exclusive Maya request's recorded CUDA intervals

`request_kernel.py` and `request_profiler.py` are an opt-in engineering primitive
for one original web request executed by one disposable Maya child on physical
A100 4, exposed only as logical CUDA0. They do not run a request or change a
service, database, admission flag, model or device lease. Importing either module
does not import Torch, initialize CUDA, invoke a subprocess or access a network.

The exact claim is **recorded CUDA kernel active-interval union for one bound
exclusive request's model phases**. Overlapping kernels count once. Memory copies,
CPU work and idle time are excluded. This is neither an unprofiled latency/SLO
measurement, lossless hardware telemetry, a per-request metric for a batching
engine, energy, nor actual fiat operating cost. No native/web acceptance exists
until an independent original canary and custody join pass.

## Closed request binding and phases

The intent contains only opaque campaign/job/request/workspace/body/child-scope
hashes; runtime image, adapter, wheel/toolchain/assets/profile hashes; actual
physical GPU UUID with physical index4/logical index0; child run UUID, PID and
start ticks; host boot/clock UUID; and explicit single-child/single-request scope.
Unknown fields, plaintext prompt/output/context, shapes, stacks, invalid hashes
and ambiguous device identities are refused. Marker names contain only the
canonical intent hash and the fixed phase name.

The normal Store wire-body hash uses its exact default ASCII-escaped canonical
JSON. The Maya child scope uses the separate UTF8 internal envelope. Their
authoritative original bytes must each be recomputed at their own boundary;
they are not interchangeable hashes. This helper cannot establish those upstream
facts merely because its caller supplies plausible digest strings.

Use one outer scope and exactly four nonoverlapping phases in order:
`load`, `warmup`, `generation`, `teardown`. Start after the existing hardware,
source and inherited device-custody checks, before Engine construction. Engine
construction belongs to load, Maya3TTS/Engine.start graph work to warmup, the
original submit through completed audio/end to generation, and Engine.close to
teardown. Actual logical0 CUDA synchronization bounds every phase. CPU marker
scope must encompass CUDA work on the Maya engine thread and graph replays.

Every recorded kernel must be wholly inside the outer span and exactly one phase,
on logical0. Foreign devices, cross-phase/gap/outside events, duplicated/missing
markers, nonfinite/negative/empty kernel durations, phase overlap and spans over
the existing900s native budget fail measurement. Warmup and generation require
positive recorded kernel counts. Load and teardown may have no recorded kernels.
An absent/failed capture never becomes zero measured time.

## Anonymous raw export and private projection

Torch CPU+CUDA profiling disables shapes, memory, stack, FLOPs and module capture.
Raw Chrome trace bytes export exclusively into an anonymous Linux memfd. Python
builds without the optional Linux wrappers use libc `memfd_create` and verify
the same anonymous inode, close-on-exec flag and complete Linux seals.

Kineto uses a [temporary-name and rename protocol](https://github.com/pytorch/kineto/blob/5e7501833f1021ce6f618572d3baf657b6319658/libkineto/src/output_json.cpp).
A fresh mode0700 directory on verified `/dev/shm` tmpfs contains only a symlink
from `trace.tmp` to the exact memfd. A process directory-FD path anchors the
export; Kineto renames that same symlink to `trace`. Before/after checks bind its
inode, target, owner, directory and original descriptor. Only the exact owned
aliases and empty directory are removed; unknown entries are retained and fail
measurement. No named regular raw-trace file or persistent-disk fallback exists.
The protocol does not claim an atomic defense against arbitrary concurrent
same-UID modification inside its private directory.

A child-local file-size limit bounds export at512MiB;
the prior signal/limit settings are restored even on failure. The memfd is sealed
against writes/growth/shrink, fully stream-validated and hashed, then closed. No
named regular raw trace file is created. This bounds exported raw bytes, not Torch's
internal collector memory; the isolated runtime still needs its resource limits.

The streaming parser retains at most one source value (1MiB) with bounded reader
buffers. Bounds are2million source events,500,000 selected events and64MiB
projected bytes. The retained projection copies original JSON numeric tokens for
kernel `cat/ph/ts/dur/args.device` and exact declared annotation
`cat/name/ph/ts/dur`. All verbose kernel/CPU names, additional arguments, inputs,
shapes, stacks and root metadata are removed. Omitted JSON is still fully
validated. Receipt counts never retain arbitrary raw category or metadata names.

Projected data and its closed intent/measurement receipts can be published into
one new private directory under a separately declared private measurement root.
It must be outside Store's `raw-*` and payload cleanup paths. Publication uses
exclusive private files and rechecks directory inode/path/owner/mode plus final
file bytes. Unknown/replaced evidence is preserved and causes failure. The
measurement does not enter the native WAV payload. Root must specify bounded
private evidence retention and delete it through its owned campaign process.

## Failure and drain contract

`RequestProfiler` exposes `profiler_drained`, `cuda_drained` and
`device_fence_must_remain`. Unknown profiler stop or CUDA synchronization preserves
the fence; Engine teardown alone must never clear it. This primitive does not
release a physical-device fence, terminate a process, replay inference or claim
child reap. Existing model/cancel/lease errors remain primary, including when
profiler shutdown also fails. A failed measurement has a null kernel metric.

After confirmed stop+CUDA drain, an export/parser/size failure affects measurement
only and does not replace the primary artifact's actual contract. A new interrupt
during export is propagated. Pre-model setup failure prevents entering the model
body. Setup does not synchronize an unverified foreign GPU. The caller must join
this conservative drain state to its existing final child synchronization/reap
receipt and durable physical-device fence.

The CPU parent retains an exclusive technical `result-<claim>.json` before
payload cleanup. A validated child projection binds scope, actual child identity,
drain flags, static profiling outcome and WAV hashes. Missing or forced child
outcomes instead retain explicit supervision facts and a null child projection;
they never establish CUDA drain. Raw child bytes contribute only a source-bound
hash, while free-form text, prompts, audio and raw traces are excluded.

The helper emits a scope-bound static finalization callback and rejects work
that returns after120s. Parent and child share that fixed limit. Optional sealed
export progress records byte count and elapsed time without resetting the clock.
A synchronous Python function cannot enforce a deadline on
a stuck native exporter. The parent must enforce a remaining deadline for the
exact owned child without extending the existing900s overall budget, retain
unknown drain when killed, and preserve all original failure evidence.

## Source closure and native acceptance still required

Integration changes the Maya adapter/image digests. The approved instrumentation
patch must add both new modules plus their actual imported dependencies
`infra/gpu/kernel_extract.py`, `infra/gpu/attribution.py` and package initializers
to the Docker image and Maya's source closure. The original unprofiled canonical
profile must remain unchanged until its owned native window is complete. Generic
`performance_report` request-kernel fields remain null; this new evidence schema
does not silently qualify them.

Root's later native canary must demonstrate actual Torch2.8/CUPTI support,
anonymous export, engine-thread/graph coverage, positive phase kernels and an
independently recomputed projected union. The helper explicitly labels coverage
`recorded_observations_only`; it never asserts lossless/graph-complete telemetry.
Root must independently join original quote/job/wire/child hashes, exact image and
source pins, UUID4, one POST/child launch, real PID/start/reap, Engine/CUDA/profiler
drain, physical4 custody, once-only settlement, WAV validation/download and runtime
payload purge. A producer receipt is not a signed hardware or web authority.

Offline tests use synthetic Chrome events and an injected fake Torch protocol;
they exercise overlap union, full-source validation, privacy, exact numeric
tokens, bounds, immutable bindings, publication substitution, stop/sync/export
failure, cancellation and memfd sealing/limit restoration. They do not supply
native performance, authentic cost or independent human quality evidence.
