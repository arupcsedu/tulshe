# Independent findings and regression evidence

Q0 authored tests independently and returned production fixes to their owners. The final command result and candidate are recorded in [run.json](run.json), [JUnit](junit.xml) and [test output](pytest.txt). A source review is identified separately from an executed regression.

| Finding | Regression | Resolution / evidence scope |
|---|---|---|
| Brief describes 59 pages and a 20,000-account appendix; supplied PDF has 52 pages and no such appendix | `pdfinfo` plus extracted report inspection | Logged by F0 as a source discrepancy; fleet numbers are requested planning scenarios |
| Empty journal could commit without any postings | `test_postgres_guards.py` | Deferred journal insertion guard added; real PostgreSQL regression passed |
| Catalog/credit responses drifted from frozen public schemas | `test_runtime_contract.py` | Backend normalized names, provider details, roles, lots and transactions; HTTP response schema regressions passed |
| Private-IP URL guard swallowed its own rejection | `test_research.py` | Guard fixed; four explicitly allowlisted private literals rejected |
| Admission used stale paid entitlement after waiting for wallet lock | `test_ledger_integration.py` | Reloads workspace/membership under lock; synchronized Team→Free denial passed |
| A valid WAV could be published with an MP3 declaration | `test_assets.py` | Real format disagreement rejected; genuine codec regression passed |
| Partial charge consumed an older paid lot before current allowance | `test_worker_recovery.py` | Settlement preserves allowance-first priority; public stop/balance/journal regression passed |
| Refunding an old subscription revoked a newer valid plan | `test_purchases.py` | Effective remaining subscription projection added; signed webhook regression passed |
| Unsupported provider envelope version could dispatch | `test_provider_gateway.py` | Pins schema1.0.0 before intent; no-upstream regression passed |
| Case-only duplicates leaked between training and evaluation after tokenization | `test_training_release.py` | Token-equivalent split validation added; independent CPU training regression passed |
| Malformed completion choice/usage details caused raw exceptions | `test_text_adapters.py` | Typed parsing/null handling added; both malformed cases passed |
| Prefill cancellation waited for response headers | `test_text_adapters.py` | Opening transport now observes cancellation/lease/deadline; bounded regression passed |
| Unversioned S3 copy could seal bytes different from the validated file | `test_s3.py` | Seals exact validated local bytes; actual S3 source-mutation/cache-eviction regressions passed |
| Concurrent completion read asset state before acquiring the lock | `test_assets.py` | Locks before state read; eight concurrent completions remain ready |
| Object-store volume limit prevented actual PUT | `test_s3.py` | Recreated SeaweedFS with sufficient volume capacity; real signed PUT succeeded |
| Issuer token/JWKS timeouts escaped as raw errors | `test_oidc.py` | Typed 503 identity errors added; mocked issuer timeout regressions passed |
| New verified identities had no first-use allowance | `test_oidc.py` | Identity lock/one-time 100-credit grant added; eight concurrent workspaces issue one lot |
| Deleted project jobs remained available through old handles | `test_identity_lifecycle.py` | Public reads/events/list enforce archival; cancellation and signed delivery denial passed |
| Numeric MCP consent could coerce to explicitTrue | `test_mcp_transport.py` | Pre-validation enforces the actual boolean; real loopback MCP rejection passed |
| Web401 left a private draft on screen | `../q3/report.json` | Client masks displayed private state while retaining scoped draft for reauthentication; independent Chromium passed |
| Web controls interpreted raw limit values as input schemas | `../q3/report.json` | Catalog now publishes typed supported controls; duration sends integer1 and quotes successfully |
| Late verification of an older pending plan downgraded a newer verified plan | `test_purchases.py` | Canonical plan projection now runs after every event; final rerun controls status |

| Scheduler claim and queued cancellation acquired job/outbox locks in opposite order | `test_worker_recovery.py` | Actual PostgreSQL deadlock reproduced; common workspace→job→outbox order fixed and synchronized regression passed |
| Root maintenance review found already-cleaned assets could starve later cleanup batches | `test_cleanup.py` | Isolated PostgreSQL schema + temporary files: 101 old cleaned rows skipped, 101 expired files drain100→1→0 with exactly101 audits |
| MCP SDK logs resource errors when closing a session | `../q6/mcp-cleanup.json` | Functional protocol case passes; actual ClosedResourceError logs retained; sustained transport lifecycle remains unqualified |

All API/identity/payment/provider data is synthetic. Payment evidence is a signed local fixture; it is not Stripe, StoreKit or Play sandbox evidence. Research is a frozen extractive corpus. Media tests establish genuine WAV/MP4 encode/decode and delivery, not AI output quality. The CPU trainer performs actual optimization on a tiny synthetic model. Actual GPU smoke evidence and its limited review are under `artifacts/verification/q5`.
