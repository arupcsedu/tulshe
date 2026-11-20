"""Independent report-authority and budget tests; all network bodies synthetic.

No live profile, deployment approval, source terms or human citation acceptance
is supplied by these fixtures. Publication is tested independently of its worker.
"""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import hashlib
import json
from urllib.parse import parse_qs, urlsplit

import pytest

from services.api import research_web
from services.research import web
from services.research.engine import ResearchError


@pytest.fixture
def independent_profile():
    return web.parse_profile({
        "schema_version": "1.0.0", "id": "independent-synthetic", "label": "Synthetic index only",
        "version": "fixture-v1", "search_origin": "https://index.fixture.example",
        "search_recipients": ["Synthetic transport; no external call"],
        "terms_version": "fixture-not-real-approval", "retention_policy": "Synthetic no-network fixture",
        "terms_approved": True, "sources_approved": True, "no_paid_upstreams": True,
        "expires_at": (datetime.now(timezone.utc) + timedelta(hours=2)).isoformat(),
        "sources": [{"host": host, "license": "Original synthetic CC0 evidence", "retention_days": 1,
                     "max_capture_chars": 24000, "path_prefixes": ["/docs/"]}
                    for host in ["one.fixture.example", "two.fixture.example"]],
    })


class IndependentNetwork:
    def __init__(self, bodies=None):
        self.bodies = bodies or {"https://one.fixture.example/docs/one": "one two three four"}
        self.calls = []

    def __call__(self, url, **kwargs):
        self.calls.append(url)
        part = urlsplit(url)
        if part.hostname == "index.fixture.example":
            candidates = [{"url": value, "title": "Synthetic captured source"} for value in self.bodies]
            if parse_qs(part.query)["pageno"] != ["1"]:
                candidates = []
            return 200, {"content-type": "application/json"}, json.dumps({"results": candidates}).encode()
        if part.path == "/robots.txt":
            return 404, {"content-type": "text/plain"}, b""
        return 200, {"content-type": "text/plain"}, self.bodies[url].encode()


def captured(profile, network=None, **limits):
    return web.run_web_research("Independent synthetic source question", profile=profile,
                                limits=limits or None, _request=network or IndependentNetwork())


def quote(profile, **limits):
    return {"mode": "research_brief", "route": "approved-web-readonly", "retention_days": 1,
            "research_web_pins": web.component_pins(profile), "parameters": {},
            "limits": {"max_report_bytes": 120000, "max_pages": 10, "max_searches": 12,
                       "max_evidence_units": 12000, **limits}}


def publication_profile(monkeypatch, profile):
    def load(*, expected_sha256=None):
        if expected_sha256 != profile.sha256:
            raise ResearchError("PROFILE_CHANGED", "Independent policy mismatch")
        return profile
    monkeypatch.setattr(research_web, "load_profile", load)


def test_extractive_catalog_never_promises_unmetered_model_output_tokens(independent_profile):
    caps = web.capabilities("creator", 7, profile=independent_profile, enabled=True)
    for cap in caps:
        assert "max_output_tokens" not in cap["limits"]
        assert "max_tokens" not in cap["limits"]
        assert cap["limits"]["max_evidence_units"] > 0
        assert cap["limits"]["max_report_bytes"] == 120000


def test_legacy_model_output_limit_is_rejected_before_transfer(independent_profile):
    network = IndependentNetwork()
    with pytest.raises(ResearchError) as error:
        captured(independent_profile, network, max_output_tokens=2500)
    assert error.value.code == "INVALID_BUDGET" and network.calls == []


@pytest.mark.parametrize("key", ["max_evidence_units", "evidence_units", "max_tokens", "tokens"])
def test_captured_units_are_explicit_and_legacy_aliases_remain_internal(independent_profile, key):
    report = captured(independent_profile, **{key: 4})
    assert report["budget"]["evidence_units_used"] == 4
    assert report["budget"]["evidence_units_limit"] == 4
    assert "not model tokens" in report["budget"]["unit_label"]
    assert "tokens_used" not in report["budget"]


def test_capture_budget_exhaustion_retains_attempt_but_no_unadmitted_excerpt(independent_profile):
    report = captured(independent_profile, max_evidence_units=3)
    assert report["completion_reason"] == "evidence_budget_exhausted"
    assert report["sources"] == [] and report["claims"] == []
    assert report["budget"]["pages_used"] == 1 and report["budget"]["evidence_units_used"] == 0


@pytest.mark.parametrize("limits", [{"max_evidence_units": 4, "max_tokens": 3},
                                     {"max_evidence_units": 4, "tokens": True},
                                     {"max_searches": 1, "searches": 2}, []])
def test_conflicting_or_malformed_budget_promises_fail_before_any_request(independent_profile, limits):
    network = IndependentNetwork()
    with pytest.raises(ResearchError):
        web.run_web_research("Synthetic question", profile=independent_profile, limits=limits, _request=network)
    assert network.calls == []


def test_multibyte_report_trimming_keeps_byte_budget_and_source_integrity(independent_profile):
    network = IndependentNetwork({"https://one.fixture.example/docs/large": "界" * 23000})
    report = captured(independent_profile, network, max_report_bytes=24000)
    assert len(json.dumps(report, ensure_ascii=False).encode()) <= 24000 - 4096
    assert report["completion_reason"] == "output_budget_exhausted"
    source = report["sources"][0]
    assert source["digest"] == hashlib.sha256(source["passage"].encode()).hexdigest()
    assert report["claims"][0]["text"] == source["passage"]
    assert source["captured_excerpt_chars"] == 23000


def test_publication_rejects_fabricated_future_capture_time(independent_profile, monkeypatch):
    publication_profile(monkeypatch, independent_profile)
    report = captured(independent_profile)
    future = datetime.now(timezone.utc) + timedelta(hours=1)
    report["sources"][0].update(retrieved_at=future.isoformat(), expires_at=(future + timedelta(days=1)).isoformat())
    with pytest.raises(ResearchError) as error:
        research_web.validate_publication(quote(independent_profile), {"report": report})
    assert error.value.code == "REPORT_POLICY"


def test_publication_retention_metadata_must_equal_reviewed_policy(independent_profile, monkeypatch):
    publication_profile(monkeypatch, independent_profile)
    report = captured(independent_profile)
    report["sources"][0]["retention_days"] = 30
    with pytest.raises(ResearchError) as error:
        research_web.validate_publication(quote(independent_profile), {"report": report})
    assert error.value.code == "REPORT_POLICY"


def test_publication_rejects_excerpts_beyond_admitted_evidence_budget(independent_profile, monkeypatch):
    publication_profile(monkeypatch, independent_profile)
    report = captured(independent_profile)
    with pytest.raises(ResearchError) as error:
        research_web.validate_publication(quote(independent_profile, max_evidence_units=3), {"report": report})
    assert error.value.code == "REPORT_POLICY"


def test_publication_rejects_more_sources_than_admitted_pages(independent_profile, monkeypatch):
    publication_profile(monkeypatch, independent_profile)
    network = IndependentNetwork({"https://one.fixture.example/docs/one": "one two three four",
                                  "https://two.fixture.example/docs/two": "different independent synthetic excerpt"})
    report = captured(independent_profile, network)
    assert len(report["sources"]) == 2
    with pytest.raises(ResearchError) as error:
        research_web.validate_publication(quote(independent_profile, max_pages=1), {"report": report})
    assert error.value.code == "REPORT_POLICY"


@pytest.mark.parametrize("mutation", ["sources_null", "bad_port"])
def test_malformed_retained_report_receives_typed_policy_failure(independent_profile, monkeypatch, mutation):
    publication_profile(monkeypatch, independent_profile)
    report = captured(independent_profile)
    if mutation == "sources_null":
        report["sources"] = None
    else:
        report["sources"][0]["url"] = "https://one.fixture.example:bad/docs/one"
    with pytest.raises(ResearchError) as error:
        research_web.validate_publication(quote(independent_profile), {"report": report})
    assert error.value.code == "REPORT_POLICY"
