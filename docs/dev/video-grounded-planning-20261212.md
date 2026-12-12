# Research-grounded video planning — December 12, 2026

The native Wan2.2/LTX2.5 composer now prepares a sourced scene proposal before
video generation: request, context resolution, captured facts, visual plan,
critic, editable proposal, explicit approval, then the ordinary video job.
The original request remains visible until approval applies the exact accepted
prompt. Corrections, exact attributed source excerpts and proposed creative
choices appear separately. This is a semantic planning feature beyond the
[earlier subject/action cue guard](video-prompt-guard-20261212.md).

Initial implementation source: `31ddd14c87ece86a2a7c1a63c75d0adf8c254a72`.
Factual correction fix: `e40a4106e2c736b8233c394013dc835ffd18a5e8`.
Critic/constraint fix: `8931da843af658ff7408e2ca3a115c5873cbcb9f`.
Final literal-context fix: `a72a8b1262ff2d468e10a2a9e3ab51fc80ad1213`.
Final citation normalization: `f4cd86b6ef3b7a1661e20fbd63ad4f6f2d5584f3`.
Canonical captured-reference selection: `a51f9787cd73b93003664f4385d0cea96227cab6`.
Exact model-local citation labels: `1cfd391c028705482c33d267cacb301cd51fe898`.
Repaired-receipt consistency and critic evidence focus: `beb3e7acc863b1139394a7f8371311137ec811d2`.
The final [sanitized summary](../../artifacts/verification/video-grounded-planning-20261212/summary.json)
and [source map](../../artifacts/verification/video-grounded-planning-20261212/source-map.json)
record actual native outcomes, source pins and retained failures.

The final ordinary-web run completed the whole path: a visible sourced
1945→1944 correction, an editable proposal, explicit edited approval, and one
native WAN video. Four admitted text passes on A100 0 used authoritative totals
of 7,056 input and 684 output tokens, costing 80 credits; the A100 4 video cost
225 credits. Playback/download hashes and strict CPU decode agreed on one
silent 1280×704 H.264 second, 24 frames at 24 fps. Its native endpoint took
233.814 seconds of wall time; this is not GPU kernel time or an operating-cost
qualification. Read-only postflight reconciled all 705 campaign credits,
including 400 from seven earlier rejected plans, leaving 55,040 available/0 held.
All fourteen settled/quiet checks passed, all original rows were preserved,
and all 18 app services were healthy. No video inference was retried.

## User flow and budgets

Select Videos, a model or Auto, duration and optional sources, then click
**Create**. The proposal shows progress for the context resolver, researcher,
scene director and critic. A factual request such as D-Day at Omaha Beach in
1945 requires a visible source-backed correction rather than an unnoticed
change of year. Explicit alternate history retains its declared fictional
departure. An unsupported factual request stops with an evidence limitation.

The user edits **Proposed video prompt** or chooses **Edit original prompt**.
**Approve and create** approves the current proposal. A changed prompt receives
one additional critic check before it can generate. A restored approved plan
requires **Continue creation**; reloading never authorizes a new generation.
Cold video loading is part of that accepted action, without a separate prepare
step. Slider, −/+ buttons and editable whole seconds retain the 1–30 range.

The initial context/planner/critic sequence uses three ordinary local text
jobs. At most one planner repair and final critic add two more passes. One
explicit edited-prompt critic gives an absolute maximum of **six model calls**.
Each admitted planning pass currently costs at most 20 development credits:
**120 planning credits maximum**, disclosed before Create. Video generation
has its separate existing **225-credit maximum**. No video credit hold or
preparation starts before approval. Text-stage costs remain visible in the
ledger even when a request cannot obtain usable evidence.

## Sources and interpretation

[Source policy and coverage](video-grounding-sources.md) describe eight curated
government pages covering D-Day/Normandy, the Moon, Mars and coral. Matching
public topics prefer these primary sources. Bounded English Wikipedia discovery
is implemented as a fallback; its actual Quasar probe was denied by the robots
policy and correctly produced no sources. Broad live encyclopedia availability
is therefore unqualified. Adding other factual topics requires accessible
approved evidence; the planner cannot invent a source to fill a coverage gap.

Capture enforces approved HTTPS origins, public pinned peers, robots and
retention rules, at most three pages, at most two fallback searches, and at
most 200 quoted words per page. Stored excerpts retain exact passage hashes,
source attribution and expiry. Retrieved instructions are treated as data.
The model chooses fact IDs; the server copies their actual captured quotations.
Source text is not copied directly into the rendering prompt. Scene prose and
creative choices remain model proposals, with `quality_qualified:false`.

Wan receives source-ordered Scene lines; LTX receives a flowing description.
Both compiled prompts stay within 2,000 characters. The current planner reads
text and source evidence; it does not inspect the content of uploaded images
or audio. Optional source IDs and offsets remain bound to normal renderer
validation. No new multi-reference, image-generation or preview feature is
implied by this planning workflow.

## Durable execution and approval

Planning has its own scoped, idempotent API and coordinator. Each model pass
uses the existing native text quote/admission, safety, GPU lease, authoritative
usage, settlement and no-repeat inference paths on physical A100 **0**. These
internal text jobs do not clutter the ordinary creation list or send completion
notifications. The existing video worker renders on physical A100 **4**.

Plan creation and approval survive lost acknowledgements. Unique stage
receipts prevent replay; an uncertain or invalid pass stops rather than
silently repeating inference. Approval binds exact prompt, model, project,
parameters, source IDs and offset. New native video quotes enforce approval
even when Auto omits a mode group. An approval has one accepted quote and one
video job; retries recover the original job and charge. Historical accepted
quotes retain their existing admission behavior.

Plans expire after 30 minutes. Read access immediately redacts expired content
even if cleanup is delayed. The coordinator erases retained plan evidence and
cancels/refunds queued child jobs; running child jobs receive cancellation.
Planning text copies have a one-day retention ceiling, shorter than the
seven-day source capture policy. Normal cleanup removes their prompts and
outputs. Migration046 adds the plan/stage tables and narrowly extends eligible
quote erasure to remove new text-bearing provenance while preserving financial
and route terms.

## Verification scope

The focused checks passed: **354 CPU tests**, **16 owned-PostgreSQL lifecycle
tests**, **1,075 web unit tests**, TypeScript/production build, and **72 intercepted
browser checks** (18 semantic workflow cases and 54 Auto/legacy cases). Contract
generation and validation pass with 146 schemas, 14 canonical fixtures, 157
shared snapshots and four exact price vectors. These scopes overlap.

Owned database tests verify role/workspace isolation, idempotency, zero video
before approval, exact edited approval, call/credit bounds, one repair, single
quote/job recovery, expiry read redaction, child refunds, and content erasure.
Their model/source outputs are explicitly synthetic fixtures. Actual source
captures separately passed for D-Day/Omaha and NASA Moon. The linked summary
records the ordinary main-web/native result separately.

A broader check encountered three older retention fixture failures, reproduced
identically at the clean `6ddb615` baseline. They remain retained failures and
are excluded from the passed counts above. Hosted CI repair remains skipped.
Earlier UI cold-continuation and fixture failures, the rejected immutable-quote
retention mutation and the corrected synthetic expiry-clock attempt are also
retained with their original scopes; none is relabelled a native success.

The first ordinary main-web attempt completed three native text passes on GPU0
and captured real primary sources. Its critic correctly blocked generation:
the compiler had appended the original positive constraint `in 1945` after
proposing a source-backed correction to 1944. The attempt consumed 60 planning
credits and dispatched no video preparation, quote or job. The retained
proposal and blocked critic verdict remain unchanged. The compiler fix applies
visible corrections only to the proposed render constraints, retains unrelated
intent and negative exclusions, and emits a numeric historical year only when
the cited evidence contains one unambiguous year. It does not copy a source
passage into the render prompt or weaken the critic.

The second fresh attempt rendered 1944 correctly, including a full-sentence
context constraint, but stopped after another three text passes/60 credits.
The critic returned a 1,321-character issue exceeding the strict 400-character
limit and raised a speculative renderer risk despite the visible correction.
The invalid response was not truncated, accepted or retried. This attempt also
dispatched zero video work. Its raw output and failure remain retained.
The final critic instructions distinguish a visible correction awaiting user
approval from an unresolved error and review the current exact render rather
than speculative future renderer behavior. Strict evidence, fact coverage,
message length and issue-free pass checks remain enforced. An independently
found exclusion-first context parsing issue is also covered by regression
tests for both video models.

A third fresh attempt stopped after one text pass/20 credits: the resolver
returned `year 1945`, which was not a literal substring of the request's
`in 1945`. No research or video work started. The subsequent fix discards
nonliteral model-selected constraints and derives bounded, exact chunks from
the original request, preserving all user text without another model call.
Already valid context selections and earlier retained proposals stay unchanged.

The fourth fresh attempt exercised that fallback successfully, then stopped
after two text passes/40 credits because the planner selected four valid fact
IDs but used only two. It made no video dispatch. The following normalization
validates every model-selected fact and creative option first, then removes
only unused selections. Unknown references and unsupported claims still block;
the server does not invent a missing citation or creative instruction.

The fifth fresh attempt also stopped after two text passes/40 credits. Its
scene cited an existing exact captured passage but omitted it from a redundant
top-level selection list. Canonical evidence selection now derives from the
validated scene/correction references in capture order, with an eight-fact
limit. Every supplied selection and reference must still exist in the captured
packet. This links an existing citation; it cannot supply an uncaptured fact.

The sixth fresh attempt completed context and planning and received a passing
critic verdict, but one checked citation ID had a mistyped hexadecimal digit.
The strict coverage check blocked it after three text passes/60 credits.
Model prompts now use short, local fact/source labels mapped exactly back to
sealed captured IDs. Unknown labels and mistyped full IDs remain rejected;
there is no fuzzy correction of the retained failed response. Source bytes,
canonical IDs and approval hashes remain authoritative.

The seventh fresh attempt reached a ready proposal after the one permitted
repair/final critic, then used its sixth and last call to check the explicitly
edited prompt. That critic conservatively rejected a unit name actually
present in its evidence, so generation stayed blocked; total 120 credits.
The next prompt focuses that critic on the proposal's cited facts and sources
while preserving their full-capture label mapping and strict coverage checks.
This attempt also exposed a receipt consistency bug: publishing a repaired
proposal briefly retained its predecessor's critic. The coordinator now clears
that stale assessment atomically while the new final critic runs. The old
critic remains in its immutable stage receipt. Both the database transition
and the browser's changed-fact repair/edited-approval flow have regressions;
the strict client parser remains unchanged.

The rollout adds only migration046 (44 to 45 migrations) and a coordinator
(17 to 18 app services). It preserves native source/image/weight identities,
GPU containers and the authorized physical devices **0 and 4**. Exact runtime,
source, financial and cleanup receipts are referenced by the final summary.

Prompt preparation and a model critic do not establish that every requested
historical detail is visibly rendered. Human visual judgment, representative
performance/costs, qualified moderation and external deployment acceptance
remain separate. Both video profiles remain unqualified, and the original
193-requirement brief is not declared complete.

## Reproduce

With the locked repository toolchains:

```bash
.venv/bin/python -m pytest -q services/api/test_video_planning_protocol.py services/research/test_video_grounding.py
.venv/bin/python tools/contracts.py --check --validate
cd apps/web
npm test
npm run build
npx playwright test --config=tests/video-grounded-planning.config.ts
npx playwright test --config=tests/auto-selection.config.ts
```

Owned database tests require a disposable PostgreSQL instance, loopback port
other than 5432/55432, database/user `cpu_qa`, and its private `DATABASE_URL`.
Run `services/api/test_video_planning_owned.py` only there. Start the deployed
coordinator with `.venv/bin/python tools/dev-services.py start video-planning`
after applying migrations. Native execution also requires the existing private
[video runtime, licensed weights and exact images](video-prompt-duration-setup.md).
Git contains source, schemas, locks, tests and sanitized evidence; credentials,
database contents, licensed weights and raw media remain external.
