# November 23 recursive backend/web execution

Product candidate: `cc648ca9e5f89ac342aedfdca54d5e268d7c4fc1`. This packet implements three concrete source
gaps found during the remaining-work review: project asset pagination and older
source hydration, current GPU0 dedicated-cache provisioning, and a staff web view
of sanitized GPU deployment observations. The ordinary cold-profile controller
also received a fail-closed fault-directory fix.

The repository is now private at [arupcsedu/tulshe](https://github.com/arupcsedu/tulshe),
with authenticated Git access and `origin` configured. An actual hosted push
workflow passed on the earlier `c02cdc4` source. The current integrated CI status
is recorded in the GitHub section below; that earlier result is not attributed
to the new source.

## Features completed in this packet

| Feature | Resulting backend/web behavior | Verification |
| --- | --- | --- |
| Project assets beyond the first 100 | Scope-bound continuation exposes all authorized pages; equal timestamps, deletion and newer inserts retain stable progress. Saved timeline clips and older master audio hydrate beyond the first page, and conditioning choices can use older authorized assets. | [Independent API/browser receipt](../../artifacts/verification/project-asset-pagination/independent.json): 17 API cases and actual Chromium with 237 synthetic metadata assets. Browser leaves 0 jobs/reservations/held credits; these fixtures do not claim uploaded-byte or model qualification. |
| Dedicated caches under the two-A100 policy | Current provisioning uses physical GPU0, checks pins/names/ports/network before evicting healthy owned peers, fences admission during transitions and preserves GPU4/foreign workloads. Fresh proof/registration binds the GPU0 wrapper. Scoped retirement/destruction reconciles lost acknowledgements and preserves faults. | [Owner regression](../../artifacts/verification/two-a100-cache/provisioning-20261123.json): 515 passes, including 41 new transition cases. [Independent packet](../../artifacts/verification/two-a100-cache/independent-final.json): 52 passes, including 43 cache cases and 9 controller fault cases. No live GPU/cache registration occurred. |
| Staff GPU status through the web BFF | Staff can request a GET-only, sanitized deployment observation through the existing durable action boundary. Cancellation and changed staff authority prevent publication. The panel shows observation age and stale/unknown states. It does not start/stop models or claim model readiness. | [Independent authority/collector/API receipt](../../artifacts/verification/gpu-deployment-web/independent-api.json): 47 passes. The owner 35-case subset and 6 rendering checks overlap that packet/current web suite. |
| Fault-directory inspection | Unreadable, aliased, non-directory, oversized or poisoned controls fail closed before ordinary model activation. Cache cleanup may destroy its attested own cell while retaining existing readable faults. | [Controller regression](../../artifacts/verification/two-a100-cache/controller-regression.json): 45 passes; independent fault cases are included in the 52-case packet above. |

The [independent Staff browser campaign](../../artifacts/verification/gpu-deployment-web/browser-20261124T042249Z-c0feef.json)
passes one actual Chromium journey with seven acceptance checks on clean
`cc648ca`, including lost-ack recovery, staff access, stale snapshots and failed
refreshes. A separate [running-app web proof](../../artifacts/verification/gpu-deployment-web/main-live.json)
uses the real privileged collector and records both allowed devices stopped and
blocked by foreign allocations, with no generation or model starts. The
[scoped deployment check](../../artifacts/verification/recursive-20261123/deployment.json)
confirms the API/API-S3/admin-worker reload, migration 034, healthy HTTP and all
15 managed services, with zero active work/held credits and unchanged GPU/foreign
start times. [Current-state observation](../../artifacts/verification/recursive-20261123/current-state.json)
retains its own timestamp; it does not promise future readiness.

The original unreadable-directory failure is preserved in
[the independent finding](../../artifacts/verification/two-a100-cache/independent-finding-fault-directory.json).
Initial staff cancellation-publication and browser-harness findings remain in
their own receipts. Corrected runs retain their exact source hashes and scopes.
Overlapping owner, independent, unit and integration totals are not added.

## Contracts and local integration checks

[Current web checks](../../artifacts/verification/recursive-20261123/web.json)
pass the production build and **323 unit tests in 14 files**, with unchanged
before/after source hashes. [Portable contracts](../../artifacts/verification/recursive-20261123/contracts.json)
pass **282 roundtrips**, with 94 current and 85 previous-consumer snapshots per
language; 98 schemas are validated. These TypeScript/Kotlin/Linux Swift checks
are separate from native application SDK, device and storefront acceptance.
[Migration compatibility](../../artifacts/verification/recursive-20261123/migrations.json)
passes six prior-schema prefixes through migration 034.

The CI runner now enables the existing **11 backend PostgreSQL push cases** on
its disposable database. [The targeted coverage receipt](../../artifacts/verification/github-ci/push-postgres-coverage.json)
records 38 passes: 27 isolation guards plus 11 database cases, with scoped teardown.
It uses fake APNs/FCM transport and grants no real push-delivery qualification.

## GitHub and hosted CI

The first observed hosted **Push CI / Backend and web (CPU)** run passed at
`c02cdc476218354ccf11abda2c3789f1668b7e87` using Python 3.12.12 and Node 22.23.5:
**2026 Python passes, 18 skips, 7 deselections; 22 public journeys; 305 web units and
build; 2 Chromium checks**, plus its recorded contracts, migrations and 53 audit
checks. See [the hosted receipt](../../artifacts/verification/github-ci/hosted-c02cdc4.json)
and [actual GitHub run 45321175863](https://github.com/arupcsedu/tulshe/actions/runs/45321175863).
The subsequent PostgreSQL push-test binding was committed as `d750d07`.

**Integrated-source CI passed** on `6e5e3927ba29f41f475f369537cb9250b8d75e2a`:
2,188 Python passes, 7 skips and 7 deselections; 22 public journeys; 323 web units
and build; 2 Chromium checks; 98 schemas, six migration prefixes and 53 audit
checks. All 11 newly enabled PostgreSQL push cases passed. The [source-bound
receipt](../../artifacts/verification/github-ci/hosted-6e5e392.json) records
unchanged source hashes and owned teardown; [actual GitHub run
45327227527](https://github.com/arupcsedu/tulshe/actions/runs/45327227527) passed.
The workflow retains all-ref push/PR triggers without path filters or
cancellation. Follow [publication and push instructions](github-publication.md)
and [CI scope/reproduction](github-ci.md). Later fixed JSON work has its own
[November 24 report](fixed-json-20261124.md) and exact-source checks.

## Runtime state and supported scope

Tulshe remains restricted to **A100 0 and A100 4**, with one loaded cold profile
per device. The twelve canonical profiles and original backups remain configured
as previously recorded. The unrelated `ragbench_engine` allocation still blocks
fresh model activation and is retained. No GPU model was started by these new
feature packets. Use [the two-A100 controller](two-a100.md) only when its normal
memory, foreign-allocation, active-work and fault checks permit activation.

The new Staff panel displays a **dated deployment observation**. It labels an
observation stale after five minutes and handles an invalid/future clock as
unverified. A running-container count, an absent deployment fence or a recent
refresh does not establish authenticated model readiness, output validity or
quality. A cancelled or unauthorized refresh leaves the previous observation
dated; the browser receives sanitized fields rather than worker credentials.

The [current 193-row requirement matrix](../../artifacts/verification/requirements/current-requirements.md)
retains **145 implemented, 47 partial and one superseded** classification. The 47
partial rows comprise 32 base requirements and 15 dependent scenario rollups.
The three source fixes do not turn their broader qualification requirements into
passes, and no route is promoted to production eligibility. The old 45-partial
audit remains a historical record. iOS/Android-dependent acceptance is excluded
from this backend/web task.

## Actual remaining source and acceptance work

The remaining queue includes source features; it is not limited to credentials:

| Requirements | Remaining feature or engineering work | Separate acceptance needed |
| --- | --- | --- |
| I1.structured, I2.structured; SCENARIO.LLM-01 | The later [fixed JSON packet](fixed-json-20261124.md) connects one default-off answer-json-v1 preset through public quote, full-request tokenization, whole-result publication and web display. Arbitrary schemas, tool-result/reasoning modes and broader SGLang public integration remain open. | Exact model/tokenizer/template/parser profiles and representative schema/tool/quality/latency corpus; no public activation inferred from fixtures. |
| I4.synthesis; GATE.research; SCENARIO.RESEARCH-01 | Full general-web report synthesis and semantic support/contradiction/independent corroboration remain beyond the current bounded extractive/quoted reports. | Approved source/search policy, actual source/runtime execution and independent support/coverage/freshness labels. |
| I2.research27b | Resolve the exact FP8 scheduler/first-forward failure and finish supported public 64K integration/qualification. Existing private BF16 mechanics do not enable that public profile. | Available allowed GPU, one complete authoritative stream before wider measurements, exact pins and representative workloads. |
| I3.av, I3.audio-video; GATE.video; SCENARIO.MEDIA-02 | Separately supported native 720p/1080p and LTX component/runtime paths remain incomplete. Existing upscaled720 engineering output is a distinct preset. | Compatible architecture/runtime, LTX access/license where applicable, actual output/yield/latency and human audiovisual assessment. |
| I6.media-training, I6.private-adapters | Broader private adapter serving and approved modality training/full-state resume remain incomplete beyond the original CC0 CPU proof and bounded ACE mechanics. | Reviewed compatible trainer/base/runtime, namespace rights, independent evaluation and human/safety acceptance. |
| EXECUTION.gpu-reservation; SCENARIO.ECON-01 | Integrate per-attempt GPU-time attribution and delivered-cost accounting. Existing process-window samples and opt-in local kernel tooling do not meter remote batched requests. | Actual allowed-device measurements, failed/cancelled denominators, approved actual rates and representative fleet/vendor costs. |

External supplier/payment/store accounts, finance exceptions and current fees,
managed identity/KMS/encrypted-database deployment, human accessibility/locale/
music/lip-sync/moderation review and representative fleet/site-recovery campaigns
retain their stated prerequisites. Native iOS/Android SDK/device/store/push
acceptance remains outside this pass. Their absence is recorded separately from
the source-feature work above.

The integrated three-feature push is verified. Continue from the later fixed JSON
packet and remaining bounded source work; execute real qualifications when their
named prerequisites exist. Cache activation/proofs follow [the current GPU0 runbook](runbooks/dedicated-text-cache.md).
