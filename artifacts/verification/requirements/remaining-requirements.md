# Independent remaining-requirements audit

Audited source: `18683110f0d0c288c121949817afffc5a0bb00cf`. Baseline: `29e76f2`.

Implementation and qualification are separate. Existing evidence is historical and scoped; no row grants production readiness. Missing credentials or a Mac block only dependent qualification. Missing adapter/API/control code remains an implementation task.

| State | Count |
|---|---:|
| implemented | 62 |
| partial | 93 |
| missing | 37 |
| superseded | 1 |

The machine-readable authority is `remaining-requirements.json`. Images has priority0; shared trust/financial/asset/orchestration implementation has priority1. The brief's Review step is superseded by the user's later instruction.

| Requirement | State | Next local work / external qualification |
|---|---|---|
| XIMAGE.catalog | missing | Complete Images FIRST under Q10, with public PNG/shape/budget contracts and compatible model readiness. |
| XIMAGE.inference | missing | Implement and smoke the exact ungated image model/runtime before declaring it available outside fixtures.; Allocated local A100,exact public checkpoint/runtime/component rights |
| XIMAGE.publication | missing | Verify published PNG dimensions/checksum/decode,unsupported/cross-tenant references,job pin/idempotency and all three client previews. |
| I3.audio-video | missing | Implement real LTX-2.5 inference/conditioning adapter and mocked-boundary tests, separate from tone/test-pattern codec fixture.; Exact compatible weights/runtime/component rights; GPU output, locale/human quality and conditioning qualification |
| I3.av | missing | Implement real Kandinsky inference/conditioning adapter and mocked-boundary tests, separate from tone/test-pattern codec fixture.; Exact compatible weights/runtime/component rights; GPU output, locale/human quality and conditioning qualification |
| I3.performer | missing | Implement real Wan2.2-S2V inference/conditioning adapter and mocked-boundary tests, separate from tone/test-pattern codec fixture.; Exact compatible weights/runtime/component rights; GPU output, locale/human quality and conditioning qualification |
| I3.sfx | missing | Implement real MOSS-SoundEffect inference/conditioning adapter and mocked-boundary tests, separate from tone/test-pattern codec fixture.; Exact compatible weights/runtime/component rights; GPU output, locale/human quality and conditioning qualification |
| I3.songs | missing | Implement real ACE-Step1.5 inference/conditioning adapter and mocked-boundary tests, separate from tone/test-pattern codec fixture.; Exact compatible weights/runtime/component rights; GPU output, locale/human quality and conditioning qualification |
| I3.tts | missing | Implement real Qwen3-TTS/Indic Parler inference/conditioning adapter and mocked-boundary tests, separate from tone/test-pattern codec fixture.; Exact compatible weights/runtime/component rights; GPU output, locale/human quality and conditioning qualification |
| P1.delete | partial | Complete derivative/research/training-reference cleanup and retention/legal-hold exceptions, with audit.; Vendor/backup purge obligations and production retention policy |
| P1.export | partial | Expand metadata-only account export to all eligible retained user data with bounded download/export lifecycle. |
| P1.invites | missing | Implement server-authorized invitation/member/role APIs and negative role-escalation tests. |
| P1.linking | partial | Complete and independently test step-up freshness and recovery around identity linking.; Live federated issuer account-recovery cases |
| P1.spend-roles | partial | Implement per-member limits and auditable team policy changes. |
| P1.step-up | missing | Implement step-up challenge/session assurance contract and enforcement before sensitive writes.; Chosen MFA/WebAuthn provider qualification |
| P1.support | missing | Implement auditable time-bounded support grants and expiry/revocation enforcement. |
| P2.editor | missing | Implement typed editorial timeline/render jobs, ownership checks and deterministic composition. |
| P2.exports | partial | Add user-facing format conversion, report Markdown/HTML/PDF and export-job lineage; generated WAV/MP4/JSON alone is insufficient.; Qualified codecs and target-device playback |
| P2.master | missing | Add master/shot lineage and independent timing/audio-preservation regression. |
| P2.multipart | missing | Expose guarded multipart sessions/parts/complete/abort/renewal; low-level S3 methods alone do not satisfy the public workflow. |
| P2.projects | partial | Add copy/branch lineage and complete prompt/result history beyond name revisions. |
| P2.retention | partial | Implement derivative graph cleanup and retention exception policy without extending expired allowance or output lifetimes. |
| P2.scan | partial | Run scanning/decoding in a constrained no-egress sandbox with resource/metadata stripping policy.; Malware/content scanner qualification |
| P3.apple | missing | Implement App Store signed transaction/notification adapter, trust-chain validation and replay vectors.; Apple developer/store sandbox account and approved products |
| P3.chargeback | partial | Complete explicit dispute states, spent-value policy and admin adjustment approvals.; Finance/channel policy approval |
| P3.play | missing | Implement Play purchase verification/RTDN adapter with injected authenticated upstream fixtures.; Play console/service identity, tester account and approved SKUs |
| P3.reconcile | partial | Build reconciliation reports that join real channel/provider records to immutable journals and flag anomalies.; Provider/store invoice sandbox records |
| P3.stripe | missing | Implement pinned official Stripe server adapter and synthetic signed-event tests before live sandbox qualification.; Stripe sandbox identity/credentials and webhook configuration |
| P3.subscription-lifecycle | missing | Implement canonical subscription lifecycle/state reducer and dated renewal/proration fixtures. |
| P3.team-wallet | partial | Implement individual/team wallet entitlement snapshots and actor-specific ceilings. |
| P4.fairness | partial | Implement measured capacity admission and weighted service across tenants/queues beyond FIFO/active-job limits.; Representative mixed-load/failure test |
| P4.fencing | partial | Implement durable fencing tokens and failure-injection recovery across multiple workers/regions.; Isolated multi-node fault/restore environment |
| P4.live-dispatch | missing | Add explicit enabled live-profile worker-control bridge to pinned real engine cells; standalone GPU smoke does not wire API jobs.; Exact engine/model profile qualification |
| P5.alerts | missing | Implement tested alert rules and escalation signals with synthetic incidents.; On-call ownership and notification destinations |
| P5.encryption | missing | Implement encryption/key-management integration and backup/restore key-recovery procedures.; Approved KMS/key custody environment |
| P5.fleet | partial | Add executable arrival/service-time replay, worker drain and resource-backed capacity tests; planning arithmetic is not a load proof.; Approved isolated load/overflow fleet and measured route costs |
| P5.moderation | partial | Implement moderation decisions/review/appeal and output quarantine enforcement beyond basic format checks/report intake.; Safety taxonomy, reviewer protocol and critical-case evaluation |
| P5.secrets | partial | Implement staged identity/egress/secret-manager templates and rotation/rejection tests.; Deployment platform/workload identity configuration |
| P5.suspension | partial | Wire operator quarantine/circuit controls into public catalog/admission and audit. |
| P5.tracing | missing | Implement structured redacted telemetry, metric export and low-cardinality dashboards. |
| C1.accessibility | partial | Run complete platform accessibility/large-text/media flows, not only automated web scans.; Mac/Xcode simulator and signed iOS/device/store/push environment |
| C1.build | partial | Run the full iOS SDK build; portable Swift rules/parser are not an iOS build.; Mac/Xcode simulator and signed iOS/device/store/push environment |
| C1.commerce | partial | Wire complete platform commerce UI to qualified server adapters, preserving drafts and server truth.; Mac/Xcode simulator and signed iOS/device/store/push environment; Channel/SKU eligibility and sandbox accounts |
| C1.lifecycle | partial | Complete platform lifecycle journeys against the real staging API, including rejected/resumed uploads.; Mac/Xcode simulator and signed iOS/device/store/push environment |
| C1.media | partial | Complete media/Images preview+export and expiring-link recovery on each client.; Mac/Xcode simulator and signed iOS/device/store/push environment |
| C1.push | missing | Implement device registration/server notification adapter and injectable push tests; current token callback is an intentional placeholder.; Apple signing/APNs environment and physical device |
| C1.teams | partial | Wire team/privacy/finance management endpoints when server modules land. |
| C2.accessibility | partial | Run complete platform accessibility/large-text/media flows, not only automated web scans.; Working Android emulator/device and store/push test identities |
| C2.commerce | partial | Wire complete platform commerce UI to qualified server adapters, preserving drafts and server truth.; Working Android emulator/device and store/push test identities; Channel/SKU eligibility and sandbox accounts |
| C2.lifecycle | partial | Complete platform lifecycle journeys against the real staging API, including rejected/resumed uploads.; Working Android emulator/device and store/push test identities |
| C2.media | partial | Complete media/Images preview+export and expiring-link recovery on each client.; Working Android emulator/device and store/push test identities |
| C2.push | partial | Complete server token/notification lifecycle and opt-in/device validation.; Firebase configuration,permissioned device and push identity |
| C2.teams | partial | Wire team/privacy/finance management endpoints when server modules land. |
| C3.accessibility | partial | Run complete platform accessibility/large-text/media flows, not only automated web scans.; Firefox/WebKit/mobile Safari and assistive-technology acceptance environment |
| C3.commerce | partial | Wire complete platform commerce UI to qualified server adapters, preserving drafts and server truth.; Firefox/WebKit/mobile Safari and assistive-technology acceptance environment; Channel/SKU eligibility and sandbox accounts |
| C3.lifecycle | partial | Complete platform lifecycle journeys against the real staging API, including rejected/resumed uploads.; Firefox/WebKit/mobile Safari and assistive-technology acceptance environment |
| C3.media | partial | Complete media/Images preview+export and expiring-link recovery on each client.; Firefox/WebKit/mobile Safari and assistive-technology acceptance environment |
| C3.teams | partial | Wire team/privacy/finance management endpoints when server modules land. |
| F0.migrations | partial | Add downgrade/upgrade compatibility and migration-from-prior-version fixtures; retained data is not a migration proof. |
| F0.roundtrip | partial | Execute complete shared snapshot/error/event vectors in every platform language, beyond selected client rules. |
| I1.benchmark | partial | Remove eager/CUDA-graph/build/output-length confounders and replay representative equal-quality requests.; Target GPU/time budget and workload |
| I1.cache | partial | Implement and test verified dedicated-cache configuration and invalidation; disabled cache smoke is not a reuse proof.; Pinned real-engine isolation tests |
| I1.profiles | partial | Expand harness to representative lengths/concurrency/failures and statistically meaningful denominators.; Exact workload GPU reservation and independent quality audit |
| I1.retrieval-models | missing | Implement exact supported embedding/reranker/ASR adapters and index version contracts.; Pinned weights and capability-specific inference tests |
| I1.structured | partial | Add exact parser-qualified tool/JSON profile; current plain-text adapter correctly rejects unqualified options.; Parser/schema quality corpus on actual runtime |
| I2.benchmark | partial | Remove eager/CUDA-graph/build/output-length confounders and replay representative equal-quality requests.; Target GPU/time budget and workload |
| I2.cache | partial | Implement and test verified dedicated-cache configuration and invalidation; disabled cache smoke is not a reuse proof.; Pinned real-engine isolation tests |
| I2.profiles | partial | Expand harness to representative lengths/concurrency/failures and statistically meaningful denominators.; Exact workload GPU reservation and independent quality audit |
| I2.research27b | missing | Create exact27B runtime/manifests and profile harness; matched9B smoke is a different checkpoint.; Verified upstream checkpoint/license/runtime support and allocated GPU profile |
| I2.structured | partial | Add exact parser-qualified tool/JSON profile; current plain-text adapter correctly rejects unqualified options.; Parser/schema quality corpus on actual runtime |
| I3.locales | missing | Build per-locale licensed evaluation corpus and audit protocol before exposing locales.; Native-speaker reviewers and qualified actual model routes |
| I3.sandbox | partial | Apply actual process/container resource and filesystem isolation with exhaustion/cancel tests. |
| I4.audit | missing | Build release-set annotation/audit and measured full/partial/cost reporting.; Independent human reviewers and live permitted source corpus |
| I4.documents | partial | Add server report document export/render jobs; client JSON download is incomplete. |
| I4.fetch | missing | Implement guarded fetch proxy, resolved-address checks, redirect checks, extraction limits and sanitization.; Approved public-source access policy |
| I4.ranking | missing | Implement index/retrieval/reranker calls and explicit embedding alias/version migration.; Pinned embedding/reranker runtime |
| I4.search | missing | Implement approved search API adapter with injectable HTTP fixtures and exact attempt metering.; Search credential/quota/terms and bounded live execution profile |
| I4.synthesis | missing | Implement model-backed bounded synthesis and verifier stages without source-granted tool authority.; Qualified synthesis runtime and human entailment audit |
| I5.asset-ingress | partial | Implement actual vendor result-fetch/asset validation and staging expiry/deletion adapters.; Vendor URL/metering contract |
| I5.audio-vendor | missing | Implement documented music/audio vendor adapter with injected upstream tests.; Vendor rights/credentials/region and permitted execution budget |
| I5.invoices | partial | Join canonical attempts to actual provider invoice records and persist reconciliation anomalies.; Sandbox or permitted provider invoice records |
| I5.transport-lifecycle | partial | Resolve or upgrade/test the observed MCP SDK ClosedResourceError shutdown path. |
| I5.video-vendor | missing | Implement documented vendor HTTP adapter with fake-server contract tests and callback verification.; Vendor account/credentials, reseller/DPA/region terms, bounded approved canary |
| I6.api-release | missing | Wire signed registry releases/canary cohorts/quarantine/rollback to actual API admissions and serving cells.; Qualified release/cell and independent shadow/canary evidence |
| I6.media-training | missing | Implement documented compatible trainers or record exact unsupported combinations with functional alternatives disabled.; Component/dataset training rights and allocated compatible hardware |
| I6.pretrained | missing | Implement pretrained trainer adapter and safe checkpoint/export paths; tiny custom bigram optimization qualifies mechanics only.; Licensed pinned pretrained model, trainer and bounded compute profile |
| I6.private-adapters | partial | Implement production adapter artifact import/scanning/resource/namespace enforcement beyond public tiny fixtures.; Reviewed serialization/runtime/component supply chain |
| I6.withdrawal | partial | Implement durable source→dataset→checkpoint lineage and enforce withdrawal in public serving.; Approved rights/retention policy |
| UX.01 | partial | Complete configured live sign-in/recovery UI and platform lifecycle evidence. |
| UX.03 | partial | Complete resumable upload/rejected-file recovery and parameter-preservation explanations. |
| UX.07 | partial | Complete image/media preview renewal,export lineage and resource handoff evidence across clients. |
| UX.08 | partial | Complete all platform citation drawers and document export/accessibility cases. |
| UX.09 | partial | Complete actual plan/store management UI bound to canonical server lifecycle. |
| UX.10 | partial | Expose and verify team access/spend/review/appeal controls when backend modules land. |
| EXECUTION.integration | partial | Integrate all unimplemented packet work,then run complete shared/API/client/engine/recovery lanes on one source SHA. |
| EXECUTION.runbooks | partial | Add and exercise real control-plane/service runbooks alongside the currently documented fixture workflows. |
| GATE.api-text | partial | Implement/execute the exact release campaign and retain all admitted/success/partial/cancel/fail denominators; small smoke is insufficient.; Representative admitted load,quality/parser corpus and statistically meaningful samples |
| GATE.audio | partial | Implement/execute the exact release campaign and retain all admitted/success/partial/cancel/fail denominators; small smoke is insufficient.; Qualified actual song/speech models,licensed locale corpus and native-speaker review |
| GATE.payments | partial | Implement/execute the exact release campaign and retain all admitted/success/partial/cancel/fail denominators; small smoke is insufficient.; Real provider/store sandboxes and sustained at-least-once/recovery campaign |
| GATE.promotion | partial | Implement/execute the exact release campaign and retain all admitted/success/partial/cancel/fail denominators; small smoke is insufficient.; Approved release/evaluation corpus,reviewers and isolated deployment/load environment |
| GATE.research | partial | Implement/execute the exact release campaign and retain all admitted/success/partial/cancel/fail denominators; small smoke is insufficient.; Independent human audits and permitted live corpus/search/model budgets |
| GATE.video | partial | Implement/execute the exact release campaign and retain all admitted/success/partial/cancel/fail denominators; small smoke is insufficient.; Qualified actual audiovisual models and annotated timing/quality/load corpus |
| SCENARIO.ASSET-01 | partial | Complete and independently verify dependencies: P2.multipart, P2.scan; Run required scenario evidence levels: Q3/Q4/Q5 D1 |
| SCENARIO.AUTH-01 | partial | Complete and independently verify dependencies: P1.invites, P1.spend-roles; Run required scenario evidence levels: Q4 D1 |
| SCENARIO.AUTH-02 | partial | Complete and independently verify dependencies: P1.delete, I6.withdrawal; Run required scenario evidence levels: Q4/Q6 D1 |
| SCENARIO.CLIENT-01 | partial | Complete and independently verify dependencies: C1.lifecycle, C2.lifecycle, C3.lifecycle; Run required scenario evidence levels: Q1/Q2/Q3 D1 + D2 |
| SCENARIO.CLIENT-02 | partial | Complete and independently verify dependencies: C1.accessibility, C2.accessibility, C3.accessibility, I3.songs, I4.synthesis; Run required scenario evidence levels: Q1/Q2/Q3 D2 |
| SCENARIO.CLIENT-03 | partial | Complete and independently verify dependencies: P2.multipart, C1.lifecycle, C2.lifecycle; Run required scenario evidence levels: Q1/Q2/Q3 D1 + D2 |
| SCENARIO.CLIENT-05 | partial | Complete and independently verify dependencies: I3.songs, I3.av, P2.exports, C1.media, C2.media, C3.media; Run required scenario evidence levels: Q1/Q2/Q3 D2 |
| SCENARIO.CLIENT-06 | partial | Complete and independently verify dependencies: P3.apple, P3.play, C1.commerce, C2.commerce; Run required scenario evidence levels: Q1/Q2/Q3 D2 |
| SCENARIO.CONTRACT-01 | partial | Complete and independently verify dependencies: F0.roundtrip, F0.migrations; Run required scenario evidence levels: F0/Q3/Q5 D0 + D1 |
| SCENARIO.ECON-01 | partial | Complete and independently verify dependencies: P5.fleet, I1.profiles, I2.profiles, P3.reconcile; Run required scenario evidence levels: Q4/Q8 D1 + D2 |
| SCENARIO.EDIT-01 | partial | Complete and independently verify dependencies: P2.editor, P2.master, P2.exports; Run required scenario evidence levels: Q3/Q5 D1 + D2 |
| SCENARIO.LEDGER-03 | partial | Complete and independently verify dependencies: P3.reconcile; Run required scenario evidence levels: Q4 D1 + D2 |
| SCENARIO.LEDGER-05 | partial | Complete and independently verify dependencies: P3.subscription-lifecycle, P3.stripe, P3.apple, P3.play, P3.chargeback; Run required scenario evidence levels: Q4 D1 + D2 |
| SCENARIO.LLM-01 | partial | Complete and independently verify dependencies: I1.structured, I2.structured, I1.profiles, I2.profiles; Run required scenario evidence levels: Q5 D0 + D2 |
| SCENARIO.LLM-02 | partial | Complete and independently verify dependencies: P4.live-dispatch, P4.fencing, I1.profiles, I2.profiles; Run required scenario evidence levels: Q5 D2 |
| SCENARIO.MCP-01 | partial | Complete and independently verify dependencies: I5.video-vendor, I5.audio-vendor, I5.asset-ingress; Run required scenario evidence levels: Q6 D1 + D2 |
| SCENARIO.MCP-02 | partial | Complete and independently verify dependencies: I5.video-vendor, I5.invoices; Run required scenario evidence levels: Q6 D1 + D2 |
| SCENARIO.MEDIA-01 | partial | Complete and independently verify dependencies: I3.songs, I3.tts, I3.locales; Run required scenario evidence levels: Q5 D1 + D2 |
| SCENARIO.MEDIA-02 | partial | Complete and independently verify dependencies: I3.av, I3.audio-video, I3.performer; Run required scenario evidence levels: Q5 D1 + D2 |
| SCENARIO.ML-01 | partial | Complete and independently verify dependencies: I6.pretrained; Run required scenario evidence levels: Q7 D1 + D2 |
| SCENARIO.ML-02 | partial | Complete and independently verify dependencies: I6.api-release, P4.fencing; Run required scenario evidence levels: Q7/Q8 D1 + D2 |
| SCENARIO.OPS-01 | partial | Complete and independently verify dependencies: P4.fencing; Run required scenario evidence levels: Q8 D1 + D2 |
| SCENARIO.OPS-02 | partial | Complete and independently verify dependencies: P5.fleet, P4.fencing; Run required scenario evidence levels: Q8 D2 + D3 |
| SCENARIO.PRICE-01 | partial | Complete and independently verify dependencies: P3.subscription-lifecycle, P3.team-wallet; Run required scenario evidence levels: Q4 D0 + D1 |
| SCENARIO.RESEARCH-01 | partial | Complete and independently verify dependencies: I4.search, I4.synthesis, I4.audit; Run required scenario evidence levels: Q6 D1 + D2 |
| SCENARIO.RESEARCH-02 | partial | Complete and independently verify dependencies: I4.fetch, I4.synthesis; Run required scenario evidence levels: Q6 D1 |
| SCENARIO.SAFETY-01 | partial | Complete and independently verify dependencies: P5.moderation, I6.withdrawal, P1.delete; Run required scenario evidence levels: Q6/Q7 D1 + D2 |
| SCENARIO.STORE-01 | partial | Complete and independently verify dependencies: P3.apple, P3.play, C1.commerce, C2.commerce; Run required scenario evidence levels: Q1/Q2/Q4 D2 |
