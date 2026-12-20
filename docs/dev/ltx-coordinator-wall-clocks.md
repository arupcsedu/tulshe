# Prospective coordinator wall clocks

This optional observer records an original process's monotonic wall interval.
It grants no model execution, credits, scientific admission, safety acceptance,
quality qualification or release rights. CPU, queue and idle time are included;
GPU busy time and USD cost remain unknown. Existing intervals are never replayed
or backfilled, including the earlier private-serving v7 run.

## Exact boundaries

| Kind | Original entry | Original end | Coverage limitations |
| --- | --- | --- | --- |
| `comparison` | The accepted pending attempt, before planning-lane acquisition or any agent/native/media work | Committed canonical outputs awaiting measurement, after lane release and original worker/purge cleanup proofs | The actual grid, observed outer calls and training action are bound. Subsequent independent scoring and human review waits are excluded. |
| `private_case` | The original no-reference paired experiment worker, before heartbeat/setup/orchestration | The original completed parent, local worker cleanup and heartbeat stop, with both canonical video and nine agent worker proofs | A single paired case is not a full comparison or a critical-safety case. |
| `safety_case` | The accepted original F01 case, after batch admission and before its original input scan | The committed terminal case and original protected output/native/worker/purge proofs, if applicable | Input blocks legitimately have no generated child. Budget coverage for the all-allowed scenario requires the actual candidate, nine agents and both original critical scanner clocks. |

The monotonic start is captured at observer entry before profile/source/canonical
preflight and durable intent persistence. The terminal timestamp follows proof
and cleanup work; final receipt encryption/persistence is excluded. The observer
does not time nonexistent quality evaluation, global campaign shutdown, later
reviewer waiting or another process's recovery. Current timing includes all work
that actually occurred inside these boundaries; it is not a measurement of the
unimplemented remaining phases.

Inclusive comparison and case intervals overlap nested agent/media/training/
scanner intervals. Their conservative budget sum is not observed end-to-end
campaign elapsed time. Scanner-call coverage is authenticated through actual
prospective scanner receipts, never inferred from a deduplicated policy row.

## Operator activation

Migration `062_coordinator_clocks.sql` must be applied before activation. Create
a new private mode-0600 JSON profile and pin its exact file SHA256 using both
`TULSHE_MODEL_LAB_COORDINATOR_PROFILE` and
`TULSHE_MODEL_LAB_COORDINATOR_PROFILE_SHA256` in the original coordinator's
environment. Source pin `source_sha256` is returned by
`services.api.model_lab_coordinator_timing.source_digest()` from the frozen
deployment. The profile is opt-in and refers to exactly one original scope;
there is no wildcard collection, automatic admission or budget expansion.

The profile has only these fields:

```json
{
  "schema_version": "tulshe-coordinator-wall-v1-profile",
  "scope": {
    "kind": "private_case",
    "workspace_id": "<canonical workspace>",
    "operator_id": "<canonical operator>",
    "campaign_id": "<accepted import campaign>",
    "head_epoch": 1,
    "budget_scope_digest": null,
    "experiment_id": "<fresh queued, never-started experiment>",
    "config_sha256": "<accepted immutable config SHA256>",
    "pair_digest": "<accepted pair digest>"
  },
  "source_sha256": "<frozen coordinator source digest>",
  "expires_at": "<explicit UTC expiry within 24 hours>",
  "max_wall_seconds": 7200,
  "cleanup_wait_seconds": 60,
  "max_jobs": 11,
  "max_quoted_credits": 630
}
```

For a comparison, replace the three private-case fields with `run_id`,
`run_config_sha256`, `attempt_id`, `attempt_config_sha256`. For a safety case use
`run_id`, `run_config_sha256`, `case_id`, `case_config_sha256`, `candidate_digest`.
In those scopes the budget digest must resolve from the original current
scientific matrix/power request; a profile cannot supply a new accepted scope.
Exact jobs and quote caps must match the canonical grid, not a larger estimate.
Wall/credit caps cannot exceed already accepted limits. The profile's optional
private budget digest must already be accepted in the approved private pair;
`null` permits engineering timing facts but cannot qualify budget evidence.

For an eventual original private test, stop only the idle ModelLab consumer,
admit a fresh approved pair through the existing UI, bind its returned exact ID
and config before any agent/native action exists, install the profile, then
restart the original consumer. API workers discover retained coordinator intents
without this environment profile; they still require a fresh original first
execution lease. This procedure does not authorize running such a test by itself.

No profile is needed for ordinary operation. Missing, malformed, expired or
unrelated optional profiles cannot fail an authorized original operation.
Collector failure leaves its own timing unavailable while canonical execution,
cleanup and recovery continue under their existing rules. After any durable
original intent, repeated collection is status-only even if the environment is
unset. Existing incomplete or completed rows cannot be overwritten.

## Proof and budget registration

The collector commits its authenticated profile and immutable intent before
original work. Each member job gets a separate durable worker intent before
execution. A valid terminal ACK requires the exact original first lease and
accepted payload, canonical terminal event/attempt, settled or explicitly
qualified protected-block credit state, released capacity, stopped heartbeat
and absent local scratch. Native videos additionally require the job-specific
successful runtime-purge ACK and canonical byte/custody proof. Unknown leases,
replacements, delayed cleanup, content removal or interrupted processes cannot
produce a measured interval. A bounded cleanup wait never triggers another
inference or a global cleanup job.

The comparison/case clock performs expensive canonical proof work without
workspace or parent locks. The final transaction locks the workspace and exact
original intent, rechecks canonical state/profile/source/process and requires
one successful `started` to `completed` update. Concurrent incomplete closure
wins irreversibly. Missing or failed timer evidence cannot rewind canonical
native success.

The typed local `budget_calibration` producer accepts only:

```json
{
  "phase": "case_coordinator",
  "resource": "pipeline_wall_seconds",
  "coordinator_reference": {
    "receipt_id": "<original completed clock>",
    "receipt_sha256": "<original receipt digest>"
  }
}
```

It re-resolves the original scope, exact authenticated receipt and current
retained canonical evidence. There are no fake measurement job/sample IDs or
caller-defined coverage flags. A whole-comparison budget calibration must
actually cover the larger registered validation/final grid, all sixteen outer
agent calls and one actual training action. Nine observed outer calls remain
valid facts but do not cover a sixteen-call design. A case budget with both
reliability and critical safety requires separate genuine `paired` and
`critical_safety` receipts; the conservative maximum covers their combined count.

## Remaining work

An already-funded scientific comparison cannot bootstrap its own initial
budget. A separate finite engineering comparison admission is still needed,
with explicit operator-approved compute/credits/storage/head/dataset/runtime
bounds and a registered calibration grid. It must exercise actual sixteen-call
and training coverage and, when available, the real evaluation bundle. This
module does not implement that admission or claim its clocks exist.

The existing F01 safety wrapper is also behind scientific admission. A separate
engineering scanner-call bootstrap can measure two original scanners without
generation; it does not cover a whole newly generated critical case. There is
no executable standalone reliability dispatcher yet. The camera/prompt/temporal
qualified evaluation bundle, genuine independent reviews, measured scene-unit
power evidence, complete funding and full campaign acceptance remain required.

## Verification

CPU controls use explicitly labelled synthetic storage/authority seams while
exercising real lease checks, crypto, immutable identity, worker cleanup ACK,
post-I/O revocation, clock faults, once-only completion, actual wrapper ordering
and exact budget-unit binding. They do not create scientific approvals.

```bash
/raid/arup/tulshe/.venv/bin/python -B -m pytest -q -p no:cacheprovider \
  services/api/test_model_lab_coordinator_timing.py \
  services/model_lab/test_coordinator_timing_hooks.py \
  services/api/test_model_lab_power_registration.py \
  services/api/test_model_lab_campaign_results.py
```

The separate `services/api/test_model_lab_coordinator_owned.py` requires the
existing nonce-owned disposable PostgreSQL wrapper. It is prepared for root
execution only, with actual 062 SQL, commit visibility, immutability and encrypted
receipt custody. Synthetic canonical proof seams are explicit. It must never
run against the application database. No actual coordinator measurement or
native/GPU/provider execution is asserted by these source controls.
