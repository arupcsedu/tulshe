# Local operation, recovery and qualification

The default profile is disposable CPU development. Keep the known-good local
profile available while qualifying engines or native clients. Every new route
needs its own immutable model/image/license/evaluation manifest; a working HTTP
adapter is not an approved customer capability.

Run these commands from the repository root with the environment from
`docs/dev/README.md`, or replace `python` with `.venv/bin/python`.

## Queue and restart

Stop/restart `python -m services.api.worker` without deleting the database. A job,
hold and outbox row commit together. A killed worker's lease expires and the next
claim resumes the same deterministic release; persisted text prefixes avoid
duplicate visible output. Cancellation and completion elect one terminal winner
under the workspace/job lock and settle once. Do not manually rewrite balances,
journals, original quotes or job pins. A busy queue returns 429 with Retry-After;
existing accepted work remains queryable/cancellable.

For Temporal, keep separate queue workers and the relay running. After a lost
dispatch acknowledgement the relay reuses the same workflow ID and treats an
already-started response as success. To target a recovery investigation:

```sh
python -m services.worker_control.temporal_worker relay --once --job-id JOB_ID
```

Do not run CPU and Temporal dispatchers against the same undispatched pool. CPU
claims exclude recorded Temporal intent. Current orchestration workers execute
deterministic fixtures; real model admission/routing stays disabled pending full
engine qualification and deployment fencing/operational review.

## Assets and deletion

Assets enter uploading/scanning before ready; only ready assets get download
capabilities. Local links last five minutes; request another authorized link on
expiry. S3 quarantine keys are separate from validated checksum-bound keys. A
validator seals exact checked local bytes, avoiding overwrite races. Metadata
publication and the accepted worker result share terminal arbitration. Signed
links are checked against current deletion/expiry state on delivery.

Delete an asset/project/account through the API to revoke access first. Run
`python -m services.api.cleanup` from the matching storage profile to physically
remove marked/expired objects and audit completion. Schedule that command through
the environment's service timer in a deployment. Backup retention and legal holds,
vendor deletion and irreversible checkpoint retirement need production policy;
the local cleanup tool does not claim those external controls.

## Purchase and provider incidents

Local checkout returns a server-signed **pending** receipt. Verification alone
never grants funds; a signed canonical fixture event changes the purchase state.
Use `services/api/purchases.signature` only in the disposable fixture environment.
Replay events by their original IDs; changed payloads conflict, stale versions
cannot undo refunds and a refunded older subscription cannot remove a newer plan.
Paid lots do not expire. Refunds append reversals; their journal history remains
unchanged. The local reducer is not Stripe/Apple/Google sandbox evidence.

Provider attempts persist intent before submit. Never repeat a potentially billed
remote operation after an unknown outcome. Poll/cancel/reconcile using its stable
request/remote ID. Suspend only the affected provider through the gateway circuit
while first-party fixture lanes remain available. Actual vendor terms, receipts,
settlement invoices and bounded paid canaries remain prerequisites. Customer
charges can never exceed their immutable quote.

## Backup and restore

```sh
python -m infra.backup_restore --container tulshe-postgres --output artifacts/operations
```

The command exports a real repeatable-read PostgreSQL snapshot, restores into a
new uniquely named temporary database, compares table counts, checks all journals,
reconstructs lot projections and validates release pins. It drops only its own
scratch database and leaves the original untouched. Dumps remain in ignored
`.data/backups/`; do not commit private exports. Use the actual Compose container
name when applicable. Regional single-writer fencing, external object backups,
multi-zone recovery and the proposed RPO/RTO require an isolated deployment drill.

## Model release and capacity

`python -m ml.pipeline smoke --root /tmp/tulshe-release-drill` performs real tiny
CPU adapter training, rights/evaluation checks, signed registration, staged local
canary, sticky pin and rollback. Rollback changes new work; retained jobs keep
their accepted release. A retired unsafe release fails closed. The file registry
is a single-operator local tool; production RBAC/managed signing and transactional
deployment control are launch work.

See `infra/gpu/` and `docs/dev/model-compatibility.md` for private bounded staging
commands. Reserve one real GPU per worker first. Indices 0,1,2,4 are A100 80 GB;
index 3 is the display GPU and is excluded. Never conflate CUDA availability,
model smoke, parser conformance, model quality or an SLO/load run.

`python -m infra.capacity --help` accepts measured/explicit GPU-seconds,
utilization, success yield, arrivals and rate. Its worker count is a throughput
floor with a one-GPU-loss alternative, not P95 queue delay. The requested
20,000-paid/200,000-Free, 80/152-GPU alternatives have no supplied workload trace
or measured capacity qualification. The PDF uses smaller planning cases; the
source discrepancy is preserved in ADR 0002. No infrastructure purchase is made.
