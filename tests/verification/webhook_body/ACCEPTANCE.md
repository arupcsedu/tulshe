This packet uses the actual public API source in one fresh child, a prebound
loopback socket, an isolated DATA_ROOT and only synthetic signing material.
Lifespan is disabled. Before main.py imports, DB connection/transaction,
reducers, payment-secret access, vendor methods, outbound HTTP/socket calls and
subprocess creation are guarded and counted. No accepted purchase event,
provider, paid account, PostgreSQL, browser, model, GPU or shared service is used.

One raw-HTTP campaign runs fourteen sequential requests, seven per real route:

- Fragmented chunked tiny body with CRLF, whitespace and a split UTF-8 codepoint:
  the original invalid-signature or disabled-policy 401 gate is preserved.
- Exact100000/1048576-byte complete body preserves the same401 gate. The fixture
  route's actual signer sees exact original bytes, checked against an independent
  HMAC oracle; no valid signature is submitted and no event is authenticated.
- Declared cap+1 is rejected413 before the first ASGI receive; no body is sent.
- Chunked cap+1 is rejected413 before EOF; no terminating chunk is sent.
- An under-cap stalled body and a continuously trickled body each return408
  under the actual default absolute10-second input deadline. Two seconds of
  observation tolerance covers process scheduling/HTTP delivery; it does not
  change the application deadline.
- Client disconnect leaves no active handler and records the typed400 path.

All observer/request state must be inactive between requests; all business guard
counters remain zero. The whole campaign is bounded90seconds, preserves partial
checkpoints/failures and checks exact owned PID/starttime, port rebind and frozen
source before/after. Parent and child never load a default database config.

Run the one pytest case only after coordinator source freeze/commit. The CLI is
additionally gated by TULSHE_WEBHOOK_BODY_EXECUTION_RELEASE=1 and requires an exact
committed source SHA plus a fresh output folder. Its result means this finite
boundary contract passed. Existing staged Nginx20MiB/30s idle limits, deployment
reachability, global concurrency, memory/DoS, actual payment vendor qualification
and any infinite-retention claim remain outside this packet.
