# Private provider gateway

The importable Python implementation lives in `services/provider_gateway/` because Python module names cannot contain `-`. `ProviderGateway` persists intent before simulated remote acceptance, correlates a stable vendor request key, and never repeats an uncertain submit. It provides submit/status/poll/cancel, signed callback dedupe, immutable request hashes, spend/unit caps, scoped consent/assets, provider suspension and terminal arbitration. The SQLite store contains only local simulator operations; wallet and customer job truth remain in the control plane's PostgreSQL transaction.

```sh
python3 -m unittest services.provider_gateway.test_gateway -v
```

Only `fixture-provider` is registered. The external video/audio fixture routes are genuine durable adapter mechanics and synthetic deliverables. Calling any live provider identifier fails before dispatch. No credential, supplier rate, licensed resale permission, production callback contract or real provider evidence is supplied. Enablement needs an independently implemented and qualified documented vendor adapter, explicit approved terms/region/rate, scoped secret injection and the live sandbox gate; this module does not claim a real supplier integration.

The optional `services/provider_gateway/mcp_server.py` adds an actual private MCP SDK transport, pinned to `mcp==1.21.0` and compatible `pydantic==2.12.4`. It exposes only `model.capabilities.v1`, `generation.submit.v1`, `generation.status.v1`, `generation.cancel.v1` and `usage.reconcile.v1`. Strict Pydantic envelopes forbid arbitrary fields and use service-authenticated loopback HTTP. The reconciliation tool polls the original provider operation; it never accepts caller-authored invoice/usage or a new destination. No ordinary user session token is accepted as service identity. There are no arbitrary HTTP, filesystem, browser or shell tools.

```sh
.venv/bin/pip install -r services/provider_gateway/requirements.txt
.venv/bin/python -m unittest services.provider_gateway.test_mcp_server -v
# Inject a separate private >=32-character key in the environment first.
.venv/bin/python -m services.provider_gateway.mcp_server --database .data/provider-mcp.sqlite --port 8105
```

The tests use the real MCP client SDK, initialize a protocol session over a private loopback Streamable HTTP server, discover schemas, call all five tools, reject invalid service identity/schema/unknown tools and prove idempotent provider submission. They are local protocol evidence, not a vendor sandbox pass. The pinned SDK logs `ClosedResourceError` from transport cleanup on client close with this ambient AnyIO/SSE dependency combination; requests and durable semantics pass, but sustained transport lifecycle/cleanup qualification remains open. A public deployment requires a reviewed SDK/dependency upgrade or upstream lifecycle fix, network identity/mTLS and authorization beyond this one local control-plane service key. Implementation follows the [official Python SDK v1.21.0 examples](https://github.com/modelcontextprotocol/python-sdk/tree/v1.21.0), with protocol/resource/tool registration supplied by that SDK.
