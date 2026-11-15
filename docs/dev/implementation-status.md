# Implementation status

The current local application includes the user's revised composer: **Texts,
Images, Music, Videos and Research** in one task dropdown, automatic compatible
model selection, Simple/Standard/Advanced difficulty and an explicit model override.
There is one Create action and no Review button. Quotes and terms are handled
inline before admission. Difficulty never invents a different model or resolution.

The repository is local Git on `main`. The implementation has advanced beyond the
original foundation checkpoint. The current integrated source includes `3becc9b`
(safe publication, research and executable trained releases), `25e115c` (retention
and complete retrieval pins), `75b6577` (model research), `0c8264e` (native media),
`143650f` (expanded clients), `a6d2d80` (operations) and `0fcfc05` (vendor protocol
adapters). Later commits contain follow-up fixes and independent evidence.

| Packet | Implemented and exercised locally | Separate qualification or remaining work |
| --- | --- | --- |
| F0 / UX | Versioned contracts and generated Swift/Kotlin/TS, one-Create composer, task/model/difficulty routing | Accessibility and device observations are platform-specific |
| P1 | PKCE/OIDC adapters, cookie/bearer sessions, refresh/revocation, scoped teams/invites/roles, spend/retention policy, step-up, linking, support grants, export/deletion | Configured identity provider, live recovery/MFA and production policy |
| P2 | Checksummed resumable multipart with S3 recovery, quarantine, signed revocable links/manifests, lineage, reversible archive, timeline trim/fades/captions/master, MP4/WAV/MP3/HTML/Markdown/PDF exports, source-bound project copies and bounded content ZIP portability | Native editing/playback/device quality; original master bytes preserved in tested export |
| P3 | Atomic integer ledger, lot reservations, subscription cycles/grace/expiry, refunds/reversals, official Stripe/Apple/Google verification boundaries, checkout idempotency | Approved SKUs/accounts/credentials, actual storefront sandbox and financial reports |
| P4 | Temporal/outbox, fenced leases, weighted workspace lanes, budgets/cancellation, one settlement, durable no-repeat inference intents | Multi-host operational campaign and production-shaped load |
| P5 | Private controls, OTel/redacted metrics, alert rules, envelope-encrypted objects/logs, key lifecycle, held safety decisions, isolated codec broker, deletion/retention, restore/writer-failover/queue-drain exercises | Qualified moderation, managed KMS, encrypted database deployment, region/fleet/SLO/DR |
| I1 / I2 | Private pinned Qwen3.5-9B vLLM and exact Qwen3.8-27B SGLang; 32K BF16 mechanics; separate actual embedding/reranker/Whisper cells | 64K/FP8, representative latency/throughput, locale/quality and production serving |
| Images | Actual pinned FLUX.2-klein-4B; real 512/768/1024 PNGs and API/client delivery | Z-Image remains unavailable; reference editing, human quality, safety and load |
| I3 | Actual Qwen stock speech, ACE-Step songs, MOSS effects and Kandinsky short SD audiovisual generation; strict decode/limits/pins and payload deletion | Extended duration, Bengali/human listening, native 720p/1080p, conditioned LTX/Wan qualification |
| I4 | Live guarded Wikipedia capture, hybrid retrieval/reranking, bounded Qwen planning and exact-quote selection, independent verification, encrypted stage recovery and durable attempt budgets | General-web access, independent human support/coverage audit and full-report targets |
| I5 | Real vendor protocol implementations, strict MCP scope, durable ambiguity and immutable terminal/invoice evidence; mocked vendor transport tests | Credentials, terms, region/rates and explicitly bounded live qualification remain disabled |
| I6 | Actual pretrained SmolLM2 LoRA/SFT, exact resume, independent recomputed evaluation, signed source-bound executable releases, warm canary/pause/rollback/retirement and actual pinned API jobs | General response quality, Qwen tuning, media listening/serving approval and production registry/operator deployment |
| C1 / C2 / C3 | All clients implement Images, inline terms, uploads, projects/editor/export, account/team/purchase/reporting flows | iOS SDK needs Mac/Xcode; push/store/device/accessibility and browser matrix recorded separately |

Independent evidence is under `artifacts/verification/q10` through `q23`, the
client evidence directories, `infra/evidence/p5`, model-worker evidence, and
`ml/evidence`. Tests use real PostgreSQL, Temporal, S3-compatible storage and local
GPU models where stated. Provider/store HTTP boundaries use synthetic credentials
and injected responses; they do not establish actual supplier or financial results.
See `verification.md` and the machine-readable requirements audit for exact runs.

The local configured application exposes healthy staging models, with engineering
credit prices and `qualified:false`. Safety explicitly reports development mode.
It is not a production release. Four A100-SXM4-80GB devices (0,1,2,4) are used;
the display GPU3 is excluded. Existing private model cells remain loopback-only.
No paid generation, purchase, gated-model acceptance or public publication ran.

The design PDF contains 52 physical pages and a 6,000-paid/60,000-free planning
case. The brief's 59-page description and 20,000/200,000-account, 80-/152-GPU cases
remain distinct targets under ADR0002. Capacity replays are planning evidence,
not measured production capacity or unit economics.

Work continues through the remaining source and independent verification packets.
`execution-queue.md` records the active owners and next integration steps. External
qualification gates must not be used to disguise actionable missing implementation.
