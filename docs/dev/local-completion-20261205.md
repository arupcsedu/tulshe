# Local implementation and acceptance — December 5, 2026

**December 10 follow-up:** [current local completion and remaining inputs](local-completion-20261210.md)
records the subsequent work. [Main-app 64K acceptance](public64k-main.md#main-server-acceptance-on-december-10-2026)
has passed on A100s 0/4, with the ordinary text model restored and 64K now
explicitly cold/preparable. The retired research capture was
[removed before expiry](../../artifacts/verification/local-completion-20261210/research-retention.json);
its earlier administrator-context blocker is resolved. Main now has 901 jobs,
40 migration rows and 655 available/0 held test credits. The dated results below
retain their original scope and outcomes; they are not a current deployment
snapshot. Complete kernel attribution, actual economics and the external
acceptances listed below remain unqualified.

This record separates completed local engineering from remaining external
acceptance. Physical A100s **0 and 4** are the only permitted GPUs.
The original 193-requirement brief remains incomplete; these bounded results do
not qualify production safety, independent human quality, actual costs or fleet
capacity. Hosted GitHub CI repair/waits remain skipped as requested.

The [sanitized summary](../../artifacts/verification/local-completion-20261205/summary.json)
records the completed bounded local results and final deployment checks.
Separate campaigns retain their own sources, denominators and failures.

| Local scope | Verified result |
| --- | --- |
| Native Temporal | Source `7f5d11f`: 8 normal-browser jobs, 7 original native attempts, 6 completed, 1 deliberately failed worker-loss case and 1 queued cancellation. Server restart, worker recovery, relay recovery and queue controls passed; 445 charged/120 released/0 held, no open leases or pending outboxes. Separately, source `4ebaef8` main selective text 9B/native 720p routing completed 2 jobs/2 native attempts,245 charged/0 released/0 held, without new grants. Legacy-history replay controls establish compatibility, not native qualification. |
| Ordered two-reference image editing | Corrected source `904b6de`/image `d817…`/source digest `d7bb…`: isolated ordinary success and lost **job-admission browser ACK** recovery each completed one native image; the latter recovered the same original body/key/job. One separate main 20-credit image canary passed. Full PNG decode, ordered original sources, expiry, encrypted storage, one inference and settlement were joined. |
| Cancellation and withdrawal | A separate 1024-pixel image was cancelled after scoped actual GPU 0 SM activity:0 charged/20 released, no output asset, native payload/scratch purged and closed lease. Direct CUDA synchronization was not independently observed; source synchronization-before-unlink and fresh idle/health evidence establish the stated drain scope. Both original source positions separately passed normal-UI withdrawal/access denial on older source `b3ee`, with no extra inference. |
| Maya Bengali speech | Source `4c06021`/image `b310…`: one profiled Ahana and one ordinary Anirban job passed native web, full WAV decode, encrypted storage, once-only 60-credit settlement and payload purge on GPU 4. Captured 245,194 kernel events have 3.541706609s recorded interval union; lossless/full-kernel coverage and actual cost remain unqualified. Ordinary mode had no profiling mounts/fields. See [the detailed report](maya-recorded-kernels-20261205.md). Earlier failed/unmeasured attempts remain excluded. |
| Cold-model preparation | Main source `7d5e38e` prepared the cold pair model and completed one image job for 20 credits (920→900). Its combined browser campaign subsequently FAILED before any text preparation because retained image inputs disabled Prepare. Only the completed pair prefix passed independently. Source `cfa6d1d` fixes Prepare to depend on model/session eligibility rather than generation draft validity; 4 actual mocked-browser cases and 816 web tests passed. The separate source `cfa6d1d` **text-only** continuation now passes: two same-key/body preparation POSTs recover one original operation/activation intent after withheld browser acknowledgment; real 9B health/catalog readiness and exactly one pair stop/text start are verified. No quote, job, upload, inference or money movement occurred; Alice remains 900 available/0 held. The original failed campaign is never relabelled or replayed. |

Writer-fenced key cutover passed its isolated staff-browser and independent SQL
proof on source `c7916d4`: prepare, original cutover recovery and newly authorized
cross-epoch rollback used 3 canonical phase operations/4 HTTP phase requests, with
0 credits/model submissions and no main DB changes. Step-up/CSRF/nonstaff/writer
denials were checked. Both ciphertexts/keys remain retained; authentic issuer,
managed KMS and global key retirement remain unqualified. The feature defaults
off and this fixture acceptance does not activate main cutover.

Original P4 lease extraction also passed: the genuine authenticated encrypted
backup was restored through memory/stdin into a separate owned CPU-only cluster.
One actual historical completed GPU 4 lease was joined to the original job,
quote/native body and pins and normalized without fabricated rows or inference.
New and old cluster identities remain separate; the restore resources closed.
Initial failed key/browser and lease-extraction attempts stay failed/preserved.

The original P4 offline 1.1 report now passed the independent CLI check:
245,194 recorded kernel events and 3.541706609s recorded union join the genuine
historical 97.527633s logical lease. These are separate scopes; full/request GPU
time and actual fiat cost remain null. The original input and empty historical
lease list were preserved, and only a new report input received the genuine
restored row. No native generation was repeated. See the
[public-safe original P4 report](../../artifacts/verification/local-completion-20261205/recorded-request-report.json),
SHA256 `3db42bfb74074f192e2b1c41e2a2654c95db67a6c60ace255af37c4c66ea929f`.

The fresh isolated encrypted-PostgreSQL V2 crash/load drill also passed at
commit `f1a7246`, script SHA256
`52112c589e8046c0b188f2d7e706ec341bb725b0a488d55378079bbde2eb994f`.
Four clients executed 32 original synthetic operations and 32 acknowledged
same-key retries with 64 once-only postings. The same PGDATA/cluster recovered
through WAL after the original postmaster was reaped; the old client disconnected,
the uncommitted sentinel was absent, TLS1.3/cold reopen passed and owned resources
closed with foreign loops preserved. This tests one PostgreSQL process crash,
not lost host power, storage failure, cloud/KMS or fleet acceptance. See its
[public summary](../../artifacts/verification/local-completion-20261205/encrypted-postgres-crash.json),
SHA256 `033c204c90233f6da2045bcc90542806c6958d3aee7db48542cd00d896b64f25`.

The first encrypted-PG attempt remains FAILED with its original receipts and
all backing/key bytes preserved. A separate [exact close-only reconciliation](../../artifacts/verification/local-completion-20261205/failed-fixture-close.json)
passed: its inactive mapper/loop, stopped owned container, empty network and helper
closed without restart, SQL or GPU calls. An earlier cleanup preflight refused
before any helper creation; its cause was not reconstructed and its original
claim/report remain preserved. V2 success never relabels or replays the failed drill.

| Task | What remains and what it depends on |
| --- | --- |
| 1. FP8 and public 64K | The [focused FP8 W8A16 completion and isolated public BF16 near 64K browser gates](fp8-public64k-native-20261126.md) passed. Public FP8, native FP8 activations, full-context FP8 and main 64K activation were outside that acceptance; unqualified profiles remain unavailable. |
| 2. Broader native coverage | [Registered schemas/tools/reasoning/cache and main activation](native-expansion-20261203.md), plus the bounded Temporal wave above, passed. Untested combinations stay unavailable. Authentic required-safety acceptance depends on task 8's qualified scanner/policy, rather than synthetic scanner results. |
| 3. Live research | Real NASA/NWS access and literal citation bindings passed within their declared partial-report scope. Semantic support, contradiction resolution, corroboration, coverage and report quality need approved unseen cases and independent reviewers; broader sources need approved access/retention rules. **Administrator process-visible execution context is required for retention cleanup by December 11, 12:44:52 UTC**, before 13:44:52 UTC expiry. The actual preflight is blocked; no timer/deletion is claimed. |
| 4. Advanced media | Supported 720p, documented 1088→1080 crop and supported image/reference profiles retain their bounded proof. LTX licensed access remains unavailable per the user. Exact unsupported native 1080/options are not enabled or replaced by cropped output. Perceptual/media/lip-sync quality requires approved material and independent people. |
| 5. Training/private models | [Qwen/ACE/FLUX fixture training, full-state 2+2 resume equivalence, evaluation and private serving](training-private-models-20261203.md) passed. Broader customer corpora/model profiles need rights/consent/retention-approved data, held-out criteria and budgets; arbitrary corpus import remains unavailable. |
| 6. Performance/economics | Existing representative two-card workload/latency/reliability/energy observations remain bounded. Genuine historical lease extraction and original P4 offline 1.1 recorded-observation reporting passed; logical allocation 97.527633s and recorded union 3.541706609s remain separate. Full request kernel attribution, actual invoices/rates, allocation policy, node/idle/failure/PUE accounting and fleet/SLO acceptance require separate evidence/infrastructure. Credits are never converted into operating cost. |
| 7. Quality/accessibility | Tooling and mechanical/browser checks are implemented. Independent text/research/image/audio/video evaluation, Bengali listening/lyric order, speaking-material lip-sync assessment and human screen-reader sessions await real reviewers, approved rubrics/data and actual observations. The user will arrange reviewers. |
| 8. External integrations/deployment | Local copy migration passed real AES/injected-KMS mechanics; isolated keyCAS staff-web/SQL acceptance passed; isolated encrypted-PG V2 crash/load acceptance and the separate failed-V1 resource closure passed. All 17 main services were refreshed with only040 added and all old data preserved. Authentic payment/provider/OIDC/moderation, managed KMS/secrets/encrypted managed DB/recovery need user-provisioned profiles/resources and finance policies. The user will provision them. Large-fleet acceptance needs separate infrastructure. See [required inputs](external-acceptance-inputs.md). |

Final-state verification passed at deployed source `7c33028c3ae770e1f7847b67c67b88092a0828f0`.
All **17 services** are healthy and all three HTTP readiness checks pass. Migration
040 is the sole schema addition,38→39, creating two empty tables. Every existing
row across57 public tables (61,951 rows) was preserved; a fresh final read also
matches the complete post-refresh snapshot. Main has899 jobs,1,265 quotes and252
fiat events; Alice remains900 available/0 held, with no new funding or generation.
Runtime and model-preparation inventory bytes remain unchanged. Text is active on
physical0 and native720p video on4; Bengali speech and key cutover remain disabled,
and main safety remains development mode. All campaign test stacks are closed.
The original `dec0` stash is preserved. The final documentation commit changes no
application code after the deployed source. See [refresh proof](../../artifacts/verification/local-completion-20261205/main-refresh.json)
and [final system check](../../artifacts/verification/local-completion-20261205/final-system-check.json).

A draft output path error briefly affected the first lease-restore failure report.
Its pre-read byte hash was restored and independently checked; inode/timestamp
continuity is not claimed. That attempt remains failed. Other retained failure
records keep their original outcomes and distinct qualification boundaries.

Reproduction commands and exact boundaries are documented in [model preparation](cold-model-preparation.md), [single-asset key cutover](../../services/api/KEY_ASSET_CUTOVER.md), [performance reporting](../../infra/PERFORMANCE_REPORT.md) and [encrypted PostgreSQL recovery](../../infra/ENCRYPTED_POSTGRES_DRILL.md). CPU regressions can be rerun with:

```sh
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest -q -p no:cacheprovider \
  infra/test_performance_report.py infra/test_recorded_request_observation.py \
  infra/test_encrypted_postgres_drill.py \
  tests/test_asset_key_cutover.py tests/test_asset_key_cutover_admin.py
```
