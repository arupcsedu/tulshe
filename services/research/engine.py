"""Offline research fixture with real budget, evidence and citation mechanics.

No generative model, web search or entailment model is impersonated. Claims are
verbatim passages from a frozen synthetic corpus, not generated unsupported facts.
Live retrieval/synthesis requires separately approved adapters and qualification.
"""
from __future__ import annotations
import hashlib
import ipaddress
import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from threading import Lock
from typing import Callable
from urllib.parse import urlsplit, urlunsplit

class ResearchError(ValueError):
    def __init__(self, code: str, message: str):
        self.code = code
        super().__init__(message)

@dataclass
class ResearchBudget:
    """Count all attempts at reservation time; failures cannot replenish quota."""
    search_limit: int
    page_limit: int
    token_limit: int = 12000
    searches_used: int = 0
    pages_used: int = 0
    tokens_used: int = 0
    _lock: Lock = field(default_factory=Lock, repr=False)

    def reserve(self, kind: str, units: int = 1) -> bool:
        if isinstance(units, bool) or not isinstance(units, int) or units < 0:
            raise ResearchError("INVALID_BUDGET", "Budget units must be nonnegative integers")
        fields = {"search": ("searches_used", "search_limit"), "page": ("pages_used", "page_limit"), "token": ("tokens_used", "token_limit")}
        if kind not in fields:
            raise ResearchError("INVALID_BUDGET", "Unknown budget dimension")
        used, limit = fields[kind]
        with self._lock:
            if getattr(self, used) + units > getattr(self, limit): return False
            setattr(self, used, getattr(self, used) + units)
            return True

    def snapshot(self):
        with self._lock:
            return {"searches_used": self.searches_used, "searches_limit": self.search_limit, "pages_used": self.pages_used, "pages_limit": self.page_limit, "tokens_used": self.tokens_used, "tokens_limit": self.token_limit}


def canonical_url(url: str, allowed_hosts: set[str] | None = None) -> str:
    """Syntactic SSRF guard. A live fetcher must also validate resolved/redirect IPs."""
    parts = urlsplit(url)
    host = parts.hostname or ""
    if parts.scheme != "https" or not host or parts.username or parts.password or parts.port not in [None,443]:
        raise ResearchError("URL_POLICY", "Only approved HTTPS sources are allowed")
    if allowed_hosts is None: allowed_hosts = {"evidence.example.test", "mirror.example.test"}
    if host not in allowed_hosts: raise ResearchError("URL_POLICY", "Source host is outside the approved read-only corpus")
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        ip = None
    if ip is not None and not ip.is_global:
        raise ResearchError("URL_POLICY", "Private addresses are forbidden")
    return urlunsplit(("https", host, parts.path or "/", parts.query, ""))


def _integer_limit(limits: dict, names: tuple[str, ...], ceiling: int) -> int:
    value = next((limits[name] for name in names if name in limits), ceiling)
    if isinstance(value,bool) or not isinstance(value,int) or value < 0 or value > ceiling:
        raise ResearchError("INVALID_BUDGET", "Research budget exceeds the admitted plan")
    return value


def verify_report(report: dict, *, allowed_hosts: set[str] | None = None, source_relation_policy: str | None = None, allow_workspace_sources: bool = False) -> None:
    from .relations import verify as verify_relations
    if not verify_relations(report,expected_policy=source_relation_policy):raise ResearchError('EVIDENCE_RELATION_INTEGRITY','Source comparisons differ from the captured evidence or displayed flags')
    sources = {source["id"]:source for source in report["sources"]}
    if len(sources) != len(report["sources"]): raise ResearchError("DUPLICATE_SOURCE", "Source IDs must be unique")
    for source in sources.values():
        if source.get('source_kind')=='workspace_text':
            if allow_workspace_sources is not True:raise ResearchError('SOURCE_POLICY','Workspace sources are not enabled for this research profile')
            from .documents import verify_source
            verify_source(source)
        else:canonical_url(source["url"], allowed_hosts)
        if hashlib.sha256(source["passage"].encode()).hexdigest() != source["digest"]:
            raise ResearchError("EVIDENCE_INTEGRITY", "Evidence digest does not match captured passage")
    for claim in report["claims"]:
        if not claim["source_ids"] or any(ref not in sources for ref in claim["source_ids"]):
            raise ResearchError("FABRICATED_CITATION", "Claim cites evidence outside the approved corpus")
        if claim["supported"] and not any(claim["text"] in sources[ref]["passage"] for ref in claim["source_ids"]):
            raise ResearchError("UNSUPPORTED_CLAIM", "Fixture support requires a directly captured passage")
    from .report import verify_sections
    verify_sections(report)


def run_research(prompt: str, mode: str = "research_brief", limits: dict | None = None, *, corpus: list[dict] | None = None, cancelled: Callable[[],bool] = lambda: False, now: Callable[[],datetime] = lambda: datetime.now(timezone.utc)) -> dict:
    if mode not in ["research_brief", "deep_research"]: raise ResearchError("UNSUPPORTED_MODE", "Not a research capability")
    if not isinstance(prompt,str) or not prompt.strip() or len(prompt)>32000: raise ResearchError("INVALID_INPUT", "A bounded research question is required")
    limits = limits or {}
    budget = ResearchBudget(_integer_limit(limits,("searches","max_searches"),12 if mode=="research_brief" else 60), _integer_limit(limits,("pages","max_pages"),10 if mode=="research_brief" else 20), _integer_limit(limits,("tokens","max_tokens"),12000 if mode=="research_brief" else 32000))
    if corpus is None: corpus=json.loads(Path(__file__).with_name("corpus.json").read_text())
    tokens=set(re.findall(r"[a-z0-9]+",prompt.lower()))-{"a","an","the","and","or","of","in","to","for","is","what","how","about","research","brief","deep"}
    plan={"question":prompt,"mode":mode,"branches":["find relevant frozen evidence","deduplicate and capture passages","verify direct claim support"],"read_only":True,"corpus_version":"synthetic-v1","synthesis":"extractive-fixture"}
    sources=[]; claims=[]; seen=set(); reason="completed"; unresolved=[]
    if cancelled(): reason="cancelled"
    elif not budget.reserve("search"): reason="search_budget_exhausted"
    else:
        ranked=sorted(corpus,key=lambda item:(-len(tokens & set(re.findall(r"[a-z0-9]+",item.get("topic","")+" "+item["passage"]))),item["id"]))
        for item in ranked:
            if cancelled(): reason="cancelled"; break
            if not (tokens & set(re.findall(r"[a-z0-9]+",item.get("topic","")+" "+item["passage"]))): continue
            if item.get("quarantined"): continue  # External instructions confer no authority.
            if not budget.reserve("page"): reason="page_budget_exhausted"; break
            if item.get("unavailable"):
                unresolved.append(f"Source unavailable: {item['title']}"); continue
            try: url=canonical_url(item.get("canonical_url",item["url"]))
            except ResearchError:
                unresolved.append(f"Source rejected by URL policy: {item['title']}"); continue
            digest=hashlib.sha256(item["passage"].encode()).hexdigest()
            if url in seen or digest in seen: continue
            estimated_tokens=len(re.findall(r"\S+",item["passage"]))
            if not budget.reserve("token",estimated_tokens): reason="token_budget_exhausted"; break
            seen.update([url,digest])
            sources.append({"id":item["id"],"title":item["title"],"url":url,"canonical_url":url,"published_at":item.get("published_at"),"retrieved_at":now().astimezone(timezone.utc).isoformat().replace("+00:00","Z"),"passage":item["passage"],"digest":digest,"conflict":False})
            claims.append({"id":f"claim_{len(claims)+1}","text":item["passage"],"source_ids":[item["id"]],"supported":True,"conflict":False})
    captured={source["id"] for source in sources}
    conflicted=set()
    for item in corpus:
        if item["id"] in captured and item.get("contradicts") in captured: conflicted.update([item["id"],item["contradicts"]])
    for source in sources: source["conflict"]=source["id"] in conflicted
    for claim in claims: claim["conflict"]=any(ref in conflicted for ref in claim["source_ids"])
    if conflicted: unresolved.append("Captured sources disagree; a human review is needed before selecting one value.")
    if not sources and reason=="completed": reason="no_sources"
    coverage="none" if not sources else "partial" if reason!="completed" or unresolved else "complete"
    if reason!="completed": unresolved.append({"cancelled":"Research was cancelled before all planned evidence was checked.","no_sources":"No approved frozen source directly matched this question."}.get(reason,"The accepted research budget ended before all candidate evidence was checked."))
    report={"title":prompt.strip()[:160],"summary":"\n\n".join(claim["text"] for claim in claims) or "No verified findings were available in the approved corpus.","claims":claims,"sources":sources,"coverage":coverage,"completion_reason":reason,"unresolved_questions":unresolved,"budget":budget.snapshot(),"plan":plan,"qualification":{"profile":"cpu-dev","synthetic_corpus":True,"live_search":False,"llm_synthesis":False}}
    from .report import attach_sections
    attach_sections(report)
    verify_report(report)
    return report
