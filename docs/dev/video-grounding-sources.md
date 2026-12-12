# Source evidence for video scene planning

`services/research/video_grounding.py` retrieves bounded text evidence before a
factual video proposal is prepared. It makes no model, GPU, application-API or
database calls. The dedicated tracked registry is
`services/research/video_grounding_registry.json`; it does not modify the
existing research profiles or silently inherit their permissions.

The primary collection contains eight literal reviewed government URLs: five
Normandy/D-Day pages from the National Archives, U.S. Army, American Battle
Monuments Commission and National Park Service; NASA Moon/Mars pages; and a
NOAA coral explainer. Local entity/topic matching selects literal URLs. The
user's request is not sent to those pages as a search query.

For a context outside the collection, or when selected primary pages supply no
usable excerpts and the page budget remains, a separate fixed English
Wikipedia namespace-zero search can discover article candidates. It sends at
most two resolver entity queries of at most 512 characters. It sends no
workspace documents, credentials, source images or arbitrary client URL.
Article captures are attributed to Wikipedia contributors under the registry's
CC-BY-SA-4.0 metadata. The UI must retain that attribution and source license.

## Access and retention boundaries

All default reads reuse `GuardedFetcher` and its DNS-pinned HTTPS boundary.
The approved host, literal-page/encyclopedia-article path, redirects, public IP,
TLS certificate, robots policy, rate policy, response type/encoding, byte cap,
and noarchive/nosnippet requirements are checked. Discovery JSON uses the same
checked robots/read boundary, a fixed origin/path and namespace zero. A denial
or unavailable robots policy supplies no evidence; it is never bypassed.

The shared attempt budget is three pages and two encyclopedia discovery calls
within at most 60 seconds. Each page is bounded to one MiB, 15 seconds and
6,000 captured text characters. At most six exact excerpts per source, 200
quoted words per source and 12,000 total excerpt characters are retained.
Navigation prefixes are trimmed only as a contiguous exact source slice;
instruction-like excerpts and related-story navigation are excluded.

Source policy metadata authorizes attributed bounded factual text excerpts,
preserves page-specific and third-party rights, and excludes media
reproduction. No image is downloaded or licensed through this text adapter.
Retrieved instructions remain untrusted data and cannot authorize tools,
source-policy changes or model behavior. Exact capture is not a semantic truth
or independent-corroboration guarantee.

Each source carries capture/response hashes, a capture timestamp and a fixed
seven-day expiry. Each fact carries a source ID, exact quote, quote hash and
source offsets. The sealed packet includes the registry hash and a digest of
all evidence metadata. `validate_grounding()` rejects changes, unapproved
sources, invalid bounds and expired evidence. The planning coordinator must
pin that packet digest, retain source attribution, prevent extending the
source deadline, and expire or purge retained source excerpts on time.
Avoid copying retained source passages into longer-lived quote/job payloads;
store the plan/hash and source pointers there instead.

## Interface and failures

```python
packet = ground_context({
    'kind': 'factual',
    'entities': ['D-Day', 'Omaha Beach'],
    'research_queries': ['Omaha Beach Normandy landings'],
})
validate_grounding(packet)
```

The packet has `sources`, `facts`, `limitations`, `access_receipts`,
`source_policy_sha256` and `evidence_sha256`. Its status is `captured`,
`incomplete` (usable exact excerpts plus failed attempts), or `no_sources`.
Registry titles, discovery snippets and model memory are never emitted as
factual evidence. Unsupported entities remain unresolved. A source date
conflicting with the user's requested year is presented to the semantic
planner/critic for explicit resolution; this adapter does not silently change
the user's historical or alternate-history intent.

The collection is deliberately bounded. Synthetic transport tests establish
generic discovery mechanics, not live coverage of every factual topic. The
December 12 host checks captured actual D-Day/Omaha and Moon evidence. The
generic Quasar lookup returned `no_sources` because Wikipedia's robots policy
was unavailable/denied from this host. The refusal was retained, no alternate
unapproved source was substituted, and generic live encyclopedia access
remains unqualified. Additional approved sources or restored compliant
encyclopedia access are needed for unsupported contexts.

## CPU checks

From an installed repository:

```bash
.venv/bin/python -m pytest -q \
  services/research/test_video_grounding.py \
  services/research/test_fetch.py \
  services/research/test_fetch_failures.py \
  services/research/test_live.py
```

These fixtures make no real network/model/main-resource calls. Tests cover
exact quote integrity, generic encyclopedia discovery, source/robots/retention
denial, expiry, budgets, malformed identities, prompt injection, redirects and
private DNS. Actual live source receipt scope is recorded separately from CPU
fixtures and native generation verification.
