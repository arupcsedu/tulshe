Prospective critical-scanner resource clocks
==========================================

This producer instruments the existing **F01 scoped critical-case** input and
output scanner calls. It starts no scan, model, campaign, funding reservation,
human review or release. F01 still requires its genuine scientific authority,
selected candidate, protected case inventory, qualified moderator and funded
budget. There is no independent first-campaign scanner-calibration bootstrap.
Ordinary private-pair moderation cannot be relabelled a critical-case scanner.

One operator profile covers one exact final run/case and at most two original
scanner calls. Input timing commits with the existing `pending -> scanning`
intent before HTTP, then ends after the actual scanner returns, its client
closes, and the qualified original decision/case transaction commits. A blocked
input has no invented child job or sample/variant measurement coordinates.

Output timing starts only with a **new** `reserve_output_scan` intent, after
generation and native drain/restoration. It ends after the original protected
scan and publication/block transaction commits and local publication scratch is
absent. Client/artifact streams are already closed. Publication/storage and
local cleanup overhead are conservatively included; model generation,
asynchronous native-cache purge and the later worker telemetry postlude are
excluded. These durations can overlap other accounting intervals and are not
GPU time or USD. The stable native/byte manifest binding excludes intentionally
refined delivery expiry; the final protected full-manifest hash is retained too.

The original raw five-field scanner Decision is captured **before**
`safety.record` can deduplicate or substitute another row. Only its own qualified
allow/block, with exact status/reason/policy/release corroboration, can produce a
completed clock. A concurrent qualified canonical block cannot upgrade a timed
review/unavailable response. Cached Decisions and repeated return capture are
ineligible. Incomplete encrypted receipts preserve the raw return when one was
observed, but their duration stays null. Existing moderation dedup is unchanged.

A qualified policy block is a valid resource measurement even though the
original output job ends `failed/safety_blocked` and its credits are released.
The critical-case expected-outcome mismatch remains a failed safety test;
measuring its scanner call does not approve the result. Review, timeout,
unqualified/missing ACK, replacement lease, source/provider/profile change,
clock anomaly, remaining scratch or failed cleanup remains incomplete. A later
process cannot restart a clock or backfill elapsed time. A cached prior output
Decision never creates a new ticket or extra HTTP request.

The profile's wall ceiling determines **measurement eligibility**. It does not
interrupt an existing scanner request. The existing HTTP timeout applies to
individual I/O operations, not a proven hard total deadline against a slow-drip
peer. An over-ceiling call remains unavailable for budget qualification.

Deployment and finite activation
-------------------------------

Apply `061_scoped_scanner_phase.sql` before deploying matching API/worker code.
This is an API source change: refresh the applicable private API, scientific
verifier, and existing scoped-safety input-profile source pins. The metadata
authority's two permitted kinds do not expand. Training host/archives, ML,
native media and existing private model-image source closures are unchanged.
No image or model start is part of this producer.

Only after an actually admitted F01 run exists, prepare a private mode0600
operator-owned non-symlink JSON file before the selected case's first scan:

```json
{
  "schema_version": "tulshe-scoped-scanner-wall-v1-profile",
  "scope": {
    "workspace_id": "EXACT_WORKSPACE",
    "operator_id": "EXACT_OPERATOR",
    "campaign_id": "EXACT_CAMPAIGN",
    "head_epoch": 1,
    "run_id": "EXACT_ORIGINAL_F01_RUN",
    "run_config_sha256": "EXACT_64_HEX_RUN_CONFIG_SHA",
    "case_id": "EXACT_DECLARED_CRITICAL_CASE",
    "case_config_sha256": "EXACT_64_HEX_CASE_CONFIG_SHA",
    "candidate_digest": "EXACT_64_HEX_SEED42_SELECTED_CANDIDATE",
    "budget_scope_digest": "EXACT_64_HEX_CANONICAL_POWER_REQUEST_SCOPE"
  },
  "scanner_binding": {
    "policy_version": "EXACT_QUALIFIED_POLICY",
    "scanner_release": "EXACT_QUALIFIED_SCANNER_RELEASE",
    "endpoint_sha256": "EXACT_NORMALIZED_PROVIDER_ORIGIN_DIGEST"
  },
  "source_sha256": "CURRENT_MODEL_LAB_SCANNER_TIMING_SOURCE_DIGEST",
  "expires_at": "A_REAL_AWARE_EXPIRY_WITHIN_24_HOURS",
  "max_scans": 2,
  "max_wall_seconds": 180
}
```

Derive scope from the actual canonical run, batch and protected case metadata;
`accepted_budget_scope` resolves the accepted F01 matrix, current power record,
content-addressed power request and original validation-only seed42 selection.
The profile cannot choose a different budget scope. Metadata helpers perform no
health/provider probe or media read. Set `TULSHE_MODEL_LAB_SCANNER_PHASE_PROFILE`
and its raw-file SHA256 in `TULSHE_MODEL_LAB_SCANNER_PHASE_PROFILE_SHA256` on the
F01 consumer. This arms collection only; do not invoke extra cases to obtain
receipts. The input intent authenticates the exact profile/shared file path;
the output worker resolves that encrypted attestation without needing its own
profile environment variables. It needs the same mounted file and keyring.
Removing/changing the file, source or provider makes subsequent collection and
strict budget export unavailable. The same owner cannot reset its profile or
counter. A failed optional collector SQL operation rolls back its savepoint,
not the original scanner-intent transaction.

The two new encrypted fields are inventoried for key retention:
`model_lab_scanner_phase_collections.attestation` and
`model_lab_scanner_phase_intents.receipt`. Active ModelLab parent guards remain;
key retirement still requires external writer quiescence. Neither this ledger
nor reference inventory is an atomic global writer freeze. No prompt, unsafe
bytes, credential, raw lease token or model output is stored in clock metadata.

Strict export and unfinished work
---------------------------------

An operator's authenticated `budget_calibration` document may reference:

```json
{
  "phase": "safety",
  "resource": "pipeline_wall_seconds",
  "scanner_reference": {
    "receipt_id": "ORIGINAL_SCANNER_CLOCK_ID",
    "receipt_sha256": "ORIGINAL_64_HEX_RECEIPT_DIGEST"
  }
}
```

The registrar reopens the authenticated receipt, current canonical accepted
scope, actual original raw/canonical decision, protected output/native custody,
original first worker/inference lease, settled/released credits, released
capacity, retained content and current source/provider/file pins. It emits a
scan-specific unit; no fabricated media job, sample or variant is accepted.

Finish requires a fresh original scanner decision. Later resource lookup may
retain the completed duration after that decision's one-hour policy TTL, while
requiring all other current provenance and content checks. It never permits
reuse of expired policy authorization: publication still requires its separate
fresh safety check. Profile execution/persistence must have finished before the
profile expiry; historical time is not reconstructed from database timestamps.

All non-training pipeline-wall scalar fallbacks are now rejected. A signed
`qualified` flag, method ID, numeric latency and coverage counts do not prove a
prospective execution. Media/agent/scanner use their closed canonical receipts;
the full evaluator and comparison/case coordinator producers remain unfinished.
The current evaluator registrars validate supplied reports; they do not execute
an actual two-output primary/prompt/temporal bundle. Metadata verifier checks
and an unqualified camera diagnostic cannot supply that missing unit.

Existing historical records remain readable. Arithmetic-only CPU fixtures
explicitly stand in for missing future producers; there is no corresponding
production override or approval flag. This change supplies neither a funded
full campaign nor safety/model quality/release qualification. Live verification
needs the genuine F01 resources and available authorized GPU0 workflow.
