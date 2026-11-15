# Implementation status

## Composer revision

The user's later UI instructions supersede the original brief's separate Review
step. Web and native Create now use a Texts/Music/Videos/Research dropdown,
server-authored Auto model selection, Simple/Standard/Advanced difficulty and
an optional exact model override. One Create action handles quote and admission
internally, with maximum credits and terms inline. Changed terms stop before
admission; an uncertain submission keeps its original quote/key for recovery.
No new model, price, provider or production route was enabled. See ADR0003,
docs/ux/ and tests/verification/q9/ for the updated contract and verification.

Source commits: backend `e10704b`, `5a8f7f5`; web/API `8ffcd49`;
native/shared UX `8d7daba`. Available checks pass: 10 backend routing tests,
12 web unit tests, seven web browser cases, Android build/lint with 12 JVM tests,
and nine portable Swift routing checks. Swift syntax passes; iOS SDK execution
still requires Mac/Xcode. Independent verification of clean source `bcd7b43`
passed 34/34 routing/API cases, 30/30 relevant legacy API/ledger/contract cases,
and 11/11 Chromium cases. Evidence commit `79328a7` and
`artifacts/verification/q9/` record the commands, screenshots and qualification
boundaries. The local web/API services remain on ports 5173/8000.

## Original foundation checkpoint

Development date: 14 November 2026 (America/New_York). Source baseline `aee8dad` preserves the original brief and PDF. Local integration branch: `main`. Four agents worked concurrently: lead/API/infra, contracts then research/providers/training/engines, clients/UX, and independent QA. Exclusive mutable paths on one checkout provided isolation. See Git history for later client, evidence and GPU commits.

This is an implemented **local development foundation**, with real dependency tests and separate hardware/native evidence. It is not the full production release described in the brief. Missing code and unavailable external qualification are listed separately. No cloud spend, paid-provider generation, storefront purchase or public release was performed.

| Packet | Owner / dependency / implementation SHA | Commands and actual outcome | Evidence / next action |
|---|---|---|---|
| F0 | contracts / source / d7da73a,843f0a6,d414af2 | `python tools/contracts.py --validate`: PASS 38 schemas,12 fixtures,4 price vectors,SSE | contracts/,sdk/,ADRs; extend shared contracts centrally |
| UX | clients / F0 / 18b17f9 | All shared/platform specifications, tokens and states created | docs/ux/; native accessibility observations remain separate |
| P1 | lead / F0 / c80b9cb,a3b14cc | D1 session,CSRF,tenancy,rotation,deletion,OIDC,one-time onboarding grant: PASS | independent identity/OIDC tests; live issuer,MFA,recovery,support access and invites remain open |
| P2 | lead / F0,P1 / c80b9cb,434ee44,a3b14cc | Actual local/S3 upload,hash,decode,seal,revocation,history: PASS | independent assets/S3/results tests; public resumable multipart and editor/timeline/export remain incomplete |
| P3 | lead / F0,P1 / c80b9cb,434ee44 | Real PG wallet races,balanced immutable journals,allowance-first partials,signed pending/verify/refund/replay/upgrade fixture lifecycle: PASS | independent ledger/purchase tests; official Stripe/Apple/Play adapters and renewal/grace/store policy remain open |
| P4 | lead / P3 / c80b9cb,434ee44,a3b14cc | Durable outbox,CPU leases,SSE,recovery,stop/cancel,single settlement; actual Temporal duplicate dispatch: PASS | independent worker/Temporal tests; full weighted scheduling,production fencing and real route activation remain open |
| P5 | lead / API / 434ee44,a3b14cc | Pinned local Compose,non-root CPU image build/health,real PG snapshot/restore: PASS | artifacts/operations/; OTel/alerts,KMS/encryption,real moderation,multi-zone/region and fleet tests open |
| I1 | serving / F0 / 157df24,b7010c4 | Strict vLLM adapter tests PASS; actual pinned Qwen3.5-9B BF16,A100 short smoke5/5 PASS | infra/gpu/evidence/; failed initial tokenizer harness retained; 4k/512,8k/2k,SLO/load/quality not qualified |
| I2 | serving / F0 / 157df24,b7010c4,5eae0a1 | SGLang adapter tests and actual matched9B BF16 A100 short smoke5/5 PASS | model-compatibility.md + GPU evidence; 27B FP8/BF16,32K/64K,cache and load remain unqualified |
| I3 | lead / P2 / c80b9cb,434ee44 | Actual stereo tone WAV and 720p/1080p A/V test-pattern MP4,full decode/hash/manifests PASS | independent worker results; native ACE-Step/TTS/MOSS/Kandinsky/LTX/Wan adapters,weights,rights/quality remain open |
| I4 | research / F0 / d414af2 | Bounded extractive frozen corpus,dedup,conflicts,no-source,cancel,provenance PASS | services/research + independent tests; live search/fetch,learned ranking/synthesis,human audit open |
| I5 | providers / F0,P3 / 1959381,09c7b5e,25ead95 | Durable async simulator,consent/caps,lost ack,callback/cancel and real authenticated MCP SDK handshake/list/call PASS | independent gateway/MCP tests; real vendor adapters/terms and sustained transport qualification open |
| I6 | training / F0 / 85385e9,06a957a | Actual tiny CPU LoRA,exact resume,recomputed eval,signed registration,canary/pin/rollback/retire PASS | ml/ and independent tests; pretrained Qwen SFT and music/video training remain disabled |
| C1 | clients / SDK,API / 18b17f9 + followups | SwiftUI source,XcodeGen,test targets and actual Swift parser-only PASS; no iOS SDK compile pass | docs/ux/ios.md; BLOCKED on Mac/Xcode,then devices,StoreKit,APNs and accessibility |
| C2 | clients / SDK,API / 18b17f9 + followups | Actual assembleDebug,4 JVM tests and lintDebug PASS; emulator tracked separately | apps/android/evidence/; signed device,Play,FCM and accessibility matrix remain open |
| C3 | clients / SDK,API / 18b17f9 + followups | React/TS build,5 state tests,6 owned browser checks,mobile axe and4 independent Chromium cases PASS | apps/web/evidence/,independent q3; Firefox/WebKit/mobile Safari and broader cases remain open |
| Q1-Q8 | independent verifier / integrated candidates / e0f9fa0,5a9fbc1,f91538a + evidence | Final Q0 141/141 PASS,no skips on clean source03f8023; actual PG,Temporal,S3,MCP; evidence43ae2f5 | artifacts/verification/q0/{run.json,junit.xml,pytest.txt}; q3 browser evidence;q5 GPU artifact review |

## Environment and qualification

Linux,Python3.12.3,Docker29.6.2; local Node22.23.5,Compose5.7.1,FFmpeg7.0.2. PostgreSQL17.6,real Temporal dev server and SeaweedFS S3 run locally. Android SDK35/Gradle8.13/JDK are ignored build dependencies. Python/client dependency locks are committed.

A100-SXM4-80GB devices are indices0,1,2,4. Index3 is a4GB DGX display device and excluded. GPUs0/1 were reserved one per worker and released after cleanup. vLLM short smoke:5/5 successes,peak55,389MiB,TTFT P50~0.0925s,cold P95(max5)~4.9916s,startup197.07s,allocated inferencewall~1.560GPU-seconds/success. SGLang matched9B short smoke:5/5,peak58,114MiB,TTFT P50~0.15435s/P95~0.69715s,startup50.794s,allocated inferencewall~0.453525GPU-seconds/success. Different library builds and eager versus CUDA-graph execution prevent a fair engine-winner claim. These are smoke denominators,not a4k/512,8k/2k,27B,quality or fleet pass. App catalog routes remain explicitly CPU fixtures/unqualified. Evidence/failures are under infra/gpu/evidence/ with independent review under artifacts/verification/q5/.

The supplied PDF has52 physical pages and a6,000paid/60,000Free scaled planning case. The brief's59-page description and20,000/200,000/80-/152-GPU case remain separate unverified targets in ADR0002. Effects pricing is also explicitly fixture-only.

## Runnable queue and continuation

1. Keep the verified CPU app usable; commands are in docs/dev/README.md.
2. Complete public resumable uploads,editor/timeline/export,team controls and full subscription renewal/grace/reconciliation behind shared contracts.
3. Implement official store/provider/search adapters; qualify approved accounts,terms,scoped credentials and explicit spending profiles separately.
4. Expand exact GPU workloads/quality/isolation; implement native media inference/pretrained training; activate routes deliberately after independent evidence.
5. Run iOS on a Mac; finish native/device/store/push/accessibility,then operational safety/observability/encryption/load/DR gates.
6. Independently rerun on each integration SHA,preserve failures/blockers,and update this file. Never relabel simulator or CPU training evidence as real model qualification.

Continue using M4 and existing code/evidence; do not overwrite or restart this baseline. No additional permission is needed for authorized local reversible implementation/verification.
