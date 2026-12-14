# External text-model MCP backend — December 14, 2026

The private backend and client are implemented at source `32b124a`. They connect
operator-configured OpenAI-compatible chat models through authenticated MCP
Streamable HTTP. The live connection check completed against the existing
self-hosted `Qwen/Qwen3.8-27B` model on physical A100 **0**. No external hosted
supplier account was exercised: no such model endpoint/credential profile has
been supplied. A100 **4** continued running its original music model.

## Implemented behavior

Three fixed tools expose profile discovery, one text request, and recorded
status: `model.capabilities.v1`, `text.generate.v1`, and
`generation.status.v1`. The service binds only loopback and reuses the existing
MCP 1.21.0 bearer authentication, bounded sessions and shutdown handling.
Endpoints and credentials are operator-owned configuration, never tool inputs.
Discovery includes model/profile pins, limits, region and handling terms while
excluding credential paths, token values and upstream URLs.

Each generation binds explicit consent to an immutable profile digest. Strict
schemas reject extra fields, coercible booleans, unsupported endpoints and
out-of-envelope requests. Credentials remain private files. Upstream HTTPS
verifies certificates; unencrypted access requires an explicit loopback-only
profile. Redirects, ambient proxies and generation retries are disabled.
Responses require an allowed exact model identity, nonempty text, a supported
finish reason and consistent authoritative integer token usage. Calls, output
tokens, response bytes and total request duration are bounded.

A private SQLite intent and quota reservation commit before the single model
POST. Exact duplicate IDs recover the original operation; changed input conflicts.
Timeout, process interruption, uncertain acceptance and malformed upstream replies
retain the original reservation and never trigger a replacement request. Status
lookup does not contact the model. Responses expire through startup, one-second
and shutdown retention sweeps, plus access-time checks; compact counters and
anti-replay tombstones remain. Connections close explicitly and secure deletion
is enabled. A failed sweep stops accepting requests. These are private local
response controls, separate from a supplier's own retention policy.

The CLI performs actual MCP initialization/discovery, submits once, validates
text and usage, and attempts status-only recovery for lost/uncertain replies.
It saves new owner-only evidence files, redacts credentials/URLs/paths and never
automatically resubmits generation. Setup, startup and example commands are in
the [runbook](runbooks/mcp-external-text.md).

## Verification

**118 tests passed** in 7.88 seconds: 78 new backend/real-MCP transport cases,
35 CLI cases and five existing MCP regressions. Unit-test supplier HTTP is
synthetic. Cases cover authentication, schema/consent/profile rejection,
workspace isolation, quota exhaustion, concurrency, duplicate suppression,
restart/crash/timeout recovery, trickling-response total deadlines, usage/model
validation, response bounds, idle retention and session cleanup.

A separately launched actual backend then handled this synthetic prompt:

> Reply with exactly: MCP connection verified.

The actual model answered **“MCP connection verified.”**, reporting **20 prompt
+ 6 completion = 26 total tokens**. The CLI generation/discovery sequence took
0.395 seconds; this single observation is not a latency qualification. The
private operation ledger recorded exactly **one upstream POST**, one completed
operation and zero generation retries. A new independent MCP status session
returned the identical answer and usage without a model call.

The dedicated test backend was stopped after verification. Uvicorn re-raises a
captured SIGTERM after shutdown, producing the observed `-15` exit with no
reported error or forced kill. The first audit incorrectly expected zero;
correcting that observer assumption required no repeated inference. The test
port is released. The main runtime file and both GPU model containers' IDs,
images, configuration contents, device assignments and startup epochs match the
baseline. No model was loaded, switched or restarted; no main application or
customer credit-ledger write was performed. The user's existing stash remains.

The [sanitized summary](../../artifacts/verification/mcp-external-text-20261214/summary.json)
records source/evidence hashes. Raw private configuration, credentials, model
weights and private state are excluded from Git. GitHub CI repair/waiting was
not performed.

## Remaining inputs and scope

For authentic hosted-provider verification, supply the approved provider/model,
endpoint and private credential-profile location, with actual region/retention
terms and account spending limits. Do not paste keys into chat. The current
profiles enforce call/output-token budgets; they do not calculate supplier fiat
charges or assert independently qualified supplier terms.

This is a private service backend. Public web-model catalog activation,
customer entitlement, external-transfer consent UI, quotes/admission and credit
settlement are separate integration work. The existing native/public routes and
media-provider policy are unchanged. This result does not close the broader
original development brief or independent human/vendor acceptance gates.

Reference interfaces: [MCP tools specification](https://modelcontextprotocol.io/specification/2025-06-18/server/tools)
and [Chat Completions API](https://developers.openai.com/api/reference/resources/chat).
