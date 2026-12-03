# Live primary-source research and measured quality

Completed December 3, 2026 (America/New_York), at implementation
`e93469a001acb6ad2847d97b1611214571591d5b`. Live capture, web/native integration,
access and retention checks, and the automated evaluation are implemented.
**The research-quality gate remains false.** Model-assisted reports still have
citation/context errors. This wave does not complete the original 193 requirements.

[Machine evidence](../../artifacts/verification/live-research-20261203/campaigns.json),
[checks](../../artifacts/verification/live-research-20261203/checks.json),
[source access](../../artifacts/verification/live-research-20261203/source-access.json)
and [final deployment](../../artifacts/verification/live-research-20261203/final-state.json)
record the actual acceptance boundaries. Source policy and configuration are in
[the primary-source guide](../research/primary-sources.md).

## Implemented behavior

The Research dropdown adds **Primary Sources Brief/Deep · live collection**.
Five reviewed literal NASA/NWS pages are selected by local question matching.
Questions, credentials and workspace files are not sent to a search service or
source host. This is a bounded live collection; broad search is a separate route.
Auto selection remains unchanged and the composer has no Review button.

Actual captures use the production DNS-pinned, certificate-checked HTTPS fetcher,
current robots permission, rate/deadline/cancellation limits, allowed literal
redirects, and archival/snippet restrictions. Failed attempts consume their
durable budgets. A local no-match performs no source or model call. Queued source
policy withdrawal fails closed and releases credits before discovery or inference.

Source records and exports retain response/passage hashes, attribution, license,
expiry and source-declared publication metadata. Unknown dates stay unknown.
NASA text uses its reviewed informational/editorial terms with attribution and
third-party exceptions; NWS information uses its public-domain terms except where
noted. Media/figures and semantic navigation elements are excluded from capture.
The installed review expires January 2, 2027 UTC. Local copies have a seven-day
maximum, shortened by workspace/plan/quote policy. Agency access-log retention is
independent of that local limit. USGS remained excluded after actual secure page
access failures; no alternate identity or proxy bypass was used.

The initial real reports exposed a retrieval defect: generic page terms displaced
requested details, and abbreviation splitting cut definitions short. The fix uses
source-local term weights, title downweighting and bounded neighboring sentences.
Each claim remains one exact contiguous source window of at most 640 characters,
with at most eight per page. Abbreviations, decimals and causal antecedents retain
context. Source-balanced native selection keeps at most eight excerpts within
one 4,000-input/1,024-output-token interpretation stage. Publication checks bind
the original encrypted stage, citations, source policy and measured token usage.

The comparison detector preserves legacy records and adds a narrowly scoped
source-reported measurement tension. It verifies quoted disjoint ranges, matching
units and affirmative unresolved context, while preserving `independent=false`.
The web reader verifies comparison hashes and source/range bindings.

## Actual execution

All source responses and model stages in these campaigns were real. Main and
isolated campaigns used development safety; no fixture moderation service was
deployed. Native text/research ran serially on physical **A100 0**; **A100 4** was
idle. Other GPUs and foreign containers were preserved.

| Accepted scope | Jobs | Completed native calls | Input tokens | Output tokens | Charged | Released | Held |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Baseline real-source questions and controls, with separate continuation | 10 | 6 | 7,433 | 2,574 | 1,720 | 160 | 0 |
| Same-question regression after retrieval fix | 10 | 6 | 9,972 | 2,618 | 1,720 | 160 | 0 |
| Ordinary main application | 2 | 1 | 1,607 | 553 | 160 | 0 | 0 |
| **Combined accepted execution** | **22** | **13** | **19,012** | **5,745** | **3,600** | **320** | **0** |

An earlier extractive report charged 80 in an isolated environment before its
browser harness stopped on a source-dialog navigation issue. It adds one job and
zero native calls: the whole task therefore created 23 own jobs, charged 3,680,
released 320 and held zero. These provisional engineering credits are separate
from paid upstream calls; the campaigns used no paid search API.

Earlier launch/receipt failures remain failed in their original receipts. The
baseline harness also incorrectly expected `settled` for a correctly refunded
zero-charge job. A distinct continuation reopened its nine existing jobs and
admitted only the remaining withdrawal control: **zero additional native calls**.
The combined canonical proof joins all ten original jobs. Subsequent regression
checks correctly expect `released` for zero-charge outcomes.

The ordinary main browser created one private verification project, one NWS
extractive report and one NASA model-assisted report. Independent read-only
PostgreSQL/SQLite checks join immutable quotes, original encrypted stages,
authoritative native usage, one settlement per job, exact result/terminal events,
and closed CPU/GPU allocations. Main changed by exactly two jobs/two quotes, two
closed execution receipts, four journals/eight postings and 160 credits; fiat and
schema-migration counts did not change. Holds, outbox/lease/capacity backlogs,
quarantine, unsettled jobs, journal imbalance and wallet drift were zero.

## Source-bound quality results

The eight-question set and 28 material facts were sealed before model answers
against independent actual captures. Four questions use Brief and four use Deep.
An independent automated file review supplied paragraph, semantic-fact and rubric
judgments. The integrated evaluator recomputed their source/report bindings.
The second campaign reuses those questions after inspecting the first results;
it is a **same-set regression**, not an unseen benchmark or human review.

| Measure | Baseline | After retrieval fix |
| --- | ---: | ---: |
| Captured quotation provenance | 88/88 | 87/87 |
| Strict predeclared literal-anchor fact coverage | 15/28 (53.6%) | 26/28 (92.9%) |
| Separate source-bound automated semantic fact coverage | 15/28 (53.6%) | 27/28 (96.4%) |
| Interpretation paragraphs supported / assessed | 5/10 | 8/11 |
| Interpretation paragraphs unassessed by narrow gold rules | 7 | 4 |
| Source-reported tension observations detected | 2/2 | 2/2 |
| Supplemental bounded comparison controls | 8/8 | 8/8 |
| Human/production quality qualified | No | No |

The two tension observations concern one underlying NASA source comparison.
Formal comparison precision/recall are both 1.0 on those positives; formal
gold-negative pairs scored zero. Six solar/weather reports abstained, and both
Hubble reports avoided false independent-publisher or winning-measurement claims.
Those supplemental controls do not establish general semantic agreement or a
representative false-positive rate.

Strict anchor coverage requires the exact sealed evidence fragment. Semantic
coverage separately credits alternate source wording with actual claim hashes;
neither metric substitutes full retained-source availability for delivered facts.
The remaining missing fact is the historical lensing uncertainty. Semantic labels
and quote-ID integrity have separate denominators.

| Automated report rubric, maximum 4 | Baseline mean | Regression mean |
| --- | ---: | ---: |
| Relevance | 1.750 | 2.750 |
| Completeness | 2.125 | 3.750 |
| Clarity | 2.125 | 2.375 |
| Source context | 2.125 | 2.625 |
| Uncertainty | 2.875 | 3.250 |

The regression still has three unsupported interpretation paragraphs: formation
detail outside its cited window, a heliosphere-boundary inference beyond the
captured statement, and a historical percentage applied without its dated source
pair. Four contextual paragraphs are unassessed by case-specific gold rules.
Noisy/overlapping excerpts also limit clarity. Both bounded and production quality
targets remain false; exact quotation checks never promote semantic qualification.
Detailed denominators are in [the final automated audit](../../artifacts/verification/live-research-20261203/quality-postfix.json),
[semantic coverage](../../artifacts/verification/live-research-20261203/semantic-coverage.json)
and [comparison controls](../../artifacts/verification/live-research-20261203/comparison-controls.json).

## Validation and final state

285 integrated research tests and 102 owned-PostgreSQL API tests passed. The
unchanged frontend retained its 632 passing unit tests and successful
TypeScript/Vite build; generated contracts pass. CPU fixtures assess mechanics
and do not grant real-source or moderation approval. GitHub CI repair/waits were
skipped as requested.

All 15 main services are healthy. Normal 9B text and calculator service run on
A100 0, with A100 4 idle. Live extractive Brief/Deep remain available to entitled
workspaces. Model-assisted primary research was verified in main, then left off
by default with SGLang cold while normal text occupies the shared GPU 0. Its
quality flag remains false. The existing signed private-model DENY remains
effective; normal main reconciliation refreshed its expiry envelope. Existing
75 container identities/configurations and the pre-existing stash were preserved.

Disposable databases, schemas, volumes, networks and worker plaintext were
removed after canonical reconciliation. Private reference/capture exports are
disposed separately after evaluation; [disposal evidence](../../artifacts/verification/live-research-20261203/retention-disposal.json)
records that final cleanup. Git contains metadata, hashes and metrics. The two
main reports remain subject to their accepted source/workspace retention.

Next qualification work is better citation-local interpretation, clearer evidence
selection, representative new questions/sources, and independent human review.
A reviewed general-search deployment and production moderation retain their
separate activation gates.
