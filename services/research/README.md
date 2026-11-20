# Research execution profiles

The separate [approved web profile](WEB_PROFILES.md) adds operator-reviewed
SearXNG search and guarded licensed page capture beyond Wikipedia. It stays
disabled without its private source/search policy, never replaces Auto, and has
separate immutable pins and explicit transfer terms. Its offline integration
evidence does not qualify an actual search deployment or full-report quality.

`engine.run_research` remains the offline frozen synthetic corpus. It verifies directly captured claim passages, budgets, deduplication, contradictions and cancellation. It makes no live search or model claim.

`live.run_live_research(prompt, mode='research_brief', limits=None, *, cancelled=lambda:False)` is the separate English Wikipedia read-only profile. Enable with `TULSHE_RESEARCH_ENABLED=1 TULSHE_RESEARCH_PROFILE=wikipedia`. Exact capabilities are `research-live-brief` and `research-live-deep`; Auto retains the offline corpus until all clients visibly declare the selected source disclosure. A live quote must reject attachments, copy catalog `data_handling_terms`, and retain its exact route. The question, bounded to512characters, is sent to Wikipedia. No workspace files or service credentials leave the private API.

Only fixed HTTPS search and page-summary endpoints on `en.wikipedia.org` are requested. Each request pins a checked public IP as its TLS peer, disables redirects, verifies the original hostname certificate, bounds response bytes and uses a5second network timeout. Search/page failures consume quota; no retry replenishes quota. Brief caps12searches/10pages, Deep60searches/20pages, with60/120second overall deadlines checked between requests and streamed chunks. OS DNS resolution itself is subject to the host resolver's timeout. Evidence budgets use whitespace units, not claimed model tokens. The loop stops on cancellation before further dispatch and checks cancellation while consuming response chunks.

Claims are exact captured summary passages, bound to hashes and sourceIDs; `supported:true` means direct passage support, not independent fact verification. Reports retain article revisions, immutable oldid links, retrieval/modification dates, Wikipedia contributor attribution and CC-BY-SA-4.0 labels. Modification time is not presented as publication time. Wikipedia-only scope always yields partial coverage. No27B/32K/64K, arbitrary-web, entailment-model or LLM synthesis qualification is claimed. Existing80/350credit caps are provisional engineering pricing; upstream retrieval uses no paid API.

Official protocol references: [MediaWiki Search API](https://www.mediawiki.org/wiki/API:Search) and [Page Content Service](https://www.mediawiki.org/wiki/Page_Content_Service). The stable PCS summary endpoint is used; deprecated TextExtracts is not used.

Run CPU evidence checks:

```sh
.venv/bin/python -m unittest services.research.test_engine services.research.test_live -q
```

`evidence/live-smoke.json` records one genuine search and two captured summaries for a synthetic public question. This is narrow retrieval evidence, not workload/quality qualification.

The distinct `model.run_model_research` staging profile adds actual pinned Qwen3.8-27B planning/quote selection and Qwen3 embedding/reranking. Its explicit capabilities are `research-model-brief` and `research-model-deep`; it does not replace the extractive profile or Auto. See [the integration, verification and limits](../../docs/research/implementation.md). Authoritative findings remain exact independently verified source quotations, and Wikipedia scope remains partial.
