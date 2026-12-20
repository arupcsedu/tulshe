# Original media phase observation before next admission

The fresh v3 experiment failed with `PHASE_PRIOR_VARIANT_STATUS_ONLY` after
its original baseline job completed and settled 225 virtual credits. Five
planning jobs completed, bringing the total charge to 325 credits with no
remaining hold. No candidate or verifier job was admitted. The failed parent
and original records remain unchanged.

The baseline worker's authenticated local cleanup receipt is completed and
reports 444.38354196 seconds. Its parent media-phase receipt remains
**incomplete**, reason `PHASE_PARENT_INTERRUPTED`, with a **null** duration.
The worker-local interval cannot replace the missing full media-phase clock.
No heartbeat failure is inferred from this run.

The coordinator previously sampled a processing child, attempted to finish its
local phase ticket, and then checked whether another variant could be admitted.
If the original child committed completion between those reads, the persistent
admission fence saw a completed job with a still-started phase and correctly
rejected the next admission. Controlled CPU interleavings reproduce this
source-level race. The original runtime did not record an exact thread schedule.

The eight-line prospective change in source commit
`097b2806977e781fa493319a3f7f7cd573a3f31c`, integrated as
`793c34b0057fd1c7b3a1543c2a5256a1b425d1c5`, keeps observing an original local
ticket until its unchanged cleanup verifier completes. While a ticket remains,
the coordinator pauses and checks the parent guard again before any new
admission read. Failed or cancelled sampled children terminate immediately.
Missing/resumed tickets still encounter the persistent status-only fence;
cleanup failure or revoked authority still blocks the candidate.

Worker heartbeats, execution leases, phase receipts, SQL admission fences,
credit/token limits and the original nine agent slots are unchanged. The 34
training-probe and 82 private-video image sources are byte-identical. The
private API and media/agent phase source digests change, so a prospective
operation needs refreshed authority/profile pins. This document does not
assert a deployed scientific authority, replay the old parent or backfill clocks.

The author and an independent reviewer each passed 171 CPU controls with zero
failures or skips. Eight new interleaving cases cover both processing-snapshot
completion timings, failed/cancelled children, cleanup failure, guard revocation
and missing/resumed tickets with the profile present or unset. The independent
review also passed four old-versus-fixed counterfactual controls. The merged
source passed 173 CPU controls with zero failures or skips. These overlapping
suites must not be added into a new test count. Canonical storage/authentication
and cleanup completion use explicitly labeled synthetic doubles; the actual
coordinator, persistent-gate and `finish_media` control flow run in the tests.

The [sanitized verification artifact](../../artifacts/verification/ltx-production-phase-observation-20261220.json)
retains the source and original proof digests without prompts, media, credentials
or private paths. Fresh v4 terminal/native-workflow verification remains pending
separate original-operation evidence. No model-quality, camera, powered-science,
T0-T9 or release qualification follows from this software repair.
