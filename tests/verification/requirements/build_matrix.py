"""Independent implementation/qualification audit of the complete Tulshe brief.

This records observed source/evidence, not desired behavior as a passing result.
Update individual rows after independently testing newly integrated packets.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "artifacts/verification/requirements"
rows = []


def row(packet, key, text, state, paths, evidence=(), *, gap="", external=(), owner="root", priority=2):
    """state: implemented, partial, missing, superseded; evidence names exact scope."""
    blockers = []
    if gap:
        blockers.append({"kind": "implementation", "detail": gap})
    blockers += [{"kind": "qualification", "detail": item} for item in external]
    rows.append({"id": f"{packet}.{key}", "packet": packet, "requirement": text,
        "source": "docs/tulshe-dev.md", "implementation": state,
        "implementation_paths": paths.split(",") if isinstance(paths, str) else paths,
        "existing_evidence": list(evidence), "blockers": blockers,
        "next_action": gap if gap else ("Run the named external qualification on the pinned implementation." if external else "Retain regression coverage on the integrated source."),
        "owner": owner, "priority": priority,
        "launch_qualified": False})


Q0 = ["artifacts/verification/q0/run.json"]
Q9 = ["artifacts/verification/q9/run.json", "artifacts/verification/q9/browser.json"]
GPU = ["infra/gpu/evidence/vllm-qwen35-9b/result.json", "infra/gpu/evidence/sglang-qwen35-9b/result.json", "artifacts/verification/q5/"]

# F0: shared contracts and reproducibility.
for key, text, paths, state, gap in [
 ("api", "Versioned OpenAPI, stable IDs/errors/money and generated platform models", "contracts/openapi.json,sdk,tools/contracts.py", "implemented", ""),
 ("fixtures", "Versioned tenant/tier/provider/replay/billing fixture corpus", "contracts/fixtures", "implemented", ""),
 ("roundtrip", "Identical snapshots round-trip in TypeScript, Kotlin and Swift", "sdk,apps/android/app/src/test,apps/ios/Checks,apps/web/tests", "partial", "Execute complete shared snapshot/error/event vectors in every platform language, beyond selected client rules."),
 ("internal", "Worker/provider/release envelopes bind scope, budget and immutable versions", "contracts/internal", "implemented", ""),
 ("profiles", "Distinct CPU, GPU, provider, store and launch evidence profiles", "docs/dev/verification.md,infra/gpu", "implemented", ""),
 ("migrations", "Versioned PostgreSQL migrations and compatibility checks", "services/api/migrations", "partial", "Add downgrade/upgrade compatibility and migration-from-prior-version fixtures; retained data is not a migration proof."),
 ("governance", "ADRs record architecture, ledger, model and source divergences", "docs/dev/decisions", "implemented", ""),
]: row("F0", key, text, state, paths, Q0 + Q9, gap=gap)

# P1: current identity code is concrete; team/support/step-up are independent work.
for key, text, state, paths, gap, external in [
 ("oidc", "Native OIDC code+PKCE; web BFF state/nonce/CSRF and issuer/audience/expiry verification", "implemented", "services/api/oidc.py,services/api/main.py", "", ["Configured OIDC issuer/client/redirects and live identity sandbox"]),
 ("sessions", "Stable users, revocable sessions, refresh rotation and replay denial", "implemented", "services/api/identity.py,services/api/main.py", "", []),
 ("tenancy", "Tenant/role filtering and workspace switching for every object", "implemented", "services/api/identity.py,services/api/jobs.py,services/api/assets.py", "", []),
 ("linking", "Reauthenticated linking, existing-account conflict and no email auto-merge", "partial", "services/api/oidc.py", "Complete and independently test step-up freshness and recovery around identity linking.", ["Live federated issuer account-recovery cases"]),
 ("workspace-create", "One identity-wide first-use allowance and workspace creation", "implemented", "services/api/main.py,services/api/migrations/007_identity_allowance.sql", "", []),
 ("invites", "Workspace invitations, acceptance/revocation and role administration", "missing", "services/api", "Implement server-authorized invitation/member/role APIs and negative role-escalation tests.", []),
 ("spend-roles", "Admin/billing-manager permissions and per-member spend ceilings", "partial", "services/api/identity.py,services/api/jobs.py", "Implement per-member limits and auditable team policy changes.", []),
 ("support", "Temporary support access with expiry, scope and audit", "missing", "services/api", "Implement auditable time-bounded support grants and expiry/revocation enforcement.", []),
 ("step-up", "MFA/step-up for privileged and sensitive operations", "missing", "services/api", "Implement step-up challenge/session assurance contract and enforcement before sensitive writes.", ["Chosen MFA/WebAuthn provider qualification"]),
 ("export", "User data export including account/project/job/asset history", "partial", "services/api/main.py", "Expand metadata-only account export to all eligible retained user data with bounded download/export lifecycle.", []),
 ("delete", "Account deletion revokes access and cleans retained derivatives", "partial", "services/api/main.py,services/api/cleanup.py", "Complete derivative/research/training-reference cleanup and retention/legal-hold exceptions, with audit.", ["Vendor/backup purge obligations and production retention policy"]),
]: row("P1", key, text, state, paths, Q0, gap=gap, external=external, priority=1)

for key, text, state, paths, gap, external in [
 ("projects", "Project create/rename/archive/delete/history and version lineage", "partial", "services/api/main.py", "Add copy/branch lineage and complete prompt/result history beyond name revisions.", []),
 ("single-upload", "Checksum/type/size-bound signed uploads and quarantine", "implemented", "services/api/assets.py,services/api/object_store.py", "", []),
 ("multipart", "Public resumable multipart sessions, parts, retry/resume and completion integrity", "missing", "services/api/object_store.py", "Expose guarded multipart sessions/parts/complete/abort/renewal; low-level S3 methods alone do not satisfy the public workflow.", []),
 ("scan", "Bounded format validation and isolated untrusted decode", "partial", "services/api/assets.py", "Run scanning/decoding in a constrained no-egress sandbox with resource/metadata stripping policy.", ["Malware/content scanner qualification"]),
 ("delivery", "Validated immutable manifests, short-lived delivery and renewal/revocation", "implemented", "services/api/assets.py,services/api/main.py", "", []),
 ("cleanup", "Retryable bounded expiry/deletion cleanup", "implemented", "services/api/cleanup.py", "", []),
 ("editor", "Shot order, trim, transitions, captions and master-audio composition", "missing", "services/asset-processing", "Implement typed editorial timeline/render jobs, ownership checks and deterministic composition.", []),
 ("exports", "MP4/WAV/MP3 and report document exports with provenance", "partial", "services/workers/media/codec.py,apps/web/src/App.tsx", "Add user-facing format conversion, report Markdown/HTML/PDF and export-job lineage; generated WAV/MP4/JSON alone is insufficient.", ["Qualified codecs and target-device playback"]),
 ("master", "Music master is immutable; shot offsets and final export preserve timing", "missing", "services/asset-processing", "Add master/shot lineage and independent timing/audio-preservation regression.", []),
 ("retention", "Expiry visibility, regeneration of authorized links and derivative/legal-hold handling", "partial", "services/api/assets.py,services/api/cleanup.py", "Implement derivative graph cleanup and retention exception policy without extending expired allowance or output lifetimes.", []),
]: row("P2", key, text, state, paths, Q0, gap=gap, external=external, priority=1)

for key, text, state, paths, gap, external in [
 ("integer-price", "Versioned integer-credit/minor-unit prices and conservative premium floors", "implemented", "services/api/billing.py,services/api/config.py,contracts/fixtures/price-book.json", "", ["Current channel/region supplier prices and approved fee schedules"]),
 ("quote", "Immutable route/max debit/expiry/price quotes have no wallet effect", "implemented", "services/api/jobs.py", "", []),
 ("admission", "Single PostgreSQL transaction reserves lots and persists job/idempotency/outbox", "implemented", "services/api/jobs.py,services/api/billing.py", "", []),
 ("journal", "Append-only balanced journal and independent lot/balance reconstruction", "implemented", "services/api/billing.py,services/api/migrations", "", []),
 ("lot-policy", "Allowance-first and paid-only premium; exact partial release to original lots", "implemented", "services/api/billing.py", "", []),
 ("fiat", "Fiat sales/refunds distinct from usage-credit journal", "implemented", "services/api/purchases.py", "", []),
 ("fixture-purchases", "Signed pending/verify/refund/revoke/replay and convergent upgraded plan fixtures", "implemented", "services/api/purchases.py", "", []),
 ("subscription-lifecycle", "Renewal, grace, billing retry, expiry, cancel-at-period-end and downgrade policy", "missing", "services/api/purchases.py", "Implement canonical subscription lifecycle/state reducer and dated renewal/proration fixtures.", []),
 ("stripe", "Stripe Checkout/Portal and verified signed server events", "missing", "services/api", "Implement pinned official Stripe server adapter and synthetic signed-event tests before live sandbox qualification.", ["Stripe sandbox identity/credentials and webhook configuration"]),
 ("apple", "StoreKit server transaction/notification verification and restore ownership", "missing", "services/api", "Implement App Store signed transaction/notification adapter, trust-chain validation and replay vectors.", ["Apple developer/store sandbox account and approved products"]),
 ("play", "Play purchase-token/RTDN canonical verification and acknowledgement", "missing", "services/api", "Implement Play purchase verification/RTDN adapter with injected authenticated upstream fixtures.", ["Play console/service identity, tester account and approved SKUs"]),
 ("chargeback", "Chargeback/dispute freezes and auditable append-only recovery", "partial", "services/api/purchases.py", "Complete explicit dispute states, spent-value policy and admin adjustment approvals.", ["Finance/channel policy approval"]),
 ("team-wallet", "Account/team wallet selection, allowances and per-member spend controls", "partial", "services/api/billing.py,services/api/jobs.py", "Implement individual/team wallet entitlement snapshots and actor-specific ceilings.", []),
 ("reconcile", "Independent provider/fiat/credit reconciliation by amount/sign/currency/attempt/version", "partial", "services/provider_gateway/gateway.py", "Build reconciliation reports that join real channel/provider records to immutable journals and flag anomalies.", ["Provider/store invoice sandbox records"]),
]: row("P3", key, text, state, paths, Q0, gap=gap, external=external, priority=1)

for key, text, state, paths, gap, external in [
 ("outbox", "Durable idempotent jobs/outbox and retry-safe execution leases", "implemented", "services/api/jobs.py,services/api/worker.py", "", []),
 ("temporal", "Actual Temporal workflow/activity/heartbeat and duplicate dispatch recovery", "implemented", "services/worker_control/temporal_worker.py", "", []),
 ("events", "Monotonic SSE, reconnect, cursor gap snapshots, heartbeat and polling", "implemented", "services/api/main.py", "", []),
 ("terminal", "One cancellation/completion winner, publication and bounded settlement", "implemented", "services/api/jobs.py,services/api/worker.py", "", []),
 ("routing", "Task/difficulty Auto, exact manual override and immutable quoted route", "implemented", "services/api/routing.py", "", []),
 ("fairness", "Weighted fair queues, per-mode depth, tier/tenant fairness and global resource budgets", "partial", "services/api/jobs.py,services/api/worker.py", "Implement measured capacity admission and weighted service across tenants/queues beyond FIFO/active-job limits.", ["Representative mixed-load/failure test"]),
 ("live-dispatch", "Public admitted text/research jobs dispatch to qualified vLLM/SGLang", "missing", "services/api/worker.py", "Add explicit enabled live-profile worker-control bridge to pinned real engine cells; standalone GPU smoke does not wire API jobs.", ["Exact engine/model profile qualification"]),
 ("provider-unknown", "Unknown provider state reconciles original attempt without billable duplicate", "implemented", "services/api/provider_bridge.py,services/provider_gateway/gateway.py", "", ["Real vendor-specific ambiguity/cancel semantics"]),
 ("fencing", "Single-writer/lease fencing, orphan cleanup and production retry policy", "partial", "services/api/worker.py,services/worker_control", "Implement durable fencing tokens and failure-injection recovery across multiple workers/regions.", ["Isolated multi-node fault/restore environment"]),
]: row("P4", key, text, state, paths, Q0 + Q9, gap=gap, external=external, priority=1)

for key, text, state, paths, gap, external in [
 ("cpu-env", "Reproducible pinned CPU Compose, database/queue/S3 and non-root images", "implemented", "infra/compose.yaml,infra/Dockerfile", "", []),
 ("gpu-env", "Independent pinned GPU profiles and hardware/model provenance", "implemented", "infra/gpu", "", ["Per-route GPU staging acceptance, not only tiny smoke"]),
 ("tracing", "Tenant-safe OTel traces and SLO/queue/TTFT/cost/GPU/billing metrics", "missing", "observability", "Implement structured redacted telemetry, metric export and low-cardinality dashboards.", []),
 ("alerts", "Burn-rate, safety, billing drift, vendor reconcile and deletion alerts", "missing", "observability", "Implement tested alert rules and escalation signals with synthetic incidents.", ["On-call ownership and notification destinations"]),
 ("moderation", "Trusted upload/output moderation, report review/appeal and consent evidence", "partial", "services/api/main.py,services/api/assets.py", "Implement moderation decisions/review/appeal and output quarantine enforcement beyond basic format checks/report intake.", ["Safety taxonomy, reviewer protocol and critical-case evaluation"]),
 ("secrets", "Workload-scoped secrets, private networking/egress and credential rotation", "partial", "infra", "Implement staged identity/egress/secret-manager templates and rotation/rejection tests.", ["Deployment platform/workload identity configuration"]),
 ("encryption", "Object/log/database encryption and key lifecycle", "missing", "infra", "Implement encryption/key-management integration and backup/restore key-recovery procedures.", ["Approved KMS/key custody environment"]),
 ("restore", "Real snapshot/restore and ledger consistency drill", "implemented", "infra/backup_restore.py", "", ["Production RPO/RTO and regional recovery exercise"]),
 ("suspension", "Model quarantine/vendor circuit break without unrelated-lane disruption", "partial", "services/provider_gateway/gateway.py,ml/pipeline.py", "Wire operator quarantine/circuit controls into public catalog/admission and audit.", []),
 ("fleet", "Pilot and20k/200k concentration/full-free/host-drain load scenarios", "partial", "infra/capacity.py", "Add executable arrival/service-time replay, worker drain and resource-backed capacity tests; planning arithmetic is not a load proof.", ["Approved isolated load/overflow fleet and measured route costs"]),
]: row("P5", key, text, state, paths, Q0, gap=gap, external=external, priority=1)

# Serving: exact boundary tests and actual smoke exist; qualification expansion remains explicit.
for packet, engine in [("I1", "vllm"), ("I2", "sglang")]:
    for key, text, state, gap, external in [
      ("adapter", f"Pinned {engine} normalization, exact tokenizer/template limits, stream/usage/cancel/drain", "implemented", "", []),
      ("runtime", f"Real privately authenticated {engine} runtime and pinned checkpoint/image startup", "implemented", "", ["Sustained deployment cell health/drain and deletion behavior"]),
      ("smoke9b", "Actual matched Qwen3.5-9B BF16 one-A100 small-corpus inference", "implemented", "", []),
      ("profiles", "Standard4k/512 and sellable8k/2k workload with target TTFT/completion/quality", "partial", "Expand harness to representative lengths/concurrency/failures and statistically meaningful denominators.", ["Exact workload GPU reservation and independent quality audit"]),
      ("cache", "Private cache isolation, retention/deletion and release invalidation", "partial", "Implement and test verified dedicated-cache configuration and invalidation; disabled cache smoke is not a reuse proof.", ["Pinned real-engine isolation tests"]),
      ("structured", "Qualified tool/reasoning/JSON parsers and unsupported-format denial", "partial", "Add exact parser-qualified tool/JSON profile; current plain-text adapter correctly rejects unqualified options.", ["Parser/schema quality corpus on actual runtime"]),
      ("benchmark", "Fair paired engine benchmark at matching quality/precision/load and memory budgets", "partial", "Remove eager/CUDA-graph/build/output-length confounders and replay representative equal-quality requests.", ["Target GPU/time budget and workload"]),
    ]: row(packet, key, text, state, f"services/workers/{engine},services/workers/text_adapter.py,infra/gpu", GPU, gap=gap, external=external, owner="contracts")
row("I1", "retrieval-models", "Embedding/reranker/ASR separate supported runtime paths", "missing", "services/workers/vllm", gap="Implement exact supported embedding/reranker/ASR adapters and index version contracts.", external=["Pinned weights and capability-specific inference tests"], owner="contracts")
row("I2", "research27b", "Qwen3.8-27B FP8/BF16 and32K/64K qualified separately", "missing", "infra/gpu,services/workers/sglang", gap="Create exact27B runtime/manifests and profile harness; matched9B smoke is a different checkpoint.", external=["Verified upstream checkpoint/license/runtime support and allocated GPU profile"], owner="contracts")

row("I3", "codec", "Genuine WAV/MP4 validation, timestamps, checksums and safe publication", "implemented", "services/workers/media/codec.py", Q0)
for key, model, condition in [
 ("songs", "ACE-Step1.5", "lyrics/instrumental song generation"),
 ("tts", "Qwen3-TTS/Indic Parler", "approved stock voice speech"),
 ("sfx", "MOSS-SoundEffect", "native sound-effect generation"),
 ("av", "Kandinsky", "text/image-to-video with synchronized native audio"),
 ("audio-video", "LTX-2.5", "native audio-driven video preserving supplied track"),
 ("performer", "Wan2.2-S2V", "performer/singing clips with permission-cleared reference"),
]: row("I3", key, f"Operational {model} adapter for {condition}", "missing", "services/workers/media", gap=f"Implement real {model} inference/conditioning adapter and mocked-boundary tests, separate from tone/test-pattern codec fixture.", external=["Exact compatible weights/runtime/component rights", "GPU output, locale/human quality and conditioning qualification"], owner="contracts", priority=1)
row("I3", "locales", "Bengali/native-speaker lyrics, pronunciation and lip-sync evaluation", "missing", "services/workers/media", gap="Build per-locale licensed evaluation corpus and audit protocol before exposing locales.", external=["Native-speaker reviewers and qualified actual model routes"])
row("I3", "sandbox", "Disposable no-egress inference/decode stages, cancellation, disk/inode ceilings", "partial", "services/workers/media/codec.py", Q0, gap="Apply actual process/container resource and filesystem isolation with exhaustion/cancel tests.")

for key, text, state, gap, external in [
 ("frozen", "Bounded frozen corpus, direct claim support, canonical provenance and conflicts", "implemented", "", []),
 ("budget", "Atomic search/page/token budgets, failed attempts and cancellation", "implemented", "", []),
 ("search", "Approved live read-only search adapter and rate/retention policy", "missing", "Implement approved search API adapter with injectable HTTP fixtures and exact attempt metering.", ["Search credential/quota/terms and bounded live execution profile"]),
 ("fetch", "Guarded DNS/redirect-aware public fetch and extraction with content limitations", "missing", "Implement guarded fetch proxy, resolved-address checks, redirect checks, extraction limits and sanitization.", ["Approved public-source access policy"]),
 ("ranking", "Lexical+embedding retrieval and budgeted reranking with versioned index", "missing", "Implement index/retrieval/reranker calls and explicit embedding alias/version migration.", ["Pinned embedding/reranker runtime"]),
 ("synthesis", "Pinned I1/I2 planning/synthesis and independent citation verification", "missing", "Implement model-backed bounded synthesis and verifier stages without source-granted tool authority.", ["Qualified synthesis runtime and human entailment audit"]),
 ("documents", "Research Markdown/HTML/PDF export with sources and completion reason", "partial", "Add server report document export/render jobs; client JSON download is incomplete.", []),
 ("audit", "≥95% support,≥90% material coverage,zero fabricated sources and latency/cost sample", "missing", "Build release-set annotation/audit and measured full/partial/cost reporting.", ["Independent human reviewers and live permitted source corpus"]),
]: row("I4", key, text, state, "services/research", Q0 if state == "implemented" else (), gap=gap, external=external, owner="contracts")

for key, text, state, gap, external in [
 ("protocol", "Real pinned MCP handshake/list/call, service auth and strict allowed tools", "implemented", "", []),
 ("simulator", "Durable audio/video simulator with intent,unknown state,reconcile,cancel/callback caps", "implemented", "", []),
 ("transport-lifecycle", "Sustained MCP connection/session cleanup without SDK resource errors", "partial", "Resolve or upgrade/test the observed MCP SDK ClosedResourceError shutdown path.", []),
 ("video-vendor", "One real eligible video vendor adapter behind explicit enablement", "missing", "Implement documented vendor HTTP adapter with fake-server contract tests and callback verification.", ["Vendor account/credentials, reseller/DPA/region terms, bounded approved canary"]),
 ("audio-vendor", "One real eligible music/audio vendor adapter behind explicit enablement", "missing", "Implement documented music/audio vendor adapter with injected upstream tests.", ["Vendor rights/credentials/region and permitted execution budget"]),
 ("asset-ingress", "Scoped staging, authorized provider URLs and result ingress quarantine", "partial", "Implement actual vendor result-fetch/asset validation and staging expiry/deletion adapters.", ["Vendor URL/metering contract"]),
 ("invoices", "Provider invoice/usage/currency/price revision mismatch reporting", "partial", "Join canonical attempts to actual provider invoice records and persist reconciliation anomalies.", ["Sandbox or permitted provider invoice records"]),
]: row("I5", key, text, state, "services/provider_gateway,services/api/provider_bridge.py", Q0 if key in {"protocol", "simulator"} else (), gap=gap, external=external, owner="contracts")

for key, text, state, gap, external in [
 ("cpu-lora", "Actual tiny low-rank optimization and exact optimizer/RNG/data-cursor resume", "implemented", "", []),
 ("rights", "Dataset provenance,license,purpose,consent and split isolation", "implemented", "", []),
 ("registry", "Signed immutable artifacts,recomputed evaluation,staged canary,pin,rollback,retire", "implemented", "", []),
 ("pretrained", "Runnable SFT/LoRA on a real compatible pretrained text model", "missing", "Implement pretrained trainer adapter and safe checkpoint/export paths; tiny custom bigram optimization qualifies mechanics only.", ["Licensed pinned pretrained model, trainer and bounded compute profile"]),
 ("media-training", "Approved modality-specific music/video adapter-training paths", "missing", "Implement documented compatible trainers or record exact unsupported combinations with functional alternatives disabled.", ["Component/dataset training rights and allocated compatible hardware"]),
 ("api-release", "API job routing binds promoted releases and preserves in-flight executable pins", "missing", "Wire signed registry releases/canary cohorts/quarantine/rollback to actual API admissions and serving cells.", ["Qualified release/cell and independent shadow/canary evidence"]),
 ("private-adapters", "Tenant namespace,rank/base compatibility,dependency scan and read-only import", "partial", "Implement production adapter artifact import/scanning/resource/namespace enforcement beyond public tiny fixtures.", ["Reviewed serialization/runtime/component supply chain"]),
 ("withdrawal", "Rights/deletion withdrawal propagates to datasets and affected serving releases", "partial", "Implement durable source→dataset→checkpoint lineage and enforce withdrawal in public serving.", ["Approved rights/retention policy"]),
]: row("I6", key, text, state, "ml", Q0 if state == "implemented" else (), gap=gap, external=external, owner="contracts")

# Shared UX and platform requirements are separate from native/device evidence.
for key, text, state, gap in [
 ("01", "Authentication restoration,private masking,export/deletion surfaces", "partial", "Complete configured live sign-in/recovery UI and platform lifecycle evidence."),
 ("02", "Scoped Create/Projects/Jobs/Account navigation and deep-link recovery", "implemented", ""),
 ("03", "Workspace-scoped drafts, upload states,compatible fields and one-action composer", "partial", "Complete resumable upload/rejected-file recovery and parameter-preservation explanations."),
 ("04", "Server-driven Auto/manual model availability,provider handling and exact selection", "implemented", ""),
 ("05", "Inline binding model/maximum/funding/cancel terms,stale/credit recovery and exact retry", "implemented", ""),
 ("06", "Job continuity,state/cancel/partial/charge/release separation", "implemented", ""),
 ("07", "Asset preview/provenance/authorized download/expiry/share/export lineage", "partial", "Complete image/media preview renewal,export lineage and resource handoff evidence across clients."),
 ("08", "Research reader,claim evidence/conflicts/focus and document export", "partial", "Complete all platform citation drawers and document export/accessibility cases."),
 ("09", "Plan/allowance/paid/holds/usage/purchase restore and approved management", "partial", "Complete actual plan/store management UI bound to canonical server lifecycle."),
 ("10", "Role-aware teams,reporting,privacy and safety controls", "partial", "Expose and verify team access/spend/review/appeal controls when backend modules land."),
]: row("UX", key, text, state, "docs/ux,apps", Q9, gap=gap, owner="clients")
row("UX", "review-step", "Original separate Review/confirmation step", "superseded", "docs/dev/decisions/0003-one-action-composer-and-routing.md", Q9, gap="", owner="clients")

for packet, app, external in [("C1", "ios", "Mac/Xcode simulator and signed iOS/device/store/push environment"), ("C2", "android", "Working Android emulator/device and store/push test identities"), ("C3", "web", "Firefox/WebKit/mobile Safari and assistive-technology acceptance environment")]:
    for key, text, state, gap, requires in [
      ("composer", "Native/responsive one-action composer with Auto,exact override,difficulty and inline cap", "implemented", "", []),
      ("draft-recovery", "Scoped drafts,uncertain quote/key restoration and no duplicate submit", "implemented", "", []),
      ("build", "Actual platform compile/typecheck and owned state/contract tests", "partial" if app == "ios" else "implemented", "Run the full iOS SDK build; portable Swift rules/parser are not an iOS build." if app == "ios" else "", [external] if app == "ios" else []),
      ("lifecycle", "Background/process-death/offline/upload/stream and deep-link matrix", "partial", "Complete platform lifecycle journeys against the real staging API, including rejected/resumed uploads.", [external]),
      ("commerce", "Approved checkout/pending/restore/manage and server-confirmed entitlement UX", "partial", "Wire complete platform commerce UI to qualified server adapters, preserving drafts and server truth.", [external, "Channel/SKU eligibility and sandbox accounts"]),
      ("accessibility", "Large text,screen reader,focus,keyboard,reduced motion,captions and layout", "partial", "Run complete platform accessibility/large-text/media flows, not only automated web scans.", [external]),
      ("media", "Actual preview/seek/captions/download/share/export and URL renewal", "partial", "Complete media/Images preview+export and expiring-link recovery on each client.", [external]),
      ("teams", "Workspace invites/roles/spend and account/safety/settings controls", "partial", "Wire team/privacy/finance management endpoints when server modules land.", []),
    ]: row(packet, key, text, state, f"apps/{app}", Q9 if app == "web" else [f"apps/{app}/evidence"], gap=gap, external=requires, owner="clients")
row("C1", "push", "APNs registration,server delivery and authorized private notification deep links", "missing", "apps/ios/Sources/Tulshe/PlatformServices.swift,services/api", gap="Implement device registration/server notification adapter and injectable push tests; current token callback is an intentional placeholder.", external=["Apple signing/APNs environment and physical device"], owner="clients")
row("C2", "push", "FCM registration/server delivery/opt-in and scoped notification routing", "partial", "apps/android/app/src/main/java/com/tulshe/app/PlatformServices.kt,services/api", gap="Complete server token/notification lifecycle and opt-in/device validation.", external=["Firebase configuration,permissioned device and push identity"], owner="clients")

for key, text, external in [
 ("api-text", "API99.9%,quote/submitP95<350ms;4k/512 TTFT≤2.5s,≥99%completion and≥99.5%structured schema", "Representative admitted load,quality/parser corpus and statistically meaningful samples"),
 ("research", "≥95%claim support,≥90%material coverage,zero fabricated URLs andP95<7min on20pages", "Independent human audits and permitted live corpus/search/model budgets"),
 ("audio", "≥98%valid audio,≥90%lyric order,per-locale WER regression≤2points;60s songP95<100s", "Qualified actual song/speech models,licensed locale corpus and native-speaker review"),
 ("video", "≥98%decode;dialogue A/V median≤80ms/P95≤160ms;5s720pP95<5min", "Qualified actual audiovisual models and annotated timing/quality/load corpus"),
 ("payments", "Provider stateP95≤60s;≥99.9%terminal settlement≤5min;zero privacy/duplicate debits", "Real provider/store sandboxes and sustained at-least-once/recovery campaign"),
 ("promotion", "200media pairs,300critical safety cases,two reviewers,cost≤10%baseline and measured fleet fit", "Approved release/evaluation corpus,reviewers and isolated deployment/load environment"),
]: row("GATE", key, text, "partial", "docs/dev/model-compatibility.md,infra/gpu,tests/verification", gap="Implement/execute the exact release campaign and retain all admitted/success/partial/cancel/fail denominators; small smoke is insufficient.", external=[external], priority=3)

row("XIMAGE", "catalog", "User-added Images option,Auto/manual compatible model list,difficulty and honest qualification", "missing", "services/api/catalog.py,services/api/routing.py,apps", gap="Complete Images FIRST under Q10, with public PNG/shape/budget contracts and compatible model readiness.", owner="contracts", priority=0)
row("XIMAGE", "inference", "Real pinned image worker and independently decoded GPU artifact", "missing", "services/workers/image,infra/gpu", gap="Implement and smoke the exact ungated image model/runtime before declaring it available outside fixtures.", external=["Allocated local A100,exact public checkpoint/runtime/component rights"], owner="contracts", priority=0)
row("XIMAGE", "publication", "One-action image job,reference gates,validated manifest,preview and secure download", "missing", "services/api,apps,tests/verification/q10", gap="Verify published PNG dimensions/checksum/decode,unsupported/cross-tenant references,job pin/idempotency and all three client previews.", owner="root", priority=0)

# The brief's independent scenario table is an additional acceptance layer, not a
# replacement for implementation requirements. Preserve every published test ID.
scenario_dependencies = {
 "CLIENT-01": ["P1.oidc", "C1.lifecycle", "C2.lifecycle", "C3.lifecycle"],
 "CLIENT-02": ["C1.accessibility", "C2.accessibility", "C3.accessibility", "I3.songs", "I4.synthesis"],
 "CLIENT-03": ["P2.multipart", "P4.events", "C1.lifecycle", "C2.lifecycle"],
 "CLIENT-04": ["P3.quote", "P3.admission", "C1.composer", "C2.composer", "C3.composer"],
 "CLIENT-05": ["I3.songs", "I3.av", "P2.exports", "C1.media", "C2.media", "C3.media"],
 "CLIENT-06": ["P3.apple", "P3.play", "C1.commerce", "C2.commerce"],
 "AUTH-01": ["P1.tenancy", "P1.invites", "P1.spend-roles"],
 "AUTH-02": ["P1.delete", "I6.withdrawal"],
 "LEDGER-01": ["P3.admission", "P3.journal", "P3.lot-policy"],
 "LEDGER-02": ["P3.admission", "P4.outbox", "P4.temporal"],
 "LEDGER-03": ["P3.integer-price", "P3.lot-policy", "P3.reconcile"],
 "LEDGER-04": ["P4.terminal", "P4.provider-unknown"],
 "LEDGER-05": ["P3.subscription-lifecycle", "P3.stripe", "P3.apple", "P3.play", "P3.chargeback"],
 "LLM-01": ["I1.structured", "I2.structured", "I1.profiles", "I2.profiles"],
 "LLM-02": ["P4.live-dispatch", "P4.fencing", "I1.profiles", "I2.profiles"],
 "MEDIA-01": ["I3.songs", "I3.tts", "I3.locales"],
 "MEDIA-02": ["I3.av", "I3.audio-video", "I3.performer"],
 "RESEARCH-01": ["I4.frozen", "I4.search", "I4.synthesis", "I4.audit"],
 "RESEARCH-02": ["I4.budget", "I4.fetch", "I4.synthesis"],
 "MCP-01": ["I5.protocol", "I5.video-vendor", "I5.audio-vendor", "I5.asset-ingress"],
 "MCP-02": ["I5.simulator", "I5.video-vendor", "I5.invoices"],
 "SAFETY-01": ["P5.moderation", "I6.withdrawal", "P1.delete"],
 "ML-01": ["I6.cpu-lora", "I6.pretrained", "I6.registry", "I6.rights"],
 "ML-02": ["I6.registry", "I6.api-release", "P4.fencing"],
 "OPS-01": ["P4.outbox", "P4.temporal", "P2.delivery", "P5.restore", "P4.fencing"],
 "OPS-02": ["P5.fleet", "P4.fencing", "P5.restore"],
 "CONTRACT-01": ["F0.api", "F0.roundtrip", "F0.migrations"],
 "ASSET-01": ["P2.single-upload", "P2.multipart", "P2.scan"],
 "PRICE-01": ["P3.integer-price", "P3.subscription-lifecycle", "P3.team-wallet"],
 "EDIT-01": ["P2.editor", "P2.master", "P2.exports"],
 "STORE-01": ["P3.apple", "P3.play", "C1.commerce", "C2.commerce"],
 "ECON-01": ["P5.fleet", "I1.profiles", "I2.profiles", "P3.reconcile"],
}
for key, text, state, gap in [
 ("parallel", "Lead coordination,exclusive path ownership and separate implementation/verifier concurrency", "implemented", ""),
 ("evidence", "Commit/command/exit/profile artifacts and honest qualification status", "implemented", ""),
 ("gpu-reservation", "One GPU per worker reservation and actual VRAM/TTFT/time/GPU-seconds", "implemented", ""),
 ("integration", "Merge by contracts/dependencies and independently rerun the complete implemented product", "partial", "Integrate all unimplemented packet work,then run complete shared/API/client/engine/recovery lanes on one source SHA."),
 ("resume", "Continue from implementation-status,evidence and unresolved dependencies without restarting", "implemented", ""),
 ("runbooks", "Deploy,throttle,suspend,rollback,restore,billing/data/moderation operational commands", "partial", "Add and exercise real control-plane/service runbooks alongside the currently documented fixture workflows."),
]: row("EXECUTION", key, text, state, "docs/dev,infra,artifacts/verification", Q0 + Q9, gap=gap, priority=3)

# Accepted deltas are independent evidence, not an optimistic projection of in-flight work.
accepted_path = ROOT / "tests/verification/requirements/accepted.json"
accepted = json.loads(accepted_path.read_text()) if accepted_path.exists() else {"updates": []}
by_id = {item["id"]: item for item in rows}
for update in accepted["updates"]:
    ident = update["id"]
    assert ident in by_id, f"Unknown accepted requirement: {ident}"
    assert update["implementation"] in {"implemented", "partial"}
    by_id[ident].update({key: value for key, value in update.items() if key != "id"})
    by_id[ident]["launch_qualified"] = False
for line in (ROOT / "docs/tulshe-dev.md").read_text().splitlines():
    match = re.match(r"\| ([A-Z]+-\d+) \| ([^|]+) \| (.+) \|$", line)
    if not match or match[1] not in scenario_dependencies:
        continue
    ident, required, requirement = match.groups()
    dependencies = scenario_dependencies[ident]
    incomplete = [ident for ident in dependencies if by_id[ident]["implementation"] != "implemented"]
    row("SCENARIO", ident, requirement.strip(), "partial" if incomplete else "implemented", "tests/verification",
        Q0 + Q9, gap=("Complete and independently verify dependencies: " + ", ".join(incomplete)) if incomplete else "",
        external=["Run required scenario evidence levels: " + required.strip()], owner="verification", priority=3)
    rows[-1]["dependencies"] = dependencies

def build(output_dir):
    """Reconstruct the old classification only in a separate scratch directory."""
    output_dir = Path(output_dir).resolve()
    if output_dir == OUT.resolve():
        raise ValueError("The historical audit is preserved; use a separate scratch output directory")
    output_dir.mkdir(parents=True, exist_ok=True)
    brief = ROOT / "docs/tulshe-dev.md"
    sha = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    changes = subprocess.check_output(["git", "status", "--porcelain", "--", ".", ":!artifacts/verification"], cwd=ROOT, text=True).splitlines()
    counts = {status: sum(row["implementation"] == status for row in rows) for status in ["implemented", "partial", "missing", "superseded"]}
    report = {"schema_version": "1.0.0", "baseline_commit": "29e76f2", "audited_commit": sha,
        "dirty_source": bool(changes), "source_changes": changes,
        "audit_basis": "Baseline29e76f2 plus individually accepted deltas in tests/verification/requirements/accepted.json. Evidence identifies source/dirty-state limitations; unverified in-flight changes remain uncredited.",
        "accepted_updates": len(accepted["updates"]),
        "source": str(brief.relative_to(ROOT)), "source_sha256": hashlib.sha256(brief.read_bytes()).hexdigest(),
        "scope": "Independent source/evidence audit. Historical evidence references are not fresh qualification passes.",
        "user_overrides": ["Separate Review step replaced by direct Create and inline binding terms", "Images added as the first current implementation priority"],
        "summary": counts, "requirements": rows}
    (output_dir / "remaining-requirements.json").write_text(json.dumps(report, indent=2) + "\n")
    lines = ["# Independent remaining-requirements audit", "", f"Audit generated at source: `{sha}`. Baseline: `29e76f2`.", "",
      "Implementation and qualification are separate. Existing evidence is historical and scoped; no row grants production readiness. Missing credentials or a Mac block only dependent qualification. Missing adapter/API/control code remains an implementation task.", "",
      "| State | Count |", "|---|---:|"]
    lines += [f"| {state} | {count} |" for state, count in counts.items()]
    lines += ["", "The machine-readable authority is `remaining-requirements.json`. Images has priority0; shared trust/financial/asset/orchestration implementation has priority1. The brief's Review step is superseded by the user's later instruction.", "", "| Requirement | State | Next local work / external qualification |", "|---|---|---|"]
    for item in sorted(rows, key=lambda item: (item["priority"], item["id"])):
        if item["implementation"] in {"missing", "partial"}:
            detail = "; ".join(blocker["detail"] for blocker in item["blockers"])
            lines.append(f"| {item['id']} | {item['implementation']} | {detail} |")
    (output_dir / "remaining-requirements.md").write_text("\n".join(lines) + "\n")
    print(json.dumps({"requirements": len(rows), "summary": counts, "artifact": str(output_dir / "remaining-requirements.json")}, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Historical builder. Use current_matrix.py for the current reconciliation.")
    parser.add_argument("--output-dir", required=True, help="Separate scratch directory; the preserved artifact directory is refused")
    build(parser.parse_args().output_dir)
