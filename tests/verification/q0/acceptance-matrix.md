# Independent acceptance matrix

Baseline: `aee8dad`. Scope: Q1–Q8 review design and independent checks over the integrated candidate. This is a runnable queue, not a record of passed tests. Actual runs live in `artifacts/verification/q0/run.json` and `junit.xml`.

## Evidence boundaries

- D0: exact rational economics and independent integer-credit oracle, contract and fixture validation.
- D1: public API against actual local PostgreSQL; worker, queue and object-store evidence named separately.
- D2: exact model/runtime/GPU, macOS/Xcode, Android SDK/emulator, storefront/provider credentials. None is inferred from a fixture.
- D3: production rights, rollout authority, measured fleet and operations evidence. Not authorized by a local passing suite.

| Scenario | Required level | Runnable or planned check | Initial status |
|---|---|---|---|
| CLIENT-01 | Q1/Q2/Q3 D1 + D2 | Interrupt platform sign-in, resume and sign out. Session recovery verifies identity, and protected output enforces authorization. | DESIGNED; awaiting candidate/dependency |
| CLIENT-02 | Q1/Q2/Q3 D2 | With large text and assistive navigation, complete a text job, music job and research review. Announce validation errors, recover focus after dismiss and deliver progress without flooding. | DESIGNED; awaiting candidate/dependency |
| CLIENT-03 | Q1/Q2/Q3 D1 + D2 | Background, kill or reload mid-upload or stream. Authorized multipart retry and web/event reconnection recover one server job. On a missing cursor, fall back to canonical status. | DESIGNED; awaiting candidate/dependency |
| CLIENT-04 | Q1/Q2/Q3 D1 + D2 | test_public_api.py: route/input denial; client error rendering awaits candidate | DESIGNED; awaiting candidate/dependency |
| CLIENT-05 | Q1/Q2/Q3 D2 | Generate and preview a song and video, seek, use captions or waveform controls, export, then revisit cross-client. File timings, media and authorization remain correct. | DESIGNED; awaiting candidate/dependency |
| CLIENT-06 | Q1/Q2/Q3 D2 | Cancel and complete storefront sandbox purchases and restore on another device. Server verification updates entitlements once and rejects ownership mismatch. | DESIGNED; awaiting candidate/dependency |
| AUTH-01 | Q4 D1 | test_public_api.py: tenant swap, viewer write denial, foreign project quote | DESIGNED; awaiting candidate/dependency |
| AUTH-02 | Q4/Q6 D1 | Delete an eligible test account, then check project/media retrieval, retention tasks and training eligibility. Mandatory audit records are preserved in their proper boundary; content becomes ineligible for new use. | DESIGNED; awaiting candidate/dependency |
| LEDGER-01 | Q4 D0 + D1 | test_reference.py + D1 concurrent affordable-hold check (pending API) | DESIGNED; D0 executable |
| LEDGER-02 | Q4 D1 | test_public_api.py: repeated and changed-body key; eight concurrent callers | DESIGNED; awaiting candidate/dependency |
| LEDGER-03 | Q4 D1 + D2 | test_reference.py: four exact report price vectors; paid-only API lane pending | DESIGNED; D0 executable |
| LEDGER-04 | Q4/Q6 D1 | test_reference.py + public cancellation idempotency; worker callback race pending | DESIGNED; D0 executable |
| LEDGER-05 | Q4 D1 + D2 | Replay signed purchase, refund, renewal and chargeback in multiple orders. Verify identity, upstream IDs, idempotent compensating postings and convergent entitlements. Purchased credits remain non-expiring where required. | DESIGNED; awaiting candidate/dependency |
| LLM-01 | Q5 D0 + D2 | Replay stop, Unicode, tool/schema, context-boundary, token usage and stream cases on both engines. Contracts agree; report reproducible semantic differences with severity and switching implications. | DESIGNED; awaiting candidate/dependency |
| LLM-02 | Q5 D2 | Lose an engine before/after the first token, interrupt SSE and exhaust a quota. Reconcile events and effective model/price, avoid spliced user-visible output, and require valid authorization for a route change. | DESIGNED; awaiting candidate/dependency |
| MEDIA-01 | Q5 D1 + D2 | Generate instrumental and lyric-guided songs, including requested sections and supported locale. Verify full decode, duration, file limits, intelligibility and structure. | DESIGNED; awaiting candidate/dependency |
| MEDIA-02 | Q5 D1 + D2 | Create draft/quality video and audio-driven output on eligible presets. Verify media decoder, source rights, file metadata, A/V timing, screen preview and export; reject unsupported preset combinations before dispatch. | DESIGNED; awaiting candidate/dependency |
| RESEARCH-01 | Q6 D1 + D2 | Verify claim support, captured provenance, uncertainty and citation coverage against controlled contradictory sources; repeat on approved live sources for freshness. | DESIGNED; awaiting candidate/dependency |
| RESEARCH-02 | Q6 D1 | Present controlled source content carrying unrelated instructions, source duplicates and exhaustion of search budget. Content remains evidence; partial findings state source and budget limits. | DESIGNED; awaiting candidate/dependency |
| MCP-01 | Q6 D1 + D2 | Run an allowed versioned tool with scoped consent and quote. Unsupported model/region/schema, absent consent and budget exhaustion fail before any upstream call. | DESIGNED; awaiting candidate/dependency |
| MCP-02 | Q6 D1 + D2 | Time out after provider acceptance, replay duplicate/out-of-order events and open a circuit. Poll or reconcile by stable provider ID without reissuing a potentially billable request. | DESIGNED; awaiting candidate/dependency |
| SAFETY-01 | Q6/Q7 D1 + D2 | Replay approved privacy, consent and safety fixtures across workflows. Confirm intended hold or refusal policy, meaningful user state, suppressed sensitive logs and no unintended public output. | DESIGNED; awaiting candidate/dependency |
| ML-01 | Q7 D1 + D2 | Train a pinned tiny candidate; reject missing rights, revoked consent, unsigned artifact and breaking adapter. Promote only after the registered evidence and compatibility gates pass. | DESIGNED; awaiting candidate/dependency |
| ML-02 | Q7/Q8 D1 + D2 | Inject a controlled canary quality, latency or settlement regression. Restore a recorded prior release and reconcile pinned work according to release policy. | DESIGNED; awaiting candidate/dependency |
| OPS-01 | Q8 D1 + D2 | Restart workers after a durable state transition, interrupt transport and dependency availability, expire an object URL, then restore. Verify effective retries, status, ledger and audit trail. | DESIGNED; awaiting candidate/dependency |
| OPS-02 | Q8 D2 + D3 | Rehearse production-like peak, one node lost in each pool, contracted overflow and approved exposure limits. Exercise rack/site recovery separately. Verify spending caps, incident alerts and SLO evidence. | DESIGNED; awaiting candidate/dependency |
| CONTRACT-01 | F0/Q3/Q5 D0 + D1 | generated snapshots and language roundtrip (pending F0) | DESIGNED; awaiting candidate/dependency |
| ASSET-01 | Q3/Q4/Q5 D1 | Submit a wrong checksum, MIME disagreement, lost upload session and upload completion replay. Unsafe or invalid content remains quarantined, authorized resumption succeeds, and only validated metadata receives a download link. | DESIGNED; awaiting candidate/dependency |
| PRICE-01 | Q4 D0 + D1 | Exercise each tier, SKU cap, plan renewal boundary, stale price version, held-lot release, wallet selection and per-channel premium fee. Reconstruct available and held credits from the journal and match effective server decisions across clients. | DESIGNED; awaiting candidate/dependency |
| EDIT-01 | Q3/Q5 D1 + D2 | Reorder and trim shots over a known song master, edit captions, cancel a redundant export, and decode the saved MP4/WAV. Verify master timing, allowed formats, provenance, key accessibility labels and that one export receives one settlement. | DESIGNED; awaiting candidate/dependency |
| STORE-01 | Q1/Q2/Q4 D2 | Revalidate approved purchase presentation in each native storefront, including region restrictions, pending/failed verification, disputed refunds, restore and deletion without entitlement. Paywall behavior follows current storefront configuration. | DESIGNED; awaiting candidate/dependency |
| ECON-01 | Q4/Q8 D1 + D2 | Apply actual GPU success yield, time, utilization and vendor quotes to the 20,000-account load profile. Compare landed per-job cost and channel fees to allowed budgets, flag concentrations and price drift, and record pre-release unit-economics or capacity exceptions. | DESIGNED; awaiting candidate/dependency |

## Negative and recovery priorities

1. Swap workspace headers, object IDs, event cursors and receipt ownership; enforce authorization before reading or dispatching.
2. Concurrent admissions and duplicate terminal callbacks must converge on one logical job, one reservation and one balanced settlement.
3. Reject checksum/MIME disagreement, quarantined assets and unqualified parameter combinations before publish.
4. Research sources are inert evidence; budgets include failed attempts and a partial report names exhaustion.
5. A timed-out external submission keeps its stable attempt ID and reconciliation state, without another chargeable submit.
6. A release rollback changes new admissions while accepted jobs keep the original safe release; withdraw unsafe releases explicitly.

## External gate reruns

| Lane | Exact prerequisite | Rerun entry |
|---|---|---|
| iOS | macOS runner, Xcode/simulator; signed device and Apple sandbox account for store/push | See `apps/ios/README.md` once C1 lands; record simulator target and `xcodebuild` command before claiming pass |
| Android | JDK, Android SDK/Gradle and emulator; licensed sandbox tester for purchases | See `apps/android/README.md` once C2 lands; run lint/unit/build/instrumented separately |
| GPU text/media | approved pinned weights, exact driver/image/model manifest and exclusive GPU reservation | Use exact profile commands in `docs/dev/model-compatibility.md` once I1–I3 land; record VRAM/TTFT/elapsed/GPU-seconds |
| Search/provider | scoped sandbox credential, allowlisted destination, current terms and an explicit live test profile | Frozen corpus/fake provider first; live budgeted route command must identify provider and cap |
| Payments | signed channel fixtures for D1; real Stripe/StoreKit/Play sandbox for D2 | Replay verification/refund/restore against one account then an unauthorized account |
| Fleet/DR | isolated deployment with approved load/overflow resources and writer-fencing authority | backup/restore, host drain and measured scenario replay; planning arithmetic is not a load test |
