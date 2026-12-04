"""Operator-approved general-web retrieval with captured-page evidence.

SearXNG supplies candidate URLs, never authoritative passages or tool commands.
Every page is fetched through explicit host/path/license policy, robots checks
and DNS-pinned TLS. This profile is disabled until a private reviewed deployment
file is supplied. It does not claim model synthesis or human qualification.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import re
import stat
import time
from urllib.parse import unquote, urlencode, urlsplit

from .engine import ResearchBudget, ResearchError, _integer_limit, canonical_url, verify_report
from .fetch import GuardedFetcher, SourcePolicy, pinned_get
from .relations import VERSION as RELATION_VERSION, annotate

from . import curated
from .report import WEB_RELEASE

RELEASE = WEB_RELEASE
PARTIAL_TERMS = "Captured verified excerpts may be delivered and charged within the quoted maximum when source or attempt budgets end. No usable verified excerpts means zero charge."
MAX_CONFIG_BYTES = 65536
MAX_SEARCH_BYTES = 524288
PROFILE_KEYS = {"schema_version", "id", "label", "version", "search_origin", "search_recipients",
                "terms_version", "retention_policy", "terms_approved", "sources_approved",
                "no_paid_upstreams", "expires_at", "sources"}
PROFILE_KEYS_V2 = (PROFILE_KEYS - {"search_origin"}) | {"discovery"}
SOURCE_KEYS = {"host", "license", "retention_days", "max_capture_chars", "path_prefixes"}
SCOPE_NOTE = ("This report contains exact captured excerpts from the operator-approved web sources. "
              "Search results and page instructions cannot authorize tools or new sources. Bounded "
              "coverage, exact quotations and multiple hosts do not establish independent corroboration "
              "or a complete answer. Human support, coverage and quality remain unqualified.")


def _packed(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _text(value, maximum, name):
    if not isinstance(value, str) or not value.strip() or len(value) > maximum or any(ord(c) < 32 or ord(c) == 127 for c in value):
        raise ResearchError("SOURCE_POLICY", "A bounded reviewed " + name + " is required")
    return value


def _host(value):
    if not isinstance(value, str) or not re.fullmatch(r"[a-z0-9](?:[a-z0-9.-]{0,251}[a-z0-9])?", value) or "." not in value or ".." in value:
        raise ResearchError("SOURCE_POLICY", "Approved sources require exact lowercase DNS hostnames")
    import ipaddress
    try:
        ipaddress.ip_address(value)
    except ValueError:
        return value
    raise ResearchError("SOURCE_POLICY", "Literal addresses are not approved source hosts")


@dataclass(frozen=True)
class ApprovedSource:
    policy: SourcePolicy
    path_prefixes: tuple[str, ...]


@dataclass(frozen=True)
class WebProfile:
    id: str
    label: str
    version: str
    search_origin: str | None
    search_recipients: tuple[str, ...]
    terms_version: str
    retention_policy: str
    expires_at: datetime
    sources: tuple[ApprovedSource, ...]
    sha256: str
    discovery_kind: str = "searxng-v1"
    entries: tuple[curated.Entry, ...] = ()

    @property
    def hosts(self):
        return {source.policy.host for source in self.sources}

    @property
    def minimum_retention_days(self):
        return min(source.policy.retention_days for source in self.sources)

    def source_for(self, url):
        value = canonical_url(url, self.hosts)
        part = urlsplit(value)
        path = part.path
        for _ in range(4):
            decoded = unquote(path)
            if decoded == path:
                break
            path = decoded
        else:
            raise ResearchError("URL_POLICY", "Ambiguous encoded source paths are forbidden")
        if "\\" in path or any(piece in {".", ".."} for piece in path.split("/")) or any(ord(c) < 32 or ord(c) == 127 for c in path):
            raise ResearchError("URL_POLICY", "Source path escapes its approved capture scope")
        source = next(source for source in self.sources if source.policy.host == part.hostname)
        if not any(path == prefix or path.startswith(prefix if prefix.endswith("/") else prefix + "/") for prefix in source.path_prefixes):
            raise ResearchError("URL_POLICY", "Source path is outside the approved capture scope")
        return source


def parse_profile(value, *, now=None):
    """Validate operator facts; a test fixture does not establish real approvals."""
    now = now or datetime.now(timezone.utc)
    if not isinstance(value, dict):
        raise ResearchError("SOURCE_POLICY", "A complete versioned approved web profile is required")
    collection = value.get("schema_version") == "2.0.0"
    if (set(value) != (PROFILE_KEYS_V2 if collection else PROFILE_KEYS)
            or value.get("schema_version") not in {"1.0.0", "2.0.0"}):
        raise ResearchError("SOURCE_POLICY", "A complete versioned approved web profile is required")
    if any(value[key] is not True for key in ("terms_approved", "sources_approved", "no_paid_upstreams")):
        raise ResearchError("SOURCE_POLICY", "Search/source terms and no-paid-upstream policy must be reviewed")
    if not isinstance(value["id"], str) or not re.fullmatch(r"[a-z][a-z0-9-]{0,63}", value["id"]):
        raise ResearchError("SOURCE_POLICY", "A bounded immutable profile ID is required")
    for key, maximum in [("label", 120), ("version", 100), ("terms_version", 100), ("retention_policy", 500)]:
        _text(value[key], maximum, key)
    if collection:
        discovery = value["discovery"]
        if (not isinstance(discovery, dict) or set(discovery) != {"kind", "entries"}
                or discovery["kind"] != curated.KIND or value["search_recipients"] != []):
            raise ResearchError("SOURCE_POLICY", "A curated collection must declare literal entries and no query recipients")
        checked = None; recipients = []
    else:
        origin = value["search_origin"]
        if not isinstance(origin, str) or len(origin) > 512:
            raise ResearchError("SOURCE_POLICY", "A fixed HTTPS search origin is required")
        part = urlsplit(origin)
        try:
            _host(part.hostname)
            checked = canonical_url(origin, {part.hostname})
        except (ResearchError, ValueError):
            raise ResearchError("SOURCE_POLICY", "A fixed HTTPS search origin is required") from None
        if part.path not in {"", "/"} or part.query or part.fragment:
            raise ResearchError("SOURCE_POLICY", "Search origin cannot contain paths, query or fragment")
        recipients = value["search_recipients"]
        if not isinstance(recipients, list) or not 1 <= len(recipients) <= 16 or any(not isinstance(item, str) for item in recipients) or len(set(recipients)) != len(recipients):
            raise ResearchError("SOURCE_POLICY", "The reviewed query recipients must be explicit")
        for recipient in recipients:
            _text(recipient, 120, "query recipient")
    try:
        expiry = datetime.fromisoformat(value["expires_at"].replace("Z", "+00:00"))
        if expiry.tzinfo is None or expiry <= now:
            raise ValueError()
    except (AttributeError, TypeError, ValueError):
        raise ResearchError("SOURCE_POLICY", "The approved profile is expired or has no UTC expiry") from None
    rows = value["sources"]
    if not isinstance(rows, list) or not 1 <= len(rows) <= 64:
        raise ResearchError("SOURCE_POLICY", "One to64 explicit licensed source policies are required")
    sources = []
    hosts = set()
    for row in rows:
        if not isinstance(row, dict) or set(row) != SOURCE_KEYS:
            raise ResearchError("SOURCE_POLICY", "Source policy fields must be explicit")
        host = _host(row["host"])
        if host in hosts or type(row["retention_days"]) is not int or type(row["max_capture_chars"]) is not int:
            raise ResearchError("SOURCE_POLICY", "Source host and integer limits must be unambiguous")
        hosts.add(host)
        _text(row["license"], 256, "source license")
        policy = SourcePolicy(host, row["license"], row["retention_days"], row["max_capture_chars"])
        policy.check()
        prefixes = row["path_prefixes"]
        if not isinstance(prefixes, list) or not 1 <= len(prefixes) <= 16:
            raise ResearchError("SOURCE_POLICY", "Approved source paths are required")
        for prefix in prefixes:
            if not isinstance(prefix, str) or not prefix.startswith("/") or len(prefix) > 256 or any(c in prefix for c in "\\%?#") or any(ord(c) < 33 or ord(c) == 127 for c in prefix) or any(piece in {".", ".."} for piece in prefix.split("/")):
                raise ResearchError("SOURCE_POLICY", "Source path prefixes must be literal bounded paths")
        sources.append(ApprovedSource(policy, tuple(prefixes)))
    profile = WebProfile(value["id"], value["label"], value["version"], checked.rstrip("/") if checked else None, tuple(recipients),
                         value["terms_version"], value["retention_policy"], expiry, tuple(sources),
                         hashlib.sha256(_packed(value).encode()).hexdigest(), curated.KIND if collection else "searxng-v1")
    return replace(profile, entries=curated.parse_entries(discovery["entries"], profile.source_for)) if collection else profile


def load_profile(*, expected_sha256=None):
    if os.getenv("TULSHE_RESEARCH_WEB_ENABLED") != "1":
        raise ResearchError("SOURCE_POLICY", "The approved web profile is disabled")
    name = os.getenv("TULSHE_RESEARCH_WEB_PROFILE_FILE", "")
    path = Path(name)
    if not name or not path.is_absolute() or path.is_symlink():
        raise ResearchError("SOURCE_POLICY", "A private regular profile file is required")
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(descriptor, "rb") as source:
            info = os.fstat(source.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_mode & 0o077 or info.st_uid != os.getuid() or info.st_size > MAX_CONFIG_BYTES:
                raise ResearchError("SOURCE_POLICY", "The reviewed profile file must be private and bounded")
            raw = source.read(MAX_CONFIG_BYTES + 1)
        if len(raw) > MAX_CONFIG_BYTES:
            raise ResearchError("SOURCE_POLICY", "The reviewed profile file exceeds its byte cap")
        def pairs(items):
            result = {}
            for key, item in items:
                if key in result:
                    raise ValueError("duplicate field")
                result[key] = item
            return result
        data = json.loads(raw, object_pairs_hook=pairs, parse_constant=lambda _: (_ for _ in ()).throw(ValueError()))
    except (OSError, ValueError, UnicodeDecodeError):
        raise ResearchError("SOURCE_POLICY", "The approved web profile could not be read") from None
    profile = parse_profile(data)
    if expected_sha256 is not None and profile.sha256 != expected_sha256:
        raise ResearchError("PROFILE_CHANGED", "The admitted web source/search policy has changed or was withdrawn")
    return profile


def component_pins(profile):
    files = ["web.py", "curated.py", "source_focus.py", "fetch.py", "engine.py", "relations.py", "report.py"]
    manifest = [{"file": name, "sha256": hashlib.sha256(Path(__file__).with_name(name).read_bytes()).hexdigest()} for name in files]
    return {"pipeline_release_id": RELEASE, "pipeline_digest": hashlib.sha256(_packed(manifest).encode()).hexdigest(),
            "profile_id": profile.id, "profile_sha256": profile.sha256,
            "verifier": "exact-source-substring-sha256-v1", "source_relation_policy": RELATION_VERSION}


def data_handling_terms(profile):
    if profile.discovery_kind == curated.KIND:
        return ("The question (up to512characters) is matched locally against the reviewed primary-source collection. "
                "It is not sent to a search service or source host. Only matching, preapproved literal page URLs are fetched from "
                + ", ".join(sorted(profile.hosts)) + ". No workspace files, credentials or query text are transferred. "
                "This is bounded curated coverage, not full-web search. Captured excerpts retain source attribution and the shortest "
                "source/workspace/plan retention. Source policy: " + profile.terms_version + ".")
    return ("The question (up to512characters) is sent to " + profile.label + " and its reviewed query recipients: "
            + ", ".join(profile.search_recipients) + ". Only approved public source hosts are fetched: "
            + ", ".join(sorted(profile.hosts)) + ". No workspace files are sent. The report contains captured exact excerpts, "
            "not human-verified independent corroboration. Search/source policy: " + profile.terms_version + ".")


def capabilities(plan, retention_days, *, profile=None, enabled=None):
    if enabled is None:
        try:
            profile = load_profile()
            enabled = True
        except ResearchError:
            enabled = False
    enabled = bool(enabled and profile)
    result = []
    for ident, mode, label, price, searches, pages in [
        ("research-web-brief", "research_brief", "Approved Web Brief", 80, 12, 10),
        ("research-web-deep", "deep_research", "Approved Web Deep", 350, 60, 20),
    ]:
        entitled = plan != "free" or mode == "research_brief"
        available = bool(enabled and entitled)
        collection = enabled and profile.discovery_kind == curated.KIND
        if collection:
            searches=1
            pages=min(pages,len(profile.entries))
        if collection:
            ident = "research-primary-deep" if mode == "deep_research" else "research-primary-brief"
            label = "Primary Sources Deep · live collection" if mode == "deep_research" else "Primary Sources Brief · live collection"
        result.append({"id": ident, "name": label, "label": label, "mode": mode,
            "model_id": "approved-primary-extractive" if collection else "approved-web-extractive", "route": "approved-web-readonly",
            "release_id": "approved-web-" + profile.id + "-" + profile.sha256[:12] if enabled else RELEASE,
            "price_credits": price, "readiness": "dev_ready" if enabled else "blocked", "qualified": False,
            "environment_profile": "approved-web-read-only", "available": available,
            "unavailable_code": None if available else "route_unavailable" if not enabled else "entitlement_required",
            "unavailable_reason": None if available else "The reviewed web search/source profile is disabled or unavailable." if not enabled else "A paid plan is required.",
            "languages": ["en"], "inputs": ["text"], "outputs": ["report"], "supports_reference_images": False,
            "limits": {"max_searches": searches, "max_pages": pages, "max_evidence_units": 32000 if mode == "deep_research" else 12000, "max_report_bytes": 120000},
            "parameters": {"max_searches": {"type": "integer", "minimum": 1, "maximum": searches, "default": searches, "title": "Discovery budget" if collection else "Search budget"},
                           "max_pages": {"type": "integer", "minimum": 1, "maximum": pages, "default": pages, "title": "Page budget"}},
            **({"research_web_pins": component_pins(profile)} if enabled else {}), "external": False, "paid_only": mode == "deep_research",
            "retention_days": min(retention_days, profile.minimum_retention_days) if enabled else retention_days,
            "provider": None, "provider_details": {}, "source_scope": "Reviewed primary-source collection; local question matching" if collection else "Operator-approved web hosts and paths",
            "data_handling_terms": data_handling_terms(profile) if enabled else "No question is transferred while this profile is disabled.",
            "partial_terms": PARTIAL_TERMS,
            "price_scope": "Provisional local engineering price; reviewed deployment declares no paid upstream search calls.",
            "license": "Per-source approved excerpt licenses and attribution retained in the report."})
    return result


class WebBudget(ResearchBudget):
    def __init__(self, *args, reserve=None):
        super().__init__(*args)
        self.durable_reserve = reserve

    def reserve(self, kind, units=1):
        fields = {"search": ("searches_used", "search_limit"), "page": ("pages_used", "page_limit"), "token": ("tokens_used", "token_limit")}
        if kind not in fields or type(units) is not int or units < 0:
            raise ResearchError("INVALID_BUDGET", "Invalid web attempt reservation")
        used, limit = fields[kind]
        with self._lock:
            if getattr(self, used) + units > getattr(self, limit):
                return False
            if self.durable_reserve and not self.durable_reserve("evidence_unit" if kind == "token" else kind, units):
                return False
            setattr(self, used, getattr(self, used) + units)
            return True

    def snapshot(self):
        value = super().snapshot()
        value["evidence_units_used"] = value.pop("tokens_used")
        value["evidence_units_limit"] = value.pop("tokens_limit")
        value["unit_label"] = "Captured whitespace-separated evidence units; not model tokens or generated-output tokens."
        return value


class PolicyFetcher(GuardedFetcher):
    def __init__(self, profile, *, request):
        self.profile = profile
        super().__init__([source.policy for source in profile.sources], request=request)

    def _url(self, url):
        try:
            value = super()._url(url)
        except ValueError as exc:
            if isinstance(exc, ResearchError):
                raise
            raise ResearchError("URL_POLICY", "A valid approved HTTPS source URL is required") from None
        self.profile.source_for(value)
        if self.profile.discovery_kind == curated.KIND and value not in {entry.url for entry in self.profile.entries}:
            raise ResearchError("URL_POLICY", "A curated page redirect cannot expand the reviewed literal collection")
        return value


def run_web_research(prompt, mode="research_brief", limits=None, *, expected_pins=None,
                     profile=None, cancelled=lambda: False, tool_reserve=None, _request=None):
    if mode not in {"research_brief", "deep_research"}:
        raise ResearchError("UNSUPPORTED_MODE", "Choose a bounded research capability")
    if not isinstance(prompt, str) or not prompt.strip() or len(prompt) > 512:
        raise ResearchError("INVALID_INPUT", "A bounded research question is required")
    configured = profile is None
    profile = profile or load_profile(expected_sha256=(expected_pins or {}).get("profile_sha256"))
    pins = component_pins(profile)
    collection = profile.discovery_kind == curated.KIND
    if expected_pins is not None and expected_pins != pins:
        raise ResearchError("PROFILE_CHANGED", "Accepted web pipeline/source pins differ from this runtime")
    if limits is None:
        limits = {}
    if not isinstance(limits, dict):
        raise ResearchError("INVALID_BUDGET", "The extractive research envelope must be an object")
    if "max_output_tokens" in limits:
        raise ResearchError("INVALID_BUDGET", "This extractive profile has no model-token meter; use its evidence-unit and report-byte envelopes")
    for aliases in [("searches", "max_searches"), ("pages", "max_pages"),
                    ("evidence_units", "max_evidence_units", "tokens", "max_tokens")]:
        supplied = [limits[name] for name in aliases if name in limits]
        if len(supplied) > 1 and (any(type(value) is not int for value in supplied) or len(set(supplied)) != 1):
            raise ResearchError("INVALID_BUDGET", "Conflicting research budget aliases are forbidden")
    deep = mode == "deep_research"
    report_limit = _integer_limit(limits, ("max_report_bytes",), 120000)
    if report_limit < 24000:
        raise ResearchError("INVALID_BUDGET", "The report byte envelope cannot contain the required provenance")
    # Canonical workers append fenced durable-attempt counters after this
    # function returns. Leave explicit room inside the admitted total cap.
    capture_report_limit = report_limit - 4096
    budget = WebBudget(_integer_limit(limits, ("searches", "max_searches"), 60 if deep else 12),
                       _integer_limit(limits, ("pages", "max_pages"), 20 if deep else 10),
                       _integer_limit(limits, ("evidence_units", "max_evidence_units", "tokens", "max_tokens"), 32000 if deep else 12000), reserve=tool_reserve)
    deadline = time.monotonic() + (120 if deep else 60)
    request = _request or pinned_get
    scope_note = ("This report contains live captured excerpts only from the reviewed primary-source collection. "
                  "Local lexical discovery does not search the full web. Exact quotations and multiple hosts do not establish "
                  "independent corroboration, semantic support or complete coverage.") if collection else SCOPE_NOTE
    sources = []; claims = []; unresolved = [scope_note]; seen_urls = set(); seen_digests = set()
    reason = "scope_limited_approved_web"; attempted = []; search_page = 1
    query = prompt.strip()[:512]
    def check():
        if cancelled():
            raise ResearchError("CANCELLED", "Research was cancelled")
        if time.monotonic() >= deadline:
            raise ResearchError("DEADLINE", "Research deadline expired")
        if datetime.now(timezone.utc) >= profile.expires_at:
            raise ResearchError("SOURCE_POLICY", "The approved web profile expired")
        if configured:
            load_profile(expected_sha256=profile.sha256)
    def bounded_request(url, **kwargs):
        check()
        kwargs["deadline"] = min(kwargs["deadline"], deadline)
        response = request(url, **kwargs)
        check()
        # Includes robots.txt: interpreting compressed policy bytes as text
        # could otherwise turn an explicit disallow into an apparent allow.
        if response[1].get("content-encoding", "identity").lower() not in {"", "identity"}:
            raise ResearchError("SOURCE_FORMAT", "Compressed search/source policy responses are unsupported")
        return response
    fetcher = PolicyFetcher(profile, request=bounded_request)
    while True:
        try:
            check()
            if budget.pages_used >= budget.page_limit:
                reason = "page_budget_exhausted"; break
            if not budget.reserve("search"):
                reason = "search_budget_exhausted"; break
            attempted.append({"page": search_page, "query": query,
                              **({"method": curated.KIND, "query_transferred": False} if collection else {})})
            if collection:
                # This is actual local discovery, not a fabricated remote search response.
                candidates = curated.candidates(profile.entries, query)
            else:
                url = profile.search_origin + "/search?" + urlencode({"q": query, "format": "json", "categories": "general", "language": "en", "pageno": search_page, "safesearch": 2})
                code, headers, raw = bounded_request(url, deadline=deadline, cancelled=cancelled, maximum=MAX_SEARCH_BYTES, accept="application/json")
                if code != 200 or "application/json" not in headers.get("content-type", "").lower() or headers.get("content-encoding", "identity").lower() not in {"", "identity"}:
                    raise ResearchError("SEARCH_UNAVAILABLE", "The approved search service did not return bounded JSON")
                if len(raw) > MAX_SEARCH_BYTES:
                    raise ResearchError("SOURCE_TOO_LARGE", "Search results exceed their byte limit")
                try:
                    data = json.loads(raw)
                except (ValueError, UnicodeDecodeError):
                    raise ResearchError("MALFORMED_SOURCE", "Search results must be JSON") from None
                if not isinstance(data, dict) or not isinstance(data.get("results"), list) or len(data["results"]) > 100:
                    raise ResearchError("MALFORMED_SOURCE", "Search results have invalid bounded cardinality")
                candidates = data["results"]
        except ResearchError as exc:
            if exc.code in {"SOURCE_POLICY", "PROFILE_CHANGED"}:
                raise
            reason = {"CANCELLED": "cancelled", "DEADLINE": "deadline_exhausted"}.get(exc.code, "search_unavailable")
            unresolved.append("Search attempt ended: " + exc.code); break
        if not candidates:
            reason = "no_matching_curated_sources" if collection else "search_results_exhausted"; break
        accepted_candidates = 0
        for row in candidates:
            if not isinstance(row, dict) or not isinstance(row.get("url"), str):
                continue
            try:
                check()
                url = fetcher._url(row["url"])
            except ResearchError as exc:
                if exc.code in {"SOURCE_POLICY", "PROFILE_CHANGED"}:
                    raise
                if exc.code in {"CANCELLED", "DEADLINE"}:
                    reason = "cancelled" if exc.code == "CANCELLED" else "deadline_exhausted"; break
                continue
            if url in seen_urls:
                continue
            seen_urls.add(url); accepted_candidates += 1
            if not budget.reserve("page"):
                reason = "page_budget_exhausted"; break
            try:
                captured = fetcher.fetch(url, cancelled=cancelled, max_seconds=min(30, max(1, math.ceil(deadline - time.monotonic()))))
                if captured["url"] in seen_urls and captured["url"] != url or captured["digest"] in seen_digests:
                    continue
                seen_urls.add(captured["url"])
                if not budget.reserve("token", len(re.findall(r"\S+", captured["passage"]))):
                    reason = "evidence_budget_exhausted"; break
                check()
                seen_digests.add(captured["digest"])
                ident = "web_" + hashlib.sha256(captured["url"].encode()).hexdigest()[:24]
                title = row.get("title")
                title = title.strip()[:512] if isinstance(title, str) and title.strip() else urlsplit(captured["url"]).hostname
                expiry = datetime.fromisoformat(captured["retrieved_at"]) + timedelta(days=captured["retention_days"])
                source = {"id": ident, "title": title, "published_at": None, "conflict": False,
                          **captured, "expires_at": expiry.isoformat(), "attribution": title + " — " + urlsplit(captured["url"]).hostname}
                sources.append(source)
                excerpts = curated.excerpts(source["passage"], query, source_title=source["title"]) if collection else [source["passage"]]
                for excerpt in excerpts:
                    claims.append({"id": "claim_" + str(len(claims) + 1), "text": excerpt, "source_ids": [ident], "supported": True, "conflict": False})
                if collection and not excerpts:
                    unresolved.append("A captured approved page had no bounded lexical match to the question; it supplies no finding.")
            except ResearchError as exc:
                if exc.code in {"SOURCE_POLICY", "PROFILE_CHANGED"}:
                    raise
                unresolved.append("Candidate page unavailable: " + exc.code)
                if exc.code in {"CANCELLED", "DEADLINE"}:
                    reason = "cancelled" if exc.code == "CANCELLED" else "deadline_exhausted"; break
        if reason in {"cancelled", "deadline_exhausted", "page_budget_exhausted", "evidence_budget_exhausted"}:
            break
        if accepted_candidates == 0:
            reason = "approved_results_exhausted"; break
        if collection:
            reason = "curated_results_exhausted"; break
        search_page += 1
    # A withdrawal invalidates even previously captured unpublished evidence.
    try:
        check()
    except ResearchError as exc:
        if exc.code in {"SOURCE_POLICY", "PROFILE_CHANGED"}:
            raise
        reason = "cancelled" if exc.code == "CANCELLED" else "deadline_exhausted"
    relations = annotate(sources, claims)
    report = {"title": prompt.strip()[:160], "summary": "\n\n".join(claim["text"] for claim in claims) or "No usable verified excerpts were captured from the approved web profile.",
        "claims": claims, "sources": sources, "coverage": "partial" if claims else "none", "completion_reason": reason, "output_limit_bytes": report_limit,
        "unresolved_questions": unresolved, "budget": budget.snapshot(), "component_pins": pins, "evidence_relations": relations,
        "plan": {"question": prompt, "mode": mode, "read_only": True, "corpus_version": profile.id + ":" + profile.version,
                 "branches": ["local reviewed primary collection discovery" if collection else "approved SearXNG search", "guarded licensed page capture", "exact excerpt verification"],
                 "synthesis": "extractive-live", "source_scope": "Reviewed primary-source collection" if collection else "Operator-approved web hosts and paths", "search_attempts": attempted,
                 "query_disclosure": data_handling_terms(profile), "source_relation_policy": RELATION_VERSION},
        "qualification": {"profile": "approved-web-read-only", "synthetic_corpus": False, "live_search": not collection, "live_capture": bool(sources),
                          "discovery_method": profile.discovery_kind, "llm_synthesis": False,
                          "independent_corroboration": False, "human_audited": False, "qualified": False, "paid_upstream_calls": False,
                          "search_cost_basis": "local curated discovery; no question transfer or paid search" if collection else "operator-declared no-paid-upstream deployment; no supplier invoice qualification"}}
    def rebuild():
        report["summary"] = "\n\n".join(claim["text"] for claim in claims) or "No usable verified excerpts were captured from the approved web profile."
        report["coverage"] = "partial" if claims else "none"
        report["qualification"]["live_capture"] = bool(sources)
        report["evidence_relations"] = annotate(sources, claims)
        from .report import attach_sections
        attach_sections(report)
        return len(json.dumps(report, ensure_ascii=False).encode())
    if rebuild() > capture_report_limit:
        report["completion_reason"] = "output_budget_exhausted"
        report["unresolved_questions"].append("Later captured sources or excerpt suffixes were omitted to fit the admitted report byte envelope.")
        while len(sources) > 1 and rebuild() > capture_report_limit:
            removed = sources.pop()
            claims[:] = [claim for claim in claims if removed["id"] not in claim["source_ids"]]
        if sources and rebuild() > capture_report_limit:
            source = sources[0]; original = source["passage"]
            source.update(captured_excerpt_digest=source["digest"], captured_excerpt_chars=len(original))
            original_claims = list(claims)
            low, high = 0, len(original)
            while low < high:
                middle = (low + high + 1) // 2
                source["passage"] = original[:middle]
                source["digest"] = hashlib.sha256(source["passage"].encode()).hexdigest()
                if collection:
                    claims[:] = [claim for claim in original_claims if source["id"] not in claim["source_ids"] or claim["text"] in source["passage"]]
                else:
                    claims[0]["text"] = source["passage"]
                if rebuild() <= capture_report_limit:
                    low = middle
                else:
                    high = middle - 1
            source["passage"] = original[:low]
            source["digest"] = hashlib.sha256(source["passage"].encode()).hexdigest()
            if collection:
                claims[:] = [claim for claim in original_claims if source["id"] not in claim["source_ids"] or claim["text"] in source["passage"]]
            else:
                claims[0]["text"] = source["passage"]
            if not source["passage"].strip():
                sources.clear(); claims.clear()
        if rebuild() > capture_report_limit:
            raise ResearchError("REPORT_TOO_LARGE", "Required report provenance exceeds the admitted byte envelope")
    verify_report(report, allowed_hosts=profile.hosts, source_relation_policy=RELATION_VERSION)
    return report
