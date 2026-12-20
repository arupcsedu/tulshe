# Original engineering comparison bootstrap

This is a separately approved engineering operation, not a scientific campaign
run, cohort funding decision, quality evaluation or release. It executes a fresh
full-input training action, copies its authenticated adapter into private serving,
runs the exact approved validation grid through ordinary paired media parents,
and collects a prospective original coordinator clock. Migration064 stores the
original grant, immutable phases, leases, storage reservations and sealed receipts.
Migration062 authenticates original job worker acknowledgements and cleanup.

No profile/catalog is installed by this source change. The optional dedicated
bootstrap worker must be explicitly enabled by the deployment operator. The
ordinary model-lab worker never claims the new engineering agent carrier.
Deployment opt-in is `TULSHE_MODEL_LAB_ENGINEERING_BOOTSTRAP_ENABLED=1`; the
optional `tools/dev-services.py` service name is `model-lab-engineering` and runs
`services.model_lab.bootstrap_worker`. The default remains disabled.
Root owns live PostgreSQL/Docker/GPU/provider/media actions. Source/CPU controls
do not qualify native performance or authorize a GPU activation.

## Required genuine inputs

* A current Kubric campaign head, current staff editor/owner/admin, exactly one
  active workspace owner, a real unrevoked session and recent step-up at admission.
* A server-private approved grant file and external SHA256. Its exact source
  digest must be regenerated/reviewed after all deployment changes are frozen.
* The approved current budget-request proof and typed official **validation**
  import. Every selected group must be disjoint from the immutable metric
  qualification/assessment reservations in066. No test media is opened here.
* A pinned prospective full-training/validation plan/case and current native host
  profile, matching LTX components, license, runtime, GPU UUID and recipe. V1
  supports text conditioning only; first-frame conditioning fails closed.
* Current private-serving authority, genuine local model availability, ordinary
  credits valid through the whole grant, daily/monthly/per-job ceilings and
  retention long enough to preserve all original job/output evidence.
* A genuinely available approved GPU. Existing physical-device, controller,
  unknown-action and foreign-process fences remain authoritative. GPU4 fault
  markers and the research pause are never cleared by this executor.

The service grant can last at most seven days. Its original session must remain
present and unrevoked; current staff/membership/head/owner/rights/source/license
and unchanged original step-up record are checked throughout. Natural session
TTL is not a renewal and does not end this explicit engineering grant. Revocation,
grant expiry, cancellation, lease loss or source change ends execution. Ordinary
scientific/private jobs retain their existing session/delegation limits.

The conservative whole-operation bound includes sixteen bounded outer agent
calls, the approved native pipeline ceiling, every paired-parent ceiling and
sixty seconds per pair for original worker cleanup acknowledgements, plus
bounded completion overhead. The bound must fit the declared wall and actual
profile expiry before admission and again before the original claim. A genuine
200-pair grid may take days. A short profile is rejected rather than advertised
as sufficient. Frozen deployment/source and the original process/worker are
required through completion; arbitrary restart/upgrade/resume is unsupported.

## Private profile schema

The file must be canonical absolute, owned/private, nonsymlinked and externally
pinned. `source_sha256` is `model_lab_comparison_bootstrap.source_digest()` after
the final deployment source closure is fixed. These are placeholders, not an
approved runnable action or authority expansion:

```json
{
  "schema_version": "ltx-comparison-engineering-bootstrap-v1-profile",
  "action_id": "REVIEWED_ORIGINAL_ACTION_ID",
  "source_sha256": "EXACT_CURRENT_64_HEX_SOURCE_DIGEST",
  "expires_at": "EXPLICIT_REVIEWED_UTC_EXPIRY",
  "coverage_mode": "partial",
  "scope": {
    "workspace_id": "CURRENT_WORKSPACE",
    "campaign_id": "CURRENT_CAMPAIGN",
    "operator_id": "APPROVED_STAFF_OPERATOR",
    "head_epoch": 1,
    "campaign_config_sha256": "EXACT_CURRENT_64_HEX_DIGEST",
    "dataset_digest": "EXACT_CURRENT_64_HEX_DIGEST",
    "budget_scope_digest": "EXACT_BOUND_64_HEX_DIGEST",
    "serving_authority_sha256": "EXACT_CURRENT_64_HEX_DIGEST",
    "serving_runtime_sha256": "EXACT_CURRENT_64_HEX_DIGEST"
  },
  "native": {
    "profile_path": "/approved/private/current-host-profile.json",
    "profile_sha256": "EXACT_CURRENT_64_HEX_DIGEST",
    "plan_path": "/approved/private/current-prospective-plan.json",
    "plan_sha256": "EXACT_CURRENT_64_HEX_DIGEST",
    "case_id": "EXACT_APPROVED_PLAN_CASE",
    "native_action_id": "NEW_ORIGINAL_NATIVE_ACTION"
  },
  "validation_import": {"evidence_id": "TYPED_CURRENT_IMPORT_ID", "digest": "EXACT_64_HEX_DIGEST"},
  "budget_request_sha256": "EXACT_APPROVED_64_HEX_DIGEST",
  "grid": [{"sample_id": "scn09600-cam00", "seed": 42, "prompt_sha256": "EXACT_CAPTION_UTF8_SHA256"}],
  "pair_budget": {"max_credits": 630, "max_execution_seconds": 1800, "max_storage_bytes": 33554432, "retention_days": 7},
  "limits": {"max_wall_seconds": 172800, "max_credits": 950, "max_storage_bytes": 2147483648, "max_native_operations": 3}
}
```

Limits are explicit ceilings, not observed consumption or dollars. Native
operation units are one training request plus two video requests per pair; native
stage counts are not conflated with request counts. The grid is sorted and unique
by sample/seed, uses validation groups/cameras and seeds42/43/44 from the pinned
request, and pins exact minimal/structured captions from the chosen recipe.
`coverage_mode=full` requires the entire frozen validation grid and sufficient
units for the final-grid budget comparison. Partial runs remain partial even if
every admitted operation succeeds. No first-budget scientific funding is needed
to admit engineering, and engineering cannot itself fund or freeze science.

Qualification currently reserves at least110 of the200 official validation
groups, leaving at most90 fresh tuning/power groups. A default200-group final
plan cannot receive full-comparison coverage from that smaller validation grid.
A plan with at most90 final independent groups and multiple views can meet a
200 matched-pair workload floor only when the actual all-endpoint/joint-power
analysis independently justifies it. Views and seeds do not create new independent
groups. The implementation never shrinks power requirements, reuses qualification
sources or adds repeat proxies to satisfy a calibration count; an infeasible
design must remain blocked or support a justified no-release report.

## Server catalog and web contract

Set `TULSHE_MODEL_LAB_COMPARISON_BOOTSTRAP_CATALOG_FILE` to an approved private
index, with no credentials in the index:

```json
{"schema_version":"ltx-comparison-engineering-bootstrap-v1-catalog","profiles":[{"id":"OPAQUE_APPROVED_ID","path":"/approved/private/comparison.json","sha256":"EXACT_EXTERNAL_SHA256"}]}
```

`catalog_status(conn,workspace_id,operator_id)` performs metadata-only preflight:
it reads the catalog, profile/source pins and current staff/head metadata. It
does not resolve host/provider/adapter/media/model inputs or reserve resources.
It returns only matching opaque IDs, campaign/head, pair counts, coverage mode
and declared limits. A listed profile is not admission or qualification.

`admit_catalog(conn,user,workspace,body)` accepts exactly
`{request_id,profile_id,expected_head_epoch}`. The route must finish its own auth
transaction before invoking it. It opens its own transaction and rechecks real
identity, current grant, all exact inputs/caps/credits/rights/head. HTTP callers
cannot supply paths, commands, scores, approval/qualification or retry flags.
The same request/profile/session returns the original row; a conflicting reuse
fails. `status(...,collection_id=...)` or `status(...,request_id=...)` is scoped to
workspace/operator and exposes no private paths, session tokens or attestation.
`cancel(...)` stops a queued grant or requests cancellation of the original run.

The dedicated worker calls `claim(worker_id,collection_id=None)` then
`services.model_lab.comparison_bootstrap.execute(claimed_row)`. Claim is atomic,
queued-only and single-use. Invalid/expired/revoked queued grants commit a bounded
encrypted incomplete receipt, allowing later independent queued work to be seen.
Started/unknown/expired originals are never requeued or replaced.

The trusted local CLI has explicit `admit` and `execute` subcommands:

```sh
python -m services.model_lab.comparison_bootstrap admit --profile APPROVED_PRIVATE_PROFILE --expected-profile-sha256 APPROVED_SHA256 --session-hash ORIGINAL_SESSION_HASH --request-id ORIGINAL_REQUEST_ID --expected-head-epoch CURRENT_EPOCH
python -m services.model_lab.comparison_bootstrap execute --collection-id ADMITTED_COLLECTION_ID
```

Use the project's configured interpreter/environment. Do not run example
placeholders, publish credential profiles, or point prepared SQL tests at the
main database. Application deployment supplies its normal required environment
and optional dedicated-worker opt-in; this module does not modify services.

## What is actually counted

The seven explicit `engineering-calibration-v1` skill files describe bounded
engineering work. The original outer sequence is master-plan, three parallel
developers, master-execute, three parallel verifiers, master-review, three
parallel developer audits, three parallel verifier audits and master-complete.
That is sixteen **observed** accounted jobs only after all sixteen complete.
The second wave independently challenges original identities, limits, omissions
and cleanup; it does not manufacture a model request to revise or authorize a
second native execution. Any genuine revise/block is terminal for this run.

Training uses the existing authenticated pinned prospective host executor with
a live current-grant guard. Its original signed engineering result, exact adapter
bytes and current runtime create a typed `authenticated_host_engineering` private
approval. It never aliases an old probe or scientific winner. Each grid item
creates one original ordinary production parent, nine genuine inner agent jobs,
and two native video jobs using unchanged native transport vocabulary. Opaque
engineering transport IDs never create scientific campaign rows or authority.

The inclusive clock starts before the carrier/training/first pair exists. A
durable output boundary precedes finishing. Qualification requires every original
worker ACK, single original lease/claim, settled credits, canonical output, scratch
cleanup/purge, all nine inner calls per pair, actual sixteen outer calls and the
signed training result. Missing ACK, veto, unknown cleanup, failed native action,
process/source change or incomplete grid gives no completed coverage receipt.
No retrospective clock or declared ceiling substitutes for an observed operation.
Pending original cleanup acknowledgements are observed within their finite bound;
an actual claim/lease anomaly is rejected. Cancellation and revocation preserve
the existing original-only planning-lane cleanup custody, without granting more
execution. Completed retained evidence can be resolved after its execution grant
expires; current source/head/license/owner/revocation and content checks remain.

The retained coordinator reference can be resolved through the existing budget
input verifier for the exact current campaign/head/budget scope. Its ordinary
`budget_coverage` function rejects partial grids and nine-call comparisons for
full-comparison budgeting. Registration of genuine cost/rate inputs and actual
scientific power/cohort funding remain separate. GPU time and dollars are never
invented from an inclusive wall interval. Human review wait and model-quality
evaluation are excluded. Quality, release and scientific flags stay false.

## Verification status and commands

Pure controls in `services/api/test_model_lab_comparison_bootstrap.py` cover
finite caps/source/split/grid checks, metadata-only catalog isolation, opaque
request rejection, actual distinct audit slots, real veto preservation, unchanged
strong-auth provenance, narrow multi-day clocks and rejection of partial budget
coverage. Existing coordinator/model-lab/private-output regressions also run.

`services/api/test_model_lab_comparison_bootstrap_owned.py` is prepared for root's
explicit nonce-owned disposable PostgreSQL harness. It checks immutable grants,
negative queued claims, unique original leases, terminal phases, monotone storage
and scoped status. Synthetic fixtures are not native, provider or scientific
qualification. Native/full-grid completion is pending genuine approved inputs,
reviewed source deployment and physical resource availability.
