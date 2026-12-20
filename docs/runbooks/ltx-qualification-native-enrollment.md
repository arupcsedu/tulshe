# Staged native qualification enrollment

This separate engineering path removes the circular requirement that a metric
already be qualified before its original generated-domain qualification cohort
can exist. It does not qualify a method, fund science, train an adapter, create
a scientific run or approve release. Existing ordinary private authority retains
its sixteen-pair limit and exact source document throughout.

The immutable066 v2 protocol first reserves all finite source/case slots and an
actual server timestamp, without future parent IDs. An explicitly approved067
grant then uses one actual already-approved private adapter and the pinned native
pair factory. It creates **one** original queued parent at a time. Both baseline
and candidate case slots bind to that real parent/config in the same transaction,
before any model job is visible to a worker. Completed batches never require
rotating the ordinary approval document. Unknown/failed originals never retry.

## Required inputs and order

1. Keep current source/head/runtime/license frozen. Obtain a genuine approved
   external issuer profile, separate human/expert keys and source/exposure audit.
2. Use066 `preregister` to freeze the full calibration/assessment groups and
   case slots, with independently reviewed prompts, plans and settings. Current
   policy requires at least30 calibration and80 assessment source groups. Groups
   are reserved by actual workspace/source SHA across training-manifest revisions.
3. Provision an operator-private externally pinned067 profile. It must cover the
   entire staged protocol, both variants per sample/seed, one existing registered
   source-adapter pair, actual GPU0 runtime/UUID, licensed host weights, credits
   valid through the full horizon, storage, retention and finite wall limits.
4. Admit the opaque catalog ID through the staff web API. The optional dedicated
   worker claims the original once and executes all pairs sequentially. Ordinary
   seven-role production workers perform the actual nine agent calls and two
   native video requests for every pair, with normal prices and moderation.
5. Use the real completed parent/config IDs from066 enrollments for bounded
   original decode/acquisition. Arrange genuine observations, independent
   reference judgments, independent same-generated-scene geometry evidence and
   external applicability review. The scoring issuer remains a separate gate.

Neither prompts nor generated2D video provide ground-truth3D geometry. Unknown
intrinsics, nonrigid/planar scenes, camera/object confusion or absent independent
geometry must abstain or remain unqualified. This adapter does not create human
reviews, scene anchors, reference labels, funding, operating-cost rates or a
positive certificate. Native enrollment completion alone cannot activate a metric.

## Approved private profile

Exact top-level keys are `schema_version`, `action_id`, `source_sha256`, `scope`,
`preregistration`, `source_pair_id`, `host_profile`, `prompts`, `pair_budget`,
`limits`, `expires_at`. Schema is `ltx-qualification-native-enrollment-v1-profile`.

* `scope` contains exact `workspace_id`, `campaign_id`, `operator_id`, integer
  `head_epoch`, `campaign_config_sha256`, `dataset_digest`,
  `serving_authority_sha256`, `serving_runtime_sha256`.
* `preregistration` is `{id,content_sha256}` for the real066 v2 row.
* `source_pair_id` selects one actual current registered approved private pair;
  it grants no permission to change the source adapter bytes or runtime.
* `host_profile` is `{path,sha256}` for the exact existing operator-owned native
  host profile. Its licensed weights/GPU0 UUID/dataset are checked. No optimizer,
  training action, native-image rebuild or old operation replay is performed.
* `prompts` is sorted unique `{sample_id,seed,prompt}`. Every UTF-8 prompt SHA,
  source group, seed and fixed native settings must match both issuer-frozen
  protocol variants. Extra, missing or duplicate slots fail before generation.
* `pair_budget` is `{max_credits:630,max_execution_seconds,max_storage_bytes,
  retention_days}`. Execution is300–7200s, output storage1–256MiB and retention
  1–30days. Generation is fixed5s/480p/16:9 and seeds42/43/44. These declared
  ceilings are not measurements or dollars.
* `limits` is `{max_wall_seconds,max_credits,max_storage_bytes,
  max_native_operations,max_active_parents:1}`. For `N` pairs it must cover at
  least `630*N` credits, `2*N` native requests,
  `N*(4*pair_output_bytes+2MiB)` storage and
  `N*(pair_execution_seconds+60)+120` seconds. Maximum grant lifetime is7days;
  the declared wall must fit the actual profile, issuer and protocol expiry.

With110 pairs, a successful complete generated cohort contains220 actual video
jobs and990 actual agent calls. At the conservative quote ceiling it requires
69,300 eligible credits. These are planned counts until original jobs actually
complete. An insufficient real duration/session policy, quota, retention horizon,
source, license, available device or safety service blocks execution. A days-long
cohort cannot be advertised as a short verification.

The original real staff session/step-up must be valid at admission. This explicit
service grant can outlast natural session TTL without renewal, while original
session existence/revocation, unchanged step-up provenance, current staff role,
membership/head/owner/rights and exact source/runtime/issuer remain checked.
Cancellation or loss ends new execution. Ordinary original-job cleanup retains
only its narrow existing custody; it cannot admit or replace work.

## Catalog, API and worker

Set `TULSHE_MODEL_LAB_QUALIFICATION_ENROLLMENT_CATALOG_FILE` to a private index:

```json
{"schema_version":"ltx-qualification-native-enrollment-v1-catalog","profiles":[{"id":"OPAQUE_APPROVED_ID","path":"/approved/private/qualification.json","sha256":"EXACT_EXTERNAL_SHA256"}]}
```

These are placeholders, not an approved runnable profile. Generate/review the
exact source SHA only after final source closure and deployment are frozen.

The shared service stays disabled unless
`TULSHE_MODEL_LAB_ENGINEERING_BOOTSTRAP_ENABLED=1`. The optional dev-services name
is `model-lab-engineering`, module `services.model_lab.bootstrap_worker`, with
kind `qualification`. No import creates resources or reads model/media/key data.

The new API module is `services.api.model_lab_qualification_enrollment`; it exposes
the same `catalog_status`, `admit_catalog`, `status`, `cancel` and
`claim(worker_id,collection_id=None)` contracts as the comparison bootstrap.
Web admission accepts exactly `{request_id,profile_id,expected_head_epoch}`.
Catalog preflight reads only approved catalog/profile/source/head metadata; it
does not resolve native weights, adapters, provider credentials or resources.
Full adapter preflight runs outside mutation locks. Commit rechecks all mutable
identities and approval metadata while holding the workspace lock. A same
request/profile/session returns the original; conflicting or consumed work is
status-only. Invalid queued originals commit a protected terminal negative result
instead of starving later queued work.

The worker calls `services.model_lab.qualification_enrollment.execute(claimed)`.
The trusted local CLI also exposes `admit` and `execute`, with the same explicit
profile/SHA/session-hash/request/head arguments as the comparison CLI. Paths,
commands, fake parent IDs, scores, approval flags and retry controls are absent
from HTTP input. Status always has `qualified_metric_issued:false`,
`scientific_training_admitted:false`, `quality_qualified:false`,
`release_qualified:false` and `max_active_parents:1`.

## Durable evidence and verification

067 stores `model_lab_qualification_collections` and original
`model_lab_qualification_pairs`. Pair intent and storage reservation commit before
command construction. Exact parent/slot enrollment commits before any job. Every
pair retains the actual canonical parent, native children, original single-claim
leases, settled credits and bounded cleanup acknowledgements. A missing ACK is
observed for at most60s; a veto, failed claim, unknown cleanup or invalid source
stops without creating another parent. The final grid must be an exact bijection.

Encrypted fields are collection `attestation`/`receipt` and pair `receipt`.
Collection `queued`/`running` or pair `started`/`queued` remain active writer windows
even after a parent is terminal. There is no claimed inclusive budget clock here.

Pure controls include a110-slot sequential software run, revocation before first
heartbeat, terminal genuine veto, strict finite profiles and an independent
actual-parent factory/config/enrollment-order test with explicit inert native and
issuer boundaries. Prepared nonce-owned PostgreSQL tests verify real immutable
SQL ownership, claims and enrollment transactions. Synthetic controls never
establish native/scoring qualification. Root alone runs owned SQL/native checks;
this implementation agent ran source/CPU tests only.
