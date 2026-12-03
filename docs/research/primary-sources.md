# Live research over reviewed primary sources

The new explicit `research-primary-brief` and `research-primary-deep` capabilities
capture current permitted public pages from a reviewed collection. Their
`research-primary-reasoned-brief/deep` counterparts add one local SGLang stage.
They use the existing approved-web routes and canonical quote, job, source-policy,
retention and settlement guards. Auto remains unchanged. [Actual native/browser results and quality limitations](../dev/live-research-20261203.md) record the completed bounded campaign.

Discovery matches the question against local reviewed titles/topics. No question,
workspace file or credential is sent to a search service. One local discovery unit
and each attempted page consume the accepted durable budgets, including failures.
A miss makes zero external source/model calls and releases the hold. Reports
remain partial or empty; matching all facts in a bounded question does not imply
full-web coverage or independent corroboration. Existing provisional engineering
maximums remain 80/350 credits for Brief/Deep, with no paid upstream search API.

## Initial local source review

Reviewed December 3, 2026 under the user's implementation instruction. This is an
automated operator/access review, not human legal or research-quality attestation.
The private profile expires **January 2, 2027 UTC** and caps attributed captures at
**seven days**, further shortened by workspace/plan/quote policy. This local cap
is independent of agency access-log practices.

| Reviewed page | Publisher | Context |
| --- | --- | --- |
| [Hubble Constant and Tension](https://science.nasa.gov/mission/hubble/science/science-behind-the-discoveries/hubble-constant-and-tension/) | NASA | Explicit measurement tension and unresolved interpretation; source-declared publication August 2025. |
| [Improved Hubble Yardstick](https://science.nasa.gov/missions/hubble/improved-hubble-yardstick-gives-fresh-evidence-for-new-physics-in-the-universe/) | NASA | Historical February 2018 measurement context. |
| [Cosmic Magnifying Glasses](https://science.nasa.gov/missions/hubble/cosmic-magnifying-glasses-yield-independent-measure-of-universes-expansion/) | NASA | Historical January 2020 lensing context; shares the NASA publisher. |
| [Solar System Facts](https://science.nasa.gov/solar-system/solar-system-facts/) | NASA | Planet/star/dwarf-planet categories, formation and observation limits. |
| [Climate versus Weather](https://www.weather.gov/climateservices/CvW) | NOAA/NWS | Definitions and forecast scope; publication time is not supplied by the page. |

NASA text is reviewed for factual informational/editorial use with acknowledgment,
no implied endorsement and per-page third-party exceptions. Figures, media,
captions and marks are excluded. NWS information is public domain except where
noted; credit and appropriate presentation still apply. See the official
[NASA usage guidelines](https://www.nasa.gov/nasa-brand-center/images-and-media/)
and [NWS disclaimer/data terms](https://www.weather.gov/disclaimer). These are
scoped source choices, not blanket approval of every page on either host.

The [USGS FAQ](https://www.usgs.gov/faqs/what-difference-between-earthquake-magnitude-and-earthquake-intensity-what-modified-mercalli)
remains excluded: two actual guarded page attempts failed `SOURCE_UNAVAILABLE`
after allowed robots checks. No proxy, browser identity or alternate endpoint was
used to bypass the failure. Its rights reference is [USGS copyrights and credits](https://www.usgs.gov/information-policies-and-instructions/copyrights-and-credits).

## Access, retention and evidence

The fetcher pins a validated public IP as the TLS peer, verifies the approved
hostname certificate, disables ambient proxy use and bounds every response,
redirect, deadline and cancellation. The meaningful User-Agent identifies this
repository. Robots permission and applicable crawl-delay/request-rate are
respected; rate pressure stops further same-host requests within the window.
Robots denial/unavailability, prohibited archival/snippet metadata and unlisted
curated redirects fail closed. Failed attempts stay consumed.

HTML capture prefers editorial main/article content and excludes navigation,
interactive/executable content and media. Up to eight source-local relevance-ranked exact context
windows per page become claims, each at most 640 characters. Repeated title and
navigation terms are downweighted; nearby definitions, antecedents and causal
details remain together. Abbreviations and decimals retain their sentence context.
Whole captured passages and response hashes remain distinct. No substring match is represented as independent semantic
verification. The source drawer displays license, attribution, capture expiry and
publication/retrieval separately, while JSON export retains the same evidence.
Source-declared dates are labeled unqualified; missing/ambiguous dates stay unknown.

Native interpretation retains at most eight excerpts with source-balanced selection
and receives stable publication
context. Its claim references and original encrypted checkpoint are validated at
publication, including held release. A completed/uncertain stage cannot silently
run again. The comparison detector retains legacy v1 records and adds v2's narrow
source-reported disjoint Hubble measurement ranges. Different methods/quantities,
negated/resolved tension and absent patterns do not establish a contradiction.
The reader verifies comparison hashes and quote/range context before displaying it.

## Operator configuration

Schema 1 remains the separate reviewed SearXNG form. Schema 2 replaces
`search_origin` with `discovery: {kind: "curated-primary-v1", entries: [...]}` and
requires `search_recipients: []`. Entries contain exactly `title`, literal canonical
HTTPS `url`, and bounded `topics`; every entry must satisfy the declared source
host/path/license policy. Unknown fields, duplicates, traversal, private hosts,
query-bearing URLs and expired approvals are rejected.

Set `TULSHE_RESEARCH_WEB_ENABLED=1` and `TULSHE_RESEARCH_WEB_PROFILE_FILE` to the
actual reviewed owner-only JSON file. Reasoned capabilities additionally require
`TULSHE_RESEARCH_WEB_REASONING_ENABLED=1` and the healthy qualified SG27B profile.
Do not install synthetic test approvals. The initial runtime profile is kept
private; renewal or a new page requires a fresh rights/access review and a new
immutable profile digest. Source policy and code changes invalidate unpublished
work rather than silently substituting sources.

Under the current two-A100 layout, native text/research/cache profiles share GPU 0
serially. The CPU extractive collection can remain available with normal 9B text;
SG interpretation requires its own explicit activation window. GPU 4 remains
within the permitted layout and is not used by this text/research campaign.

## Evaluation

`services.research.audit` accepts the separate `actual-source-automated` manifest,
with source/profile/report hashes, real capture references, predeclared material
facts, independently supplied paragraph judgments, comparison TP/FP/FN/unassessed
labels and relevance/completeness/clarity/source-context/uncertainty scores.
Its result exposes all denominators and keeps the human/production gate false.
The eight-question NASA/NWS set includes historical/date context, category and
measurement-method negatives, and an affirmative unresolved tension. Two separate
browser controls cover a true local no-match and queued policy withdrawal.
Representative general-web coverage, human audits and production SLOs remain
independent qualification work.

The installed deployment keeps extractive primary-source research enabled with normal 9B text. Local interpretation was verified through the ordinary web client and is off by default; its automated quality gate remains false. See the linked December 3 report for exact coverage, citation-local errors and retention disposal.
