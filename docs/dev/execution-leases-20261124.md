# Execution lease accounting — November 24

Durable dispatcher lease receipts and a bounded Staff allocation report are
implemented and running on main product `dbb448e756cdcc8fe44110f41014588d47e19a8b`.
The exact integrated push `2b3e5cf`
[passed hosted CI](https://github.com/arupcsedu/tulshe/actions/runs/45417210600):
2,691 Python tests passed with seven explicit skips,367 web tests/build and all
five Chromium tests passed. The [exact receipt](../../artifacts/verification/github-ci/hosted-2b3e5cf.json)
binds all1,736 source hashes,13 step logs, artifact checksum and cleanup. This
does not establish native kernel, actual fiat or fleet qualification.

## Recorded behavior

[Migration035](../../services/api/migrations/035_execution_leases.sql) and the
[producer](../../services/api/execution_accounting.py) retain each actual claim,
renewal deadline and logical close reason. The grant timestamp comes from
PostgreSQL after workspace/job/outbox/capacity locks. Stale tokens cannot renew
or close a newer claim. Reclaim, completion, partial Stop, failure, cancellation,
safety hold and provider deferral preserve separate intervals before clearing
their current token. Provider retry backoff is outside its execution interval.
Header/rate snapshots and closed rows cannot be updated or deleted.

Records contain job/workspace IDs, accepted model pins, queue/pool, placement and
timestamps. They contain no prompts, outputs, raw lease tokens or private URLs.
Existing jobs are **not backfilled**. Missing claim history, absent outbox rows,
unknown placement and backwards clocks remain explicit unknowns.

The [Staff report](../../services/api/execution_reports.py) uses the existing
local staff action worker (`cpu-dev`): `operations.execution_report`. Its fresh
repeatable-read, read-only capture freezes a server-selected timestamp, scope,
ordered lease rows, job cohort, summary and digest in one durable action result.
Pages/export never revisit mutable producer rows. Reads require current staff,
session and fresh step-up both before collection and at final response authority.
Publication separately rechecks creator authority and cancellation.

| Bound | Limit |
| --- | --- |
| Lookback | 1–168 hours; default24 |
| Scope | Optional workspace and resource pool |
| Capture | At most10,000 lease rows and10,000 cohort jobs;8MiB snapshot |
| Query | 3-second statement /1-second lock deadline |
| Page | 1–200 rows; Staff offers5/25/100 |
| Retention | 24hours; at most16 retained snapshots /64MiB, including pending reservations |

Overflow fails explicitly without a partial aggregate. Generic action status,
replay and overview return compact descriptors. Cursor HMACs bind the snapshot,
action, current reader, scope, position/key and expiry. Expiry erases row contents
but retains the action/idempotency tombstone; the original key cannot recapture
a different cohort. An expired report returns410.

## Allocation estimates are a separate measurement

GPU allocation intervals are unioned per physical device, so overlaps count once.
Failed, cancelled and partial intervals contribute. CPU rows show their actual
control-plane interval but contribute no GPU allocation seconds. Optional
`TULSHE_ALLOCATION_RATES_FILE` captures an immutable server-declared USD/hour
profile at claim. Missing/invalid files preserve unknown rates and do not block
jobs. The strict file format is documented in `allocation_rate()`; no authentic
rate profile was installed by this packet.

Mixed/unrated coverage, missing history, unknown placement or clock anomalies
withhold the overall estimate. The per-completed-job ratio divides recorded GPU
allocation estimates by distinct completed jobs in the **selected capture
cohort**, including CPU jobs when unfiltered. That cohort includes jobs created
or updated in the lookback, intersecting lease rows and overlapping outbox
deadlines. It is not a count of historical completion events strictly inside the
window. It must not be treated as measured delivered unit economics.

`native_kernel_seconds` and `actual_fiat_usd` remain null. Logical lease closure
does not confirm CUDA release. No wallet, SKU, settlement, customer credit policy
or existing `tulshe_gpu_seconds` telemetry is changed.

## Verification

The producer commit is `b1f45bf`; report commit `b22a28f`; shared contracts/UI/CI
`d62da41` plus denominator clarification `47e538e`; independent QA `dbb448e`.
[Integration](../../artifacts/verification/execution-leases/integration.json)
binds the main and isolated committed trees exactly. Evidence scopes overlap;
the following counts are not one additive campaign denominator.

| Evidence | Result |
| --- | --- |
| [Producer and existing publication/fencing regressions](../../artifacts/verification/execution-leases/producer.json) |179 passed,0 skipped; seven tested source hashes match integration |
| [Report/admin/retention owner checks](../../artifacts/verification/execution-leases/reports-owned.json) |58 passed,0 skipped; four source hashes stable |
| [Independent PostgreSQL/API](../../artifacts/verification/execution-leases/api-20261124T143209Z-53891e.json) |76 passed,0 skipped;1,720 input hashes stable |
| [Real Chromium](../../artifacts/verification/execution-leases/browser-20261124T143140Z-fb6fc5.json) |One journey /12 checks; seven completed CPU jobs, seven closed leases,140credits; original six-row snapshot stays fixed |
| [Actual CI browser wrapper](../../artifacts/verification/execution-leases/ci-stage.json) |Same12 checks; canonical accounting, source custody and independent schema/port cleanup pass |
| [Web](../../artifacts/verification/execution-leases/web.json) |Production build and367 tests pass |
| [Portable contracts](../../artifacts/verification/execution-leases/contracts.json) |330 round trips /110 snapshots per language;91 old-consumer reads per language;109 schemas; no native device claim |
| [Migrations](../../artifacts/verification/execution-leases/migrations.json) |Seven prior prefixes to035, concurrent/idempotent upgrades and old SQL readers/writers pass; no invented intervals |
| [CI guards](../../artifacts/verification/execution-leases/ci-guards.json) |90 pass |

[Earlier failures](../../artifacts/verification/execution-leases/verification-history.json)
remain recorded, including the first locator timeout and root's undersized
disposable PostgreSQL volume. The corrected runs did not require a product bug
fix. [Cleanup](../../artifacts/verification/execution-leases/cleanup.json) removed
the owned CPU verification database, volume and plaintext scratch.

## Running app and remaining work

[Deployment](../../artifacts/verification/execution-leases/deployment.json)
applied035 at zero active work and refreshed all14 backend services; all15
managed services and API/web health checks pass. The
[main API smoke](../../artifacts/verification/execution-leases/main-api.json)
creates/replays one bounded one-hour report, verifies compact status/export and
post-logout denial. That report has zero new lease rows; existing jobs were not
assigned invented history. Customer jobs, leases and credit totals are unchanged.

Open **Staff → Verify local staff identity → Execution allocation**, then capture
and open a report. New ordinary CPU jobs will produce real dispatcher receipts.
The separate Chromium campaign exercises actual populated pages and downloads.

The [dated runtime observation](../../artifacts/verification/execution-leases/current-state.json)
retains allowed A100s **0 and4**, all12 cold profiles stopped and their backups,
and the unrelated allocation unchanged. All16 GPU capabilities remain unavailable;
no model was started. Genuine per-request kernel attribution, real rates,
representative success yield and fleet/vendor economics remain open. The193-row
matrix therefore stays145 implemented /47 partial /one superseded.

Next, after this integrated push passes: implement a bounded server-owned JSON
preset registry plus `outline-json-v1`, preserving the old answer preset and
requiring independent native qualification for each schema. Broader scoped tools,
reasoning, model/rights/quality and platform/fleet gates retain separate work.
