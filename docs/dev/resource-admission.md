# Local resource admission and fairness

Wallet eligibility and operational capacity are separate checks in the same
PostgreSQL admission transaction. A rejected request creates neither a job nor a
wallet hold. Idempotent admission returns the original job before capacity checks.
Every 429 overload response has Retry-After: 2 and a typed constraint and pool ID.

Migration031 installs deployment-managed resource_pools and durable job_capacity
records. Initial limits describe this local four-A100 deployment and bounded CPU
workers. They are not measured production throughput. Each native GPU pool permits
one live fenced execution lease. Speech, songs, sound effects and video share the
same gpu-media pool, including fairness across their short/long worker queues.
Text, research and diffusion use separate pools. Per-pool/per-capability job counts,
aggregate context tokens and conservative queued GPU-millisecond estimates bound
outstanding work. A global1000-job cap is serialized across all pools.

Context reservations use the full admitted input ceiling plus the selected output
ceiling. Model research reserves its largest sequential synthesis-stage envelope,
not the sum of its two sequential model calls. GPU-millisecond estimates are
explicit planning ceilings from bounded worker envelopes. They never replace actual
model usage, GPU telemetry, delivered-cost measurement or integer wallet accounting.
Limits must be changed through a reviewed deployment migration, based on independent
measurements before increasing production exposure.

Claims enforce live execution slots and aggregate context tokens using database
lease timestamps. Atomic expiry/reclaim changes the lease token; an old worker
cannot publish or settle. Terminal settlement releases the durable capacity record
once. A validating safety hold or unknown provider operation retains admission
capacity while consuming no completed-worker execution slot. Older app writers
without capacity records are still counted from their accepted job envelopes, and
older terminal writes cannot leave stale operational occupancy.

Schema compatibility does not make an old application enforce a new policy.
Before rolling back to a binary without these admission/claim checks, pause new
admissions and drain affected queues, or select a capacity-compatible rollback.

Weighted finish times use admitted resource work and tier weights Free1, Creator2,
Pro4, Team/Enterprise10. A durable per-pool virtual clock advances when work starts;
new requests cannot continually reset their place ahead of another workspace.
Each shared pool selects its earliest eligible finish tag across worker queues.
This is nonpreemptive service: one long running generation can delay the next short
request. The local deterministic PostgreSQL test keeps both tiers backlogged and
observes20Pro/5Free claims over25service opportunities, with free service in every
five. This is scheduler evidence, not latency or production-load qualification.

Private operations metrics expose only bounded pool labels, counts, limits and
reserved estimates. They do not expose workspace IDs, prompt contents or wallets.

Run the owner checks with:

```sh
.venv/bin/python -m pytest -q services/api/test_capacity.py
```

The tests use isolated full-migration PostgreSQL schemas, real synchronized
transactions and synthetic fixture jobs. They perform no inference or paid calls.
