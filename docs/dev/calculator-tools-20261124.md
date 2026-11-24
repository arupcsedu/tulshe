# Fixed calculator workflow — November 24

The server-owned `calculator-v1` workflow is implemented and independently
verified through backend and web at product `8f9a13c`. This is the local pre-push
acceptance snapshot; Push CI checks its exact remote source separately. The
previous outline push
[passed](https://github.com/arupcsedu/tulshe/actions/runs/45427147386), with its
exact downloaded proof retained under `artifacts/verification/github-ci`.

## User behavior

Compatible text models expose a **Calculator** menu under Options and details.
The single **Create** action remains. Selecting a calculator clears a JSON
response format, and selecting JSON clears the calculator. Explicit models stay
selected. Attachments and unrelated conditioning are rejected, including empty
unregistered input fields; the ordinary empty `asset_ids` list remains valid.

The one approved function, `calculate_integer_v1`, supports add, subtract,
multiply and divide on two strict integers from −1,000,000,000 to 1,000,000,000.
Booleans, floating values, expressions, unknown functions and multiple calls are
rejected. The pure local implementation uses exact rational arithmetic and
returns canonical reduced decimal strings for numerator and positive denominator.
Division by zero fails without a second model call or charge.

A completed response includes a schema-validated final answer and its verified
calculator receipt. The web independently recomputes the fraction with `BigInt`,
checks the accepted profile/schema identities, escapes Unicode content and copies
both answer and receipt. No model reasoning, raw tool IDs or intermediate output
is delivered. **Cancel calculator** replaces **Stop and save** for this mode;
legacy Stop is also cancellation. Failed/cancelled work releases the whole hold.

## Immutable protocol and recovery

| Bound | Accepted value |
| --- | --- |
| Logical tool calls / model phases | 1 / 2 maximum |
| Combined model input | 8,000 tokens; initial full request ≤3,500, with 4,500 reserved for final history |
| Combined output | 512 default/minimum, 2,000 maximum; call phase ≤256, final within its allocated and actual remaining cap |
| Execution deadline | 180 seconds from first durable inference intent, using database wall clock after locks; queueing before that intent excluded |
| Credit maximum | The existing 20-credit engineering text maximum; one hold and one settlement, no surcharge |

The tool schema is
`cae1923eb8475938c1ace2485aae1871f74c65ecabb8e8928ab10c21882f4944`,
final answer schema
`832d3b25e0af27be2cc20b8ba8a24aede35ff9934b470b7cd608be3a260d2431`,
and budget policy
`cb12e61db63e1bd9d7f006c69b1ad12149976b30c9de5297980ceb4139b69d88`.
The calculator final answer requires 1–4,096 codepoints and nonblank content;
the old answer JSON preset retains its separately approved empty answer behavior.

One global `inference_attempts` row binds accepted input/profile/parameters and
the original database origin. Two namespaced `research_stages` records,
`calculator.call.v1` and `calculator.final.v1`, store encrypted checkpoint values
with workspace/job/stage-specific authenticated context. Distinct phase request
journals prevent another inference after uncertain transport acceptance. A proven
completed call may replay after lease replacement, then run final once under the
same deadline. Incomplete/unknown stages never authorize another model dispatch.
Pure arithmetic can be recomputed to verify a saved receipt.

Temporal carries only opaque job IDs and a server-owned calculator recovery flag.
A calculator activity that loses its lease returns a durable recovery marker;
it cannot finish the workflow while a job/hold remains active. Durable timers
reclaim checkpoints under the original database deadline. Unknown model stages
fail/refund without another inference. Three-argument workflow histories and
ordinary native no-retry behavior remain compatible. Controller finalization
retries financial-writer unavailability without abandoning the hold. Explicit
SDK workflow cancellation propagates as CANCELED after one canonical refund;
ordinary user job cancellation can complete its workflow normally.

A genuine safety-held handoff verifies both encrypted stages and matching
quarantine answer/receipt/usage. Missing or corrupt proof requests controller
failure/refund. Staff publication still checks the original execution deadline;
after that deadline it can refund but cannot publish the calculator answer.

Fresh guards cover writer/outbox lease, active creator and current owner/admin/
editor membership, route/rights/profile and deadline. Checks after blocking row
locks prevent stale authority from publishing or charging. Revoked nonfinancial
authority still permits failure/refund with a valid financial writer. The job
binds creator identity and current workspace role, not the original browser
session; logging out does not itself cancel an admitted job. Valid completed
history survives later profile withdrawal, subject to normal access, safety and
retention controls. Retention erases checkpoint ciphertexts without reinference.

## Native eligibility and test scope

Both native public text routes use the real TextClient/adapter and authenticated
`/tokenize/fixed-tool` protocol. It counts the exact tools/schema/template and
matched final tool history, checks authoritative runtime usage, buffers both
phases and independently revalidates the current profile. The tokenizer CLI takes
an explicit `--fixed-tool-config` file.

A strict `fixed_tool_profiles["calculator-v1"]` record separately binds both
schemas, budget, parser, tokenizer policy/evidence and exact engine/model/runtime
pins. Old answer/outline JSON qualifications cannot authorize tools. Withdrawing
only this record leaves separately qualified plain/JSON work independent. Native
activation also requires `TULSHE_CALCULATOR_ENABLED=1` and the eligible base route.
No genuine calculator qualification record was issued or installed in this packet.

`TULSHE_CALCULATOR_FIXTURE_ENABLED=1` is restricted to CPU development and defaults
off. Its explicit synthetic profile uses deterministic full-body UTF-8 envelope
counts, never native token measurements. The browser injects only per-phase model
responses while executing the real shared orchestrator, pure calculator,
PostgreSQL callbacks, actual relay and Temporal workflows. Private HTTP tests
exercise both native adapter paths, but
synthetic transports establish no model quality, GPU performance or serving
qualification. Main native and synthetic calculator flags remain off.

## Evidence and continuation

Counts overlap across lanes and are not one combined campaign denominator.

| Evidence | Actual result |
| --- | --- |
| [Engine](../../artifacts/verification/calculator-tools/engine.json) | 338 pass: 97 new plus 241 legacy; seven tested source hashes match integration |
| [API owner](../../artifacts/verification/calculator-tools/api-owned.json) | 216 pass: 50 calculator, 49 outline, 52 answer, 55 SG and 10 routing; 17 source hashes |
| [Temporal owner](../../artifacts/verification/calculator-tools/temporal-owned.json) | 56 pass: 23 new and 33 legacy; actual owned-server recovery/history replay and three legacy real-server cases |
| [Independent API](../../artifacts/verification/calculator-tools/api-20261124T165011Z-a63891.json) | 165 pass, 0 skipped: 24 literal/math, 112 PG/both-engine API and 29 Temporal cases; 1,798 source hashes stable |
| [Actual Chromium/Temporal](../../artifacts/verification/calculator-tools/browser-20261124T165504Z-48e57e.json) | 17 milestones; seven closed workflows, one real timer, eight execution activities; two completed/one cancelled/four failed jobs, 40 charged/100 released/0 held, 10 model-fixture phase calls, one intent/settlement per job |
| [Actual CI wrapper](../../artifacts/verification/calculator-tools/ci-stage.json) | 17 checks in 20.438s; 1,800 source hashes stable; independent server-history hashes/counters and schema/two-port/process cleanup pass |
| [Web](../../artifacts/verification/calculator-tools/web.json) | Build and 428 tests pass |
| [Portable contracts](../../artifacts/verification/calculator-tools/contracts.json) | 384 round trips / 128 current and 97 previous-consumer reads per language; 8 structural wire rejections |
| [Schema guards](../../artifacts/verification/calculator-tools/contract-guards.json) | 30 pass; 116 schemas, 12 canonical fixtures, 4 exact price vectors |
| [CI safeguards](../../artifacts/verification/calculator-tools/ci-guards.json) | 168 pass |
| [Migration scope](../../artifacts/verification/calculator-tools/migration-scope.json) |No SQL/checker changes; prior exact hosted seven-prefix 035 proof retained; next push reruns compatibility |
| [Main reload/discovery](../../artifacts/verification/calculator-tools/main-api.json) | 15 healthy services; disabled calculator quote rejected 422 before hold; jobs/quotes/leases/credits unchanged |
| [Cleanup](../../artifacts/verification/calculator-tools/cleanup.json) |Own CPU PG/Temporal containers, volumes/network removed; zero open verification workflows; main/GPU untouched |


Earlier failed runs are retained and classified in the verification history.
Concrete fixes include enum-only string schema bounds, correct whole-result
cancellation copy/behavior, strict empty input fields, route withdrawal guards,
post-lock publication/refund authority, delayed old-route responses, durable
Temporal recovery and wrapped SDK cancellation. Verifier-only expectation/observation errors
are recorded separately; neither a corrected assertion nor a fixture passes a
native qualification gate.

All 14 backend services were refreshed at zero active work, with 15 managed services
healthy. Main discovery validates the full contract and rejects default-off
calculator quotes before holds; customer jobs, quotes, execution receipts and
credits are unchanged. Only physical A100s 0 and 4 remain configured; cold model cells,
rollback containers and unrelated `ragbench_engine` allocations are preserved.
No model start, GPU generation, paid call or new native qualification occurred.

The 193-row reconciliation remains 145 implemented, 47 partial and one superseded.
This bounded tool workflow does not complete broader reasoning modes, exact native
parser/quality/performance acceptance, general-web source/service approval,
permissioned media/training, actual kernel/fiat economics or fleet/human gates.
Native iOS/Android-dependent acceptance remains excluded.

The next bounded task is a reproduction-first MCP session lifecycle packet:
kill an owned CPU client after initialization without DELETE, measure retained
sessions/tasks/FDs, then add instance-local admission/idle cleanup if the orphan
retention is confirmed. Preserve active requests and original durable provider
operation IDs; reconnect/poll must never resubmit or duplicate settlement. It
requires no GPU, external account or new policy decision. Source inspection alone
is a finding to reproduce, not a completed failure campaign.
