# Verification and qualification

Evidence is separated into D0 deterministic, D1 real local integration, D2 exact
hardware/native/sandbox qualification and D3 launch. Local passes grant no
production permission. The independent verifier did not write production fixes.

| Lane | Evidence / command | Qualification |
|---|---|---|
| Frozen OpenAPI + SDKs | `python tools/contracts.py --validate` | D0: 38 schemas, 12 fixtures, four exact price vectors and ordered SSE |
| Independent API / database | `python tests/verification/q0/run.py` with explicit URLs/DSN | D0/D1: auth/tenant/CSRF, wallet races, immutable journals, idempotency, purchase lifecycle, assets, worker recovery, OIDC and research; final report in `artifacts/verification/q0/` |
| Actual Temporal | `TULSHE_TEMPORAL_ADDRESS=127.0.0.1:7233` verifier lane | D1: duplicate dispatch acknowledgement yields one workflow, result and settlement |
| Actual S3-compatible store | S3-backed API + `TULSHE_S3_API_URL` verifier lane | D1: presigned upload, byte validation/sealing, cache eviction/fetch, overwrite race and revocation |
| Local media | independent worker-result tests + FFprobe/full FFmpeg decode | D1: real WAV/MP4 encode/decode and hashes; synthetic tones/test patterns, no speech/music/model quality claim |
| Tiny training/release | owner `ml.test_pipeline` + independent training cases | D0/D1: actual CPU gradients, exact resume, signed artifacts, canary/pin/rollback; no pretrained-model qualification |
| Private provider/MCP | gateway and real SDK protocol tests | D0/D1 simulator/protocol only; no paid vendor or approved production tool |
| Web | `npm run build`, `npm test`, `npm run test:e2e` in apps/web | React/TS build, state tests, browser integration and mobile axe evidence under apps/web |
| Android | pinned Gradle assemble, JVM tests and lint | Actual native build evidence under apps/android/evidence; emulator/device/store results recorded separately |
| iOS | XcodeGen + xcodebuild commands in docs/ux/ios.md | BLOCKED: macOS/Xcode runner unavailable; source and test targets only |
| GPU | infra/gpu harness + model compatibility report | Exact model smoke/metrics recorded independently; 4k/512 and 8k/2k serving/load/quality remain distinct |
| Snapshot/restore | `python -m infra.backup_restore` | D1 aggregate report under artifacts/operations; balanced journals, matching lots and pinned jobs; no regional DR claim |
| Full container build | infra/Dockerfile + container health smoke | Actual non-root CPU image build/PG health report under artifacts/operations |

Important verifier-found regressions have executable tests: admission after
entitlement revocation while blocked on a lock; partial allowance-first settlement;
empty journals; mislabeled MP3; old-plan refund after upgrade; concurrent upload
completion; unversioned S3 copy race; parser/null-content and cancelled prefill;
queued-cancel/scheduler lock order; token-equivalent dataset leakage; fabricated/private research sources; unknown
provider schemas; OIDC network failures; and one-time identity grant races.

For a final reproducible D1 run, start API 8000, S3 API 8001, PostgreSQL, Temporal
interactive worker and S3 service; stop the general CPU worker during recovery
tests, set the four environment variables documented in README and run Q0. Store
the tested source SHA and exit code. After any source fix, rerun affected tests
before refreshing the combined integrated report. Browser acceptance may run with
the CPU worker restarted after the verifier's worker-recovery lane.

Unresolved launch gates: Mac/native iOS, signed devices and push, storefront
sandboxes and current SKU policy, live OIDC account recovery/MFA, live provider
terms/MCP/vendor billing, live read-only search, actual media weights/quality,
pretrained SFT, measured target serving/load/failover, moderation, encryption/key
management, OTel/alerting, production privacy/retention and regional recovery.
These are open work items, not passing or skipped release gates.

The bounded GPU artifacts pin image/model/tokenizer/template/workload and actual
hardware measurements. Their initial harness did not capture the executing Git
SHA or execution-file hashes. They therefore establish recorded runtime smoke,
not a source-SHA-pinned qualification. A release campaign must capture those
source identifiers before execution; current source hashes cannot prove which
evolving harness revision produced a past sample.

Final independent integration: clean source `03f8023`, Q0 **141/141 passed**, zero skips/failures with all D1 dependencies enabled; independent Chromium **4/4 passed**. Evidence commit `43ae2f5`. The final handoff commits after that source contain documentation and evidence only.
