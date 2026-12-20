# Independent runtime payload deletion

`python -m services.api.runtime_cleanup_worker --watch` polls the existing
canonical `runtime_purges` queue immediately, then waits five seconds after
each attempt. Each transaction claims at most one pending row using the
existing `FOR UPDATE OF p SKIP LOCKED` query. No job/intent is created or
backfilled by this worker. Route-specific identity/custody checks and exact
positive deletion acknowledgements remain in `runtime_cleanup.cleanup`.
The private LTX hook uses GET/DELETE or cold offline deletion; this scheduler
does not start inference or activate a model.

The supervised `runtime-purge` service is included in local default/all startup.
It has independent PID ownership and graceful shutdown through `dev-services`.
SIGTERM/SIGINT stop future polls. An in-flight original deletion must return
before exit; no forced termination, replay or replacement request is added.
Errors log only their class and retain the original pending queue semantics.

The general lifecycle daemon retains its backfill and deletion compatibility
fallback, now limited to one row so it cannot reserve twenty rows away from
the dedicated consumer during remote I/O. Other retention passes are unchanged.

The phase source closure includes this worker, the general cleanup scheduler
and the local supervisor. A prospective phase profile/private API authority
must use the refreshed source pins. Native training and private-video image
sources are unchanged. The original sixty-second cleanup wait, actual ACK,
worker/native drain, source, retention and custody checks are unchanged.

This separates deletion scheduling from unrelated lifecycle work. It does not
guarantee an acknowledgement within sixty seconds: backlog, an existing row
lock or slow/unavailable purge can still miss the deadline. In that case the
original clock remains unavailable. At one row per five-second interval,
thirteen older rows can exceed that wait even with instantaneous deletion.
Actual queue state and original acknowledgements must be checked during a
fresh bounded verification. No older failed workflow or unknown clock may be
replayed or backfilled. CPU lock-protocol doubles do not qualify PostgreSQL
concurrency or native deletion; separately owned SQL/runtime checks are needed.

## Verified checkpoint, December 20, 2026

Scheduler source `6e645b7259d0825af76e1a51172760ea066562a3` was integrated
and deployed as `87d74499444b500a953f42a5f5320ae768ff67bc`. The author and
an independent reviewer each passed 196 CPU controls with zero failures or
skips. The merged source passed 195 targeted controls, also with zero failures
or skips. These overlapping suites have different selection scopes and must
not be summed.

The operator executed 11 owned PostgreSQL controls: all passed in 17.11
seconds, with no skips. Actual cleanup SQL/transactions verified single-row
selection, exact True ACKs, failed retries, stale done-row preservation,
attempt rotation, two concurrent claims with `SKIP LOCKED`, a third nonblocking
poll and interrupted-transaction rollback. Only the route deletion callback
was synthetic. The exact owned container, volume and network were removed;
the application database was untouched. These are SQL producer controls, not
real native deletion or a loaded-queue latency guarantee.

The operator started the dedicated service at 09:26:34 UTC, verifying its
command and source, one-row batch and five-second wait. The retained start
observation reports zero models started and zero physical GPU0 compute
contexts. This is an attributed operator observation, not a new hardware
query or successful native-workflow test.

The previous v4 parent remains failed with
`PHASE_MEDIA_CLEANUP_NOT_ACKNOWLEDGED`; its encrypted phase reason is
`PHASE_CLEANUP_ACK_TIMEOUT`. Its original worker cleanup completed, reporting
443.959475787 local seconds, but the full parent media-phase duration remains
null. The canonical purge succeeded on its first attempt without error
61.973626 seconds after the completed job update, 1.045820 seconds after
parent failure. Later authentication of those prerequisites does not restore
the original clock, replay the failed parent or qualify the missing interval.

The deployed metadata authority version 9 still allows only official evaluation
import and inventory registration. Its two metadata records retain the prior
25 records, all 38 curriculum rows, five phase tables and three failed parent
rows. The private API/phase source digests changed; prospective pair/collector
profiles must bind the current pins. All 34 training-probe and 82 private-video
image sources remain unchanged. This grants no broader
scientific, native or release authority.

The [sanitized verification artifact](../../artifacts/verification/runtime-purge-scheduler-20261220.json)
pins the source, tests, SQL custody, late acknowledgement and service-start
proofs. Complete native verification of a separate fresh v5 workflow remains
pending its own terminal evidence. No quality, powered-budget, T0-T9 or release
qualification is claimed.
