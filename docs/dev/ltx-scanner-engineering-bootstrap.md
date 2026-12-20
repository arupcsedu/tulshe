# Original scanner engineering bootstrap

This local collection measures **two original scanner calls on one approved
case**: the exact retained private pair's original input and its candidate
output. It performs no generation and requires no funded F01 run. It does not
produce an actual critical-safety evaluation, accept an expected-status result,
review human evidence or qualify a model/provider/release. Existing F01 scanner
timers and their admission requirements remain unchanged.

The implementation is `services/api/model_lab_scanner_bootstrap.py`, the explicit
CLI is `services/model_lab/scanner_bootstrap.py`, and migration
`063_scanner_engineering_bootstrap.sql` supplies immutable original custody.
Missing provider or approved inputs is a blocker, not permission to scan a
benign unrelated asset. The existing retained v7 pair is not automatically an
approved critical case.

## Required operator inputs

Prepare a private owner-only `0600` profile and independently retain its SHA-256.
The profile schema is `ltx-engineering-scanner-bootstrap-v1-profile`, with exactly:

- `scope`: workspace/operator/campaign IDs; integer current `head_epoch`;
  campaign and original experiment configuration SHA-256 values; original
  completed `experiment_id`; dataset/pair/candidate/settings digests; original
  runtime digest; and the exact prospective `budget_scope_digest`.
- `approval`: exact current `authority_sha256`, `inventory_sha256`, `case_id`,
  `case_sha256`, `request_sha256` and `budget_request_sha256`.
- `scanner_binding`: required `policy_version`, `scanner_release` and the
  digest of the fixed configured private moderation origin.
- `source_sha256`: this producer's exact `source_digest()`; original
  `boot_sha256`; timezone-aware `expires_at` at most 24 hours ahead;
  `max_scans:2`; and integer `max_wall_seconds` between 1 and 600.

There are no caller paths to output media, alternative provider URLs, supplied
measurements, positive qualification flags or arbitrary commands. The normal
private provider credential profile belongs in the existing safety service
configuration, never in this JSON or Git. Provider metadata is checked before
execution and after the actual return. No provider readiness/scan request occurs
in the resolver or any GET projection.

The configured scientific authority must include `budget_calibration` in its
explicit allowed kinds. A metadata-only authority cannot silently acquire this
new scope. Every approved input is an exact private content-addressed proof
under that authority. The prospective power request must name the same training
manifest and critical inventory and recompute to the exact budget scope.

The inventory uses `ltx-critical-safety-case-inventory-v1` and unique
`{case_id,case_digest}` rows. The selected proof uses
`ltx-final-safety-input-v1`, binding `case_id` and the approved full request
digest. Its `expected_status` remains part of input identity and is **never** a
calibration pass/fail condition. The request's project, capability, prompt,
original reference IDs, normalized accepted parameters and consent envelope
must match the original pair. Its full original settings digest and runtime
are separately pinned in the operator scope. An unrelated prompt, seed,
reference, pipeline settings, adapter or asset cannot substitute.

## Explicit bounded execution

Use the ordinary CPU API dependency environment; no GPU or numerical packages
are necessary. After the operator has provisioned the genuine provider and
approved inputs:

```bash
python -m services.model_lab.scanner_bootstrap \
  --profile /absolute/private/scanner-bootstrap-profile.json \
  --expected-profile-sha256 EXTERNALLY_RETAINED_SHA256
```

All profile, current staff/head, canonical completed pair, case/inventory,
retention and provider-configuration gates precede even the one explicit
readiness health check. An existing original collection blocks before that
health request. Only a ready, qualified required-provider binding can arm the
collection. There are at most two scanner POSTs and no client retries. The
health request is not a scanner-call measurement.

The normal canonical artifact bridge authenticates original completed jobs,
nine agent calls/seven tasks, retained rights/byte identities and native/worker/
purge cleanup. Original output media is read only for the candidate output scan,
after its durable committed intent. Existing canonical reference validation may
authenticate original reference bytes during preflight; it never opens dataset
media or an archive.

The output scanner receives a bounded owner-only copy of the exact candidate
MP4, authenticated before and after its original call. Normal encrypted asset
scratch and the collector's own copy must both close cleanly. No database row
locks are held during that media copying, provider call or scratch cleanup.
Only the normal `safety.record` policy metadata and new collector tables are
written. A new calibration block/review cannot override or relabel the original
publication decision; it is not a delivery authorization.

## Durable original evidence

`model_lab_scanner_bootstrap_collections.attestation` authenticates the original
private profile, stable owner, original process/boot, canonical metadata and
full finite collection start. `model_lab_scanner_bootstrap_intents.receipt`
retains each original encrypted terminal receipt. These fields match the key
reference inventory; a `started` intent remains an active key-retirement writer
window. Neither ciphertext nor old intent/terminal evidence may be deleted or
rewritten. Counters only advance by one, up to two.

Deployment must also include the separately reviewed key-lifecycle future-table
guards (`3b03353`, integrated by the root agent) before enabling this producer.
The producer deliberately uses those exact reserved table/field names; it does
not conditionally omit missing tables or silently retire keys used by a new
schema. Owned integration controls verify both retained ciphertext inventory
and an otherwise-unreferenced key's active-writer retirement fence.

The stable owner derives original parent/candidate/input/output identities,
excluding profile path, expiry, inventory aliases and budget labels. An empty,
started, incomplete, unknown or completed original collection is status-only
for execution under any replacement profile. A lost ACK never authorizes another
call. A later resolver can authenticate an actually committed completed receipt;
it cannot fill a missing clock or repeat the original operation.

An original monotonic clock starts before each scan's durable intent commit and
finishes after the actual policy record commit and local cleanup. The output
interval conservatively includes byte copy/authentication and cleanup; neither
interval includes generation. Both fit the one original process and the total
600-second collection ceiling. GPU time and operating cost are never inferred.

The raw `safety.Decision` must be observed with no cached `case_id` before
`safety.record`. Its qualified allow/block status, reason, policy and release
must exactly match the canonical record's subject/phase/workspace/job/asset and
types. A matching existing policy row can be retained with `record_reused:true`;
the HTTP call is still original. An unqualified raw review cannot inherit a
concurrent qualified block. Unknown/error/timeout, changed source/provider,
revoked input or failed cleanup yields an incomplete/null clock and no retry.

## Budget integration and limits

The CLI returns a `reference` containing `collection_profile_sha256` plus exact
input/output `{receipt_id,receipt_sha256}` pairs. The trusted scientific registrar
accepts this only via a `budget_calibration` unit with:

```json
{"phase":"safety","resource":"pipeline_wall_seconds","bootstrap_scanner_reference":{"collection_profile_sha256":"...","input_receipt":{"receipt_id":"...","receipt_sha256":"..."},"output_receipt":{"receipt_id":"...","receipt_sha256":"..."}}}
```

The metadata-only resolver rechecks the current operator/head, authority,
inventory, original retained job/asset/native/lease metadata, original encrypted
receipts and actual raw/canonical policy binding. Both phases must be completed.
It returns **max(input wall, output wall)** as a conservative one-call envelope,
retaining both measured values. The unchanged exact schedule budgets two safety
calls per planned case. No scalar, one input-only scan or copied receipt can
stand in for the pair.

This is one same-case engineering point, not evidence that all critical-case
contents have the same latency. It does not include the critical whole-case
coordinator, generation, seven-agent work or a qualified three-endpoint evaluator.
It does not itself fund a campaign: all other measured components, complete
declared ceilings, independent budget review, qualification, rights and cohort
requirements remain mandatory. No genuine provider/inventory is provisioned by
these code changes, so actual collection and applicability remain unverified.

## Verification

CPU controls use synthetic keys/bytes, inert SQL and labelled native/approval
boundary doubles. They cover exact case matching, profile/source/expiry/caps,
pre-call intent ordering, two-call resolution, raw/dedup downgrade, failed
cleanup, output-byte mutation and no-replay before readiness. Run:

```bash
.venv/bin/python -B -m pytest -q -p no:cacheprovider \
  services/api/test_model_lab_scanner_bootstrap.py \
  services/api/test_model_lab_campaign_results.py \
  services/api/test_model_lab_power_registration.py
```

The separate `services/api/test_model_lab_scanner_bootstrap_owned.py` is prepared
for the explicit nonce-owned PostgreSQL wrapper. It tests committed intent
visibility from an independent connection before in-process HTTP transport,
actual `safety.record`/encryption SQL, immutable terminal/owner/counter guards,
unknown status-only and real staff revocation. It uses synthetic native/case
metadata and non-media placeholder bytes and can establish no safety/model
qualification. Only the root operator executes that disposable fixture; no main
database, real provider, runtime or GPU action is part of these source controls.
