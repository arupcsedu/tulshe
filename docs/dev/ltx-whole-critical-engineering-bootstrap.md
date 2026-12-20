# One original whole critical-case engineering bootstrap

This is a separate finite engineering admission, implemented by
`services/api/model_lab_critical_bootstrap.py`, the explicit
`services/model_lab/critical_bootstrap.py` CLI and migration065. It can run
before scientific F01 funding. It inserts no scientific run, cohort, funding,
review or result record and supplies no model-quality, safety or release pass.
The063 retained-output two-call sampler remains a different, smaller workload.

The full path is: approved exact case → original required input scan → fresh
candidate-only private native job → seven roles/nine genuine model calls →
original required output scan → protected publication → worker/native/purge
cleanup → canonical whole-case timing. Existing model vetoes remain binding.
An approved retained adapter can be reused; its old output cannot substitute for
this fresh candidate. No new optimizer or training result is claimed.

## Genuine prerequisites

- A current staff operator, strong original session and current Kubric head.
- A current authority explicitly allowing `budget_calibration`, its approved
  prospective budget request and critical inventory, one exact case proof and
  full request body. These are content-addressed private approved records.
  Expected allow/block is input identity, not permission to manufacture a pass.
- A qualified, ready **required** moderation provider, with genuine configured
  policy/release/endpoint/credential binding. GET catalogue/status calls never
  contact it. An absent provider remains a blocker.
- One current registered, independently approved private adapter/pair, current
  applicable license attestation, authentic source/runtime/custody and exact
  matching prompt/accepted parameters. V1 supports no reference asset and only
  the approved physical GPU0 runtime; GPU4 is untouched.
- Current private native/client configuration, matching pinned weights/text
  encoder, ordinary media/agent/ModelLab consumers and cleanup services. Nothing
  here starts Docker, displaces another service or generates an approval.
- Available credits/spending/storage/retention limits for the whole case.
  Admission grants no credit or storage waiver; canonical children recheck
  their normal reservations and settlement at execution time.

## Exact private profile

Supply one new owner-private mode0600 JSON file and independently retain its
file SHA256. The exact schema is `ltx-whole-critical-engineering-v1-profile`:

- `action_id`: fresh immutable opaque original ID; `session_hash`: the original
  operator's session; `source_sha256`: current `source_digest()`;
  `boot_sha256`: original `process_identity()` boot pin; timezone-aware
  `expires_at`: no more than24h ahead.
- `scope`: `workspace_id`, `operator_id`, `campaign_id`, integer `head_epoch`,
  `campaign_config_sha256`, `dataset_digest`, `budget_scope_digest`,
  `source_pair_id`, `candidate_digest`.
- `approval`: `authority_sha256`, `inventory_sha256`, `case_id`, `case_sha256`,
  `request_sha256`, `budget_request_sha256`.
- `scanner_binding`: `policy_version`, `scanner_release`, `endpoint_sha256`.
- `budgets`: integer `max_wall_seconds`300–7200, `max_credits` exactly405,
  `pair_storage_bytes`8–128MiB, `max_storage_bytes` at least four pair caps
  plus16MiB and at most2GiB, and `retention_days`1–30 within workspace policy.

The405-credit ceiling covers one225-credit video and nine20-credit agent
ceilings. Fixed current controls remain5s/480p/30 steps with the approved seed.
Existing base/adapter weights are prerequisites, not newly allocated storage.
The four-pair storage envelope covers bounded copies/working storage; the normal
native per-job byte limits remain enforced. Whole-case elapsed time is bounded
by the original grant; each original scan is additionally bounded to600s.

The stable consumed-case owner binds workspace/head/candidate/request. Renaming
the action, source-pair alias or budget namespace cannot replay the same case.
Changing a substantive approved request requires a new genuine approval.

## Entry points and opaque web integration

After root verifies source/SQL and provisions the genuine prerequisites:

```bash
.venv/bin/python -m services.model_lab.critical_bootstrap \
  --profile /absolute/private/new-whole-critical-profile.json \
  --expected-profile-sha256 EXTERNALLY_RETAINED_SHA256
```

This command admits, claims and executes once. An existing consumed original is
status-only. It does not resume an uncertain scan or generate a replacement.

For the staff dashboard, root can provision the private server-owned file named
by `TULSHE_MODEL_LAB_CRITICAL_BOOTSTRAP_CATALOG_FILE`. Its exact envelope is
`{"schema_version":"ltx-whole-critical-engineering-v1-catalog","profiles":[]}`;
each entry has only `id`, private absolute `path`, external `sha256`. At most32
unique opaque entries are allowed. HTTP callers supply only `request_id`,
`profile_id`, `expected_head_epoch`; paths and approval flags are rejected.

The API exports compatible `catalog_status`, `admit_catalog`, `status`, `cancel`,
`claim`, `execute`. The route closes its authentication read transaction before
`admit_catalog`; admission owns its preflight and locked metadata-only recheck.
The shared optional worker is disabled by default. It claims only pending
originals and must execute one original at a time in a process. No profile or
metadata/catalogue GET grants admission or performs provider/native/model I/O.

## Original evidence and terminal states

Pending → claimed → scanning → input_allowed → preparing → running → completed
is forward-only. A qualified input denial terminates as `input_blocked`, with
its authenticated original scan and **no generation**. It never covers the
all-allowed critical workload. Unknown input/output, revocation, timeout,
interruption or veto terminates/status-locks the original. An invalid pending
original becomes `unknown` with an encrypted unstarted receipt, allowing later
pending work to be considered without replay. Cancellation is terminal failed
with `OPERATOR_CANCELLED`, cancels only original canonical children, and never
turns an unfinished original into a new attempt.

Original intents commit before every scanner call. Raw provider returns must
match the canonical current policy row exactly; a deduplicated/upgraded allow
cannot replace an unqualified/block/review return. Output evidence is encrypted
even when publication is denied. No media path, key or credential enters the
public status response. Started/incomplete intents and terminal receipts cannot
be rewritten, deleted or retried.

Whole-case budget coverage needs actual **input_allow + output_allow**, one
fresh completed candidate, all nine original completed agent jobs/seven roles,
their binding model decisions and deterministic tests, original worker lease
ACKs, stopped heartbeat/scratch, native drain/restore and per-job purge ACKs.
An expected-block mismatch or protected block is not all-allowed coverage.

The monotonic clock begins at the original coordinator observer entry before
the input scan. It includes pair preparation, real agents/media, queue/CPU idle,
proof work and acknowledged cleanup. Pre-admission health/approval checks,
claim and derived observer-profile file creation are outside that boundary;
final receipt encryption/persistence and later human reviews are excluded.
GPU busy seconds, authentic operating cost and independent quality remain
separate evidence. A receipt is usable only through the existing typed
coordinator resolver and workload coverage checks; no caller timing scalar or
fake all-allowed flag can replace it.

## Verification state

Pure synthetic controls cover strict finite profiles, metadata-only catalogues,
original owner/request fences, locked rechecks, claim/cancel/retry behavior,
raw-policy downgrades, source/subject/process-bound scanner clocks and actual
seven-role/nine-call orchestration with binding model vetoes. Existing safety,
private serving, coordinator and orchestrator controls remain covered.
`test_model_lab_critical_bootstrap_owned.py` is **PREPARED**, syntax-checked,
and must be run only by root in a new `tests.verification.owned_postgres`
fixture. It exercises real065 SQL/crypto/transactions using explicitly inert
adapter/case approval metadata and in-process required-scanner HTTP. Such tests
are not native timing, provider qualification or scientific acceptance.
Native whole-case evidence remains absent until the genuine prerequisites are
provisioned and root performs the single newly approved original execution.
