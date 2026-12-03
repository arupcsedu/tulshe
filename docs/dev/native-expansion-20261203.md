# Broader native coverage and main-app activation

Completed December 3, 2026 (America/New_York), at product
`add83ddb7a16386cf801ff710e50f1edf0c9a394`. The implemented changes and native
verification are complete for this wave. [Machine-readable evidence](../../artifacts/verification/native-expansion-20261203/evidence.json),
[phase table](../../artifacts/verification/native-expansion-20261203/evidence.md),
[checks](../../artifacts/verification/native-expansion-20261203/checks.json) and
[final deployment](../../artifacts/verification/native-expansion-20261203/final-state.json)
record the bounded acceptance scope. The original 193-requirement brief remains
incomplete; production and external acceptance criteria retain their own gates.

## Implemented behavior

`c68cbff` adds current-policy/scanner checks through held-output publication and
settlement, including the final savepoint/credit lock. Cache withdrawal fails with
a typed refund. A policy change cannot publish or debit a stale automatic allow.
`POST /v1/safety/cases/{id}/recheck` and the contextual web **Retry safety check**
action rescan the original encrypted retained bytes, without a new quote, hold,
model call or extended expiry. Staff review, terminal decisions, permissions and
stale-response guards remain authoritative. Cancelling asset-less held text/report
removes its quarantine, cancels pending output cases and refunds once; later
approval cannot resurrect the output. The composer has no Review button.

Native qualification found a real calculator rendering mismatch. vLLM's typed
tool serialization used a different field order from the CPU template, and the
FINAL template expected parsed assistant argument mappings. `add83dd` normalizes
only the validated fixed calculator protocol, retaining nested wire schema order.
Tokenizer policy v2 withdraws old authority. Public safety contracts and web types
were regenerated. No schema migration or dependency installation was needed.

## Actual browser coverage

| Scope | Jobs | Native calls | Charged | Released | Held |
| --- | ---: | ---: | ---: | ---: | ---: |
| Isolated vLLM structured/tools/required-safety |7|11|100|40|0|
| Isolated SGLang schema/original-corpus/recovery |5|4|60|40|0|
| Isolated vLLM dedicated cache |5|5|60|40|0|
| Isolated SGLang dedicated cache |5|5|60|40|0|
| Main vLLM schema/calculator |5|8|100|0|0|
| Main SGLang schema/original corpus |2|2|40|0|0|
| Main fresh vLLM cache cold/warm |2|2|40|0|0|
| **Passing campaigns** |**31**|**37**|**460**|**160**|**0**|

Expected failed/cancelled/partial outcomes are included as their own terminal
states in these passing campaigns. Raw qualification, denied controls and failed
whole windows are excluded from this table. Main's 9 jobs independently join
accepted quotes, canonical results, persisted events/history, native attempt
journals, encrypted calculator/research checkpoints, closed physical GPU 0 execution
receipts, once-only settlements and balanced postings. The exact main delta is
9 jobs/9 quotes/9 receipts/18 journals/36 postings, 180 credits charged, 0 released/held,
with no added fiat events or migrations. vLLM's independently observed server
request counter advanced 34→42 for the five interactive jobs. Research/cache
counts use source-bound completed client journals and native meters; no server
counter or packet capture is invented for them.

Coverage includes two additional registered JSON schemas; calculator subtraction,
signed multiplication and reduced rational division; rejected division by zero
without a FINAL call; late held approval after a real execution deadline; original
fictional corpus interpretation, a contradictory **user assertion**, and no-match
rejection; scanner outage with original-byte retry, explicit browser disconnect,
API/worker restart and reconnect without inference replay; schema/cache authority
withdrawal; held cancellation and repeated staff refusal; and measured cache reuse.
The successful restart does not claim graceful shutdown with an active SSE subscriber.

## Fresh qualification and actual main authority

Fresh vLLM controls completed 11 generations and 14 full CPU/native token-vector
comparisons. SGLang completed 5 native controls and 6 CPU comparisons. Generated
SGLang cases join actual native input meters; its ungenerated Unicode probe proves
CPU determinism only. Persistent qualified profile/parser/tokenizer files were
used by the main catalog, quotes and results, rather than copying ephemeral authority.

Each isolated cache engine used new alpha/beta cells: 4 accepted raw generations
and 5 denied generation-route controls, followed by 5 web generations. A separate
fresh main vLLM alpha/beta proof used another 4 accepted/5 denied controls before
registration in the **actual main registry and public key** with a 3600-second TTL.
The two main browser prompts measured **1,399 input / 16 output** tokens each:
**0 cached cold, 1,056 cached warm**. Main quote/result bindings verified the exact
new signed profile, release, cell and workspace. Official cleanup then proved
beta-only eligibility, native reset, exact physical destruction, and retired/done/
purge-verified registry state while protecting unrelated history. No key, SQLite
store, signature or retired proof was copied from isolated tests.

Across passing current-source raw and web campaigns there are 65 accepted native
generations. The old-source 11 raw successes and the 1-generation failed browser
window are retained separately; including those engineering attempts gives 77
accepted calls plus 15 denied generation-route controls. These are transport/request
counts, not a throughput or success-rate sample. Tokenizer/health/admin/reset and
lifecycle requests have separate scopes.

The tested profiles remain Qwen3.5-9B / vLLM 10K interactive, Qwen3.8-27B / SGLang 32K
(research public input 8K), and plain-only dedicated 9B 2K cache variants for both
engines. Exact checkpoint, tokenizer, template, revision and image pins are in
the evidence. This wave adds no 64K/FP8, cached 27B, shared/hierarchical-cache,
cache+schema/tool/reasoning, media or multi-GPU concurrency qualification.
The [earlier FP8/64K report](fp8-public64k-native-20261126.md) remains separate.

## Required safety and preserved failures

No real qualified moderation scanner is configured. Required-mode tests use an
**isolated synthetic HTTP protocol fixture** and establish recovery mechanics.
Ordinary main remains **development safety** (`development-bypass-v1`,
`qualified=false`, `scanner=None`). No synthetic scanner was installed in main.
Research uses two original fictional CC0 records without live search; no conflicting
sources, independently verified semantic support or exposed chain of thought is
qualified. Fixed calculator tests do not authorize arbitrary tools. Model quality,
production moderation/safety, representative load and SLOs remain unqualified.

The older source's raw 11 controls passed but its CPU vector gate failed; authority
was withheld. A native rendering fix was committed, followed by fresh controls
and comparisons. A zero-generation browser metadata-cap failure and a
one-generation SSE shutdown failure remain false. The latter held job was
cancelled through the public API, with exactly one 20-credit refund, no result and
no new inference. Separate receipts prove disposal; reconciliation never changes
an earlier failed result into a pass. Fixture-policy pins were also corrected
after the first broader API run's 324 passes/12 failures; the final 336-case rerun passed.

Some consumers stop at protocol DONE with final usage and report transport
EOF false. The evidence retains that distinction; it is not described as observed
EOF or packet capture. Native and private runtime logs remain outside Git.

## Checks, deployment and reproducibility

Separate completed suites: 44 recovery API cases, 336 broader API cases, 141 calculator/
template/protocol cases, 204 text-worker cases, 627 frontend cases, TypeScript,
production web build and contracts (123 schemas/14 fixtures/154 snapshots).
The suites overlap and are not added as one denominator. The two API runs recorded
earlier HEADs; all 9 / 453 sealed source files respectively were rehashed and
match the final product. Native campaigns used clean committed `add83dd`.
Focused regressions live
in `services/api/test_safety_recovery.py`, `test_cache_publication_recovery.py`,
`test_safety_auto_publication.py`, `test_held_text_terminal_owned.py`, and
`tests/verification/calculator_tools/test_native_template_inputs.py`.
Use a disposable PostgreSQL database for API tests, never main. Standard gates
are `python tools/contracts.py --check`, `npm test` and `npm run build` in
`apps/web` (the build includes TypeScript), and the relevant pytest modules with
their owned fixture prerequisites.
Fresh native qualification uses the guarded `infra/gpu/qualify_structured.py`,
`qualify_cache.py` and `register_cache.py` entrypoints. Exact once-only private
window plans, inputs, code and receipt hashes remain retained in project `.data`;
public metadata is sanitized through an explicit file/hash manifest.

Final restoration passed: **15 healthy main services**, canonical 9B text/JSON/
calculator active on **physical A100 0**, A100 4 idle, and two healthy CPU tokenizer
companions without GPU devices. All 75 container identities/configurations match
the retained post-drain baseline; original running CPU epochs are preserved.
All temporary schemas, PostgreSQL/process/RAM/cache cells were removed. GPU fault
fences are clear. Research and cache remain verified serial cold profiles,
disabled after restoring 9B because they share GPU 0. Public 64K stays off.
No foreign ragbench workload was present or recreated. The existing stash is
preserved. GitHub CI repair/waits and native-mobile acceptance remain excluded.
