# Tulshe development entry point

Latest hosted-model follow-up — December 17, 2026: [OpenAI, Claude and Gemini text choices](verification/hosted-text-models-20261217.md) are deployed at `04c06d4`. Unconfigured providers open setup guidance without changing the draft or submitting a request. Approved profiles support explicit text replies and bounded same-chat context with provider consent; Auto stays local. OpenAI Chat Completions, native Claude Messages and native Gemini generation use durable request/completion records, paid-credit admission, safety checks and status-only recovery after uncertain acceptance. Migration 049 adds a separate non-GPU text pool. Passed 1,184 web units, 10 hosted browser cases, 61 chat browser regressions, 223 backend/gateway/CLI CPU cases, 13 context cases, 38 owned PostgreSQL cases, contracts and the actual deployed setup UI check. Custody passed 63 checks/14 invariants; all 25 native GPU cell identities and startup epochs are unchanged and all 18 services are alive. Actual hosted execution remains disabled: approved developer credentials, account/model access, handling terms, spending limits and one real completed prompt per provider are still required. No API credits or subscriptions were purchased and no hosted model was called. [Setup and billing guide](dev/runbooks/hosted-text-models.md).

Latest automatic-reference follow-up — December 17, 2026: [automatic references and simple image creation](verification/automatic-references-20261216.md) are deployed and verified on physical A100s **0 and 4**. Long LTX creation no longer requires a crop-preview checkbox; supported uploads are oriented/resized automatically and the native pipeline crops to the selected video shape. Create image accepts one reference, selects its compatible model through Auto and continues the same Send after loading; explicit compatible image selection also continues after loading. Incompatible image-model choices retain the reference and block submission. The continuous-shot compiler preserves timing beats without inserting cuts, and an already admitted video's approved plan stays readable under its existing job/source retention without extending the approval deadline. The native web image on GPU 0 produced a 512 × 512 PNG; the single 30-second LTX web video on GPU 4 produced 854 × 480, 720 frames at 24 fps with AAC audio, verified playback, circular completion and downloaded hashes. Final checks passed 1,179 web units, 138 intercepted browser cases, 79 verifier/auditor checks, 64 owned planner cases, both canonical native audits and all 65 custody checks/14 invariants. Actual campaign spending was 405 engineering credits, including the retained 100-credit blocked compiler plan, within the existing 495-credit cap. Original GPU profiles are restored, 23 unrelated native startup epochs are unchanged and all 18 services are alive. This supersedes the earlier manual crop-acceptance UI; 30-second WAN/all-format native coverage, perceptual quality, face identity and human accessibility retain their separate scopes. Earlier entries remain historical.

Latest video UX follow-up — December 14, 2026: [reference framing and circular progress](dev/video-quality-progress-20261214.md) are deployed at `b548912`. The LTX reference is an opening-frame guide; the user's portrait lost half its area to native center cropping, and exact face identity was not locked. The UI now previews framing, gates long/high-crop references on explicit acceptance, and offers a draft-only five-second test. Video progress rotates while active, reaches 100% only on completion, and keeps earlier concurrent chat videos current. Passed 106 browser cases, 1,153 web units and build. All 18 service identities and native/runtime configuration are preserved; no new render or credit charge. An approved superhero keyframe, short visual evaluation and any dedicated identity/native-shot implementation remain separate quality work. Earlier entries are historical.

Latest UI follow-up — December 14, 2026: [simple chat composer](dev/chat-composer-20261214.md) is deployed with a reference-style rounded input bar, integrated + tools/files menu, compatible native model picker and accessible Send icon. Image, video, music and Deep Research are in the menu; Deep Research selects advanced routing and detailed settings stay collapsed. Verification passed 43 chat browser cases, 54 legacy Auto/video cases, 1,120 web units, TypeScript/build and automated mobile/enlarged-text accessibility checks. All 18 service identities, native GPU profiles and runtime are preserved; no model call, customer credit charge or main database write was needed. Earlier entries retain their historical scopes.

Latest backend follow-up — December 14, 2026: [external text-model MCP backend](dev/mcp-external-text-20261214.md) is implemented with private authenticated discovery, bounded one-shot generation and durable status/recovery. All 118 targeted cases passed. An actual existing self-hosted Qwen API on A100 0 returned “MCP connection verified.” with 20 input / 6 output tokens; exactly one model POST and an independent matching status were verified. GPU 4 music and both native configurations/startup epochs remain unchanged. The dedicated test backend was stopped. Authentic hosted-provider verification still needs an approved endpoint/model and private credential profile; public web-catalog/quote/credit activation is separate work. Earlier entries below are historical.

Latest local follow-up — December 13, 2026: [LTX planning and compatible references](dev/ltx-planner-recovery-20261213.md) are deployed and verified. The app automatically uses the installed 27B planner on A100 0, checks image bounds before planning, and offers an encrypted, source-linked compatible copy of oversized original uploads. The supplied 30-second brief passed as six scenes; a separate one-second LTX clip on A100 4 passed playback, checksum and full video/audio decode. Final checks passed 207 owned database cases, 218 protocol/catalog cases, 1,120 web units, 32 chat browser and 54 existing browser cases, contracts and build. The full campaign cost 685 credits; 53,920 remain with 0 held. All 18 services and 14 invariants pass. Original data and native configuration contents are preserved, with the original 27B profile on GPU 0 and music profile on GPU 4 restored. A full 30-second render and broader independent quality/original193/external gates retain their separate scopes. Earlier entries below are historical.

Earlier local follow-up — December 13, 2026: [chat creation and continuation fixes](dev/chat-resume-20261213.md) are deployed and verified. New Chat stays local until the first Send; automatic zero-message placeholders are omitted from History without deleting stored data. Existing chats continue under the same canonical ID/project, including repeated prompts, reload, browser navigation and recovery of previously admitted responses after quote expiry. Final checks passed 27 chatbot browser cases, 54 legacy browser cases, 1,109 web unit tests and the production build. The native A1000 canary used four New Chat clicks but created only one chat, then completed two identical-prompt turns across History/reload for 40 credits without inference retries. The wallet has 54,675 available / 0 held; all 18 services and 14 invariants pass, schema/native cells/runtime remain unchanged. One changed pre-existing empty-chat row is explicitly disclosed in the audit; every other original row and all financials pass preservation checks. Broader original193 and external/human acceptance retain their scopes. Earlier entries below are historical.

Earlier local follow-up — December 12, 2026: [chat workspace and tiered history](dev/chat-workspace-20261212.md) is implemented and deployed. New chats have separate IDs/projects; History shows seven recent renameable titles and a full paginated ID list. Idle user transcripts move after seven days to compressed intermediate storage and after fifteen days to compressed local archives, as approved by the user; cheaper hardware remains a future input. The final checks passed 154 owned-database tests, 390 CPU tests, 1,109 web unit tests, 13 chatbot and 54 legacy browser checks, contracts and build. Two native web text turns on A100 0 verified server-side recall, titles/history/reload and authoritative usage for 40 credits, with no generation retry. All 18 services are healthy, migration047 is applied, all fourteen invariants pass, original rows and native cells/runtime are preserved, and 54,715 credits remain with zero held. The later UI-only polish collapses completed activity and prevents composer overlap; its browser checks passed without repeating inference. Broader human/vendor/data/economics/fleet and original193 acceptance retain their scopes. Earlier entries below are historical.

Earlier December 12 follow-up: [research-grounded video planning and explicit approval](dev/video-grounded-planning-20261212.md) implements context resolution, approved-source evidence, a bounded scene planner/critic, an editable proposal and explicit approval before WAN/LTX preparation or generation. The final ordinary-web canary corrected the D-Day request visibly, checked the edited prompt with four GPU0 text passes/80 credits, and completed one GPU4 WAN video/225 credits with playback, download hash and strict full decode verified. The run cost 305 credits; seven earlier rejected attempts/400 credits remain recorded. The reconciled wallet has 55,040 available/0 held. Migration046 and the video-planning coordinator are deployed (18 app services); native source/images and physical GPUs0/4 remain unchanged. Planning is capped at six calls/120 credits, separate from the 225-credit video maximum. This wave repeats one 1-second WAN case; LTX native rendering and the broader 193 requirements, independent quality, human/vendor/data/economics/fleet gates retain their separate scopes.

Current checkpoint (December 3, 2026): [native expansion and main activation](dev/native-expansion-20261203.md) completed this bounded wave. The original 193-requirement brief remains incomplete. The current authorized GPU allowance is physical A100s **0 and 4 only**; historical four-GPU text below does not override it. Required-safety tests have isolated synthetic-fixture scope; ordinary main uses development safety.

**Start here.** Put this file at the root of the intended repository and make the accompanying design report available to Codex. In the repository's Codex session, paste **Prompt M0**. This is an implementation brief with copy-ready prompts, a parallel assignment plan, client UX documents, and independent verification criteria.

## Start with the multi-agent prompts

### M0 — Lead coordinator and implementation kickoff

~~~text
Read tulshe-dev.md end to end in the current repository. Start implementing Tulshe now. Act as the lead coordinator and integrator. Spawn multiple Codex subagents to implement all independent modules and three client apps in parallel. Spawn separate verification agents to develop and run tests in parallel as candidates become available. Give each agent one packet ID, exact owned paths, a branch/worktree or equivalent isolated checkout, the contract baseline commit, acceptance cases, and instructions to execute the packet.

Read applicable AGENTS.md instructions and inspect the repository, branch, local changes, toolchain, CI, and available Codex agent capacity. Preserve in-progress user work. If this is an authorized empty repository, bootstrap it under F0. Use the attached multimodal_ai_platform_design.pdf as the product, architecture, financial and capacity baseline; locate it in the repo, attachments, or docs/design. This Markdown includes day-one contracts and tests. If the PDF is unavailable, continue work supported by this file and flag design questions in the decision log. The product name is Tulshe.

Start F0 contract ownership, UX design system, and independent QA design at once. Queue implementation packets against written fixtures as soon as they are ready. Dispatch multiple independent packets concurrently within the runtime limit. Keep at least one separate reviewer/verifier in the active pool when candidate commits are available. Use M1 for implementation, M2 for verification, M3 for integration, and M4 for continuation. Maximum concurrency depends on the Codex surface. When full, keep a visible runnable queue and fill slots as agents complete. If native subagents are unavailable, keep the same ownership model using parallel Codex sessions in separate worktrees. Report the actual concurrency achieved.

Continue through the integrated end-to-end slice and subsequent waves. Merge by dependency order after review; independently rerun verification on the integrated SHA. Resolve recoverable failures with the owner, rerun the affected checks, and pick up unblocked work. Maintain docs/dev/implementation-status.md with packet, owner, dependency, SHA, command, outcome, next action and evidence link. Keep fixtures and qualification status visible. Treat type-safe simulator, sandbox, real GPU, provider, store, and production evidence as distinct. Never label a missing capability or simulated output production-ready.

The work here authorizes repository implementation and local verification. Use no-cost deterministic infrastructure by default. Gate workspace-external paid calls, new cloud spending, production releases or purchases, signing assets, and gated model downloads behind the existing authorized environment and explicit execution settings. Continue offline work when a live test is unavailable and leave a reproducible command and exact dependency for the next run. Hand me the implemented branches or integration diff, runnable commands, UX docs, verification artifacts, and launch items requiring credentials or environment access.

Use my four A100 80 GB GPUs as the MVP staging environment. Let agents build and run CPU tests in parallel. Coordinate GPU reservations for live tests, start with one GPU per worker, and record peak VRAM, time to first token, job completion time, and GPU-seconds per successful result. Use a Mac runner for native iOS verification against the same staging API.

~~~

### M1 — Assign an implementation agent

~~~text
Implement packet <PACKET_ID> in tulshe-dev.md. Read M0, the shared execution rules, the packet, required UX, and listed tests. Baseline commit: <SHA>. Owned paths: <PATHS>. Worktree/branch: <PATH>. Keep changes inside owned paths; ask the coordinator to allocate edits needed elsewhere. Start from shared contract fixtures and implement real local behavior wherever possible. Capture platform and paid-provider gaps as explicit qualification items. Add owned unit and adapter checks. Run them and report the relevant command, exit code, SHA and evidence. Return changes, tests passed, concrete failures, unresolved dependencies, and safe integration order. Stay available to fix verifier findings.
~~~

### M2 — Assign an independent verification agent

~~~text
Execute verifier packet <Q_ID> against <CANDIDATE_SHA> using tulshe-dev.md, the cited contracts and known acceptance vectors. Write independent test cases and fixtures in the assigned verification paths. Run negative and recovery paths with synthetic data; synchronize any required shared fixtures with F0. Reproduce findings with minimal sanitized evidence and send them to the owner without changing production code. Rerun after the fix on the integrated SHA. A real environment test may be reported as pass only when run with the pinned runtime and relevant hardware or sandbox. Return passed/failed/blocked, commands and artifacts for every test and the final candidate SHA.
~~~

### M3 — Integration and release candidate

~~~text
Integrate accepted packets from the lead's verified branch. Record their SHAs. Aggregate outstanding verifier findings, review schema and migration changes, rebase or merge shared changes in dependency order and regenerate SDKs centrally. Run unit, contract, migration, fixtures, end-to-end and client-native lanes on the new integration SHA. Prove the vertical slice with the public API and each client. Run authorized non-production qualification only for enabled profiles. Report distinct dev-ready, staging-qualified and production-eligible states per route. Keep settings reversible, list rollback evidence, and leave launch and native publication steps ready for the authorized operator.
~~~

### M4 — Resume a blocked or interrupted run

~~~text
Read tulshe-dev.md and docs/dev/implementation-status.md, then inspect current branches, logs and the integrated SHA. Continue from completed evidence and outstanding dependencies. Redispatch only incomplete implementation or independent verification packets. If an agent is blocked on a GPU, macOS runner, provider credentials, signing, or storefront configuration, complete all unaffected work and leave the exact missing dependency and reproduction command. Reconcile stale contract changes through F0. Finish the remaining in-scope integration and list unresolved external prerequisites precisely.
~~~

For supported surfaces and configuration, see the official [Codex subagents guide](https://developers.openai.com/codex/subagents), [Git worktrees guide](https://developers.openai.com/codex/app/worktrees), and [AGENTS.md guide](https://developers.openai.com/codex/guides/agents-md). If concurrency requires configuration, inspect the installed release and existing settings. The current documented setting is `agents.max_concurrent_threads_per_session`. An IDE, CLI or app session can have different provisioning. Worktrees require a Git repository. The coordinator can initialize an authorized empty repository, create a baseline commit, and assign worktrees using standard Git when the UI lacks worktree automation.

### Jump to a packet family

- [Shared execution rules](#shared-execution-rules)
- [Foundation and platform agents — F0 and P1–P5](#foundation-and-platform-implementation-prompts)
- [Serving, research, external providers and training agents — I1–I6](#ai-serving-research-providers-and-model-lifecycle)
- [Client UX and implementation — UX and C1–C3](#client-ux-specifications)
- [Independent verification — Q1–Q8 and scenario tests](#independent-verification-prompts)
- [Integration and handoff](#integration-operating-evidence-and-handoff)

## Shared execution rules

### Product goals and source of truth

- Ship native iOS (SwiftUI), native Android (Kotlin and Jetpack Compose), and web (React and TypeScript). The clients share account, workspace, project, jobs, model catalog and wallet history.
- Generate streaming text, synthesized speech, original songs with lyrics or instrumental music, effects, short video with synchronized scene audio, and audio-driven video. Support a song-master-to-video workflow, including trim, assembly, captions and export. Release advanced conditioning per qualified route.
- Implement bounded Deep Research as a read-only workflow that returns verified source-backed reports and a claim-to-evidence view. It is separate from chat and from premium generation. Select search and reasoning tools under explicit budgets.
- Run both vLLM and SGLang as independently deployable providers. Default vLLM to interactive text and SGLang to research synthesis at first. Route by verified eligibility and measured service profile. Keep native media workers for tasks that require them.
- Support a controlled model catalog with optional approved third-party providers via MCP, real subscription and individual/team entitlement paths, integer usage credits and audit. Add an operational model training, evaluation and deployment pipeline with exact rollback and user job pinning.
- The attached 59-page report controls product commitments and numerical assumptions. Chapters 1–4 cover apps, platform, model routing and workflows. Chapters 5–6 cover training and reliability. Chapters 8–10 cover plans, unit economics and hardware. Use this brief to implement contracts and tests. When the two disagree, log the divergence and propose a versioned resolution in the decision log instead of silently changing a promise.

### Parallel dependencies and ownership

| Wave | Start concurrently | Gate into the next dependency |
| --- | --- | --- |
| W0 | F0 contract/design bootstrap, UX shared design, Q1–Q8 test design | Land API/events/schema/fixture baseline. Pin versions and label environment profiles. |
| W1 | P1 identity and tenancy, P2 projects/assets, P3 billing, P4 orchestrator, P5 platform, I1–I6, C1–C3 | Each agent uses frozen fixture server and interface stubs while dependent services are in flight. Provider and store traits exist before live adapters. Independent reviewers test fixtures and completed slices as they land. |
| W2 | First vertical slices plus independent Q agents | End-to-end local jobs, payments sandbox, public API SDKs, engine routing, research and media. Join only at the applicable dependency gate. |
| W3 | Exact-preset GPU runs, store sandbox/device checks, provider sandbox, training/runbook exercises and P5 load/DR | Qualification proceeds in parallel on pinned non-production builds. Integrator records passed or blocked launch gates and stable fallbacks. |

F0 owns contract edits and fixture versions. Only the coordinator or a designated contract owner updates generated SDKs, shared lockfiles, root task scripts and cross-project CI wiring. App owners iterate behind generated interfaces. Post a change request with schema example, consumers and migration approach when a shared contract needs revision. Never merge incompatible interpretation changes through a local UI workaround. Keep small commits. Run dependent checks before and after each merge. Multiple parallel agents may read any path allowed by the environment. Assign one writer per mutable path. QA authors regression artifacts and evidence separately. Production code fixes go to the implementation owner, with independent rerun.

### Repository defaults and interfaces

Preserve established repository conventions when present. For a greenfield implementation use these starting boundaries.

~~~text
tulshe-dev.md                        developer entry point
contracts/                          public OpenAPI 3.1, internal schemas, fixture feeds and SDK input
apps/ios/                           SwiftUI native iOS app
apps/android/                       Kotlin + Jetpack Compose Android app
apps/web/                           React + TypeScript web app and BFF boundary
services/api/                       control-plane modules: identity, workspace, catalog, jobs, billing
services/worker-control/            Temporal execution, job scheduler, result validation coordinator
services/workers/vllm/              vLLM adapter and runtime configuration
services/workers/sglang/            SGLang adapter and runtime configuration
services/workers/media/             native media routes, GPU worker and related codec operations
services/research/                  planner, retrieval, evidence, verifier and export
services/provider-gateway/          approved external routes and MCP adapters
ml/                                 training, evaluation, registry and promotion
infra/                              local Compose, staging templates, queue/deployment capacity
docs/ux/                            shared + platform-specific UX and flow artifacts
docs/dev/                           decisions, commands, compatibility and work status
tests/verification/                 independent verification code and fixtures
artifacts/verification/             reproducible evidence; large outputs or private logs stay external
~~~

Use PostgreSQL for durable data and the shared wallet/admission transaction. Keep billing and admission logically separate within the same initial API deployable so both use one database transaction. Use FastAPI and Python if starting from scratch, versioned migrations, Temporal workflows, containerized workers, and S3-compatible signed uploads. Redis can handle cache or ephemeral throttling, never the ledger source of truth. Prefer Docker Compose for CPU-dev and separate image profiles for vLLM, SGLang, media and training. Keep tenant IDs, error codes, job IDs, timestamps, quote and balance types consistent across Swift, Kotlin and TypeScript. Put fixture server behavior, seed data and retry test vectors in version control. Route external interfaces through tests with injected clocks and synthetic credentials.

Define stable, versioned request/event models for `/v1/capabilities`, projects, `/v1/assets/uploads`, asset completion and status, `/v1/quotes`, `/v1/jobs`, job status/events/cancel, `/v1/billing/credits`, `/v1/purchases/verify`, and webhook intake. Include output manifests, research claims and source refs, permitted provider scopes, account linking/deletion and pagination. Preserve 409 for idempotency conflicts, 422 for incompatible inputs, 429 for quota or overload with retry guidance, and typed stale quote/insufficient credit errors. Document SSE event IDs, streaming token vs progress events, snapshot recovery, heartbeat and polling fallback. Define stable money fields as integers in minor units and credits as integers, with explicit currency and price version.

## Foundation and platform implementation prompts

### F0 — Bootstrap, contracts and deterministic sandbox

~~~text
Own contracts/, docs/dev/decisions/, and the bootstrap changes authorized by the coordinator. Produce the setup baseline for parallel work. Inventory compatible toolchains and existing code. Add ADRs for repo structure, API/schema versioning, event IDs, ledger/journal transaction and model manifests. Define OpenAPI, worker/MCP inputs and normalized results, fixture streams, error types, typed client generation, schema validation and billing vectors. Include two users across two workspaces, a team member with a lower role, a test entitlement for every tier, both funding sources, model readiness flags for all four modalities, and a sanitized mock provider, OIDC, search, object storage and checkout mode with versioned behaviors.

Contract for each job binds tenant, project, mode, chosen canonical model/capability, route policy, release/checkpoint, quote/version, limits, typed input/output, timings, billing unit, residency and consent record. A vendor receives only a minimized authorized envelope with request/attempt IDs and scoped asset references. Worker status/usage/terminal reporting uses idempotent event IDs and measured integer units. Seed traces must simulate replay, unknown-provider state, cancellation, billing races, signed-URL renewal and citations. Generate SDKs and ensure canonical snapshots round-trip across platform languages. Record commands, minimum toolchains and new version requirements. Gate downstream writers on a small fixture commit, then evolve backward-compatibly with coordinator approval.
~~~

### P1 — Identity, organization and account controls

~~~text
Own services/api/identity/ and services/api/workspaces/ or the repository's equivalent. Implement OIDC authorization code plus PKCE for native clients via system browser, and secure cookie/BFF sessions on web. Validate token issuer, audience, expiry and nonce as applicable. Model stable user IDs, multiple external identities with reauthentication, revocable sessions, refresh rotation, role and tenant checks, workspace switching and invites, temporary support access, step-up for sensitive operations, data export, deletion and platform sign-out. Implement per-workspace filtering for all shared objects, scoped additional permissions for admins and billing managers, audit entries and redaction. Use test-only identity fixtures for local execution. Publish SDK inputs and evidence for sign-in, restore, stored/rotating sessions, mixed-workspace object attempts, account linking conflicts, deletion and role revocation. Run tenant and entitlement contracts with Q4. The client verifiers Q1–Q3 independently exercise sign-in and account recovery.
~~~

### P2 — Projects, artifact lifecycle and media edit/export

~~~text
Own services/api/projects/, services/api/assets/, and services/asset-processing/ if needed. Implement project CRUD/history/version lineage and per-tenant object access. Reserve checksum- and type-bound multipart uploads and verify completion before scan and use. Quarantine untrusted objects with size, dimensions, decode limits and retention. Give workers short-lived scoped URLs and signed downloadable manifests. Implement export/edit jobs for draft shot order, trim, timeline transitions, master-audio preservation, captions, MP4/WAV/MP3 and research report documents as applicable. Coordinate the waveform/video generation payload with I3. P2 owns editorial composition and final project exports. I3 owns model generation, worker-local codecs and model-conditioned shot artifacts. Track provenance and include expiry, export before expiry, regeneration of valid asset links and cancellation. Deletion must revoke access and schedule cleanup across derivative artifacts with audit and retention exceptions. Add deterministic tests for upload retry, integrity, accessibility metadata, declared aspect ratio and sync, expired links and cross-tenant retrieval.
~~~

### P3 — Entitlements, subscriptions, quote engine and atomic ledger

~~~text
Own services/api/billing/ and its migrations, purchase/provider verification adapters, and the price-book fixture. Build versioned plan/price/fee/channel configuration, entitlement snapshots, quotes with immutable route and maximum credit debit, wallet lots and append-only balanced journal. Use integer credits and currency minor units. Separate fiat accounting events from usage credits. Define quote expiration, reserved lots, paid/top-up eligibility, lost entitlement, spend ceilings, allowances and channel checks. Support account and team wallets, renewal, upgrade/downgrade, refund, rollback adjustment and chargeback as append-only transitions.

Implement Stripe sandbox Checkout/Portal and webhook verification, StoreKit 2 server receipt/event adapter, and Play Billing purchase-token plus RTDN reconciliation. Deduplicate channel transaction and notifications; read canonical purchase state before entitlement changes. Handle pending, grace period, renewal, cancel at period end, purchase already associated with an account, restore and slow/out-of-order notifications. Native clients show storefront price quote and restore/manage. Paid top-ups persist per policy. Put store-safe implementation branches behind effective-dated config and verify current storefront rules and receipt sequence before enabling paid SKUs.

Keep quote free of reserve effects. P4 and P3 jointly agree on the single PostgreSQL transaction interface for lot lock, spend ceiling, job/outbox write and reservation. Settle at most the immutable maximum. Release unused funds to original lots exactly once. Queued cancel releases; running no usable result generally refunds; disclosed provider billing is configurable and default disabled until approved. Unknown provider state reconciles original attempt. Add independent reconciliation report for amount, currency, sign, price version, attempt IDs and duplicate anomalies. Include race, webhook replay and crash-after-admission evidence against real local PostgreSQL.
~~~

**Price-book fixture, pending per-store eligibility.** Read these values from versioned backend data. Do not hard-code them in clients.

| Tier | Price USD/month | Included credits | Active jobs | Hosted result retention |
| --- | ---: | ---: | ---: | ---: |
| Free | 0 | 100 | 1 | 7 days |
| Creator | 19.99 | 4,000 | 2 | 30 days |
| Pro | 39.99 | 9,500 | 4 | 90 days |
| Team | 99.99, three seats | 22,500 pooled | 10/workspace | 180 days |
| Enterprise | Quoted | Contract | Contract | Contract |

Free supports bounded standard text, Research Brief, and short song or speech as eligible. Video, Deep Research and premium top-ups are paid-only. The pilot recurring service allowance is subject to storefront review. Paid packs are modeled as $10/1,000 or $30/3,000 and non-expiring. First-party charges use eligible plan credits before paid credits, and premium model routes use eligible paid credits only. Baseline credits for first-party text, Research Brief, Deep Research, song, speech, draft 720p video and quality 1080p video are **20 / 80 / 350 / 50 / 60 / 225 / 500**, respectively. Tier and model caps come from configuration. Core sellable envelopes are up to 8,000 input/2,000 output standard tokens, 12/60 paid search calls for brief/deep, a two-minute stereo song, one minute speech, five-second 720p draft and six-second 1080p quality. Govern any different scope with a distinct quote.

Premium floor in integer credits is `ceil((delivered_cost + allocated_fixed_fee) / (gross_value_per_credit * (1 - channel_fee) * (1 - margin_target)))`. Implement exact decimal or rational rounding, including channel/region currency and conservative upstream effective prices. The study anchors use one cent per credit, 30% selling fees, 25% contribution on net sales and stress-tested delivered costs. In the frozen economics fixtures, the illustrative Runway, Veo Lite, Veo Fast and Lyria examples yield 124, 46, 86 and 21 credits respectively for the exact version, duration, conditions and costs described in report `8.4. A published example isn't a live rate. Reconfirm license, regional eligibility, runtime availability, provider fees and internal spend ceiling before exposing real options.

### P4 — Job orchestration, routing and event streams

~~~text
Own services/worker-control/ and services/api/jobs/ and the model catalog API module assigned by F0. Create jobs using P3's atomic admission invariants and caller idempotency key/body hash. Use Temporal with retry-safe activities and durable IDs/outbox dispatch, keeping private payloads out of telemetry and history where possible. Separate text streaming, short/long media, research, external provider, encoding, and training queues. Put deadlines, token/frame/search caps, workspace fairness, tier concurrency and cancellation budgets in policy. Default text to approved vLLM and research to approved SGLang after capabilities match. Qualify fallback for the same pinned release only when control-plane policy allows it, and preserve user-selected model, price, retention and residency. Any vendor or materially changed route needs a new explicit user approval and quote. Never reroute an ambiguous provider acceptance or switch engines after emitted tokens under the same stream.

Implement monotonic SSE with Last-Event-ID, heartbeat, paged catchup/fallback and expiring replay windows, and authorized per-job snapshots. Preserve queued, processing, validating, completed, partial, failed and cancelled states and an explicit reconciling/external-unknown indicator. Keep charge state independent from job state. Disconnect continues server-side by default. Explicit streaming stop persists documented partial text; explicit job cancellation uses the state machine. Atomically elect terminal winner, commit usage/funds once, publish only validated result metadata, handle late callbacks and prune orphan assets. Respect output deletion and stale entitlements. Test ambiguous remote submit, lease loss, duplicate activity, budget exhaustion, conflicting cancellation and no-token fallback.
~~~

### P5 — Environments, deployment, safety controls and observability

~~~text
Own infra/, observability/ and platform-runbook material assigned by the lead. Wire reproducible local CPU-dev using PostgreSQL, Temporal, S3-compatible storage and deterministic fake providers. Ship isolated engine-specific GPU images and compose/Kubernetes stage profiles that set regions, workload identities, quotas and worker placement. Set up private network paths, no application credentials in images, secrets manager mounts, health and readiness, immutable pinning, model supply-chain validation, object/log encryption and backup restore. Keep public gateway and internal worker administration separate. Apply retention, structured redaction, tenant isolation, secure provider egress, trusted upload processing and moderation gates with review/appeal and consent evidence. User data defaults to excluded from training. Coordinate policy surfaces with P1, P2, P4, I5 and I6.

Instrument tenant-safe OTel metrics and tracing for queue delay, text TTFT and inter-token latency, job stage latency, retry and success yield, budget and unit cost, GPU usage, KV/memory pressure, vendor reconcile lag, billing drift, admission, safety and deletion. Quarantine a model and trip a vendor circuit breaker without disrupting unrelated lanes. Build rollback, snapshot/restore and single-writer failover exercises. Model load at pilot and 20,000 paid plus 200,000 free with 100% paid/35% free redemption, 80-GPU hybrid and 152-GPU owned alternatives. Replay the mix, test full-free traffic and high music/video concentration, and derive actual capacity from the pinned run. Never convert the report's planned metrics to a passed test. Report whether each failure and burst target is attainable and the blocking resource, workflow or cost.
~~~

### Initial integration slice

1. Bootstrap local services with reproducible fixtures. Sign in via each platform, create a workspace/project, view capabilities and get a text quote.
2. Submit an idempotent job, atomically reserve credits, emit SSE, save terminal text and display the settlement on all clients. Prove disconnect/reconnect and low-credit behavior.
3. Repeat with a local speech/song/video artifact. First verify genuine local media encode/decode with synthetic inputs. Capture external model proof separately on qualified hardware.
4. Run a Research Brief over a frozen corpus and open verified source passages on the three clients. Exercise incomplete report and no-source cases before moving to live search.
5. Run sandbox purchase and refund to drive local account entitlement. Run mock MCP selection and ambiguous cancellation under caps. Qualify real provider and native store separately.
6. Promote a trained fixture release through a local shadow/canary path, run a new pinned job and an in-flight old job, roll back and confirm model and billing boundaries. Tie every real release to independent evidence.

## AI serving, research, providers, and model lifecycle

Start with the frozen contracts and fixture catalog under `contracts/`. Switch to existing ownership/layout conventions if already present. Default to deterministic local mocks and CI profiles. Use actual weights, model downloads, GPU allocation, external credentials or provider calls only through explicit real-test profiles for which access, spend and data use are authorized. The names below describe interface behavior. Reuse the repository’s canonical types, paths, and error codes. A change affecting multiple owners requires a contract proposal and a fixture from the coordinator before the owner implements it. Each packet can develop against generated schemas and deterministic local adapters while its dependencies are being built. Because fixtures cannot establish model compatibility, model quality, or device capacity, run and report the live qualifications separately.

### I1 — Build and qualify the vLLM inference lane

> Own `services/workers/vllm/` (runtime, internal adapter, benchmark bindings and deployment configuration). Implement a real, privately reachable vLLM service using pinned image digest, vLLM/driver/CUDA compatibility, upstream model revision, tokenizer, prompt template, and parser configuration. Target Qwen3.5-9B for conversational streaming, rewriting, captions and constrained output, subject to exact capability qualification. Add Qwen3-Embedding-0.6B and Qwen3-Reranker-0.6B through supported pooling/scoring paths or the separately approved retrieval runtime. Treat ASR and alternate text models as separate qualified capabilities. Start with the [vLLM serving documentation](https://docs.vllm.ai/en/latest/), [automatic prefix caching guide](https://docs.vllm.ai/en/latest/features/automatic_prefix_caching/), and selected model cards. Record the exact documented protocol and actual runtime behavior in your compatibility report.
>
> Normalize trusted inference envelopes into runtime inputs. Include request/attempt identifiers, pinned release and deployment cell, token ceilings, lease/deadline and cancellation, tenant cache isolation, and authorized input references. Emit ordered token and structured-output events, actual input/output tokens, cache counts when reliably supplied, and a terminal status with provenance. Enforce the admitted token envelope before dispatch, including tokenizer/template and tool overhead; reject unsupported options and over-budget requests through the agreed typed statuses. Implement health/readiness, startup warmup, graceful draining and bounded cancellation. Keep metric labels low cardinality and prompts, file contents, credentials and raw engine traces out of production logs. Keep a single authoritative meter for billing; the worker emits data and leaves settlement to the ledger service.
>
> Use private service authentication and trusted workspace partitioning. Verify behavior for the pinned engine before enabling any private prefix reuse, even when a cache namespace option exists. Clear or retire affected caches during deletion or release changes. Permit sharing across tenants only for explicitly public prefix material whose separation is tested and approved.
>
> Build deterministic adapter, parser, normalization, limit, cancellation, disconnect, duplicate-event, and draining tests. Add streaming tests that reconnect through the existing job and resume from the event cursor without starting another chargeable inference. Validate mixed prompt lengths, cold/warm behavior, structured output compatibility, and cross-workspace isolation. Run a real smoke and controlled load campaign on the declared target GPU. Record P50/P95 TTFT, inter-token latency, end-to-end time, successful goodput, KV/VRAM headroom, per-output GPU-seconds, cost and parser success. The report’s initial benchmark slice is at most 4k input and 512 output tokens with P95 TTFT ≤2.5 s and ≥99% admitted streams completing. Separately qualify the sellable 8k input / 2k output profile; report both denominators and target versus measured outcomes.

### I2 — Build and qualify the SGLang lane and paired serving benchmark

> Own `services/workers/sglang/` (runtime, internal adapter, benchmark bindings and deployment configuration). Implement the shared internal text/stream/usage and health contracts in a deployable runtime independently of I1. Target Qwen3.8-27B for premium summaries and Deep Research synthesis, with a pinned FP8 candidate and a BF16 reference where hardware allows. Use [SGLang documentation](https://docs.sglang.io/) and the selected checkpoint’s own serving instructions. Serve only context sizes, precision, tool/reasoning modes and constrained schemas verified for the exact build. Qualify 32K and 64K profiles separately, and keep 64K disabled until real acceptance. Put synthesis in its own resource queue. Implement deadline propagation, bounded concurrent context admission, warm/cold readiness, cancellation after prefill begins, draining and a pinned release for in-flight jobs.
>
> Qualify Radix or hierarchical caching with the project’s tenant-isolation and retention rules. Verify private-cache separation in the deployed configuration, including host/offload storage settings and release invalidation. Disable cross-workspace private reuse and any unverified hierarchy tier. Reject unsupported schema/parser settings explicitly. Emit comparable engine/profile metadata and usage observations without making provider or billing decisions.
>
> Build local contract tests for streaming, tool/result parsing, token caps, structured output, unsupported capabilities, timeout, cancellation, cache isolation, healthy drain and backpressure. Use the identical request fixtures, checkpoint where compatible, hardware SKU, precision, offered load, and quality thresholds as I1 for the fair comparison. Include single request, production-shaped concurrency, cold/warm prefix use, and long-context burst scenarios. Report P50/P95 queue and first-token latency, decode latency, throughput, goodput within SLO, quality, successful GPU-seconds and cost, failed attempts and out-of-memory headroom. Implement the adapters before measurements exist. Keep vLLM/SGLang selection as a data-backed recommendation under the router owner’s control and document any checkpoint or harness differences that limit comparisons.

### I3 — Build audio, music, audiovisual generation, and media qualification

> Own `services/workers/media/` (local media inference and worker-local codec stages). Start with an actual ACE-Step 1.5 adapter for lyrical and instrumental songs, stock-voice speech using the approved Qwen3-TTS/Indic Parler route, a native sound-effect adapter for MOSS-SoundEffect, and one real short text/image-to-audiovisual Kandinsky route. Generate individual music-video shot artifacts against the approved master audio excerpt. Return master ID and offset to the P2 owner, responsible for editorial composition and final export. Preserve the original master audio. Treat user-supplied audio-to-video and performer-conditioned lip sync as distinct capabilities. Qualify LTX-2.5 through its native audio-to-video pipeline where permitted, and Wan2.2-S2V for performer clips as a separate approved target. Integrate alternate ASR, upscale, extension, sound-to-video or voice modes only after functionality, access rights and capability-specific licensing are confirmed.
>
> Use [ACE-Step](https://github.com/ace-step/ACE-Step-1.5) and [Kandinsky](https://github.com/kandinskylab/kandinsky-6) deployment instructions, and check the [vLLM-Omni support matrix](https://docs.vllm.ai/projects/vllm-omni/en/latest/models/supported_models/) and [SGLang Diffusion docs](https://docs.sglang.io/) for each exact pinned combination. Keep native PyTorch/Diffusers as an explicit registered route where optimized engines omit conditioning, synchronized audio, export metadata or parity. Benchmark output quality and completion economics against the native implementation before choosing an optimized deployment. Keep diffusion out of the same resource pool as latency-sensitive chat and research.
>
> Validate prompt/lyric length, locale, documented options, decoded input dimensions, frame rate and media duration against an allowlist. Obtain authorized opaque handles with expiration and check resource ownership via the asset interface. Reject malformed, quarantined and oversized inputs. Use constrained scan/decode/transcode containers with no general egress, resource ceilings and disposable workspace. Check execution lease, cancellation and heartbeat around long stages. Put outputs into quarantine for checksum, content validation and applicable safety checks. Finalize media through the artifact service with MIME type, track/sample/frame metadata, codec/format, duration, checksums, seed where supported, model/engine revision and licensing/provenance fields. Use the defined versioned asset state transition and never publish a partial or unchecked artifact.
>
> Add deterministic CPU fixtures and FFmpeg/ffprobe assertions for duration/offset, container/track count, stable chronology and original music-master preservation. Cover unsupported modes, malformed and oversized inputs, missing consent, nearly empty or corrupt outputs, cancel during generation and encoding, retry cleanup, publish failure, inode/disk limits, malformed engine metadata and asset visibility. Run a genuine approved local GPU smoke for each advertised workstation/server preset. Benchmark 5 s 720p draft and 6 s 1080p quality independently, including warm/cold arrival, primary and alternate routes, and planned GPU classes. For music and speech record lyric order, pronunciation and intelligibility by enabled locale (including native-speaker Bengali assessment before claiming Bengali support). Report audio validity, lip-sync timing, video decode/packaging success, P95 latency, actual successful GPU-seconds, and failure yield. Exercise load under one node drained before claiming the 20,000-account fleet envelope.

### I4 — Build Deep Research and citation verification

> Own `services/research/` (research planning, budgets, retrieval, evidence capture, ranking, synthesis, verification and export adapters). Call I1/I2 through the pinned/tenant-scoped worker interface, and call search through an approved API. Implement a fixed, bounded research workflow for Research Brief and Deep Research. Persist the research plan, approved job budget, canonical/dated evidence records, source and passage digests, claim-to-evidence links, contradiction flags, coverage status and explicit completion reason. Include bounded search, follow-up, retrieval, reranking, generation and verification, then deliver complete or policy-permitted partial reports according to the accepted quote. Lock the quote contract before deciding what happens when search limits are reached or verification finds unsupported claims. Recognize the plan’s ceilings of 12 paid searches for Research Brief and 60 for Deep Research, with route/plan-specific pages, tokens, rounds, deadlines and cost.
>
> Use approved read-only search/fetch and enforce source and content limitations. Treat fetched pages and attachments as untrusted research data. Model-suggested links, page instructions and generated citations cannot grant authority to invoke tools, access tenant data, switch vendors or expand budgets. Keep URL validation and egress decisions in a guarded fetch component. Preserve authorized provenance sufficient to recheck citations and avoid retaining prohibited content. Search caching follows search terms and tenant-data rules. Index metadata pins the embedding version, and reranking is budgeted. Reject fabricated source IDs and references to evidence outside the job’s approved corpus. Publish the same linked source data consumed by the mobile/web citation drawer.
>
> Test against a frozen synthetic and curated corpus for redirects and unavailable sources, duplicate mirrors, date conflicts, irrelevant or adversarial content as inert data, budget exhaustion midway, source removal, unverifiable factual claims, cancellation, stable citation ordering, event replay and export. Assert that budgets count all billable attempts, worker cancellation stops downstream tasks, concurrent tool use cannot over-reserve, and late events do not re-open completed outcomes. Independently qualify live queries using explicitly approved credentials and spend. Target ≥95% of audited citations directly supporting their claims, ≥90% citation coverage of material factual claims, full provenance checks for displayed URLs and zero fabricated citations in the release set. Show sample size, human audit protocol, full/partial frequency, median/P95 latency and search/model cost by plan, including a bounded slice of up to 20 retrieved pages. Keep prohibited data out of traces and examples.

### I5 — Build the third-party MCP provider gateway

> Own `services/provider-gateway/` (private MCP tool boundary, normalized provider adapters and provider attempt/reconciliation storage). Integrate via a pinned Model Context Protocol SDK, [MCP specification](https://modelcontextprotocol.io/specification/latest), pinned tool schemas and [MCP security guidance](https://modelcontextprotocol.io/docs/2025-11-25/tutorials/security/security_best_practices). Implement capability discovery, submission, status, best-effort cancellation and usage reconciliation with the control-plane contracts. Deliver deterministic fake providers for both asynchronous video and audio. Implement one real eligible video provider and one real music/audio provider against their documented interfaces, sandboxed where the supplier offers it. Start from a decision matrix covering region, account, verified reseller/processor terms, retention, supported feature, availability, input rights, quote freshness, usage semantics and maximum costs. Put each live route behind explicit enablement pending scoped credentials, policy approval, current terms and signed-in test authorization. No public freeform tools, arbitrary user endpoints, browser login workaround, shared provider secrets, or silent backend switching.
>
> Require a service-authorized, scoped invocation carrying consent state, pinned model/region, provider rate revision, wallet/job reservation identity, maximum spend and admitted deliverable units. Router and wallet own customer quotes, integer credit calculations and ledger settlement. Normalize actual provider units and amount/currency with vendor operation IDs. Respect channel-specific eligibility, tariff snapshots, regional overrides and the accepted cap. Staff can see internal variance; a provider price increase or retry never silently raises a customer’s quote. Validate outbound URL policy and use short-lived, narrowly scoped asset staging. Fetch result assets through the approved ingress path into quarantine. Verify callback signatures based on the vendor contract before processing status. Reduce duplicate, delayed and out-of-order events into canonical state.
>
> Implement crash recovery between provider acceptance and local acknowledgement by persisting intent and correlating a stable vendor request ID. If the vendor’s support is incomplete, mark uncertainty and reconcile via approved polling/invoices. Never create a second chargeable provider attempt until the first is conclusively reconciled. Test malformed fields, missing spend/consent/region, URL policy, invalid signatures, provider throttling, deadline, stale rate, duplicate callback, simultaneous cancel and terminal callback, uncertain timeout, duplicate same-key submission, settlement event redelivery, invoice mismatch, and circuit breaker reopen. Local end-to-end tests must prove cancellation and settlement once despite at-least-once delivery. Sandbox or explicitly approved bounded paid canaries are separate. Record no billable invocation before authorization and give actual observed vendor charges if a permitted canary ran.

### I6 — Build internal model training, qualification, and release controls

> Own `ml/` (train, eval, registry integration, manifests, reproducibility and model promotion evidence). Establish a separate training runtime and account with no default read access to production prompts and media. For each training data object, require manifest identity, provenance, named license and purpose, consent where relevant, region, retention, deduplication and split isolation. Quarantine unapproved inputs and bind held-out datasets by version. Record deletion, expiry and revocation handling including whether a past trained release must retire. Third-party output and ordinary user prompts/likes stay excluded unless rights and purpose-specific permission are approved.
>
> Implement one runnable LoRA/SFT path on a known-compatible text model with a tiny licensed/synthetic fixture, GPU/money/time limits, separate experiment metrics, optimizer/RNG/data cursor checkpoint resume, initialization and stop states, and artifact integrity checks. Design music/video adapters for explicitly supported base/trainer combinations, with documented training rights, prerequisites and spend estimates. Provide a functional adapter-training path for each approved modality when upstream and compute permit. Mark unsupported combinations as disabled with evidence; do not silently train substitutes or substitute control-plane fake runs for real training. Treat foundation-model pretraining and distributed training as separately budgeted experiments.
>
> Publish immutable, signed/digest-pinned manifests to the registry with checkpoint, tokenizer/template, runtime compatibility, licenses, deployment-cell requirements, eval provenance and adapter metadata. Pin every accepted job to the qualified release revision. Enforce tenant namespace for private LoRAs, compatibility and rank/resource limits on import, safetensors or reviewed format, dependency scanning and reviewed custom code, and read-only model mounts. Supply a developer release command/workflow for registration, evaluation, shadow traffic, health probes, canaries and rollback. Use separate warm candidate instances. Provide sample gates for offline quality, safety, citation coverage, audio/video integrity, latency and per-artifact cost by modality. For the live production path use approved sticky cohorts at 1%, 5%, 25%, 50% and 100% with minimum evidence and human approval boundaries; synthetic local tests accelerate the workflow and carry no production permissions. A rollback changes routing for new work. Pinned safe jobs may drain. Unsafe or withdrawn releases fail closed and follow the import/export and ledger rules.
>
> Tests must cover rights denial, missing consent, corrupt artifact and candidate hashes, training checkpoint resume, evaluation regression, cross-workspace adapter access, mixed-model deployment, stale manifest, denied promotion, cancellation and rollout pause, shadow isolation from provider calls and settlement, pinned in-flight releases, and warm rollback. Report a distinct CPU training smoke, staging compute smoke where available, and authorized live qualification for each advertised model profile. Provide evidence on artifact hash, data manifest, GPU architecture/software, approved rollback target, measured results and controlled anomalies, with no private prompts or keys.

## Client UX specifications

<a id="ux"></a>

These four specifications are the initial UX documents. Copy them into the repository at the paths below, preserve the requirement IDs, and update them when implementation changes a user flow. Each client agent owns its platform UX document, UI tests and screenshots. The shared UX agent owns cross-platform states, copy and tokens. Use the attached design's Chapters 1–4, 8 and 11 for product requirements, contracts, payments and privacy.

### UX — Shared interaction contract (`docs/ux/shared.md`)

**Objectives.** Let a user sign in, choose a workspace, fund an eligible job, create or research, resume on another device, and inspect or export the result. Maintain consistent language and semantics across clients. Use native navigation, file and media surfaces wherever possible. Target WCAG 2.2 AA on web and equivalent platform accessibility behavior on native. Default to a quiet working interface with high-contrast neutrals, one action accent, descriptive text status and distinct danger states. Never rely on color, animation, sound or hover alone.

| ID | Surface and information order | Required behavior and recovery |
|---|---|---|
| UX-01 | **Authentication:** email or permitted identity providers, help and privacy. **First run:** workspace selector/creation, first useful action. | Restore the intended route after browser sign-in and workspace authorization. If sign-in, linking or verification is cancelled, retain the unsubmitted draft. An expired or revoked session masks private content and asks the user to sign in again. Offer export and account deletion in account settings. |
| UX-02 | **Navigation:** Create, Projects, Jobs, Account with a workspace switcher. Project view contains prompt versions, saved assets, jobs, results, and usage when allowed. | Empty projects give one creation action. Initial loading preserves layout with accessible status. Filter errors offer retry; revoked membership shows access removed and routes to workspace selection. Workspace switching scopes every query, clears prior view payload and checks object access before recovering a deep link. |
| UX-03 | **Composer:** modality → prompt and files → model and supported parameters → Review → Submit. | Autosave draft text and permitted references within the selected workspace. Show per-file queued/uploading/scanning/ready/rejected state. Block use of an asset until ready; explain checksum, upload type, duration or permission errors. Offer retry/resume per file and preserve the prompt. Model switches retain compatible inputs and explain any dropped fields. |
| UX-04 | **Model picker:** Auto, explicitly selected first-party models, authorized external models. Show availability, languages, compatible inputs, outputs, price scope and provider handling. | Filter by server capability and entitlement. Show why a route is unavailable. Never silently replace an explicit model. Require renewed review when an alternative changes model, provider, parameters, price or consent. Use the catalog response and test fixtures to populate controls; keep unqualified controls hidden. |
| UX-05 | **Quote and confirmation:** requested output, resolved route or named provider, estimated wait, maximum credits and funding wallet, expiration, partial completion and cancel terms. | Editing quote-bound inputs invalidates the quote. Show insufficient funds, expired price or blocked entitlement with a useful next step while preserving the draft. Provide separate consent for data transfer to an external provider with its declared destination and retention; cancel leaves the draft unsubmitted. A successful submission displays the authoritative job and reserved amount. On timeout use the same idempotency key for the same submission. |
| UX-06 | **Job view:** name, project, state, current step, last update, expected result, and cancel eligibility. **States:** queued, running, awaiting provider, validating, completed, partial, failed, cancelled. | Distinguish disconnected UI from job state. Resume from the server event cursor and fetch a snapshot on replay gap. Avoid fabricated percentages and ETA precision. Cancel shows an intent-pending state until authoritative resolution. The failed view shows whether a hold was released and offers an eligible recommit. Completed and partial views show final charge and released credits as separate line items. An explicit stop on text returns the server-saved partial. |
| UX-07 | **Asset detail:** preview or playable rendition, provenance, originating inputs, versions, download/share, report action. | Use secure, expiring download links, obtain a fresh URL after expiry, and show revoked/expired assets without exposing previous content. Show captions where available, duration, format and audio presence. Confirm destructive actions. Preserve each export's lineage and format. |
| UX-08 | **Research reader:** outline, report, claim markers, sources, unresolved questions and export. | Each claim marker opens the evidence excerpt, title, date, URL and retrieval time supplied by the server. Highlight conflicting evidence and mark incomplete reports with what was covered. Keyboard and assistive focus enter the source panel, return to the origin on close and reach all exported content. |
| UX-09 | **Account and billing:** plan, included and purchased balances, active holds, itemized settlement, renewal channel and approved management actions. | Localize prices and credit amounts. Distinguish reserved, spent and released credits. Show pending purchases, retries, restored entitlements, refunds and reversals from server truth. Never grant balance on a client success screen alone. Switch to the appropriate channel's management UI. Preserve the draft when the user dismisses checkout. Show paid eligibility and plan terms before payment. |
| UX-10 | **Workspace access and safety:** role-aware project, usage and team controls, report form and privacy controls. | Owner/admin/editor/viewer/billing-manager actions follow current server permissions; role labels do not grant access. A declined report or safety block shows eligible next actions without exposing enforcement internals. Allow data export/deletion and audit-visible spend actions without sharing other tenants' information. |

**Mode fields.** Text offers a prompt, optional approved files, streamed reply, stop, copy, saved partial and branching from a prior prompt. Song offers lyrics and style or instrumental, duration and eligible reference inputs, preview, and WAV/MP3 export where supported. Speech exposes approved voices and permitted language; ambience/foley exposes only supported formats. Stem actions appear only if the selected route produced viable stems. Video offers text-to-video, qualified reference-image, explicit audio-driven mode, aspect ratio, duration, resolution, audio preference, video preview and supported MP4 export. For a music video, select a track/master and clip excerpt, keep the master immutable, and include in each shot's manifest the master ID, offset and duration. Show mouth-sync only for a qualified route and permission-cleared reference. Research asks for question, scope, sources, time window, budget and optional evidence uploads. The review panel shows these inputs. Allow a new version from an existing report.

**Interaction and accessibility.** TalkBack, VoiceOver and screen-reader landmarks must announce meaningful state changes in order, with token updates summarized to avoid flooding. Use visible keyboard focus, semantic names/roles, error association, large text, autoscaling, reduced motion, captions, and sufficient hit areas. Keep the primary action reachable with software keyboards and large text. Reject unsafe pasted URLs or share targets through the platform's normal validation. Localize plain-language states and date/currency/credit formatting. Avoid showing unapproved locales for model outputs. Provide a resource-handoff screen while downloads or export jobs continue. Show project results across clients once the server has published them, regardless of the initiating device.

**Acceptance fixtures.** Record deterministic fixtures for Free and paid accounts, one shared project, multiple accessible and inaccessible workspaces, quote expiry, external consent, every job state, SSE disconnect and recovery, asset scanning/rejection, a source-backed partial research report, pending and reconciled purchases, role revocation, billing holds, and localized large text. Match the same fixtures against all client SDKs.

**Parallel prompt UX**

> Own `docs/ux/shared.md` and the repository's shared design tokens and cross-platform mock state fixtures. Convert UX-01 through UX-10 and the mode requirements into state diagrams, event/state-to-copy mappings, interaction flows, accessibility checks and platform-agnostic fixtures for all three clients. Use the repository's shared contract schemas and fixture governance. Simultaneously review the three platform specs asynchronously through comments or findings while the client agents execute; do not edit their owned code. Record how each UX requirement maps to a client fixture, test and platform difference. Run the fixture validations and report commands, results and gaps.

### C1 — iOS UX (`docs/ux/ios.md`)

<a id="c1"></a>

**Navigation and presentation.** Use SwiftUI tabs for Create, Projects, Jobs and Account on iPhone. Place the workspace control in the navigation toolbar. iPad can use `NavigationSplitView` for workspace, project and detail. On Create, use the native modality picker, prompt field, Photos/file pickers and compact advanced settings. Review the quote in a confirmation sheet. Job status links from APNs navigate through login and workspace checks. The player uses AVFoundation for video/song/voice and exposes captions, low-data preview, pause, scrub and native share/download behavior. Keep mobile editing to composition, job review, shot selection and lightweight export before a qualified timeline is shipped.

**Identity and lifecycle.** Use system web auth and PKCE with Keychain custody. When the user backgrounds the app or the OS suspends it, recover active jobs and event position at foreground. Use background URLSession transfers where appropriate. A request that reached the server remains alive when the app is suspended. Deep links never expose a signed asset URL in notification text or logs. If a share fails or the URL expires, refresh authorized metadata and allow another attempt.

**Commerce.** Use StoreKit 2 for permitted digital checkout and a restore/manage flow. Display localized product price and renewal terms from StoreKit; keep dashboards bound to verified server entitlement and wallet data. Represent cancel, pending, confirmed, already owned, retryable verification and expired subscription explicitly. Avoid unapproved outbound checkout links. Account deletion and export remain accessible after paywall or loss of entitlement.

**Platform acceptance.** Verify iPhone compact and iPad split navigation, Dynamic Type, VoiceOver, Reduce Motion, interruption of the media session, quote expiry while a confirmation sheet is open, background upload recovery after a kill, and an authorized deep link after sign-in. Exercise StoreKit configuration/sandbox for pending purchase, cancellation, successful server confirmation and restore, with honest distinction between automated tests and manual device evidence.

**Parallel prompt C1**

> Own the iOS app in `apps/ios`, iOS UX documentation and iOS tests. Build a SwiftUI app with Swift structured concurrency, generated API bindings, Keychain, system OIDC/PKCE, background URLSession, AVFoundation, StoreKit 2 and APNs. Implement shared UX-01 through UX-10 and the iOS acceptance flows, using mocks to progress while the server develops. Keep storage workspace-scoped. Wire integration fixtures to the real API. Verify Swift unit tests, UI tests and simulator builds with xcodebuild or the repo's declared command. Report simulator target and commands. Device-only, signed-build, store and push validation require appropriate credentials and evidence; list their status explicitly.

### C2 — Android UX (`docs/ux/android.md`)

<a id="c2"></a>

**Navigation and presentation.** Use Jetpack Compose and a platform navigation bar for Create, Projects, Jobs and Account on handsets, with navigation rail and list/detail for large screens. Provide the system photo/file picker and runtime permissions only when needed. Validate options, uploads and quotes identically to the shared flow. Use Media3 for accessible previews, captions, seek and audio controls. Download and share through a scoped Android mechanism rather than storing access tokens or document URLs in intents.

**Lifecycle and identity.** Use Custom Tabs for OIDC/PKCE and Keystore-backed secure storage, as appropriate for the foundation. WorkManager resumes eligible uploads when conditions permit. Offline drafts can queue locally while logged in and in the correct workspace. On reconnect load fresh capability and quote data before costly submission. Handle process death and rotation without duplicate submission. Use FCM opt-in and safe job/project deep links validated after auth. Protect stored drafts/media pointers on logout or workspace change.

**Commerce.** Use Play Billing for approved SKUs, requery buys on foreground, verify with the backend and render pending, completed, cancelled, unavailable and recovered outcomes without client-side credit grants. Make support/account deletion easy to locate. Respect client and storefront policy when rendering available payment actions.

**Platform acceptance.** Verify compact and tablet layouts, TalkBack, font scaling, touch target/focus order, rotation, process recreation, airplane mode and metered network, resumed upload, denied picker/notification permissions, pending Play purchase, restore/requery, and a cross-workspace deep-link failure. Use local/test fixtures and Play Sandbox accounts with distinct evidence.

**Parallel prompt C2**

> Own the Android app in `apps/android`, Android UX document and Android tests. Implement Kotlin/Compose, generated API bindings, Custom Tabs OIDC/PKCE, keystore-backed storage, WorkManager, Media3, Play Billing and FCM. Implement UX-01 through UX-10 and Android acceptance, using contract fixtures while server work proceeds. Add unit tests for local state reconciliation and instrumented or emulator tests for process death, offline drafts, purchases and job reconnection. Run repository Gradle lint, build and test targets, then emulator integration if available. Report what used mocked billing, the Play Sandbox or a real device.

### C3 — Web UX (`docs/ux/web.md`)

<a id="c3"></a>

**Navigation and interactions.** Use a responsive React/TypeScript app supporting URL-addressable projects, jobs and citation locations with server access checks. Desktop has a navigation rail, primary pane and optional preview/evidence panel. Mobile web uses the same actions with panels collapsed appropriately. Provide keyboard-navigable forms, accessible media/text editors, drag-and-drop plus a normal upload button, visible progress, and downloadable results. Show bidirectional text and wrapped prompt content safely. Enforce authorization through the BFF and API; private state is never stored in publicly cacheable responses.

**Larger-screen workflows.** Project pages group drafts, takes and outputs with version, date, author, model and charge. Provide batch review with per-item compatibility and cumulative quoted maximum; each accepted unit is visible in the jobs view. Add qualified lightweight timeline editing for crop/trim, reorder, fades, captions and master audio after the baseline create/export flows work. Timeline controls need a keyboard alternative and a visual and textual readout for playhead and clip position. Research supports anchored evidence, HTML/PDF export if qualified, and inline or side-pane citation review. Mobile web preserves reading and reviewing.

**Authentication and commerce.** Use the BFF session cookie and CSRF protection, direct resumable signed uploads and authenticated SSE recovery. Use Stripe-hosted checkout and portal for permitted web payment flows. A checkout redirect only signals a return to the app. Poll or refresh backend status until payment is verified. Recover a saved draft from the return route.

**Platform acceptance.** Test keyboard-only creation and citation review, 200% text zoom and narrow widths, large drag/drop upload and fallback file picker, SSE refresh/multiple tabs, valid and unauthorized deep links, Stripe checkout mock and sandbox, paywall dismissal, and cross-device parity of job history and charges.

**Parallel prompt C3**

> Own the web client in `apps/web`, the web UX document and web tests. Implement the BFF only if assigned in the ownership map. Implement the responsive React/TypeScript workflows from UX-01 through UX-10 and the web acceptance list. Run tests against shared mocks first, then the real API. Implement cookie+CSRF auth, authorized signed/resumable uploads, SSE cursor recovery, citation source views, checkout/portal return, and a qualified accessible media export journey. Provide Playwright and automated accessibility checks across mobile and desktop widths. Keep independently assigned BFF/server paths read-only and file required changes with their owner. Report unit, browser integration, accessibility and payment sandbox evidence separately.

## Independent verification prompts

Launch verification in parallel with the owning implementation agents. Each verifier begins with the frozen API contracts, fixtures and acceptance requirements and reruns against the integrated commit. The dependency DAG still blocks integration tests until their upstream implementations exist. Concurrent CI jobs can run as soon as their own contracts, fixtures and executables are available. Pair each module with a verifier who did not write it. Verifiers own only their tests and evidence under **tests/verification/<packet>** and **artifacts/verification/<packet>**. Send reported production bugs to implementation owners. The coordinator independently confirms high-impact fixes.

### Shared verification prompt

~~~text
You are an independent Tulshe Codex verification agent. Read tulshe-dev.md, your assigned UX and design sections, repository instructions and pinned contracts. Work in the supplied worktree. Write only tests/verification/<packet> and artifacts/verification/<packet>. Use deterministic fixtures first, then real dependencies as authorized and available. Run public entry points, report independent PASS, FAIL or BLOCKED statuses by test ID and environment, and send production fixes to the owning implementer. Record integration commit, exact command, runtime/dependency/model versions, fixture profile, expected/actual outcome and evidence path. A skip, mock, timeout or unavailable agent has no passing real-engine, native device, live-service or production evidence status. For blocked cases report prerequisites and exact rerun commands, and keep testing independent cases.
~~~

| Level | Evidence it can provide |
|---|---|
| **D0 deterministic** | Unit and property tests, normalized contract and fixture tests, timeout/reconciliation state-machine tests, local file validation. |
| **D1 integration** | Real ephemeral database, queue, object store and server against deterministic adapter fixtures. Restart, replay and restore in an isolated environment. |
| **D2 qualification** | Real Apple/Android build and test environments, required physical hardware, payment sandboxes, exact GPU/driver/engine/model, and authorized live research/partner tests. Name the specific dependency. |
| **D3 launch** | Licensed and approved production integrations, policy and release controls, measured serving under the intended load, spending limits and on-call readiness. |

Use unique disposable tenants, deterministic clocks and seeds where meaningful, known balances, and provider idempotency IDs. Retain redacted test reports, traces, SQL invariant results, UI captures and media samples as relevant. Exclude payment secrets, raw provider credentials and private media. A failure that can debit the wrong account, cross a tenant boundary, publish unsafe output, or corrupt the release or ledger blocks the affected launch lane.

### Q1 — iOS acceptance

~~~text
Verify the iOS UX against its specification. Use XCUITest for authentication, all generation modes, interruptions, purchase/restore, VoiceOver, dynamic type, permissions and export. Run a simulator CI matrix with hosted fixtures and StoreKit configuration. Use a signed physical-device build for push, platform/media behavior and real sandbox purchase cases beyond simulator coverage. Verify that repeated taps recover the original job and receipt ownership stays bound to the verified account. Record unsupported feature paths and primary-journey screenshots.
~~~

### Q2 — Android acceptance

~~~text
Verify Android lifecycle and UX with JVM state tests and instrumented Compose tests. In the emulator matrix cover minimum/recent supported APIs, small/large screens, TalkBack, large fonts, back navigation and process death mid-purchase or mid-generation. Use a signed test track and licensed testers for Play Billing plus an appropriate device for push validation. Verify redelivered callbacks and foreground restoration reconcile with the server without duplicate grants. Report emulator, device and sandbox results separately.
~~~

### Q3 — Web and cross-client acceptance

~~~text
Verify web UX using Playwright across Chromium, Firefox and WebKit with responsive viewports, keyboard navigation and accessibility checks. Cover multitab quote/submit races, project sharing, SSE replay, subscriptions, downloads, playable codecs and research citations. Trace an entitled job from each initiating client into both other client experiences with the same account. All clients must converge on the canonical project revision, job state, resources and wallet balance. Validate mobile Safari separately from desktop WebKit.
~~~

### Q4 — Platform, identity and billing

~~~text
Exercise account linking, team membership, credit issuance, reservation, settlement, release, signed webhooks and outbox consistency using real database and queue instances. Use independent clients with overlapping requests and controlled interruptions around commit boundaries. Compare immutable journal postings to an independent integer-credit/fixed-decimal reference model rather than trusting API balances. Qualify Stripe, StoreKit and Play in independent sandboxes. Provide reproducible evidence for every paid transition.
~~~

### Q5 — Engine and media parity

~~~text
Run the same pinned request corpus against vLLM and SGLang, recording checkpoint digest, tokenizer, template, sampling, context, dtype, offered concurrency, GPU, driver and engine version. Validate both routes' stream event sequences, finish reason, usage, tools, schema output and error forms. Compare normalized semantics and quality within defined tolerances. Measure GPU-backed serving independently of fixture conformance. Test media pipeline pairs each engine actually supports, and qualify dedicated speech, song and audio-driven workers independently. Decode the full artifact, check muxing, sync and playback, and prove model or provider fallback respects the user authorization and accepted quote.
~~~

### Q6 — Deep research, MCP and privacy

~~~text
Verify bounded research using a frozen corpus, approved live read-only queries and evidence replay. Label claim support and material citation coverage independently, including duplication, contradiction and failed sources. Use controlled synthetic pages for untrusted external content handling and authorized tool boundaries. Test MCP with a fixture server first and a vendor-approved sandbox where authorized. Assert no unintended outbound call, retry charge or data disclosure when consent, identity, policy, capability or budget prevents dispatch. Avoid sending user data or secrets to test fixtures or unauthorized services.
~~~

### Q7 — Training, promotion and rollback

~~~text
Verify dataset and consent manifests, pinned releases, separate checkpoints, evaluation, artifact signatures, adapter compatibility, approval, canary progression and rollback. Use a tiny synthetic CI training run for mechanics and a licensed real model on the exact deployment configuration for quality/cost qualification. Verify already-admitted jobs retain their recorded executable model version; quarantine paths follow explicit policy and reconcile credits. Test controlled rights withdrawal, tag retirement and authorized rollback. Record candidate/incumbent artifacts and independent gate results.
~~~

### Q8 — Reliability, chaos and launch

~~~text
Use approved isolated staging to exercise burst traffic, mixed job sizes, GPU host drain, provider loss, service restarts, queue recovery, backup restore and spend caps. For 20,000 paid and 200,000 active free accounts replay 100% paid/35% free redemption at the report's workload mix, plus video/music-heavy and full-free variants. Qualify the staged 80-GPU purchase only with tested contracted overflow and a separate failover drill. Record latency and queue age, goodput, worker occupancy, total cost and recovery. Check that overload degrades admissions and customer messaging without dropping held credits. Report production permissions or resources that remain blocked.
~~~

### Scenario matrix

Parameterize appropriate scenarios by plan, tenant, client, backend, model/release version, time and delivery replay. Each stage reports the **minimum evidence** below plus any prerequisites from its release plan.

| Test ID | Owner / minimum evidence | Stimulus and expected result |
|---|---|---|
| CLIENT-01 | Q1/Q2/Q3 D1 + D2 | Interrupt platform sign-in, resume and sign out. Session recovery verifies identity, and protected output enforces authorization. |
| CLIENT-02 | Q1/Q2/Q3 D2 | With large text and assistive navigation, complete a text job, music job and research review. Announce validation errors, recover focus after dismiss and deliver progress without flooding. |
| CLIENT-03 | Q1/Q2/Q3 D1 + D2 | Background, kill or reload mid-upload or stream. Authorized multipart retry and web/event reconnection recover one server job. On a missing cursor, fall back to canonical status. |
| CLIENT-04 | Q1/Q2/Q3 D1 + D2 | Trigger an expired quote, insufficient balance, route outage, unsupported input, cancellation and expired artifact. Show distinct price/credit/job states and recovery actions. Preserve the editable draft under privacy policy. |
| CLIENT-05 | Q1/Q2/Q3 D2 | Generate and preview a song and video, seek, use captions or waveform controls, export, then revisit cross-client. File timings, media and authorization remain correct. |
| CLIENT-06 | Q1/Q2/Q3 D2 | Cancel and complete storefront sandbox purchases and restore on another device. Server verification updates entitlements once and rejects ownership mismatch. |
| AUTH-01 | Q4 D1 | Exercise two tenants with similarly named projects and invited roles. Scoped API, object and artifact access, invite permissions and revoked session effects agree. |
| AUTH-02 | Q4/Q6 D1 | Delete an eligible test account, then check project/media retrieval, retention tasks and training eligibility. Mandatory audit records are preserved in their proper boundary; content becomes ineligible for new use. |
| LEDGER-01 | Q4 D0 + D1 | Submit competing holds against insufficient shared funds. Only affordable reservations commit and preserve valid eligible lot allocations. Reconcile journals and balances. |
| LEDGER-02 | Q4 D1 | Retry a request key with identical and changed payloads. Interrupt after commit before response. Identical requests return one job, changed requests conflict, and the outbox dispatches one effective attempt. |
| LEDGER-03 | Q4 D1 + D2 | An allowance-only wallet cannot buy premium. With eligible packs compute the price floor; at $0.65 delivered cost, $0.01/credit, 30% selling fee and 25% net margin the floor is 124 credits. A supplier price rise pauses or requotes new work without changing accepted caps. |
| LEDGER-04 | Q4/Q6 D1 | Race completion with duplicate callbacks, timeout, cancellation and retry. One terminal decision, publication and settlement survive. Recover a lost acknowledgement by status/reconciliation. |
| LEDGER-05 | Q4 D1 + D2 | Replay signed purchase, refund, renewal and chargeback in multiple orders. Verify identity, upstream IDs, idempotent compensating postings and convergent entitlements. Purchased credits remain non-expiring where required. |
| LLM-01 | Q5 D0 + D2 | Replay stop, Unicode, tool/schema, context-boundary, token usage and stream cases on both engines. Contracts agree; report reproducible semantic differences with severity and switching implications. |
| LLM-02 | Q5 D2 | Lose an engine before/after the first token, interrupt SSE and exhaust a quota. Reconcile events and effective model/price, avoid spliced user-visible output, and require valid authorization for a route change. |
| MEDIA-01 | Q5 D1 + D2 | Generate instrumental and lyric-guided songs, including requested sections and supported locale. Verify full decode, duration, file limits, intelligibility and structure. |
| MEDIA-02 | Q5 D1 + D2 | Create draft/quality video and audio-driven output on eligible presets. Verify media decoder, source rights, file metadata, A/V timing, screen preview and export; reject unsupported preset combinations before dispatch. |
| RESEARCH-01 | Q6 D1 + D2 | Verify claim support, captured provenance, uncertainty and citation coverage against controlled contradictory sources; repeat on approved live sources for freshness. |
| RESEARCH-02 | Q6 D1 | Present controlled source content carrying unrelated instructions, source duplicates and exhaustion of search budget. Content remains evidence; partial findings state source and budget limits. |
| MCP-01 | Q6 D1 + D2 | Run an allowed versioned tool with scoped consent and quote. Unsupported model/region/schema, absent consent and budget exhaustion fail before any upstream call. |
| MCP-02 | Q6 D1 + D2 | Time out after provider acceptance, replay duplicate/out-of-order events and open a circuit. Poll or reconcile by stable provider ID without reissuing a potentially billable request. |
| SAFETY-01 | Q6/Q7 D1 + D2 | Replay approved privacy, consent and safety fixtures across workflows. Confirm intended hold or refusal policy, meaningful user state, suppressed sensitive logs and no unintended public output. |
| ML-01 | Q7 D1 + D2 | Train a pinned tiny candidate; reject missing rights, revoked consent, unsigned artifact and breaking adapter. Promote only after the registered evidence and compatibility gates pass. |
| ML-02 | Q7/Q8 D1 + D2 | Inject a controlled canary quality, latency or settlement regression. Restore a recorded prior release and reconcile pinned work according to release policy. |
| OPS-01 | Q8 D1 + D2 | Restart workers after a durable state transition, interrupt transport and dependency availability, expire an object URL, then restore. Verify effective retries, status, ledger and audit trail. |
| OPS-02 | Q8 D2 + D3 | Rehearse production-like peak, one node lost in each pool, contracted overflow and approved exposure limits. Exercise rack/site recovery separately. Verify spending caps, incident alerts and SLO evidence. |
| CONTRACT-01 | F0/Q3/Q5 D0 + D1 | Replay identical fixture payloads through Swift, Kotlin and TypeScript. Cross-check quote expiry and integer money, error types, asset states and monotonic cursors. An older consumer tolerates compatible schema additions. |
| ASSET-01 | Q3/Q4/Q5 D1 | Submit a wrong checksum, MIME disagreement, lost upload session and upload completion replay. Unsafe or invalid content remains quarantined, authorized resumption succeeds, and only validated metadata receives a download link. |
| PRICE-01 | Q4 D0 + D1 | Exercise each tier, SKU cap, plan renewal boundary, stale price version, held-lot release, wallet selection and per-channel premium fee. Reconstruct available and held credits from the journal and match effective server decisions across clients. |
| EDIT-01 | Q3/Q5 D1 + D2 | Reorder and trim shots over a known song master, edit captions, cancel a redundant export, and decode the saved MP4/WAV. Verify master timing, allowed formats, provenance, key accessibility labels and that one export receives one settlement. |
| STORE-01 | Q1/Q2/Q4 D2 | Revalidate approved purchase presentation in each native storefront, including region restrictions, pending/failed verification, disputed refunds, restore and deletion without entitlement. Paywall behavior follows current storefront configuration. |
| ECON-01 | Q4/Q8 D1 + D2 | Apply actual GPU success yield, time, utilization and vendor quotes to the 20,000-account load profile. Compare landed per-job cost and channel fees to allowed budgets, flag concentrations and price drift, and record pre-release unit-economics or capacity exceptions. |

### Quantitative release targets

The attached design's Chapters 5–6 specify the initial qualification gates below. Use the cited workload slices with disclosed timings, sample size and confidence intervals. Report admitted, successful, canceled, timed-out, blocked and partial jobs as separate denominators. Qualify longer or higher-quality paid SKUs in their own load profiles.

| Area | Target and measurement boundary |
|---|---|
| API and text | Control API 99.9% availability target; authenticated quote/submit P95 under 350 ms. Standard profile up to 4,000 input/512 output tokens: P95 time to first token ≤2.5 s and ≥99% admitted streams completed. ≥99.5% schema-valid structured output and no more than a two-point baseline regression on each promoted locale/task slice. |
| Research | ≥95% checked claim-citation support, ≥90% material fact citation coverage, all URLs checked against captured provenance and zero fabricated sources in the release set. Up to 20 retrieved pages: P95 under 7 min and ≥95% full verified reports. |
| Music and speech | ≥98% technically valid audio, ≥90% requested lyric section ordering, speech WER regression ≤2 percentage points per promoted locale. Standard local music up to 60 seconds: P95 under 100 s and ≥98% completed. Measure the two-minute song SKU separately. |
| Video | ≥98% decode/packaging success. On dialogue clips with measurable events, median absolute A/V offset ≤80 ms and P95 ≤160 ms. Local fast 720p up to 5 s: P95 under 5 min and ≥98% completion. Assess longer/higher-quality video separately. |
| Provider jobs and payments | Provider status reflected within P95 60 s after an authenticated callback receipt or detection by polling. ≥99.9% terminal jobs settled within five minutes in the specified profile. Zero critical privacy or policy failures and zero duplicate debits. |
| Promotion and capacity | Paired candidate/incumbent evaluation with blind ordering and two independent reviewers on a subset. Start with 200 media pairs per promoted modality and 300 critical safety cases per relevant class. Unit cost ≤10% above baseline absent approved exception. Verify fit using measured goodput and production-like failures. |

Pull-request CI must cover relevant D0/D1 suites, migration and contract compatibility, lint and available client builds. Attach native, GPU and provider qualification evidence before enabling those modes in a release. Staged deployment must identify the release owner, approved users, monitoring, spend limits and rollback version. Separate build completion from deployment approval and keep blocked models or platforms unavailable until the required evidence passes.

## Integration, operating evidence, and handoff

### Boundaries for parallel implementation within a packet

The lead may subdivide work after the packet's interfaces are frozen. Create unique child IDs by suffixing the packet (for example, I3a). Establish ownership before assigning a child. The parent owns composition, adapters between children, and any paths excluded from child ownership. Prefer sibling paths, with a draft fixture or fake adapter available at each boundary.

| Parent | Independent work to delegate when capacity allows | Join point |
| --- | --- | --- |
| P2 | Project history and permissions, signed asset lifecycle, timeline and export | Canonical project, asset, render and manifest types |
| P3 | Ledger and pricing, Stripe, iOS purchase adapter, Android purchase adapter, reconciliation | Verified channel event reducer and one admission transaction |
| P4 | Durable workflow, queue policy and fairness, SSE and recovery, validation and settlement coordinator | Job/event/result contract and terminal-state arbitration |
| I3 | Songs, speech/effects, GPU video generation, and media validation/mux | Backend model catalog and shared artifact encoding/acceptance |
| I4 | Planner/budget, retrieval and reranker, evidence and claim verification, report generation | Evidence schema and immutable budget |
| I5 | Gateway contract, video provider, audio provider, callback/reconciliation | Approved provider registry and normalized attempt units |
| I6 | Corpus/rights, training, evaluations, registry/deployment | Signed pinned manifests and evaluation results |
| C1/C2/C3 | Within each app, create/project and jobs/evidence can proceed against shared navigation and SDK as commerce/media are built separately | One navigation/session/state owner per app and a visual pass against UX-01–UX-10 |

### Parallel CI profiles and evidence

The integrator wires documented root commands or their existing equivalents. Keep exit codes truthful. Run relevant lanes concurrently across agents and CI runners, then post the combined evidence against the same integration SHA.

| Evidence profile | Runtime and authority | Minimum deliverable |
| --- | --- | --- |
| CPU-dev | Local CPU with deterministic offline fixtures and genuine local components as appropriate | Bootstrap, seeded data, compile/typecheck/lint, PostgreSQL migrations, API contracts, wallet races, jobs/recovery, frozen research, clients using mocks and integrated API |
| Native builds | Android SDK/emulator; macOS/Xcode simulator for iOS; signed devices when authorized | Lint/build/unit/instrumented results, screenshots, accessibility review and distinct sign-in/purchase/push/device evidence |
| GPU staging | Explicit profile, exact model and engine, authorized weights/cost, isolated non-production GPU | Reproducible smoke and benchmark per worker, pinned runtime/model/driver hardware metadata, staged ingress and comparison artifacts |
| Provider and storefront | Approved test identity, permissioned sandbox or bounded canary | Recorded server reconciliation, refunds/restore/cancel, consent and cost evidence, rate terms and pass/fail flags |
| Operations | Isolated rollout, production-shaped data and authorized scale tests | Model and service rollback, queue/backpressure, policy/observability, ledger and backup/restore proof, gap list |

For each command record commit SHA, environment, scope, parameters, fixture/checkpoint, exit status and log location. For performance, include date, GPU SKU/count, driver/container/model digests, input size distribution, warmup, concurrency, retries, samples and denominators, plus median and tail. Store logs, screenshots and short deterministic examples without identifiable user data or secrets. Publish summary Markdown and machine-readable results. Do not commit large checkpoints or raw sensitive logs. Make changes visible in unit, contract, integration and end-to-end suites. Add a focused regression for every material defect found by independent verification.

### Implementation acceptance and runbook index

- `docs/dev/README.md` names exact dev bootstrap, tests, seeded accounts and the local iOS, Android and web commands. Include repo versions and supported environment matrix.
- `docs/dev/implementation-status.md` captures each packet, independent verifier, durable branch/commit, changed modules, test command/result, readiness, blocker and next action.
- `docs/ux/shared.md` and `docs/ux/{ios,android,web}.md` become the app-specific working UX documents, including screen diagrams, error states, flows, availability and test IDs.
- `docs/dev/model-compatibility.md` records each deployable vLLM/SGLang/native/media route, exact checkpoint/build, hardware and precision, quality limits, engine/mode parity, licenses, price assumptions and fallback rules.
- `docs/dev/verification.md` lists reproducible gate commands with actual status. An unavailable macOS runner, iOS developer account, provider terms, model weights or GPU profile gets a clear blocked entry and next action. A passed offline suite can be dev-ready while a production route remains disabled.
- `docs/dev/runbooks/` documents deployment, queue throttling, model rollback/pin behavior, provider suspension, incident restart, backup/restore and billing, data or moderation escalation. Preserve a simple known-good local build.
- A completed implementation contains actual code and tested integration paths for all three clients, both engine adapters, the complete subscription/credit lifecycle, media and research, controlled MCP routes, and at least one training-to-release path. Verify behavior with the right environment before enabling real customer access. Include all evidence produced and the exact work still blocked in the final handoff.

### Supporting sources

- Product and capacity assumptions come from the attached `multimodal_ai_platform_design.pdf` (59 pages). It includes a 20,000-paid-account deployment case. Use its GPU counts and economics as planning scenarios for load testing.
- Use primary [vLLM](https://docs.vllm.ai/en/latest/), [SGLang](https://docs.sglang.io/), [Temporal](https://docs.temporal.io/activity-definition), and [MCP](https://modelcontextprotocol.io/specification/latest) documentation to verify the versions and functions actually used.
- Verify purchase and authentication specifics with [Apple's App Review Guidelines](https://developer.apple.com/app-store/review/guidelines/), [Google Play Billing](https://developer.android.com/google/play/billing), [Stripe webhook docs](https://docs.stripe.com/webhooks), and [OAuth for Native Apps](https://www.rfc-editor.org/rfc/rfc8252). Track eligible storefront behavior as versioned policy.
