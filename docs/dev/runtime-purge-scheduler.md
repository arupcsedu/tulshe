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
