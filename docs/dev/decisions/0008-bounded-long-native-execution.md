# ADR 0008: Explicit long native execution and measured progress

Status: accepted for local backend/web engineering verification.

The exact Wan S2V preset uses 80 frames at 16 fps, 40 inference steps and the
recorded model/source pins. A real GPU-T5 attempt reached 8/40 steps at 527
seconds and failed at the earlier 600-second limit. It produced no usable output
and released all 225 reserved credits. Earlier PNG and CPU-T5 failures also
remain separate evidence; none is replayed or relabelled successful.

Keep the preset unchanged and declare a 3000-second Wan execution ceiling in
the server capability and immutable quote. Show the local maximum of 50 minutes
before Create. Other conditioned targets retain 600 seconds. Exact trusted
target/budget pairs are checked before quoting, admission and private dispatch;
request parameters cannot enlarge them. Legacy accepted envelopes retain their
original budgets. The new profile remains explicit, outside Auto and
`qualified:false`; it does not satisfy the fast-video latency target.

Migration 033 raises the shared GPU1 admitted-work ceiling to 6,000,000 estimated
GPU milliseconds. A new Wan job reserves 3,000,000 of that planning budget in
the same transaction as its credit hold. Existing physical device and live-lease
exclusion remain in force. Estimated work is distinct from measured usage and
does not change an accepted maximum charge.

The private adapter reports phases and actual completed denoiser forward calls.
For this preset there are 80 calls across conditional and unconditional passes.
The bridge accepts telemetry only for the exact job, and the public worker
requires the current positive execution lease, authorized workspace, eligible
sources and monotonic phase/counts. Events and canonical snapshots carry the
same bounded projection. The web client describes native work counts, without
claiming an overall completion percentage or a precise ETA. Terminal, withdrawn
or expired results do not expose active progress.

Temporal retains the legacy one-argument workflow. New native dispatches receive
the server-recorded budget and a single activity attempt. A bounded recovery
activity can elect the canonical terminal state, release the hold, clear the
lease and enqueue payload cleanup; it cannot call a model. Cancellation wins
through the existing terminal election. Transport ambiguity never authorizes a
second inference submission. CUDA is drained and staged models are offloaded
before releasing GPU1; a drain failure preserves the physical device fence.

A busy pool returns a private capacity-wait marker before a lease or inference
is started. New native workflows wait with a durable five-second timer. The
worker enforces a one-hour admission-to-claim cutoff atomically on the outbox
lease update, including delayed Temporal dispatch; timeout releases the hold.
Queue time does not consume
the inference allowance. Legacy activities retain their previous retry behavior;
only the explicit native activity flag enables the marker. An activity error
after claiming work follows finalization and never enters the capacity-wait loop.
Direct Temporal cancellation uses shielded canonical cleanup; cancellation before
thread entry also passes through the normal fenced settlement path.

Audio and Wan require refreshed immutable source-only runtimes because they
share the changed helper. Their previous cells and configuration are retained
for rollback. Readiness, CPU regression, actual browser output, financial
reconciliation and cleanup are recorded separately. This decision authorizes
local mechanics, without changing external service, license, quality or fleet
qualification requirements.
