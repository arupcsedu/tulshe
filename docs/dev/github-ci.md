# GitHub push verification

## November 24 MCP browser Node resolution

The [MCP browser Node repair](ci-node-runtime-repair-20261124.md), source `88278aa`, uses the pinned Node runtime from PATH with an existing local fallback. The previous push passed 3,559 Python cases, 428 web tests, seven Chromium cases and calculator histories, then failed before MCP browser startup on its checkout-only Node path. The corrected local MCP wrapper and 357 CI/contract safeguards pass. The next exact pushed head still requires full hosted verification. Application/MCP service code and the two-A100 policy are unchanged; earlier notices are dated snapshots.

## November 24 pinned CI tool acquisition

The [pinned CI tool repair](ci-bootstrap-repair-20261124.md), source `aa61d41`, passes 343 local CI/contract safeguards and an actual clean-checkout download/cache check. The namespace push failed during upstream FFmpeg download before tests; the prior calculator repair failed one default-namespace regression control, now isolated. Both completed failures are preserved. The next exact push requires full hosted verification. Application/MCP bytes and the two-A100 policy remain unchanged; earlier notices are dated snapshots.

## November 24 dispatch regression namespace isolation

The [namespace follow-up](calculator-namespace-isolation-20261124.md), source
`7c518d6`, isolates both dispatch controls from CI's existing default Temporal
worker. One real PG/SDK case passes with an active default poller; independent
histories show zero private activities and an unchanged default counter. App,
MCP, browser and uploader code remain unchanged. The next exact source still
requires its own hosted result; earlier push outcomes stay separate.

Current November 24 repair source changes the calculator fixture and CI
diagnostic retention; application/MCP product bytes remain at `108a137`.
Hosted `8c388cd` [failed](https://github.com/arupcsedu/tulshe/actions/runs/45457601893)
at calculator after completed backend/web stages and six Chromium tests. Its
exact failed assertion was absent from the upload, and MCP browser was not
reached. The original failed receipt is preserved. The proven local fixture
queue race is fixed; the next exact repair push needs its own hosted check.

Actual calculator 17/MCP 14 wrappers pass locally in 48.9 seconds with 1,876
source hashes stable and independent campaign cleanup. Seven calculator and
six MCP diagnostic files were captured with matching hashes. Focused safeguards
pass 249 CI plus 42 contract cases. See the [repair report](calculator-ci-repair-20261124.md).

Source-bound browser wrappers now retain only the exact invocation's allowlisted
report/checks/diagnostics and API/worker/web/browser logs, on success and failure.
Files are capped at 4 MiB each; oversized files become labeled head/tail previews
and a manifest records sizes/hashes. Symlinks, nonregular files and another
invocation's directory are rejected. Keys, profiles, control files and runtime
data are excluded. Missing diagnostics are reported rather than invented.

## Historical MCP local pre-push status — November 24

Current November 24 local source is MCP product `108a137`; its exact next normal
push still requires hosted verification. The preceding calculator push
`4dbfbe6` [passed](https://github.com/arupcsedu/tulshe/actions/runs/45445093476)
with 3,302 Python tests, 428 web tests and seven Chromium journeys, including
seven closed calculator Temporal workflows. That run omitted 30 calculator
contract guards. Current default discovery and the hosted Python command now
include all 42 contract guards explicitly; no retroactive coverage is claimed.

## Workflow behavior

The [Push CI workflow](../../.github/workflows/push-ci.yml) runs the
**Backend and web (CPU)** check on every `push`, every `pull_request`, and manual
dispatch. There are no branch or path filters and no concurrency cancellation.
Commit the workflow before the first push; the first uploaded commit then has
the same checks as later pushes. Repository creation and account authentication
are described in [GitHub publication](github-publication.md).

## What the hosted check runs

An Ubuntu 24.04 GitHub-hosted runner installs pinned Python 3.12.12, Node 22.23.5,
the locked Python/npm dependencies, checksum-verified FFmpeg 7.0.2, and Chromium.
It builds the existing no-network CPU decoder image from its pinned public base.
No application, model or cloud credentials are needed. Official actions are
referenced by immutable commit IDs and the workflow token has read-only content
access; checkout does not retain Git credentials.

`tools/ci/run.py` starts its own pinned PostgreSQL, Temporal and S3-compatible
SeaweedFS services. It runs, in order:

1. Contract generation and validation.
2. The portable Python tests under `tests`, `services`, `ml`, `infra` **and
   `contracts/checks`**, with
   real PostgreSQL, two API instances, S3 single/multipart uploads, the offline
   decoder and the Temporal interactive worker. This includes backend/web
   authorization, billing, dispatch, cancellation, purge, exports, training and
   registry control logic, plus the two-A100 policy/controller unit tests.
   Push registration, token encryption, ownership, retry and lease-recovery tests
   use unique PostgreSQL schemas with a fake delivery transport. Their explicit
   test DSN is enabled only after the runner verifies database/root custody;
   inherited push test DSNs are discarded. No APNs/FCM delivery is attempted.
3. TypeScript/web production build and web unit tests.
4. Real prior-version PostgreSQL migration compatibility and the offline
   requirements/evidence consistency check.
5. Public editor and consumed-credit refund journeys with their own fixture
   encoding/research/interactive workers. These workers start after the earlier
   tests because ledger/fencing tests deliberately control their own dispatch.
6. Two Chromium checks against the real disposable API: one Create request,
   completed synthetic text history, exactly one 20-credit charge after reload;
   and task-dropdown, keyboard, narrow viewport and automated accessibility
   checks. The text output is explicitly a synthetic CPU fixture.
7. One additional fixed-JSON Chromium journey with five acceptance checks,
   its own UUID PostgreSQL schema, API, web and interactive worker. It proves
   same-key retry/reload, Unicode/HTML-safe JSON display/copy/history, cancellation,
   invalid-result suppression and tenant denial. Only the explicit synthetic
   fixture runs. The CI wrapper validates exact source/HEAD and zero native or
   command calls, checks schema absence and released ports independently, and
   copies its source-bound receipt into the uploaded report directory. Historical
   receipts remain unchanged. No receipt or forced timeout fails the stage with
   cleanup unverified; it never grants authority to kill unknown processes.

The next campaign is [public SGLang text/JSON](public-sglang-20261124.md): one
Chromium journey with 12 checks, an owned private HTTP fixture and independent
schema/three-port cleanup. It exercises seven jobs with exactly40 provisional
credits delivered and zero held, research credentials only, no JSON fragments,
no interactive fallback or retrieval/provider/model calls. Every normal push
runs this campaign after the original Chromium and fixed-JSON campaigns.

The [execution lease report campaign](execution-leases-20261124.md) follows
SGLang on every normal push. It creates seven actual CPU jobs and closed leases,
then verifies one recoverable six-row frozen staff report, real Next/Previous
pages and JSON download, unchanged credits, current staff step-up and complete
owned schema/process/two-port cleanup. The wrapper validates all12 milestone
checks and the exact canonical counts; GPU/model/egress/command calls stay zero.

The [outline JSON campaign](outline-json-20261124.md) follows the lease report
on every push. Its seven-job Chromium journey exercises both formats, lost-ack
recovery, copy/history, cancellation, invalid output and outline-only withdrawal
while answer/plain remain usable. The wrapper enforces four completed, one
cancelled and two failed jobs,80 charged/60 released/0 held, no JSON fragments
and no native/provider/egress/command/GPU/model calls. It independently verifies
source custody and released schema/process/two-port resources.

The [calculator campaign](calculator-tools-20261124.md) follows outline on every
push. It runs 17 browser milestones through the actual owned Temporal server,
real relay/API/PostgreSQL and shared calculator orchestrator. Seven workflows
close with one recovery timer and at least eight execution activities, while the
seven jobs retain40 charged/100 released/0 held,ten fixture model phases and no
intermediate output/native calls. The runner requires an explicit owned Temporal
address, rejects main 7233, and independently refetches closed workflow histories
to verify run/status, length-framed protobuf hashes, activity/timer counts and
schema/process/two-port cleanup. Independent real-server backend tests separately
verify SDK cancellation, missing held proof, uncertain-stage refunds and completed
checkpoint recovery. The existing three-argument native no-retry policy remains.

The [MCP session campaign](mcp-sessions-20261124.md) follows calculator on each
normal push. One Chromium journey has 14 milestones, using its own UUID
PostgreSQL schema, API/web/gateway ports, actual authenticated MCP 1.21.0 HTTP
clients, real provider bridge/ledger and a predetermined CPU-generated MP4 through
the offline decoder. Supplier HTTP is mocked. One completed and one cancelled
job retain two original supplier operations and exactly two submissions/settlements,
124 charged/124 released/0 held, one validated result asset and zero token events.
Active client disconnect, idle expiry and new-session recovery cannot submit
again or cancel a supplier as a cleanup side effect. Real vendor, paid, model,
GPU and Temporal calls remain zero in this fixture.

The wrapper validates source/HEAD, all 14 checks, operation/session identity
bindings, exact canonical counts, decoder metadata and raw resource evidence.
It independently verifies schema absence and released three-port resources,
owned SDK clients, gateway shutdown and sweeper cleanup. This bounds HTTP
session actors; it does not qualify total memory, arbitrary concurrent RPCs,
fleet capacity or real suppliers. Production `Runtime.call` remains in process.
The actual local wrapper passed 14 checks in 28.539 seconds with 1,847 source
hashes stable. Its independent local safeguards pass 229 CI and 42 contract
checks; these are separate from the still-pending exact new hosted run.

The runner records exact test counts, exclusions, configuration custody,
before/after source hashes, step-log hashes and service teardown in
`.data/ci/reports/result.json`. JUnit, build and scoped service logs are uploaded
as `cpu-ci-<run-id>-<attempt>` for seven days, including when a test fails. Runtime
keyrings, operator tokens, database volumes and the rest of `.data` are outside
the upload path.

## Explicit model and external boundaries

The hosted check does not activate GPUs or claim inference quality, throughput,
native output provenance, real supplier delivery or iOS/Android verification.
The GPU/live opt-in tests remain disabled and report skips where applicable.
The following test files cannot be meaningfully run from Git source alone and
are explicitly excluded, with their reasons recorded in every result:

| Test file | Missing dependency |
| --- | --- |
| `q10/test_image_api.py` | Healthy exact pinned native image worker, including quote/admission cases |
| `q15/test_native_text.py` | Healthy pinned Qwen worker and tokenizer |
| `q20/test_pretrained_release.py` | Original evaluated adapter/tokenizer and signed warm CPU releases outside Git |
| `q22/test_native_artifact_evidence.py` | Five original retained GPU-generated audio/video outputs outside Git |

Four `q26/test_rights_and_imports.py` cases also require the original warm registry
release; two `q17/test_live_research.py` cases require an enabled reviewed live
Wikipedia profile. Their exact node IDs are in `tools/ci/run.py` and the result.
The portable image/text admission, registry, rights, research and provenance
tests still run. The excluded original bytes are never replaced with generated
witnesses. These exclusions are separate work from the hosted push gate and do
not turn unavailable model or vendor qualifications into passes.

There is no automatic self-hosted GPU job. Running untrusted pull-request code
on the configured GPU server would give that code the server's privileges.
Physical two-A100 verification follows [the two-A100 runbook](two-a100.md), with
its normal explicit resource and runtime-health checks.

## Reproduce on a clean Linux checkout

Use a new clone or detached worktree, not `/raid/arup/tulshe` while it serves the
configured application. Linux x86-64, Docker daemon access, Python 3.12.12,
Node 22.23.5/npm, `curl`, `tar`, `make`, fonts and Poppler are required. GitHub
provisions these explicitly; the bootstrap installs locked dependencies, a
checksum-verified Compose fallback if needed, and the decoder. Allow public
package/image downloads and Docker storage for the disposable services.

```sh
git worktree add --detach ../tulshe-push-check HEAD
cd ../tulshe-push-check
sudo apt-get update
sudo apt-get install --yes python3-venv fonts-dejavu-core poppler-utils
bash tools/ci/bootstrap.sh
cd apps/web
npx playwright install --with-deps chromium
cd ../..
.venv/bin/python tools/ci/run.py
```

The runner rejects configured `.data/runtime-env.json`, symlinked `.data`,
`.venv`, `.tools` or `node_modules`, occupied ports and an existing Docker project
with the same label. It replaces inherited application/provider configuration
before any application import, then verifies its exact database/root paths
before using a database helper. Default loopback ports are 15432 (PostgreSQL),
17233 (Temporal), 15900 (S3), 18080/18081 (API), 15173 (web). The configured app's
ports are explicitly refused. For parallel independent checkouts, set distinct
`TULSHE_CI_<POSTGRES|TEMPORAL|S3|API|S3_API|WEB>_PORT` values and a fresh
`TULSHE_CI_PROJECT=tulshe-ci-<unique-suffix>` before starting.

Only processes created by the runner are stopped, and only its newly created
Compose project's volumes are removed. A failed diagnostic log collection does
not prevent teardown. Successful and failed tests leave a private local runtime
directory so their output can be inspected; after all owned processes and
containers have stopped, remove that checkout or its `.data/ci/runtime` before
rerunning. Never remove configured application volumes to resolve a conflict.

`--no-browser` is available for a focused local investigation. The GitHub workflow
always runs both browser campaigns. For a failed remote run, inspect the check and
download its scoped report:

```sh
gh run list --workflow push-ci.yml
gh run view RUN_ID --log-failed
gh run download RUN_ID --name cpu-ci-RUN_ID-ATTEMPT
```

GitHub controls exceptional delivery behavior such as account quotas and its
documented bulk-ref push limits. The workflow applies no repository-side filter
or cancellation. See the official
[workflow trigger reference](https://docs.github.com/en/actions/how-tos/write-workflows/choose-when-workflows-run/trigger-a-workflow)
and [workflow syntax reference](https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-syntax).

## Observed GitHub-hosted execution

The first [push run](https://github.com/arupcsedu/tulshe/actions/runs/45321175863)
passed on exact source `c02cdc476218354ccf11abda2c3789f1668b7e87` in the private
`arupcsedu/tulshe` repository. The actual runner used Ubuntu 24.04.5, Python
3.12.12, Node 22.23.5 and the successful Chromium system-dependency install.
It recorded 2,026 Python passes, 18 skips, seven deselections, 22 public journeys,
305 web unit passes, two Chromium passes, contracts, five migration prefixes and
53 requirements checks. All 1,563 source hashes were unchanged, every step-log
hash matched, and owned Docker teardown passed. The downloaded artifact ZIP
matches GitHub's SHA256 digest; see the [hosted receipt](../../artifacts/verification/github-ci/hosted-c02cdc4.json).

One additional skip compared with the earlier local run requires an exact
previously staged FFmpeg 4.4 runtime image. Eleven other skipped backend push
tests exposed a missing disposable test-DSN binding. The new binding has passed
those eleven real-PostgreSQL cases and 27 isolation guards without skips, with
all test schemas and owned resources removed; see the
[coverage receipt](../../artifacts/verification/github-ci/push-postgres-coverage.json).
The binding was integrated as `d750d07` and passed all 11 cases in the subsequent
[6e5e392 hosted push](https://github.com/arupcsedu/tulshe/actions/runs/45327227527).
That integrated run passed 2,188 Python tests, 22 public journeys, 323 web tests
and two Chromium checks, with six migration prefixes and all 53 audit checks.
See [its receipt](../../artifacts/verification/github-ci/hosted-6e5e392.json).
The newer [fixed JSON packet](fixed-json-20261124.md) adds the seventh stage above;
its exact pushed head needs its own hosted check. Historical receipts retain
their original source and denominators.


The first fixed-JSON [3553403 push](https://github.com/arupcsedu/tulshe/actions/runs/45334576679)
failed during Python collection: two verification files shared the bare module
name `test_api`. No tests executed in that phase. [The failed receipt](../../artifacts/verification/github-ci/hosted-3553403.json)
retains exact source, uploaded-log/ZIP hashes and owned cleanup. The package
marker and full-scope collection checks in the [fixed JSON report](fixed-json-20261124.md)
resolve that collision; each corrected pushed head receives a fresh full check.
