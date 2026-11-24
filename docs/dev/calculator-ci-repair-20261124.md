# Calculator CI queue repair — November 24

The calculator browser fixture now dispatches only the exact job returned by its
private queue remap. Fixture commit `5bb9d6a` fixes a reproduced admission/relay
race; CI commit `b44e9db` retains bounded diagnostics from isolated browser runs.
The deterministic real PostgreSQL/Temporal SDK regression, original 17 calculator
milestones, 291 focused safeguards and actual calculator/MCP CI wrappers pass.
Application and MCP product bytes remain at `108a137`. No main-service restart,
model activation or GPU action occurred. The next exact repair push still needs
its own hosted check.

## Failed hosted run and reproduced boundary

MCP metadata push `8c388cd`
[failed hosted CI](https://github.com/arupcsedu/tulshe/actions/runs/45457601893).
Its [original receipt](../../artifacts/verification/github-ci/hosted-8c388cd.json)
is preserved verbatim. Before the calculator failure, the runner passed 3,486
Python tests, the web build and 428 web tests, contracts, seven migration
prefixes, the 53-check audit, 22 public journeys and six Chromium tests. These
are completed stages, not a successful full workflow. All 42 contract guards
were collected in that run.

Calculator reached five of its 17 milestones. Its Temporal workflow closure
check did not pass; subsequent owned Docker teardown reported success. The MCP
browser campaign was not reached. The uploaded artifact did not contain the
calculator Playwright report or API/worker/browser logs, so it cannot establish
the exact failed assertion or underlying cause by itself.

An unchanged-source local replay exposed a fixture routing race, supported by
real PostgreSQL/Temporal history and 66 recorded snapshots. A job admitted after
the fixture's UPDATE-remap but before its unrestricted relay could be sent to
`tulshe-interactive`. The only fixture worker polled its unique QA queue, leaving
that job without a poller. No application defect or supplier behavior is inferred
from this fixture-only failure.

`relay_fixture_once` now returns and relays only the explicit job ID whose row
was remapped. An admission in the gap waits for the next remap/relay cycle. The
normal application's relay policy is unchanged. One deterministic real
PostgreSQL/Temporal SDK regression passes both the corrected path and an
old-path negative control. It starts no worker or inference and invents no
settlement: its two owned workflows are terminated and its disposable schema,
including the 40 fixture-held credits, is removed. That disposal is separate
from the full browser journey's actual settlement evidence.

## Verified repair and diagnostic retention

On committed fixture source, the original calculator browser journey passes all
17 milestones: seven closed workflows on one private queue, one recovery timer,
eight execution activities, 40 credits charged, 100 released, zero held and ten
synthetic model phases. Workflow identities and the shared calculator's exact
result behavior remain intact. The deterministic regression is one test; its
controls are not counted as separate test cases.

The actual CI wrappers subsequently pass calculator's 17 and MCP's 14 milestones
in 48.9 seconds, with 1,876 source hashes stable and independent owned campaign
cleanup verified. Seven calculator and six MCP diagnostic files were captured
with matching hashes. These are actual local wrapper runs, not a completed full
hosted workflow. Focused CI and contract checks pass 291 cases: 249 CI safeguards
and 42 contract guards. Counts overlap other campaigns and must not be summed
into a whole-application denominator.

The two owned repair containers, two volumes and dedicated network were removed
after verifying zero open workflows, QA schemas and fixture processes. Fourteen
completed positive workflows remain distinct from two failed-fixture terminations;
original failure receipts and logs are preserved.

For an exact source-bound invocation receipt, the CI wrapper now captures an
allowlist after verifying source/HEAD, on failed and successful browser runs.
Eligible files are `report.json`, `checks.json`, `diagnostics.json`, `api.log`,
`worker.log`, `web.log` and `browser.log`. Each is capped at 4 MiB; a larger file
becomes an explicitly labeled head/tail preview. A manifest records captured
hashes, sizes and truncation. Capture rejects another invocation's directory,
symlinks and nonregular files. Keys, profiles, control files and runtime data are
excluded. Missing diagnostic files are reported rather than invented.

| Evidence | Scope |
| --- | --- |
| [Routing finding](../../artifacts/verification/calculator-ci-repair/routing-finding.json) | Unchanged-source local replay, real PG/Temporal history and snapshot evidence |
| [Deterministic dispatch](../../artifacts/verification/calculator-ci-repair/deterministic-dispatch.json) | One actual PG/SDK regression with corrected and old-path controls |
| [CI guards](../../artifacts/verification/calculator-ci-repair/ci-guards.json) | 291 focused cases: 249 CI plus 42 contracts |
| [Actual CI stages](../../artifacts/verification/calculator-ci-repair/ci-stage.json) | Calculator 17/MCP 14, 48.9 seconds, stable source, captured diagnostic hashes and independent campaign cleanup |
| [Cleanup](../../artifacts/verification/calculator-ci-repair/cleanup.json) | Exact owned CPU PostgreSQL/Temporal disposal after captures; separate from campaign cleanup |
| [Integration](../../artifacts/verification/calculator-ci-repair/integration.json) | Fixture/CI/test-only changes; application/MCP product and deployed services unchanged |
| [Verification history](../../artifacts/verification/calculator-ci-repair/verification-history.json) | Original failed hosted receipt, local failures and final source-bound outcomes |

For focused verification, configure an explicit owned disposable PostgreSQL DSN,
Temporal address, private data root and keyring before importing the application.
Never use the running application's database or Temporal address. The dispatch
regression is:

```sh
.venv/bin/python -m pytest -q tests/verification/calculator_tools/test_browser_dispatch.py
```

The source-bound failed receipt remains separate from later local or hosted
successes. A green older head cannot qualify the next repair push.

## Remaining work

The 193-row matrix remains 145 implemented, 47 partial and one superseded.
Only physical A100s 0 and 4 are configured; unrelated `ragbench_engine`
allocations and disabled native/provider flags are preserved. This fixture/CI
repair issues no model, native, supplier, fleet, performance or production
qualification. iOS/Android-dependent acceptance remains excluded.

The next gate is the exact repair push and its downloaded hosted result. Broader
native/source-policy/media/training/human/platform/fleet/economics prerequisites
retain their existing scope in the [execution queue](execution-queue.md).
