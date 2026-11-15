# Q17: explicit, bounded live research

The public API case asks the synthetic public question “Photosynthesis” with one Wikipedia search and at most two summary captures. It verifies explicit-only selection, copied transfer terms, partial coverage, exact passage hashes and revision links, contributor/license attribution, one capped settlement and tenant denial. Workspace files and unsupported options fail before dispatch. The offline transport cases independently check fixed-origin GET requests, absent credentials/cookies, malformed/foreign sources, redirect denial and exhaustion without replenished budget.

```sh
TULSHE_API_URL=http://127.0.0.1:8000 \
TULSHE_VERIFY_DATABASE_URL=postgresql://tulshe:tulshe_dev_only@127.0.0.1:55432/tulshe \
TULSHE_VERIFY_EVIDENCE_DIR=artifacts/verification/q17 \
.venv/bin/python -m pytest tests/verification/q17 -q
```

This is attributed English Wikipedia summary retrieval. It does not qualify full-web search, independent corroboration, entailment, model synthesis, a 27B model, language coverage or representative research quality/latency. The public report preserves CC-BY-SA-4.0 attribution and links to the captured revisions.
