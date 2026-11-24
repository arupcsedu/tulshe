# Private MCP session bounds — November 24

Product `108a137542009d33abed0d1a5807bfdd19abe99d` fixes retained idle sessions
in both authenticated private HTTP MCP gateways. Source, independent backend,
Chromium and actual CI-wrapper verification pass. All 14 backend services were
refreshed at zero active work; 15 managed services and HTTP ports 8000, 8001 and
5173 were healthy at 18:05:59 UTC. The next normal push still requires its own
exact hosted CI result.

The preceding calculator push `4dbfbe6`
[passed hosted CI](https://github.com/arupcsedu/tulshe/actions/runs/45445093476):
3,302 Python tests, 428 web tests and seven Chromium journeys, including seven
closed calculator Temporal workflows. Its 30 calculator contract guards were
not collected by that hosted run. The current collection fix includes all 42
contract guards in both default pytest discovery and hosted Python checks.

## Reproduced problem and behavior

On both gateway factories, six actual SDK clients killed after initialization
left six sessions and 18 additional background tasks after ten idle seconds.
Orderly clients and explicit authenticated DELETE cleaned up. File descriptors
stayed at ten in that campaign; no file descriptor or RSS leak is inferred.

Each HTTP gateway now owns a strict server-side `SessionPolicy`:

| Setting | Default and validation |
| --- | --- |
| Maximum sessions | 64; integer 1–256, rejecting booleans/coercion |
| Idle timeout | 120 seconds; finite real 1–3,600, rejecting booleans |
| Sweep interval | `min(1 second, idle timeout / 4)` |
| Admission accounting | Reserved, initialized and closing slots all count |

At capacity, a new session receives HTTP 429, private error code
`MCP_SESSION_LIMIT`, `Retry-After: 1` and `Cache-Control: no-store`, without a
session ID. Authentication runs first: invalid service credentials remain 401,
unknown or expired session IDs remain 404, and standalone GET remains 405.
Denied GET requests cannot extend a session's lifetime.

Idle time uses a monotonic clock and authorized work completion. Both active HTTP
work and SDK logical/queued requests protect the session after a real client
disconnect. The pinned MCP 1.21.0 instance-local `Server.run` association covers
work before its scheduled handler begins; instance request handling tracks actual
completion. No process-global SDK class is patched. The five fixed tool names
and schemas remain unchanged.

One cleanup task owns each closing slot. Capacity is released only after actual
transport connection exit, completed cleanup and zero protected work. A two-second
wait can mark uncertain closure; it does not override the SDK's shield or free
uncertain resources. The five-second shutdown budget covers this component's
cleanup phase, not total SDK or synchronous provider shutdown. One sweeper runs
only during the HTTP application's lifespan. These controls bound session actors;
they do not establish a total-memory, per-session RPC, fleet or denial-of-service
qualification.

Session expiry never submits, cancels or reconciles a supplier operation. Its
durable identity survives transport replacement. Production `Runtime.call`
continues to invoke FastMCP in process and creates no HTTP watcher. No new public
API, UI control, price, SDK contract or migration is introduced.

## Independent backend and web verification

The private verification fixture explicitly replaces only the trusted runtime's
transport with actual authenticated SDK HTTP. It retains real PostgreSQL,
quote/admission, provider bridge, gateway journal, credit ledger, publication and
canonical media decoding. Runway responses and downloads use `MockTransport`;
the predetermined two-second 1280×720/24 fps H.264 blue MP4 is CPU generated.
It is not model output or authentic supplier qualification.

The browser completes one job and cancels another after actual client/session
loss. Both retain their original request, attempt and supplier operation IDs:
two mocked supplier submissions, two inference intents, two settlements, one
validated result asset, 124 credits charged, 124 released and zero held. No
token events, real vendor calls, paid calls, model starts, GPU work or Temporal
calls occur. Independent API cases separately retain an uncertain original
acceptance and hold without resubmitting or inventing a terminal supplier state.

Counts below overlap and must not be added as one campaign denominator.

| Evidence | Actual result |
| --- | --- |
| [Gateway owner](../../artifacts/verification/mcp-sessions/owner.json) | 96 pass: 44 new plus 52 legacy |
| [Independent API/transport](../../artifacts/verification/mcp-sessions/api-20261124T180239Z-b988e5.json) | 37 pass: 33 transport plus four real PostgreSQL/API cases |
| [Chromium](../../artifacts/verification/mcp-sessions/browser-20261124T180325Z-1ccde6.json) | One journey, 14 milestones; real SDK HTTP loss/recovery and canonical settlement |
| [Actual CI wrapper](../../artifacts/verification/mcp-sessions/ci-stage-summary.json) / [browser receipt](../../artifacts/verification/mcp-sessions/ci-stage.json) | 14 milestones in 28.539 seconds; 1,847 source hashes stable and independent schema/process/three-port cleanup |
| [CI and contract guards](../../artifacts/verification/mcp-sessions/ci-guards.json) | 271 pass: 229 CI and 42 contract guards |
| [Original reproduction](../../artifacts/verification/mcp-sessions/reproduction.json) | Both factories retain abruptly abandoned sessions before the fix; raw task/FD/RSS measurements preserved |
| [Verification history](../../artifacts/verification/mcp-sessions/verification-history.json) | Earlier failures and corrections retain their original scope |
| [Integration](../../artifacts/verification/mcp-sessions/integration.json) | Exact integrated source; web build and 428 tests pass; application UI, SDKs, public contracts and migrations unchanged from prior hosted source |
| [Deployment](../../artifacts/verification/mcp-sessions/deployment.json) / [current state](../../artifacts/verification/mcp-sessions/current-state.json) | 14 backend restarts, 15 healthy managed services; no active jobs, leases, outbox, holds or financial drift |
| [Main API](../../artifacts/verification/mcp-sessions/main-api.json) | Authenticated discovery and default-off route checks; no generation admission |
| [Cleanup](../../artifacts/verification/mcp-sessions/cleanup.json) | Owned verification resources and processes released; unrelated workloads preserved |

For focused reruns, first install the explicit owned disposable database and
private data/keyring environment before importing application modules. Valid media
cases require the pinned offline CPU decoder. Never use the running application's
database or Temporal address. The verification entry points are:

```sh
.venv/bin/python -m pytest -q services/provider_gateway
.venv/bin/python tests/verification/mcp_sessions/api.py
.venv/bin/python tests/verification/mcp_sessions/browser.py run
.venv/bin/python -m pytest -q tests/verification/ci contracts/checks
```

The normal push workflow runs the MCP browser campaign after calculator and
independently verifies cleanup. Historical receipts remain intact. Its exact new
remote source must pass before any new hosted result is claimed.

## Remaining prerequisites

Only physical A100s 0 and 4 are configured. Cold model cells and unrelated
`ragbench_engine` allocations are preserved; no GPU activation or new native,
provider, model-quality or performance qualification occurred. Native and
synthetic calculator flags and live provider activation remain off.

The 193-row matrix remains 145 implemented, 47 partial and one superseded.
An independent whole-brief review found no additional confirmed prerequisite-free
product gap after this MCP packet. Broader native/parser/reasoning qualification,
actual search/source approval and full synthesis, supported media/training
profiles, human review, managed deployment, fleet capacity and actual kernel/fiat
economics remain separate prerequisites. iOS/Android-dependent acceptance remains
excluded. The [execution queue](execution-queue.md) records the next exact-push
gate and these dependencies.
