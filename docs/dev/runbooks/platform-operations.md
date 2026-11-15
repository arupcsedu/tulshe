# Platform operations and qualification

P5 supplies executable controls and local drills. It does not establish a regional
RPO/RTO, a qualified moderation model, storefront approval or80/152-GPU capacity.
The source discrepancy between the brief and PDF remains in ADR0002.

## Private administration

Public ingress must reject `/internal/`; `infra/staging/gateway.conf` does so.
Private metrics/readiness require `X-Operations-Token`, matched against a mounted
`TULSHE_OPERATIONS_TOKEN_FILE` with at least32characters. Route controls, writer
promotion and moderation resolution also require a current staff account and a
fresh session step-up. Ordinary owner/admin/billing roles grant no operator access.
No secrets are embedded in images or returned by these endpoints.

`GET /internal/operations/metrics` returns low-cardinality Prometheus aggregates.
`GET /internal/operations/readiness` checks database/ledger, encryption keyring,
financial writer and the exact pinned moderation release. Required moderation
fails readiness when its authenticated private health does not match policy and
scanner release. A non-development deployment additionally requires database TLS
and verified encrypted storage. Setting an attestation flag is not proof of an
approved storage/KMS installation; the deployment owner retains that evidence.

## Route quarantine and financial fencing

`PUT /internal/operations/controls` accepts scope `capability`, `model` or
`provider`, resource ID, paused/unsafe flags, bounded reason code and expiry.
Safe maintenance closes new quotes/admissions while already accepted safe work
drains. Unsafe quarantine has no automatic expiry and rejects accepted execution
and protected artifact access. Controls are audited and affect only matching lanes.
Clear a control explicitly after independent recovery evidence. Never alter an
accepted quote, model pin, journal or wallet balance to recover an incident.

With `TULSHE_WRITER_FENCE_REQUIRED=1`, every financial writer must match mounted
`TULSHE_WRITER_CELL` and `TULSHE_WRITER_EPOCH` against the unexpired database fence.
Shared transaction locks serialize financial writes against an epoch promotion.
Private staff promotion increments the epoch atomically; the old cell is rejected.
An authenticated active cell can renew before expiry; an expired cell cannot
resurrect itself. Reconcile state and promote deliberately after lease loss.

```sh
.venv/bin/python -m infra.failover --output infra/evidence/p5
```

This drill creates/drops its own SQL schema, runs real credit grants and proves
stale-epoch rejection, new-writer success, duplicate grant replay, expired-lease
rejection and balanced journals. It does not fence a disconnected old PostgreSQL
primary. A regional promotion additionally needs external quorum, old-primary
network/storage/WAL fencing, replication replay bounds and independent recovery.

## Moderation, quarantine and appeals

`TULSHE_SAFETY_MODE=development` is available only in cpu-dev and is explicitly
unqualified. There is no keyword filter masquerading as a qualified scanner.
Required mode calls a fixed private scanner origin with a mounted service token,
an exact policy/scanner revision and the validated content digest. Text, lyrics
and style remain data. Media bytes stream through the private scan boundary with
size limits; scanner responses are bounded to64KiB. Missing, malformed, changed
or unqualified scanner results become review, never allow.

Input review commits a scoped case without a hold or job. Output review retains
validated bytes privately as scanning plus an encrypted result, leaves the job
validating and keeps its original hold. Required-mode text buffers before review;
unreviewed tokens do not enter SSE or public snapshots. A user can inspect their
case and submit an encrypted appeal reason. The Create flow has no review button.

Only private staff+step-up resolution invokes the coordinator's publication
callback. It rechecks current bytes, tenant, expiry, cancellation and terminal
state, then publishes/settles the original result once. It never infers again.
Deny, expiry and cancellation release the hold and clean quarantined bytes. An
automatic block has already failed/refunded; an appeal does not reopen a terminal
financial decision. A later attempt requires a new explicit request/quote.

Review caches bind workspace, subject digest, policy and scanner version. A new
stricter scanner decision cannot reuse an old automatic allow. Human approval
under an old policy cannot bypass a changed policy. Case/audit records contain no
raw prompts or media; appeal/review reasons are encrypted separately.

## Encryption and key custody

`crypto.create_keyring(path)` creates a0600versioned AES256 keyring and returns
only key IDs. Mount it at `TULSHE_CRYPTO_KEYRING_FILE`. With object encryption on,
ready objects hold authenticated chunk envelopes, bound to
`artifact:workspace_id:asset_id`; plaintext size/SHA/MIME remain authoritative
asset identities. Ciphertext size/SHA are separate transfer checks. Downloads and
editor inputs decrypt only into a protected tmpfs directory and remove temporary
plaintext after use. Legacy plaintext objects remain readable until an audited
migration; enabling encryption does not silently claim old data was migrated.

The mounted signing key has its own purpose and lifecycle. Do not reuse it as the
object key. Database volumes and telemetry backends require encrypted storage and
key recovery managed by the deployment platform; application envelope encryption
does not prove PostgreSQL data pages or external logs are encrypted.

```sh
.venv/bin/python -m infra.key_lifecycle inventory --keyring /mounted/app-keyring --archive-keyring /mounted/backup-keyring
.venv/bin/python -m infra.key_lifecycle rotate --keyring /mounted/app-keyring
```

Rotation retains old keys and is serialized against concurrent rotations. New
objects use the new active key; existing objects remain decryptable. Inventory
reports unknown reference IDs without key bytes. Preserve all required recovery
key versions outside the application host. Retirement refuses an active/referenced
key, malformed envelope, in-flight job/upload or retained backup. Backup inner
records can still reference old keys even when the outer envelope was rekeyed;
drain writers and complete an independent key-archive restore audit before any
retirement. No live key was retired by the local verification commands.

## Encrypted snapshot restore

```sh
.venv/bin/python -m infra.backup_restore --container tulshe-postgres --output infra/evidence/p5 --keyring /mounted/backup-keyring
```

The command holds a repeatable-read source snapshot, discovers every base table,
encrypts the dump before persistence, restores through private tmpfs into a
uniquely named database, checks all counts, journal balances, wallet projections
and job pins, then drops only that scratch database. It leaves the source data
unchanged. Preserve the encrypted dump and its recovery key separately. The local
cpu-dev fallback creates `.data/backup-keyring.json`; that is a development custody
mechanism. This drill verifies the database copy, not external object versioning,
vendor deletion, physical regional failover or every historical encrypted field's
key custody. Unknown historical fixture keys must be reported as a recovery gap.

## Telemetry and safe failures

Explicit SDK instrumentation records API latency, admitted job queue/runtime,
stream first chunk/intervals, authoritative token usage and credit units. Chunk
counts are not relabeled as tokens; absent GPU timing or cost is omitted. Metrics
never label user/workspace/job/transaction IDs, prompts, receipts or signed URLs.
The optional GPU sampler reports actual A100 utilization/memory for reserved
indices0/1/2/4 and excludes display index3. Private metrics aggregate ledger drift,
held age, unknown providers, safety review and deletion backlog from PostgreSQL.

Local encrypted traces use `TULSHE_OTEL_ENABLED=1` plus
`TULSHE_OTEL_ENCRYPTED_TRACE_FILE`, with the mounted crypto keyring. The actual
OTel SDK writes bounded AES-GCM records and retains keys across rotation. OTLP
export requires an approved private collector origin and TLS configuration;
collector config filters span attributes again. No automatic HTTP/body/SQL
instrumentor captures private input. The outer `SafeErrorBoundary` logs only a
bounded exception class, returns a generic failure and suppresses failing-row
traceback text; typed API errors remain unchanged. Interrupted streams close and
clients recover through durable status/cursors.

`observability/config/alerts.rules.json` contains11validated Prometheus rules;
`dashboard.json` is the private Grafana dashboard. On-call destinations and paging
ownership must be assigned before deployment. The following incident headings
match rule runbook anchors.

### BillingIntegrity

Fence the affected financial lane. Preserve append-only journals and reconcile
available/held balances from postings. Page immediately on any imbalance/drift.

### TerminalSettlement

Investigate terminal reservations older than five minutes; replay the original
terminal/settlement intent, never a replacement debit.

### ApiFastBurn

Inspect both5minute/1hour windows and minimum traffic before shedding affected
admissions. Keep snapshots, cancellation and existing work accessible.

### ApiSlowBurn

Compare30minute/6hour windows, dependency errors and capacity; avoid paging from a
single tiny-volume spike without supporting probes.

### AdmissionLatency

Inspect quote/submit P95, database locks and admission budgets. Do not trade ledger
atomicity for a latency target.

### ProviderReconciliation

Retain original operation/request IDs and holds while upstream spend is ambiguous.
Poll or reconcile approved invoices; never issue a parallel paid attempt.

### QueueAge

Throttle the affected lane and check qualified worker health. Do not switch a
user's model/provider or increase the accepted cap to clear a queue.

### DeletionBacklog

Access must already be revoked. Retry object/part cleanup through the same
tombstone until last issued presigns expire; preserve required audit exceptions.

### SafetyReview

Keep results private, assign a qualified reviewer and let expired reviews refund.
Do not bypass the scanner or release unverified bytes to reduce queue age.

### SecurityFailure

Investigate signature, tenant, egress and safety signals with redacted traces and
scoped audits. Rotate only the affected workload credential and verify rejection
of the previous version before restoring traffic.

### RuntimePurge

Keep the original purge record and retry the exact private engine receipt/result
deletion. A temporarily missing helper must remain pending and observable; never
mark deletion done merely because a worker was restarted.

## Bounded load, planning and staging templates

```sh
.venv/bin/python -m infra.queue_drill --output infra/evidence/p5
.venv/bin/python -m infra.fleet_replay --output infra/evidence/p5/fleet-replay.json
```

The first command runs real isolated PostgreSQL, four final CPU worker processes
and local codecs across40fixture jobs, kills one owned worker after a persisted
token, expires that lease, recovers the same job and checks backpressure and all
settlement invariants. It makes no real GPU/provider call. The second executes15
discrete-event scenarios: pilot and20k-paid/200k-Free,80/152-GPU alternatives,
baseline/full-Free/music-heavy/video-heavy and one graceful worker drain. Exact
measured smoke profiles/hashes remain attached. Missing research profiles and
sellable envelope/quality/fleet/overflow qualification stay blocked. No production
fleet was allocated and no contracted overflow was inferred.

`infra.render_staging` renders digest-pinned control images, per-role service
accounts, non-root/read-only/resource-limited pods, tmpfs plaintext, CSI secrets,
approved encrypted PVCs, strict workload mTLS and deny-by-default network policy.
External research/provider egress is restricted to a separate CONNECT proxy with
fixed destinations and private-address denial. SDK clients must explicitly use
that approved proxy or a validated transparent egress gateway; `trust_env=False`
must never be weakened to accept user proxies. Native GPU cells retain their own
profiles under `infra/gpu/`. The renderer does not apply infrastructure. It needs a
real approved storage class, database TLS, secret-manager roles, mTLS-capable CNI,
private model/scanner dependencies and independently qualified policy versions.
