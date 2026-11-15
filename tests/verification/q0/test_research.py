"""Independent frozen-corpus and budget checks. These are D0, not live search evidence."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

import pytest

from services.research.engine import ResearchBudget, ResearchError, canonical_url, run_research, verify_report


def source(ident, passage, **extra):
    return {"id": ident, "topic": "observatory", "title": f"Synthetic record {ident}", "url": f"https://evidence.example.test/{ident}", "passage": passage, "published_at": "2026-01-01T00:00:00Z", **extra}


def test_independent_corpus_dedup_dates_and_direct_claim_support():
    original = source("one", "The observatory opened in 2024.")
    mirror = source("two", original["passage"], canonical_url=original["url"])
    report = run_research("observatory", corpus=[mirror, original], now=lambda: datetime(2026, 11, 14, tzinfo=timezone.utc))
    assert len(report["sources"]) == 1
    assert report["sources"][0]["retrieved_at"] == "2026-11-14T00:00:00Z"
    assert report["claims"][0]["text"] == original["passage"]
    assert report["budget"]["pages_used"] == 2  # Both inspected attempts count.
    verify_report(report)


def test_unavailable_source_attempt_does_not_replenish_budget():
    corpus = [source("a", "Observatory record unavailable.", unavailable=True), source("b", "Observatory record published.")]
    report = run_research("observatory", corpus=corpus, limits={"max_pages": 1})
    assert report["budget"]["pages_used"] == 1
    assert report["completion_reason"] == "page_budget_exhausted"
    assert report["coverage"] == "none"
    assert report["unresolved_questions"]


def test_contradiction_is_visible_and_report_remains_partial():
    corpus = [source("one", "Observatory opened in 2024."), source("two", "Observatory opened in 2025.", contradicts="one")]
    report = run_research("observatory", corpus=corpus)
    assert report["coverage"] == "partial"
    assert all(claim["conflict"] for claim in report["claims"])
    assert all(record["conflict"] for record in report["sources"])
    assert report["unresolved_questions"]


def test_cancel_midway_stops_further_page_attempts():
    calls = 0
    def cancelled():
        nonlocal calls
        calls += 1
        return calls >= 3
    report = run_research("observatory", corpus=[source("one", "Observatory first record."), source("two", "Observatory second record.")], cancelled=cancelled)
    assert report["completion_reason"] == "cancelled"
    assert report["coverage"] == "partial"
    assert report["budget"]["pages_used"] == 1


def test_research_budget_reservations_are_atomic_under_contention():
    budget = ResearchBudget(12, 10)
    with ThreadPoolExecutor(max_workers=24) as pool:
        accepted = list(pool.map(lambda _: budget.reserve("search"), range(200)))
    assert sum(accepted) == 12
    assert budget.snapshot()["searches_used"] == 12
    assert not budget.reserve("search")


@pytest.mark.parametrize("host", ["127.0.0.1", "10.0.0.1", "169.254.169.254", "::1"])
def test_explicit_allowlist_never_overrides_private_ip_policy(host):
    literal = f"[{host}]" if ":" in host else host
    with pytest.raises(ResearchError):
        canonical_url(f"https://{literal}/", allowed_hosts={host})


def test_fabricated_id_and_tampered_passage_are_independently_rejected():
    report = run_research("observatory", corpus=[source("one", "Observatory first record.")])
    report["claims"][0]["source_ids"] = ["invented"]
    with pytest.raises(ResearchError) as error:
        verify_report(report)
    assert error.value.code == "FABRICATED_CITATION"
    report = run_research("observatory", corpus=[source("one", "Observatory first record.")])
    report["sources"][0]["passage"] = "Changed after capture."
    with pytest.raises(ResearchError) as error:
        verify_report(report)
    assert error.value.code == "EVIDENCE_INTEGRITY"
