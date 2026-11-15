# Canonical external provider profiles

`services/api/provider_runtime.py` exposes two fixed protocols only: `live-provider-runway` / `gen4.5` and `live-provider-vertex-lyria` / `lyria-002`. Neither is configured or enabled in the running application. Source and synthetic tests establish canonical integration, not supplier account access, current rates, model quality or production qualification. Auto selection excludes these capabilities.

The default `TULSHE_PROVIDER_ENABLED` is unset. Discovery then returns no live profiles and makes no network calls. An operator deployment must explicitly supply `TULSHE_PROVIDER_ENABLED=1` and `TULSHE_PROVIDER_PROFILES_FILE=/absolute/private/profiles.json` to the API and provider worker, together with mounted credentials, the approved decode broker and encrypted artifact custody. Only a separately approved deployment should set those variables; this runbook does not activate them. The profile file, provider credentials and private MCP key must be regular files with no group/world permissions. Keep the profile and immutable snapshots on private storage. Do not put credentials or snapshots in Git.

The strict configuration is `{ "schema_version": "1.0.0", "profiles": [...] }`, at most eight profiles and 64 KiB. Each enabled profile has exactly these fields:

| Field | Required value |
| --- | --- |
| `id`, `release_id`, `label` | Stable operator profile ID, immutable release label, bounded public label |
| `enabled`, `price_approved` | Literal `true`, after the relevant approvals |
| `provider_id`, `model_id` | `runway` / `gen4.5` or `vertex-lyria` / `lyria-002` |
| `price_credits` | Approved integer customer price, at least `billing.premium_floor(cost_ceiling_minor / 100)` |
| `deadline_seconds` | Integer 30–900; rate and execution authorization must cover this interval |
| `service_token_file` | Absolute private file containing a distinct MCP service key, at least 32 ASCII characters |
| `output_egress_approved` | Literal boolean; Runway requires `true` plus exact approved output hosts |
| `policy` | The exact policy object described below |
| `execution` | The separate, bounded execution authorization described below |

`policy` contains exactly `account_id`, `region`, `project_id`, `terms_version`, `retention_policy`, `rate_revision`, `rate_expires_at`, `cost_ceiling_minor`, `max_provider_credits`, `output_hosts`, `terms_approved`, `processor_approved`, `region_approved`, `rates_approved`, and `credential_file`. The four approvals must be literal `true`; all approval evidence belongs to the operator record, not a user request. The credential file contains a dedicated supplier token, at least 16 ASCII characters. For Lyria it is the operator's valid Google bearer credential; automatic token minting is not provided. Lyria uses an approved `global` or `us-central1` project endpoint. `output_hosts` is a bounded list of exact lowercase approved DNS names. `max_provider_credits` is a nonnegative integer cap or `null`. Fiat caps use integer USD cents and are distinct from supplier credits and application credits.

`execution` contains exactly `enabled:true`, `authorization_id`, `qualification_sha256` (64 lowercase hexadecimal characters identifying reviewed evidence), `expires_at`, `max_calls` (1–1000), `max_spend_minor`, and `provider_ids`. Its spend cap must cover at least the per-operation reviewed ceiling. The gateway durably consumes one call and the reviewed worst-case cost before the original POST, even if the response is lost. Credentials alone cannot authorize dispatch. Do not substitute test digests or synthetic approvals for this authorization.

A quote freezes the canonical profile SHA-256, public profile ID and safe provider details. It never exposes local paths, credentials, supplier account/project IDs or supplier output URLs. Changing the approved profile requires a fresh quote before admission. The accepted consent must include literal `accepted:true`, exact provider, region, policy version and retention policy. The web client may add a bounded UTC `accepted_at`; the private MCP envelope contains only the five strict consent facts. Nonempty source references, lyrics, performer consent and style inputs are rejected. Canonical Lyria currently exposes prompt and seed only; its lower-level adapter's negative-prompt option is not exposed by this profile.

The user needs a paid plan, a workspace provider allowlist entry and sufficient **paid** credit lots. Allowance and plan credits cannot fund the route. The stable gateway request and attempt IDs derive from the canonical job; all generation/status/cancel/reconcile actions go through the frozen five-tool MCP handlers. The canonical worker uses `FastMCP.call_tool` in the trusted private process; it does not claim an HTTP handshake for each job. Separate existing loopback tests cover authenticated MCP transport.

## Reconciliation, cancellation and withdrawal

The PostgreSQL attempt is committed before the gateway call, and the gateway commits its own immutable original intent before POST. Unknown acknowledgment, unavailable status or unconfirmed cancellation keeps the same job and paid hold reconciling. Neither generic worker lease recovery nor Temporal activity retry issues another supplier POST. A PostgreSQL intent without a gateway receipt also stays unknown: it cannot safely infer that the supplier was never contacted. Lyria has no invented polling/cancel API for an unknown synchronous operation.

Each supplier side effect checks the current positive canonical worker lease. Lease loss raises `LeaseLost`; it cannot masquerade as a customer cancellation. Only customer cancellation may cancel the original supplier task. Known terminal failure or definitively invalid completed output releases the hold with zero charge. A completed usable output is fully decoded in the isolated decoder, then enters the ordinary safety, encrypted asset, signing and settlement transaction. Safety review holds the same encrypted validated bytes and clears supplier reconciliation; staff release publishes them without reinference. Customer credits settle once; supplier fiat stays unknown until authenticated invoice reconciliation.

Authorization renewal supports original-operation reconciliation. Retain the immutable snapshot and its service-key file. A currently enabled profile with the same profile ID, provider, model, account, region and project may supply a renewed execution authorization and rotated provider credential for original status/cancel only. Frozen policy, rate, supplier identity and cost caps remain unchanged, and that runtime rejects `generation.submit.v1`. A supplier/account/region/project change cannot adopt an old operation. Disabling execution prevents real transport; it does not silently release unknown holds. An operator must resolve uncertain supplier acceptance using the original receipt/evidence.

Canonical terminal results and safety-held artifacts enqueue `runtime_purges`. Cleanup requires explicit gateway purge acknowledgment and retries on error. Purge removes private WAV payloads and output URLs while retaining intent/usage receipts; late responses cannot repopulate purged data. Preserve the private gateway SQLite ledger and profile snapshots in controlled custody until all original operations and invoice obligations are resolved.

For the existing private staff reconciliation view, explicitly mount that same ledger read-only and set `TULSHE_PROVIDER_EVIDENCE_DB` to the absolute `TULSHE_DATA_ROOT/live-provider/operations.sqlite` path. This view joins provider request/job/reservation identities to the canonical PostgreSQL credit journal without converting supplier fiat into application credits. Its evidence-store setting is separate from execution authorization and cannot activate supplier transport.

## Offline verification and browser fixture

Run the bounded canonical owner packet from the repository root:

```sh
.venv/bin/python -m pytest -q services/api/test_provider_runtime.py services/provider_gateway
```

These tests create disposable PostgreSQL schemas and private temporary profiles, use actual frozen MCP handlers, inject `httpx.MockTransport` for every supplier/CDN request, generate synthetic CPU MP4/WAV and use the real isolated full decoder. No paid API, model runtime or main service is activated. `services.api.test_provider_runtime.configure_profiles(private_root)` is a **test-only** fixture helper returning `(profiles_file, raw_profiles)`; synthetic IDs are `provider-test-runway` and `provider-test-vertex-lyria`. Browser fixtures may inject `provider_runtime.runtime_for(q)` with `Runtime(frozen(q), transport=mock_vendor, download_transport=mock_download, resolver=approved_test_dns)` in their isolated API process. Never install those synthetic approval facts into an application deployment.
