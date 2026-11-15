# Tulshe contract baseline 1.0.0

`openapi.json` is OpenAPI 3.1. Generate it and the three SDK model sets from the single owned source:

```sh
python3 tools/contracts.py
python3 tools/contracts.py --check --validate
```

`--validate` requires the pinned project's `jsonschema` dependency. Generation itself is offline and uses Python 3.12's standard library. Only the contract owner changes `tools/contracts.py`, these contracts, fixtures or generated SDK files. Regenerate instead of editing generated outputs.

Lists use `items` and `next_cursor`. Resource keys are opaque strings. Every scoped request requires `X-Workspace-ID`; permissions are checked against the authenticated principal. All credits and currency minor-unit amounts are integers. Swift uses `Int64`, Kotlin uses `Long`, and TypeScript uses safe integral `number` values. The API must reject values outside the IEEE754 safe integer range. Timestamps are ISO8601 UTC strings to preserve identical wire values across SDKs. Optional additive properties are compatible in v1; removing required data or changing meanings needs a new contract version. Clients ignore unknown object fields and unknown event types, then refresh the canonical snapshot.

The SDKs generate wire models; the TypeScript SDK also has a small fetch transport. iOS and Android own native secure-storage, HTTP/session, OIDC, events, purchase and lifecycle integration. [Portable compatibility checks](checks/README.md) execute the shared canonical corpus in real TypeScript/Node, Kotlin/JVM and Linux Swift/Foundation, including initial-F0 consumer compatibility. Swift preserves required nullable keys; Kotlin rejects quoted integer fields. Generation and portable checks do not establish Apple SDK, device, store or GPU qualification.

`POST /v1/auth/dev-session` is the explicitly enabled CPU-dev fixture identity endpoint. It grants no upstream OIDC evidence. Web writes require `X-CSRF-Token` with the HttpOnly session cookie. Native clients use Bearer sessions. Fixtures use reserved `example.test` domains and synthetic tokens. Never reuse fixture keys or users in a public deployment.

The client-visible job state is independent of `charge_state`; `reconciling` denotes an uncertain external outcome without inventing a new terminal state. The event ID is `job_id:sequence`, where sequence is positive and strictly increasing per job. Persist the last event ID, discard duplicate delivery and reconnect with `Last-Event-ID`. A cursor outside replay retention yields 410 `replay_gap`; load the job snapshot and resume from `event_cursor`. Heartbeat SSE comments carry no state mutation. Polling the snapshot is an equivalent recovery path. Disconnect continues execution; cancel and explicit text stop are separate mutations.

`fixtures/price-book.json` preserves plan allowances and the report's four exact illustrative premium price floors. Its provider examples are dated planning inputs, not verified live tariffs. Both `live_rates_verified` and `store_eligibility_verified` are false. `effects-standard` is a deterministic engineering fixture priced separately at 50 credits; there is no approved production effects tariff in the supplied design.

Canonical CPU-dev fixture routes have `environment_profile: cpu-dev`, `qualified: false`, and synthetic release IDs. Separate real model profiles advertise their exact readiness and provenance; unqualified routes never acquire a quality claim from a mechanical smoke. Native-codec fixtures exercise genuine media encoding but cannot prove generative quality. Real model routes require immutable checkpoint/runtime/license/evaluation manifests and their independent D2/D3 gates. Internal schemas define the minimized trusted worker and provider envelopes; provider envelopes contain no entire workspace record, payment secret or session token.

Public error fixture codes follow the API: `idempotency_conflict` (409), `stale_quote` (409), `insufficient_credits` (402), and `replay_gap` (410). Internal worker/provider errors are normalized by the API boundary before client display.

The simplified composer uses server-owned `Capabilities.routing` previews. `capability_id: "auto"` plus `mode_group`/`difficulty` resolves a first-party task route; an existing exact capability ID remains an explicit override. Logical task IDs are text/image/song/speech/effects/video/research. The backend retains canonical research_brief/deep_research output modes. Preview rows carry an explanation and limitations; no client duplicates the router policy. Catalog price version and cancellation/partial terms allow an internal quote to be checked against the visible bounds before one-action submission. Changed terms require another deliberate Create action. Ambiguous submission retries retain the same accepted quote and idempotency key.

`fixtures/contract-vectors.json` is generated with the SDKs and validated by `--validate`. Its additive research `evidence_relations` metadata retains exact source-pair quotes/digests and possible-conflict/source-agreement labels; it establishes neither semantic proof nor independent corroboration. Source-owned [language](checks/evidence/languages.json) and [migration](checks/evidence/migrations.json) results state their exact scope. Migration rollback compatibility keeps the schema at head and tests prior explicit SQL reads/writes; an old binary still requires paused admissions/drained queues before it can be selected under a new operational policy.
