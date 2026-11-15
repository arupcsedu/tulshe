# Independent acceptance matrix

Baseline: `aee8dad`. Scope: Q1–Q8 review design and independent checks over the integrated candidate. The table names implemented coverage and remaining qualification. Actual command results, not table descriptions, control status and live in `artifacts/verification/q0/run.json` and `junit.xml`.

## Evidence boundaries

- D0: exact rational economics and independent integer-credit oracle, contract and fixture validation.
- D1: public API against actual local PostgreSQL; worker, queue and object-store evidence named separately.
- D2: exact model/runtime/GPU, macOS/Xcode, Android SDK/emulator, storefront/provider credentials. None is inferred from a fixture.
- D3: production rights, rollout authority, measured fleet and operations evidence. Not authorized by a local passing suite.

| Scenario | Required level | Implemented check | Scope / remaining evidence |
|---|---|---|---|
| CLIENT-01 | D1 + D2 | test_identity_lifecycle.py: cookie CSRF, rotation/logout, deletion | API covered; native interruption requires simulator/device |
| CLIENT-02 | D2 | Client accessibility/large-text/platform journeys | Native and assistive-device evidence required |
| CLIENT-03 | D1 + D2 | test_worker_recovery.py: disconnect, event cursor, killed process/lease recovery | Server continuity covered; platform upload/process recreation remains |
| CLIENT-04 | D1 + D2 | test_public_api.py, test_ledger_integration.py, test_assets.py | API negatives covered; client rendering/device evidence separate |
| CLIENT-05 | D1 + D2 | test_worker_results.py: WAV/MP4 signed delivery, ffprobe and full decode | Real codec packaging covered; generated quality/native playback separate |
| CLIENT-06 | D1 + D2 | test_purchases.py: pending/verify/receipt ownership/refund | Local signed sandbox covered; native stores blocked |
| AUTH-01 | D1 | test_public_api.py, test_identity_lifecycle.py: tenants, roles, revocation | Public authorization covered with synthetic membership fixtures |
| AUTH-02 | D1 | test_identity_lifecycle.py: erasure, revoked delivery, retained journals | Active access denial covered; external purge qualification separate |
| LEDGER-01 | D0 + D1 | test_reference.py, test_ledger_integration.py: 2x80 against100, journal projection | Independent oracle and actual PostgreSQL covered |
| LEDGER-02 | D1 | test_public_api.py: eight concurrent same-key callers, body conflict | One logical admission and unchanged-body replay covered |
| LEDGER-03 | D0 + D1 + D2 | test_reference.py:124/46/86/21 exact floors; paid-only admission402 | Frozen economics covered; live rate/store qualification blocked |
| LEDGER-04 | D1 | test_worker_recovery.py, test_provider_gateway.py: terminal/replay/retry | Effective outcome and settlement mechanics covered |
| LEDGER-05 | D1 + D2 | test_purchases.py:8-way callback replay, refund before/after grant, old-plan refund | Signed fixture reducer covered; live channels separate |
| LLM-01 | D0 + D2 | test_text_adapters.py: both engines, Unicode, tokenizer/usage/caps | HTTP fixtures covered; one actual vLLM9B smoke reviewed; full profiles and SGLang remain separate |
| LLM-02 | D0 + D1 + D2 | test_text_adapters.py + test_worker_recovery.py | Prefill cancellation and server transport recovery covered; GPU loss separate |
| MEDIA-01 | D1 + D2 | test_worker_results.py: real stereo WAV encode/decode | Synthetic tones qualify codec mechanics only |
| MEDIA-02 | D1 + D2 | test_worker_results.py:720p portrait/1080p square H264/AAC | Packaging/aspect checked; actual model/audio-driven quality blocked |
| RESEARCH-01 | D0 + D1 + D2 | test_research.py, test_worker_results.py: claims/digests/conflicts | Frozen extractive evidence covered; live query/human audit blocked |
| RESEARCH-02 | D0 + D1 | test_research.py: unavailable source counts, page exhaustion, cancellation | Bounded frozen workflow covered |
| MCP-01 | D0 + D1 + D2 | test_provider_gateway.py, test_worker_results.py: consent/cap/paid envelope | Actual MCP SDK loopback auth/schema/tools covered by test_mcp_transport.py; live vendor sandbox blocked |
| MCP-02 | D0 + D1 + D2 | test_provider_gateway.py: lost ack,40 submit calls,restart,late callback | Original simulator attempt covered; actual vendor semantics blocked |
| SAFETY-01 | D0 + D1 + D2 | test_identity_lifecycle.py + test_training_release.py: consent/deletion/rights | Functional boundaries covered; production moderation evaluation blocked |
| ML-01 | D0 + D2 | test_training_release.py: actual tiny LoRA optimization, rights/signatures/eval | CPU mechanics covered; licensed production model qualification blocked |
| ML-02 | D0 + D2 | test_training_release.py: quality denial, canary order, pause/pin/rollback | Local signed registry covered; GPU deployment canary separate |
| OPS-01 | D1 + D2 | test_worker_recovery.py, test_temporal.py, test_s3.py | Actual PostgreSQL/Temporal/S3 lanes require enabled environment variables |
| OPS-02 | D2 + D3 | Fleet burst, host loss, contracted overflow, fenced DR | Blocked on isolated production-like deployment and approved resources |
| CONTRACT-01 | D0 + D1 | test_runtime_contract.py: actual API responses vs OpenAPI | Python runtime schema coverage; Swift/Kotlin compiler qualification separate |
| ASSET-01 | D1 | test_assets.py, test_s3.py: checksum/MIME/quarantine/replay/seal/cache | Local/S3 lifecycle checks; no untrusted file claimed safe without format check |
| PRICE-01 | D0 + D1 | test_ledger_integration.py, test_worker_recovery.py, test_purchases.py | Lots/priority/cap/entitlement races covered; real channel policy separate |
| EDIT-01 | D1 + D2 | Timeline/master-audio/caption/export editing | Not established by generation-only codec tests |
| STORE-01 | D2 | Approved native storefront presentation/receipt/purchase lifecycle | Blocked on store accounts, signed builds, policy and sandbox evidence |
| ECON-01 | D0 + D1 + D2 | test_reference.py frozen arithmetic; actual GPU cost replay still required | No capacity or realized unit-economics qualification inferred |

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
