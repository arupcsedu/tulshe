# Remaining CPU/backend execution — November 24

Seven tasks in this wave have completed their stated local acceptance. Product
source is `d84675b1f2dbe1d37dcb3f07c9ab713676610757`. The first integrated push
`466cef3` failed one backup compatibility check after 3,842 Python passes and
seven expected skips; web/browser stages were not reached. The corrected
following metadata push requires its own complete hosted check. Earlier `b659b45`
[passed hosted CI](https://github.com/arupcsedu/tulshe/actions/runs/45486275141)
with 3,573 controlled Python cases, 428 web tests and eight Chromium tests; that
success belongs to its exact source.

| Order | Completed task | Bounded evidence |
| --- | --- | --- |
| 1 | Staging input validation | `3cb2f7e`: namespace, region, storage-class and Vault authority validation. Owner 96 tests and 43 independent checks pass. Pure renderer/CLI behavior; no applied Kubernetes or Vault qualification. |
| 2 | CPU model HTTP and proxy lifetimes | `48ed470`: nonqueued admission, bounded request reads/writes and proxy connection/idle/total deadlines, preserving active generation and purge until actual return. Owner 98 focused cases and 82 independent HTTP/TCP cases pass. A real cached CC0 CPU model/API/Chromium journey passes 13 milestones, with two generations/18 output tokens, one ordinary 20-credit settlement, foreign denial and purge. Its raw policy-guard failure is retained; 19 independent file-only reconciliation checks pass. |
| 3 | Account archive boundaries | `cf16b9a`: seven browser milestones pass with interrupted/resumed 20 MiB upload, 25 encrypted assets/500 MiB account ZIP, canonical rejection at 26 assets/520 MiB and two 260 MiB project ZIPs. No generation or financial effects. The raw lowercase Docker absence-classifier failure is retained; 26 exact decoder names are independently confirmed absent, and 24 classifier controls pass after `92112ae`. |
| 4 | Maximum supported editor composition | `64b598e`: 16 clips, 100 captions, 180 seconds and 1080p. Eight browser milestones pass through saved/reloaded revisions, seven invalid-input checks, actual MP4/WAV exports and cancellation. Independent full decode verifies 4,320 video frames, all 17,280,000 audio samples exactly, 16 corner markers and three caption windows. Two five-credit settlements and one five-credit release leave zero holds. Audio exports retain caption metadata with no burned-in claim. |
| 5 | Staging plaintext scratch | `b2b7be3`: mount memory at `/dev/shm`, create the application's private child and allow 1 GiB for the supported account-export envelope. All 98 renderer cases pass, including two new checks over all nine profiles. The declared single-export scratch bound is 656 MiB. This does not qualify aggregate RSS, concurrency or a deployed cluster. |
| 6 | Webhook body admission | `6cee1af`/`d311fe2`: enforce existing byte caps while streaming and one ten-second total read deadline. All 39 pure cases and 14 actual HTTP cases pass. Both routes reject declared/chunked overflow before complete body/EOF, stall/trickle return 408 at about ten seconds, disconnects become inactive and raw authentication bytes remain intact. All nine business guard counters stay zero; owned process and listener are removed. |
| 7 | Registry custody source compatibility | `d84675b`: accept the exact legacy four-file and current five-file signed serving snapshots for encrypted backup/restore. Preserve strict source/initializer checks and normalize known registry integrity errors to the custody boundary. Twelve custody cases plus 98 overlapping CPU transport/source cases pass with stable hashes. No model execution or main database access. |

Counts above have different denominators; owner, independent and hosted cases
may overlap and must not be added as distinct product requirements. The new
model, archive and maximum-editor campaigns are separate local browser journeys;
they are not additional claims about the existing eight hosted Chromium tests.

The full `466cef3` hosted run exposed a real integration gap: early signed-code
validation raised a registry error before the custody layer could return its
expected error. Review also reproduced rejection of a valid new five-file
release by the old backup allowlist and three-file digest. The repair uses the
authoritative closed-source validator, retains legacy compatibility and inert
package-initializer checks, and keeps unknown programming errors distinct.
Actual encrypted roundtrips preserve both formats and restore cold. The failed
run and its verified source/artifact/cleanup proof remain recorded separately;
its 318 new renderer/transport/webhook cases all passed.

The CPU source change includes the shared transport in new signed source
closures. Legacy public/private closures retain explicit compatibility without
being credited with new transport bounds. Existing signed releases, keys and
old model cells were preserved. No private corpus was trained, no new public
model was promoted and no GPU workload was started.

The model journey's raw overall failure arose because the original immutable
guard included a separately refreshed signed policy. All 16 immutable source,
manifest, adapter, routing and state files remained identical. The corrected
guard observes policy separately. Independent reconciliation verifies two later
signed policy observations that differed only in expiry; the original pre/post
body delta and the specific writer PID were not proved. No model rerun was used merely to replace that failed receipt.

The archive journey's raw overall failure arose from an exact cleanup diagnostic
using lowercase `no such object`. The repaired classifier still requires a
failed inspection, an empty Docker JSON list and one diagnostic naming the
exact owned container. Read-only reinspection confirmed all 26 recorded names
absent; uploads and exports were not repeated for this reconciliation.

Earlier editor preparations and failed acceptance attempts remain recorded:
wrong fixture entry, invalid quote endpoint, same-value format selection,
PNG encoder thread exhaustion and incorrect WAV caption mode. The last two
findings produced a bounded sampler correction and the real caption-mode fix.
Final acceptance passed in 231.546 seconds with source stability, independent
media hashes and owned cleanup. Ten focused codec cases also pass against an
explicitly owned isolated PostgreSQL instance and preflighted tools.

An earlier focused codec test invocation accidentally used the default main
database before failing tool setup. It inserted four empty test workspaces and
four empty projects. Exact-ID, timestamp and reference checks preceded removal
of only those eight rows; an independent read-only review confirmed all eight
absent and 31 scoped reference counts zero. No user assets, jobs, balances or
journals were changed. The original ten setup errors and cleanup evidence are
retained. Later database-bearing acceptance used explicit owned databases and
tool preflight.

Published evidence lives under
[`cpu-http-bounds`](../../artifacts/verification/cpu-http-bounds/),
[`account-export-envelope`](../../artifacts/verification/account-export-envelope/),
[`editor-envelope`](../../artifacts/verification/editor-envelope/),
[`staging-renderer`](../../artifacts/verification/staging-renderer/) and
[`webhook-body-bounds`](../../artifacts/verification/webhook-body-bounds/) and
[`registry-custody-closure`](../../artifacts/verification/registry-custody-closure/).
The original and failed private receipts remain under ignored `.data/` folders;
large inputs, ZIPs, weights, keys and raw credentials are not published.

## Remaining execution gates

1. Push this reviewed integrated source and verify its exact head through the
   full existing backend/web/eight-browser workflow, preserving logs, artifact
   digests, source manifests, accounting, Temporal and cleanup evidence.
2. Refresh only the owned backend services at zero active work after that check;
   preserve current model/profile flags, keys and signed releases. Do not copy
   mutable model source into live processes before stopping those processes.
3. Continue the prepared native fixed-JSON check when a fresh census establishes
   sufficient free memory on physical A100 0 or 4. Both currently have unrelated
   allocations; no other GPU or foreign workload is authorized.
4. Supply actual reviewed search/source profiles, compatible media/trainer
   components and rights, LTX access, payment/provider accounts and finance
   policy, managed platform identities, independent human reviewers and fleet
   capacity before their dependent campaigns. Actual per-attempt kernel time
   and authentic fiat rates remain unknown.

The complete audit remains 193 rows: 145 implemented, 47 partial and one
superseded. The partial count comprises 32 base requirements and 15 dependent
scenario rollups. This wave adds bounded evidence and fixes confirmed defects;
it does not grant production eligibility. iOS/Android-dependent acceptance
remains excluded. The prior main-service runtime observation is explicitly
dated; these local campaigns do not pretend that a new main deployment already
occurred.
