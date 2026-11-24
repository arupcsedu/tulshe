# Dispatch regression namespace isolation — November 24

Source `7c518d698416e9cf465053937f180dc8a0b5098c` isolates the dispatch regression
in a uniquely registered Temporal namespace. The one-case actual PostgreSQL/SDK
regression passes with a real default-namespace interactive worker present.
Production application, MCP, browser fixture, uploader, public contracts, SDKs,
migrations and runtime configuration are unchanged by this follow-up. Its exact
new pushed head still requires hosted CI.

The earlier [queue-fixture and diagnostic repair](calculator-ci-repair-20261124.md)
remains intact. Its push `dd9fa6c` is checked separately by
[run 45468236525](https://github.com/arupcsedu/tulshe/actions/runs/45468236525).
That source's result cannot qualify this namespace isolation change. The prior
failed `8c388cd` receipt and original failed browser captures remain preserved.

The negative control deliberately exercises the former unrestricted relay, whose
queue is `tulshe-interactive`. Hosted CI already starts an interactive worker in
the default namespace. A unique positive-path queue alone therefore cannot keep
the negative control from that worker. This was a source-reviewed isolation gap;
no failure of the still-running `dd9fa6c` run is invented.

The test now registers `qa-calculator-dispatch-<uuid>` with one-day retention,
verifies registration through the actual SDK, and binds both workflow clients and
exact-ID disposal to that namespace. Their actual histories still prove the
corrected private queue, reject the old interactive queue, and contain zero
activity scheduling or inference. Real API admissions reserve 40 synthetic
credits; the test invents no settlement or refund before disposable schema
removal. Namespace records are removed with the owned test server.

For local verification, a separate default-namespace `TulsheJob` probe schedules
one harmless counter activity. Its completed history proves an active default
poller. The final committed-source regression passes one case in 2.707 seconds,
with 1,894 source hashes and three installed SDK hashes unchanged. Both private
workflows close by exact-ID termination, while the default counter stays at one.
Independent history/poller observation confirms zero private activities and no
cross-namespace consumption across 387 observations. These are bounded correctness
observations, not resource, model-quality or performance qualification.

| Evidence | Scope |
| --- | --- |
| [Namespace regression](../../artifacts/verification/calculator-namespace-repair/namespace-regression.json) | One source-bound real PG/API/SDK case, private namespace and exact-ID closure |
| [Independent control](../../artifacts/verification/calculator-namespace-repair/independent-control.json) | Both actual private histories, active default poller and unchanged counter |
| [Default probe](../../artifacts/verification/calculator-namespace-repair/default-probe.json) | One completed harmless activity establishes the control worker |
| [Cleanup](../../artifacts/verification/calculator-namespace-repair/cleanup.json) | Exact owned worker, PostgreSQL/Temporal, volumes and network disposal |
| [Integration](../../artifacts/verification/calculator-namespace-repair/integration.json) | Only the regression test changes; prior app/browser/uploader proofs retained |
| [History](../../artifacts/verification/calculator-namespace-repair/verification-history.json) | Provisional versus committed runs and the source-reviewed default-worker gap |

The prior 17 calculator/14 MCP actual CI-wrapper milestones and 291 CI/contract
safeguards remain source-bound to their unchanged implementations; they were not
repeated as new namespace proof. Every normal push still runs the full backend,
web and Chromium workflow. The final exact-head result is a separate gate.

The 193-row matrix remains 145 implemented, 47 partial and one superseded.
Only physical A100s 0 and 4 remain configured; unrelated allocations and disabled
native/provider activation are preserved. No application restart or GPU action
is required. Native, external, source-policy, human, managed platform, fleet and
actual kernel/fiat prerequisites remain separate; iOS/Android-dependent acceptance
stays excluded. See the [execution queue](execution-queue.md).
