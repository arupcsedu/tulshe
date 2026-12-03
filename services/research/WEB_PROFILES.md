# Approved web research

Schema2 adds the distinct [reviewed primary-source collection](../../docs/research/primary-sources.md): literal approved pages, local discovery, no search origin or external query recipient. The schema1 SearXNG protocol and historical evidence below retain their own scope.

`web.run_web_research` implements an explicit extractive research profile beyond
the fixed Wikipedia origin. An operator supplies a reviewed SearXNG deployment
and licensed source host/path policies. It remains **disabled by default**.
The ordinary frozen and Wikipedia profiles are unchanged; Auto does not select
the new route.

The [official SearXNG Search API](https://docs.searxng.org/dev/search_api.html)
supports `GET /search` with `q`, `format=json`, `categories`, `language`,
`pageno` and `safesearch`. JSON must be enabled in the deployment's
[search settings](https://docs.searxng.org/admin/settings/settings_search.html).
Many public instances disable it. This implementation does not discover a random
public instance, bypass a403, or assume a search engine's terms or pricing.

The API chooses `research-web-brief` or `research-web-deep` explicitly. A quote
freezes `research_web_pins`, including the complete profile SHA256 and the local
pipeline digest. The disclosed question bound is512characters. Search candidates
only suggest URLs: their snippets and instructions never become evidence.
Each retained passage comes from an actual guarded page response. Claims are
exact captured excerpts bound to SHA256, source IDs, retrieval time, host/path
policy, license, expiry and attribution. Publication time stays unknown unless
independently supplied by a qualified source path; it is not invented from
retrieval time.

Search and page attempts are reserved before dispatch, including failed and
blocked fetches. Evidence units use bounded whitespace units; they are not
claimed language-model tokens. The canonical worker supplies fenced durable
`search`, `page` and `evidence_unit` reservations. Brief/Deep ceilings remain
12/60searches and10/20pages; the overall60/120second deadline bounds every request,
redirect and robots check. DNS-pinned TLS validates the hostname certificate and
the exact public peer. Redirects recheck the approved host and path before any
new request. Robots denial/unavailability and prohibited excerpt retention fail
closed. Compressed robots responses are rejected rather than misread as text.
Duplicate URLs and content hashes cannot manufacture corroboration.

The public evidence envelope is `max_evidence_units` (12,000 for Brief and
32,000 for Deep), measured as captured whitespace-separated units. This
extractive route declares no `max_output_tokens` or model-token usage.
The internal legacy `tokens`/`max_tokens` aliases remain explicit evidence-unit
aliases; conflicting aliases and a model-output-token limit are rejected before
transfer. Publication independently checks the frozen page/search/evidence
ceilings, source license and retention metadata, past capture time and current
source/pipeline pins. These checks also apply when a held report is released.
Quotes retain the shortest source, workspace and plan retention window.

The declared report envelope is120,000UTF-8JSONbytes, including metadata, sources,
claims, summary and source relations. If captured content exceeds that bound,
later sources are omitted; a single oversized first excerpt is shortened to an
exact source prefix and rehashed. The original response hash and captured-excerpt
digest remain in provenance. Attempt counters stay consumed and the completion
reason becomes `output_budget_exhausted`. Large Unicode passages cannot bypass
this byte envelope through a low whitespace-unit count.

The report is always partial or empty, with explicit completion reason and
unresolved scope. Multiple hosts are not proof of independent corroboration;
exact quotations are not human semantic support or coverage qualification. This
profile performs no LLM synthesis or hidden inference. No usable verified
excerpts means zero charge under the canonical settlement policy. Human research
quality, representative sources/load and full reports remain separate work.

## Operator configuration

Set `TULSHE_RESEARCH_WEB_ENABLED=1` and
`TULSHE_RESEARCH_WEB_PROFILE_FILE=/absolute/private/profile.json` only for a
reviewed deployment. The file must be a regular owner-only file with no
group/world permissions, at most64KiB. The loader rejects duplicate fields,
unknown fields, symlinks, expired approvals and ambiguous bounds. Never install
synthetic test approvals into the live application.

The exact schema is:

```json
{
  "schema_version": "1.0.0",
  "id": "your-reviewed-profile",
  "label": "Your reviewed search service",
  "version": "your-source-policy-version",
  "search_origin": "https://your-reviewed-search-host.example",
  "search_recipients": ["Your actual reviewed upstream query recipient"],
  "terms_version": "your-reviewed-terms-version",
  "retention_policy": "Your actual search-query retention policy",
  "terms_approved": true,
  "sources_approved": true,
  "no_paid_upstreams": true,
  "expires_at": "2027-01-01T00:00:00Z",
  "sources": [{
    "host": "your-reviewed-source.example",
    "license": "The actual approved text/excerpt license",
    "retention_days": 2,
    "max_capture_chars": 8000,
    "path_prefixes": ["/your-approved-path/"]
  }]
}
```

This is a structural example, not approval evidence or a usable deployment.
There are1–64source hosts,1–16path prefixes per source,1–30retention days and
256–24,000capture characters. Prefixes match path segments; `/docs` does not
authorize `/docs-private`. Search origins are HTTPS DNS origins on443, without
path, credentials, query or fragment. The current adapter intentionally supports
no search-service credentials or paid upstreams. Reviewed actual query
recipients must match the deployment's configured engines and their terms.

Changing or withdrawing the profile invalidates unadmitted quotes and prevents
accepted work from adopting new sources, retention or search service. The worker
rechecks the current profile before every network request and before returning
captured evidence; a mid-job withdrawal invalidates unpublished results. Source
deletion/retention outside the job still follows the ordinary canonical account,
project and report lifecycle.

## Verification

Run the offline service/boundary cases:

```sh
.venv/bin/python -m pytest -q services/research tests/verification/general_web
.venv/bin/python -m pytest -q services/api/test_web_research.py
```

The new boundary fixtures exercise adversarial snippets, private/unsupported URLs,
licensed path escapes and encoded traversal, approved/unapproved redirects,
robots/retention denial, duplicate mirrors, zero/exhausted/durable budgets,
cancellation/deadline, profile withdrawal and report integrity. API fixtures use
real disposable PostgreSQL schemas and encrypted custody with synthetic search
and page responses. They are not actual search-service qualification.

For an actually configured reviewed deployment, a bounded one-search/two-page
manual check can call:

```python
from services.research.web import load_profile, component_pins, run_web_research
profile = load_profile()
report = run_web_research(
    "A public, non-sensitive qualification question",
    limits={"max_searches": 1, "max_pages": 2},
    expected_pins=component_pins(profile),
)
```

Record the actual service/source approvals, frozen pins, attempts, source receipts
and result separately from offline evidence. The implementation campaign did
not supply or activate an approved SearXNG service and made no real search call.

Actual December 3 NASA/NWS access, web/native integration, automated quality results and final activation are recorded in [live primary-source research](../../docs/dev/live-research-20261203.md). Extractive primary research is active; native interpretation remains unqualified and off by default.
