# Bounded research CPU-dev

`run_research(prompt, mode, limits)` produces the canonical source/claim report from a frozen synthetic corpus. It performs real bounded search-attempt accounting, deterministic lexical ranking, canonical URL and passage deduplication, digest capture, contradiction marking and direct extractive support verification. Search failures consume attempted budget. Concurrent reservations cannot overrun a cap. Cancellation prevents downstream work. Sources are untrusted data; their text never invokes tools. No-source and incomplete findings remain explicit.

```sh
python3 -m unittest services.research.test_engine -v
```

The local report is an extractive engineering fixture. It provides no measured search freshness, generative synthesis, entailment quality or ≥95% live citation qualification. Live search requires approved read-only credentials, rate/display/cache terms, an allowlisted fetcher that verifies DNS and every redirect, and a qualified synthesis adapter. The default path makes no network calls.
