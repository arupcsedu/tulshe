Prospective ModelLab media and agent phase clocks
================================================

This collector measures original, bounded engineering jobs. It grants no job
admission, scientific budget, model qualification, human approval or release
permission. Evaluator, scanner and comparison/case coordinator clocks remain
separate software prerequisites. A complete campaign budget cannot be inferred
from these two implemented phases.

The media parent commits a unique `(experiment, variant)` intent before input
moderation or quote/job admission. Its same-process monotonic interval includes
moderation, admission, queue and CPU/idle time, original native execution,
ordinary output moderation/publication, actual native drain/restoration,
worker-local scratch cleanup and an acknowledged original runtime-cache purge.
It additionally authenticates retained output bytes outside parent/workspace
locks, then rechecks authority, profile, source and canonical fingerprints.
Final proof encryption/persistence is outside the reported interval.

The inner and outer agent clients commit a unique original slot intent before
admission/concurrency waiting. Their interval ends after original job completion,
the original worker's client/finally cleanup, parsing and canonical decision
commit. It excludes the production verifier's preceding CPU checks, independent
human waiting, and later global planning-lane cleanup. It is one canonical model
call, not an entire verifier wave or text-server GPU drain. Parallel call times
can overlap; summing them is conservative sequential accounting, not makespan.
Neither phase measures CUDA/kernel time, reserved GPU seconds or actual USD.

An independent worker intent binds the exact accepted payload, actual first
execution-lease ID/token hash/claim ordinal, current source and process/boot.
The terminal job legitimately clears its current token; proof uses its retained
original completed lease and inference intent, settled accounting, released
capacity and terminal event. A replacement lease, quarantine/later approval,
live heartbeat, remaining scratch, failed/partial/cancelled/unknown work, missing
begin, changed source/profile/process, clock anomaly or replay cannot qualify.
No retrospective timestamp reconstruction or replacement dispatch exists.

Activation is deliberately exact and private:

1. Deploy migration `060_model_lab_phase_timing.sql` and the matching API and
   ModelLab consumer source. Preserve the existing source checks. Fresh API
   production/scientific authority source pins are required; this collector
   does not expand the metadata authority's two permitted kinds. The training
   host/ML image and existing private native image closures are unchanged.
2. Stop only the idle ModelLab consumer under the existing operator process
   workflow. Admit **one fresh approved private pair** through the ordinary web
   flow while that consumer is stopped. It must remain queued with no lease,
   calls or children. Read its exact returned experiment ID/config digest,
   approved pair digest, workspace/operator, campaign and head. Do not reuse a
   comparison whose first call/child already exists.
3. Write a new operator-owned, mode0600, non-symlink single-link JSON file with
   the following fields. Use `model_lab_phase_timing.source_digest()` from the
   final merged source, not a copied example digest. Set a real aware expiry
   within24 hours and preserve the approved original job/credit/wall limits.

   ```json
   {
     "schema_version": "tulshe-model-lab-phase-profile-v1",
     "scope": {
       "workspace_id": "EXACT_WORKSPACE",
       "operator_id": "EXACT_OPERATOR",
       "campaign_id": "EXACT_CAMPAIGN",
       "head_epoch": 1,
       "config_sha256": "EXACT_64_HEX_CONFIG_DIGEST",
       "experiment_id": "EXACT_FRESH_QUEUED_EXPERIMENT",
       "pair_digest": "EXACT_64_HEX_APPROVED_PAIR_DIGEST"
     },
     "source_sha256": "EXACT_CURRENT_PHASE_SOURCE_DIGEST",
     "expires_at": "A_REAL_AWARE_EXPIRY",
     "max_jobs": 11,
     "max_quoted_credits": 630,
     "max_phase_wall_seconds": 3600,
     "cleanup_wait_seconds": 60
   }
   ```

   These are upper bounds: two media quotes at225 plus nine agent quotes at20
   yield630. Counters reserve these ceilings prospectively and cannot reset,
   decrease or acquire a new profile for the same owner. They are not charges.
   A campaign-agent-only profile instead binds the exact run/attempt/config;
   the same11/630 limits still apply, so it does not admit all16 outer calls.
4. Set `TULSHE_MODEL_LAB_PHASE_PROFILE` to that private file and
   `TULSHE_MODEL_LAB_PHASE_PROFILE_SHA256` to its **raw file SHA256** on only the
   ModelLab consumer, then restart that consumer. The API worker needs current
   source/migration and the existing shared encryption keyring, but no profile
   environment variables: it authenticates the committed encrypted profile
   attestation before recording the original worker identity. No native runtime
   credentials or model-image selector are added by this feature.
5. Observe the original comparison. Cleanup polling is read-only, job-specific
   and bounded; it never invokes a global purge or starts/retries a model.
   A profiled baseline must have its completed phase/worker/purge evidence before
   candidate admission, including after coordinator restart or environment
   removal. Missing cleanup records an immutable incomplete interval and stops
   that comparison's next variant. The original completed job stays completed.
   Invalid/unrelated collector profiles cannot abort ordinary uncollected calls.

The retained tables are `model_lab_phase_collections`,
`model_lab_phase_intents`, and `model_lab_phase_worker_receipts`. Intents contain
IDs and hashes, not prompts, responses, pixels or raw lease tokens. Profile
attestations and terminal receipts use the existing authenticated encryption
keyring; key-lifecycle inventory includes these envelopes. Financial/source
metadata remain immutable, while normal job/artifact retention still applies.
Erased/expired original content cannot be used as current calibration evidence.
Reference inventory is not an atomic global writer freeze: key retirement still
requires the existing operator workflow to quiesce all external writers. Active
ModelLab parent guards close this feature's pre-first-job reference window.

The experiment GET response includes a sanitized `phase_timings` summary:
`schema_version=tulshe-model-lab-phase-summary-v1`, status `recorded` or
`unrecorded`, and at most11 phase records. Each has a server-controlled
label/role/variant, `measured`, `pending` or `unavailable`, optional positive wall
seconds and the fixed unit scope. Pending/unavailable time is null, never zero.
The summary authenticates retained clock/worker metadata and current job
retention without artifact I/O, locks or native calls. Historical complete facts
can remain visible after a source version change; budget qualification is always
false in this summary and requires the separate current strict resolver.
It exposes no clock ticks, PID/boot/lease, source/profile hash, prompt or path.

`model_lab_phase_timing.resolve` is a read-only canonical exporter. New budget
units accept only `phase_receipt_id` and `phase_receipt_sha256` with the actual
job and closed phase. They reopen the authenticated receipt, original job/lease,
role or variant, decision/artifact/cleanup, current source and accepted budget
scope. Media/agent legacy latency labels and invented sample/variant coordinates
cannot substitute for this evidence. An outer agent without an originally
accepted calibration-scope tag remains unavailable to the budget consumer;
accepted payloads are never retrofitted.

Validation uses labelled CPU fixtures and nonce-owned disposable PostgreSQL.
Those tests exercise real SQL/holds/leases/terminal accounting/encrypted
artifacts with explicitly synthetic native bytes and ACKs. They provide no
native-model quality or real deployment timing result. An actual bounded web
pair run still needs the original operator activation and available GPU0.
