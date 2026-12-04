# Performance, quality and deployment work, December 3–4, 2026

This campaign adds reusable measurement, quality-review and deployment controls and exercises bounded real workloads on physical A100s 0 and 4. It establishes local engineering results. It does **not** complete all performance/economics, human-quality/accessibility or external/production requirements.

The reviewed public evidence will be published at [summary.json](../../artifacts/verification/performance-quality-deployment-20261203/summary.json). Each phase keeps its original source commit, public model/release/image/checkpoint pins and independent denominators. The report excludes prompts, generated content, signed links, workspace/job/container identities, host paths and hardware UUIDs.

**Pending root closeout:** final main-app canaries, the fresh research canary after the source-selection fix, final source-manifest verification, the final web unit/build repeat and the independent service/GPU/financial/cleanup audit. Earlier baseline observations do not substitute for that closeout. The protected starting main baseline was 894 jobs, 84 containers, 19 registered profiles and 15 services; final comparisons remain to be recorded.

## Browser workload results

The seven native phases include **38 planned cases,31 offered cases and27 accepted jobs**. The server ultimately completed all 27 accepted native jobs. The original browser collectors observed 25 completions and 2 unknown outcomes; those unknowns remain unknown in latency/reliability evidence. There were 2 unknown admissions after quotes with no job POST, 2 explicit admission rejections and 7 planned cases that were never offered. No accepted unknown operation was replayed to obtain a cleaner result.

| Native phase | Planned | Offered | Accepted | Browser completed | Browser unknown | Not offered |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Initial text/speech | 6 | 6 | 4 | 3 | 1 | 0 |
| Funded text/speech | 6 | 6 | 6 | 6 | 0 | 0 |
| Concurrent burst | 10 | 10 | 8 | 8 | 0 | 0 |
| Image/native720 video | 4 | 3 | 3 | 3 | 0 | 1 |
| Portable native composer v1 | 4 | 0 | 0 | 0 | 0 | 4 |
| Portable native composer v2 | 4 | 2 | 2 | 1 | 1 | 2 |
| Portable native composer v3 | 4 | 4 | 4 | 4 | 0 | 0 |

The initial text/speech phase also contains two quote-only client credit blocks. Both remain offered with unknown admission and zero job POSTs. In image/video, an unsupported seed prevented the last planned video from reaching quote/admission. Portable v1 retains its scoped-GET preparation failure. Portable v2 retains its unexpected-origin browser failure and the unoffered second wave. These are part of the campaign denominator, rather than successful model attempts.

The burst accepted six text jobs and two speech jobs and rejected two other text admissions. All eight accepted jobs completed. The six successful text jobs took 70.47–166.02 seconds from client offer to observed terminal state. Their observed P95 was 166.02 seconds; the sample does not establish a production tail. The independently reported text/speech/media profiles must not be pooled into one model SLO.

The first image took 5.40 seconds and the native720 video took 377.75 seconds end to end; a later image took 3.39 seconds. Portable v3 completed both text tasks and native 10-second instrumental and 20-second lyric-bearing songs through the ordinary composer. Its two text observations were 11.18 and 14.54 seconds and its two song observations 6.67 and 8.44 seconds. These small fixed fixtures do not reproduce the design's representative long-context/output-token workloads or qualify its target latencies.

The separate CPU live-research phase has **two accepted partial reports**, taking 8.08 and 11.14 seconds, with 80 customer credits settled for each. It used extractive research with no LLM inference or GPU allocation. Runtime/checkpoint pins remain null; a strict exception requires matching, complete, closed CPU-only execution leases before the reporter accepts unavailable model pins. The partial reports are not counted as completed native jobs or quality successes.

## Measurement and economics

[tools/performance_web.mjs](../../tools/performance_web.mjs) provides the reusable normal-web workload runner. [infra/performance_report.py](../../infra/performance_report.py) and its [contract/runbook](../../infra/PERFORMANCE_REPORT.md) join private browser timings, canonical states, quote pins, recorded execution leases and hardware observations. The input remains closed and preserves the complete plan, exact POST counts, admission outcomes, partial results and censored observations. Each profile/phase retains separate latency and reliability statistics.

These particular reports use direct read-only snapshots from the owned staging PostgreSQL instance, checked against its custody and system identity. They are not authenticated Staff exports. The offline report distinguishes logical request/GPU reservation intervals from CUDA kernel execution, and sampled GPU electricity from whole-node energy, PUE and billable cost. NVML cumulative counters cover their actual saved observation windows; they are not interpolated into exact per-phase or per-request energy. Power samples are clipped only within their demonstrated clock/coverage window.

Original failed collectors are retained beside the corrected offline collections. The repairs reconcile supported plan schemas, authoritative token totals, late media timestamps and the strictly evidenced CPU-only pin case. They reuse the original browser observations without generating replacements, promoting unknown outcomes or hiding preparation failures. Invalid first-output timestamps are withheld rather than moved to invented times. Failed collection attempts are not additional model requests or passing workload samples.

A separate short native speech process yielded a **posthoc** Kineto measurement of 0.448697575 GPU-seconds across 76,145 CUDA kernels. The original 169MB profiler finalizer failed; it remains failed. Two earlier extraction failures are retained. A bounded extraction scanned 607,619 source events and produced a 6.18MB selected-event derivative with source and derivative hashes. This later measurement is not an original-profiler pass and is not attributed to a browser request or a batching-engine request. The [public kernel projection](../../artifacts/verification/performance-quality-deployment-20261203/kernel/posthoc-speech.json) must preserve that distinction.

Actual fiat cost, landed cost per successful task, TCO, node/PUE energy, per-request batched-engine kernel time and 80-/152-GPU fleet capacity remain unknown/unqualified. Planning tariffs, customer credits and reservation wall time are never substituted for those measurements. Contracted overflow, invoices, utilization allocation, representative load and fleet recovery still require their own evidence.

## Quality and accessibility findings

The accessibility browser run at source `8af6475a8aacfbfdfaed7a4835990976cca7fdc8` passed 18 automated checks across three widths and two in-app text sizes, with 12 axe scans and no recorded automated failure. It exercised composer/Staff keyboard-focus paths and reduced-motion preference. These observations do not establish human screen-reader participation, browser-native zoom, native mobile accessibility or WCAG conformance.

Text review has three signed **AI** observations and zero human observations. It exposes task failures instead of treating a signed agent score as human gold. The bounded review/export machinery in [ml/quality_review.py](../../ml/quality_review.py) and the domain audit tools support reproducible packets and independent annotations; the present unpaired pilots do not qualify model quality or production promotion.

Research checking found 40/40 retained quotations mechanically supported by the retained source text. That result did not establish relevance, coverage, contradiction handling or report quality. The NWS report included eight off-topic NASA claims; both requested reports remained partial, with repetition/coverage defects and zero independent human or source-transport observations. The original defective reports remain in the quality evidence. The curated source-selection correction is source-tested; **a fresh browser canary and quality reassessment remain pending root execution**.

Eight media artifacts passed a separate CPU-only full-decode/mechanical probe, with no NVIDIA allocation and zero human observations. That confirms technical decoding, declared properties and source-byte stability, not image/video fidelity, listening quality, intelligibility or audiovisual synchronization. The new original lyric fixture has four lines and 24 words; no human listening, lyric-order or timing judgment was performed. See the [media audit](../../services/workers/media/evaluation/audit.py) and [research audit](../../services/research/audit.py) for the separate evidence requirements.

## Local recovery and deployment implementation

The nonce-owned PostgreSQL17.6 drill passed real LUKS2/ext4 storage, TLS1.3 `verify-full`, UTF8 SQL identity, wrong-key rejection and a clean cold close/reopen of the original encrypted filesystem. SQL and cluster-identity hashes matched after reopening. PGDATA/WAL were on the encrypted mount; the exact owned loop/mapper/container/network were cleaned up, with foreign loops preserved. This used an explicitly selected, nonprivileged local AppArmor mount profile, no NVIDIA devices and direct dm-crypt volume-key transport. Earlier build/configuration/SQL_ASCII failures and the default-profile/kernel-keyring block remain failed/blocked. This is a local cold-reopen result, not cloud storage, crash/failover, regional RPO/RTO or managed-KMS qualification. Reproduce only through the guarded [encrypted PostgreSQL drill](../../infra/ENCRYPTED_POSTGRES_DRILL.md).

A separate encrypted application-dump restore recovered the 29-job owned staging snapshot with matching table counts, zero unbalanced journals, zero wallet projection drift and no missing job pins. It did not mutate the source database. The native-registry custody roundtrip encrypted 308,419,155 bytes across 23 entries in 35.57 seconds, preserved the source and restored 30 previously allowed subjects as DENY. Recovered admission is paused and releases remain retired with serving disabled; no recovered runtime was started. The [native registry recovery runbook](../../infra/NATIVE_REGISTRY_RECOVERY.md) describes that authority boundary.

Managed deployment gates are now implemented rather than represented by an always-false storage placeholder. The [RDS verifier](runbooks/database-storage.md) requires actual exact-instance RDS encryption metadata, a pinned customer KMS key and the same current verify-full TLS hostname/port/backend session. The managed-keyring path uses hardened workload credentials and wrapped data keys. Missing configuration, unsupported credentials, unsafe endpoints or failed provider/session checks fail closed. Neither feature was qualified against an authentic supplied AWS deployment in this campaign.

Recorded validation includes 516 focused CPU tests and 52 real owned-PostgreSQL regressions. Eight signed-payment fixture HTTP tests, previously explicitly skipped without their fixture prerequisites, subsequently passed against the isolated staging API. These are signed synthetic issuer/store/webhook contracts, not authentic Stripe, Apple, Google or supplier transactions. Overlapping earlier batches are retained separately and are not added into an inflated test total. The final 646-web-test/build repeat and final source audit remain pending root closeout.

## Concrete work still required

1. Complete the final main-app/native canaries, fresh corrected research/quality run, source manifests and independent service/GPU/ledger/cleanup comparison. Preserve any new failed or partial outcomes.
2. Obtain independent human/locale/listening/accessibility reviews with approved representative corpora, complete task/quality/safety denominators and independent citation/contradiction/coverage evidence. Current mechanical or AI-only observations cannot fill these gates.
3. Configure approved authentic identity/payment/provider sandboxes, a finance-owner policy, qualified moderation and workload IAM/managed secrets. Exercise the implemented external paths with their real callbacks, revocations, retention and deletion rules; preserve actual vendor charges separately from credits.
4. Supply approved managed database/KMS resources and run the session-bound proof, key/secret recovery and deployment drills. Add actual invoices, cost-allocation/node-energy provenance, contracted overflow and representative multi-host/fleet load before making economic, SLO or fleet claims.

No section of this report declares all user performance, quality and external/deployment requests complete. The evidence deliberately retains the remaining gates and the failures that shaped the implementation.
