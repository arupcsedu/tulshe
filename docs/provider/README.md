# Reviewed vendor protocol boundary

The repository implements the actual Runway Gen-4.5 video and Vertex Lyria-002 music request/response protocols behind `services.provider_gateway.live.LiveProviderGateway`. **Neither supplier is enabled.** The gateway rejects every non-`httpx.MockTransport` transport even when credentials and policy flags are present. No paid request, supplier sandbox receipt, legal approval, verified account rate, or live output qualification is claimed.

The existing deterministic `ProviderGateway` and its five MCP tools remain compatible. `live_mcp.create_live_server()` creates a separate private five-tool service for the reviewed protocol implementations, with workspace scope on status/cancel/reconcile. It does not replace `api/provider_bridge.py` or expose a public application capability.

## Frozen protocols

| Profile | Fixed destination and model | Narrow request | Reconciliation |
| --- | --- | --- | --- |
| Runway video | `https://api.dev.runwayml.com/v1/text_to_video`, `gen4.5`, API version `2024-11-06` | Text only, one 2–5 second MP4, 1280:720 or 720:1280, optional uint32 seed | Original task ID; poll at least five seconds apart; best-effort DELETE of that original task |
| Vertex music | Reviewed `global` or `us-central1` Google API origin, fixed operator project and `lyria-002:predict` | One instrumental text-to-music WAV, optional negative prompt or seed; no lyrics, attachments, vocals, or duration control | Synchronous response; no documented operation status/cancel API is invented |

Runway uses its direct model endpoint, without a model router or hidden fallback. Its terminal `cost.credits` is supplier credit usage; `estimatedCost` is ignored. Neither field establishes fiat. Returned HTTPS URLs require an exact operator host allowlist and remain quarantined. They are not client asset URLs. Runway documents their 24–48 hour expiry, so activation also requires bounded download, independent MP4 decode and private canonical asset publication. These are prerequisites, not an implemented live publication claim. Sources: [Runway API](https://docs.dev.runwayml.com/api/), [output ownership and expiry](https://docs.dev.runwayml.com/assets/outputs/), [official SDK types at immutable revision](https://github.com/runwayml/sdk-python/tree/949ac4e657d57fe7e0145399bff98b72906226b0/src/runwayml/types).

Google's [Lyria model page](https://docs.cloud.google.com/gemini-enterprise-agent-platform/models/lyria/lyria-002) and [generation guide](https://docs.cloud.google.com/gemini-enterprise-agent-platform/models/music/generate-music) describe 32.8-second, 48 kHz WAV output. The [API reference](https://docs.cloud.google.com/gemini-enterprise-agent-platform/reference/models/lyria-music-generation) also contains 30-second prose and a regional URL; the model page advertises global availability. The adapter therefore admits a 32,800 ms maximum and records the decoded actual duration within 30,000–32,800 ms. It does not promise exact length or assert account availability in either region. Base64 size, WAV MIME, RIFF length, complete PCM frames, rate, channels, duration and empty output are checked before private quarantine. Seed and sample_count are mutually exclusive on the wire. The synthetic tests do not settle Google's documentation discrepancies or establish musical quality.

## Admission and durable uncertainty

The trusted envelope contains exact version, request/attempt/job/workspace/reservation IDs, provider/model/region, paid funding, current rate revision, integer USD minor-unit cap, millisecond cap, current explicit provider/region/retention consent, deadline, prompt and declared parameters. Caller URLs, user session tokens and arbitrary endpoints are forbidden. Credentials come from a separate operator callback and are omitted from journals and tool schemas.

Before a mock POST, the gateway validates explicit terms/processor/region/rate approvals, fixed account/project, unexpired rate window, a reviewed worst-case supplier cost that fits the accepted spend cap, exact current consent, model and input controls. It commits a unique immutable intent before dispatch. Forty competing submits produce one original POST. A timeout, malformed acknowledgment or process restart leaves the recorded operation uncertain; replay never issues a second POST. In particular, a lost synchronous Lyria response cannot be recovered by silently making another music request.

Runway cancellation uses only the original task ID. Cancellation while POST awaits its acknowledgment is remembered and applied when that task ID arrives. A DELETE acknowledgment proves neither a refund nor zero supplier spend. The first terminal winner preserves status, usage and outputs; later conflicting result receipts are kept separately as hashes and operational metadata. Payload withdrawal uses an explicit purge flag. It removes private WAVs and prevents late in-flight responses from repopulating them while retaining immutable intent and usage receipts.

Fiat remains `null` and `fiat_reconciling=true` until a trusted invoice-ingest process supplies authenticated evidence. It is not an MCP tool and cannot be authored by a product client. Evidence binds an immutable source SHA, supplier account/currency, unique invoice/line identity, original operation and scoped request. Duplicate lines are idempotent; charge and credit lines accumulate. Aggregate invoices without an exact operation allocation stay unallocated. Lyria has no documented remote operation ID, so its synchronous response alone cannot establish an operation-specific invoice allocation. An authoritative over-cap credit or fiat result opens the supplier circuit for new attempts; the actual evidence remains visible rather than being clamped to a cap.

## Remaining activation gates

Every row remains blocked: supplier account and credentials; current terms and processor assessment; destination/retention approval; account-specific region/model access; accepted rate revision and expiry; reviewed worst-case cost; a separate bounded paid-canary authorization; authoritative invoice allocation evidence; safe canonical video ingestion; real quality, cancellation and failure testing. Lyria also needs its documented duration/region discrepancies resolved against the approved account. The hard mock-only transport guard must not be removed merely because credentials exist.

The private MCP service requires a distinct service bearer token, validates strict schemas, and exposes only `model.capabilities.v1`, `generation.submit.v1`, `generation.status.v1`, `generation.cancel.v1`, `usage.reconcile.v1`. The pinned MCP SDK is 1.21.0. This request/response service advertises no server-initiated notifications and returns the protocol-permitted 405 on optional GET/SSE. An instance-local lifecycle shim closes producers before consumers on session DELETE, avoiding the SDK's normal-shutdown `ClosedResourceError`; it does not modify installed dependencies or suppress error logs. Twenty actual loopback sessions check handshake/list/DELETE, closed transports and absence of resource warnings.

Run from the project root:

```sh
.venv/bin/python -m unittest services.provider_gateway.test_gateway services.provider_gateway.test_live services.provider_gateway.test_mcp_server services.provider_gateway.test_live_mcp -q
```

All supplier HTTP responses in these tests are synthetic. The MCP client/server handshake uses real local HTTP and the pinned SDK. This packet requires no new dependencies, model downloads or GPU work.
