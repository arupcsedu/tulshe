# Native Temporal recovery and selective dispatch

The December 4 engineering campaign ran eight real web jobs on physical A100s
0 and 4 against an isolated PostgreSQL/API/web/Temporal deployment. Six jobs
completed, one deliberate post-generation worker-loss case failed and refunded,
and one queued workflow was cancelled before inference. Seven original native
attempts were recorded; no inference was replayed. The existing main database
was not used by this campaign.

The final read-only audit joined browser quotes and submissions, PostgreSQL job
and journal rows, Temporal histories, native body/attempt receipts, physical
placement and encrypted artifacts. WAVs and the native 1280×720 MP4 passed full
CPU decoding. Successful jobs charged 445 nonmonetary fixture credits; the two
failure/cancellation cases released 120. No holds, open leases, financial drift
or pending native payload purges remained. The isolated database was exported
encrypted, and its processes, containers, network and volume were closed.

Recovery controls covered server restart with the same workflow run, lost relay
acknowledgement with the same workflow run, a durable capacity wait and queued
cancellation, and worker loss after the native child had drained. The worker-loss
control held the settlement writer until the ledger-only finalizer reached its
fourth attempt, then verified one refund and no second inference. Three histories
seeded with the previous workflow source replayed against the new implementation.

New native workflow histories retry settlement without a finite attempt ceiling.
The inference activity still permits one attempt. A versioned workflow patch
preserves the earlier retry commands for old histories. Heartbeats continue
while blocking worker/SQL work runs off the activity event loop. An authenticated
existing safety-held result survives a lost acknowledgement; this grants no
moderation or publication authority and does not certify CUDA drain.

New admission routing is **off by default**. Its two closed scope IDs are:

- `qwen35-9b-plain-v1`: the exact public Qwen3.5-9B plain-text release and limits.
- `kandinsky-native720-v1`: the exact native 1280×720 release, geometry, frame,
  memory, execution and sampling controls.

Schema, tool, reasoning, cache, Bengali, reference-image and 1088-to-1080 crop
variants do not inherit this scope. Model eligibility, safety, quote, capacity,
GPU fences and wallet authority remain with their existing checks.

For an explicitly qualified deployment, configure:

```sh
TULSHE_NATIVE_TEMPORAL_ENABLED=1
TULSHE_NATIVE_TEMPORAL_PROFILES='["qwen35-9b-plain-v1","kandinsky-native720-v1"]'
```

Run the corresponding Temporal queue workers and the supervised
`temporal-native-relay` service from `tools/dev-services.py`. Its command uses
`relay --preassigned-only`. Admission assigns the deterministic workflow marker
in the same PostgreSQL transaction as job, hold and outbox, excluding ordinary
workers before acknowledgement. The selective relay additionally requires a
matching static profile and queue: a canonical marker left by an older broad
relay cannot expand its model scope. The old broad relay remains a separate
compatibility command.

To withdraw new Temporal admission, set `TULSHE_NATIVE_TEMPORAL_ENABLED=0` and
refresh the API configuration. Keep the selective relay and queue workers alive
until accepted workflows finish. Do not erase accepted markers or send uncertain
inference to an ordinary worker. Existing idempotent recovery returns the original
job before checking new-admission configuration.

Root reruns passed 75 offline routing cases and 15 disposable-PostgreSQL admission
cases before integration. The separate earlier finalization/queue/controller
suites and actual replay/server/native controls retain their own denominators.
The [sanitized receipt](../../artifacts/verification/native-temporal-20261204/summary.json)
separates these tests from main activation, human quality, qualified moderation,
kernel attribution, actual cost and production/fleet acceptance.

Main activation subsequently passed against commit
`4ebaef874877027d91be2d1b017f8c8ed359f205`. Both exact profiles completed through
the normal main web composer, its existing PostgreSQL namespace and Temporal
server. The read-only audit verified two original native attempts, authoritative
usage, closed physical-0/4 leases, full MP4 decode and one-time settlement. Alice’s
existing seeded balance changed from 1,185 to 940; no credits were granted, and
seed/grant/fiat records were unchanged. Main now has 16 supervised services and
keeps development safety and Bengali disabled. Text completed in 4.880 s;
native720 completed in 389.133 s. This single video canary exceeds the 300 s
release target and establishes no production latency/SLO acceptance.
