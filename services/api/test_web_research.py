"""Canonical web research with mocked search/pages and real PostgreSQL custody.

Synthetic operator approvals and source bodies stay inside disposable schemas.
These checks never authorize a live search deployment or supplier execution.
"""
from copy import deepcopy
from datetime import timedelta
import hashlib
import json
from urllib.parse import urlsplit

from fastapi import HTTPException
import pytest

from .test_operations import environment
from . import billing, capacity, db, jobs, safety, worker
from .db import now
from services.research import web


def configure_web_profile(folder):
    folder.mkdir(parents=True, exist_ok=True)
    raw = {
        "schema_version":"1.0.0", "id":"synthetic-web", "label":"Synthetic search fixture",
        "version":"test-v1", "search_origin":"https://search.example.test",
        "search_recipients":["Synthetic fixture only"], "terms_version":"synthetic-terms-v1",
        "retention_policy":"Synthetic no-network test only", "terms_approved":True,
        "sources_approved":True, "no_paid_upstreams":True,
        "expires_at":(now()+timedelta(hours=2)).isoformat(),
        "sources":[{"host":host, "license":"CC0-1.0 synthetic test fixture", "retention_days":2,
                    "max_capture_chars":2048, "path_prefixes":["/docs/"]}
                   for host in ("source-a.example.test", "source-b.example.test")],
    }
    path = folder / "profile.json"
    path.write_text(json.dumps(raw)); path.chmod(0o600)
    return path, raw


def synthetic_request(seen, *, unavailable=False):
    def request(url, **kwargs):
        seen.append(url)
        part = urlsplit(url)
        if part.hostname == "search.example.test":
            if unavailable:
                return 503, {"content-type":"application/json"}, b"{}"
            body = {"results":[{"url":"https://source-a.example.test/docs/solar", "title":"Fixture A"},
                               {"url":"https://source-b.example.test/docs/storage", "title":"Fixture B"}]}
            return 200, {"content-type":"application/json"}, json.dumps(body).encode()
        if part.path == "/robots.txt":
            return 404, {"content-type":"text/plain"}, b""
        text = ("Original synthetic solar collectors convert sunlight to electricity." if part.hostname.startswith("source-a")
                else "Original synthetic storage preserves collected energy for later use.")
        return 200, {"content-type":"text/html"}, ("<html><body><p>"+text+"</p></body></html>").encode()
    return request


@pytest.fixture
def web_world(environment, monkeypatch):
    env = environment
    path, raw = configure_web_profile(env["tmp"] / "operator-web")
    monkeypatch.setenv("TULSHE_RESEARCH_WEB_ENABLED", "1")
    monkeypatch.setenv("TULSHE_RESEARCH_WEB_PROFILE_FILE", str(path))
    monkeypatch.setenv("TULSHE_RESEARCH_MODEL_ENABLED", "0")
    monkeypatch.setenv("TULSHE_SAFETY_POLICY_VERSION", "policy-v1")
    monkeypatch.setenv("TULSHE_SAFETY_SCANNER_RELEASE", "scanner-v1")
    monkeypatch.setattr(safety, "scan", lambda *_a, **_k:safety.Decision("allow","synthetic","policy-v1","scanner-v1",True))
    with db.transaction() as conn:
        conn.execute("INSERT INTO projects(id,workspace_id,name) VALUES('web_project','workspaceA','Synthetic web research')")
        billing.grant(conn, "workspaceA", "allowance", 1000, "web-fixture-funding")
    seen = []
    real_run = web.run_web_research
    state = {"unavailable":False}
    def run(*args, **kwargs):
        return real_run(*args, **kwargs, _request=synthetic_request(seen, unavailable=state["unavailable"]))
    monkeypatch.setattr(web, "run_web_research", run)
    def quote(**changes):
        body = {"project_id":"web_project", "capability_id":"research-web-brief",
                "mode_group":"research", "task_type":"research", "selection":"explicit",
                "input":{"prompt":"How do synthetic solar collectors store energy?"},
                "parameters":{"max_searches":1,"max_pages":2}}
        body.update(changes)
        with db.transaction() as conn:
            workspace = conn.execute("SELECT * FROM workspaces WHERE id='workspaceA'").fetchone()
            return jobs.quote(conn, workspace, {"user_id":"owner"}, body)
    def admit(q):
        with db.transaction() as conn:
            workspace = conn.execute("SELECT * FROM workspaces WHERE id='workspaceA'").fetchone()
            return jobs.admit(conn, workspace, {"user_id":"owner"}, q["id"], "web-"+q["id"])
    return {**env, "file":path, "raw":raw, "seen":seen, "state":state, "quote":quote, "admit":admit}


def test_quote_freezes_disclosed_source_policy_without_search_or_hold(web_world):
    env = web_world; quote = env["quote"]()
    profile = web.load_profile()
    assert quote["research_web_pins"] == web.component_pins(profile)
    assert quote["data_handling_terms"] == web.data_handling_terms(profile)
    assert quote["retention_days"] == 2 and quote["route"] == "approved-web-readonly"
    assert "Synthetic search fixture" in quote["data_handling_terms"]
    assert env["seen"] == []
    req = capacity.requirements(quote)
    assert req["pool_id"] == "cpu-research" and req["context_tokens"] == req["estimated_gpu_millis"] == 0
    assert req["work_units"] == 3000
    with db.transaction() as conn:
        assert conn.execute("SELECT coalesce(sum(held),0) n FROM credit_lots").fetchone()["n"] == 0


@pytest.mark.parametrize("change", [
    {"input":{"prompt":"x"*513}},
    {"input":{"prompt":"Synthetic question", "lyrics":"Private content must not transfer"}},
    {"input":{"prompt":"Synthetic question", "style":"Unapproved option"}},
    {"parameters":{"voice":"unapproved"}},
    {"parameters":{"max_pages":1000}},
])
def test_incompatible_inputs_fail_before_search_or_reservation(web_world, change):
    env = web_world
    with pytest.raises(HTTPException) as denied:
        env["quote"](**change)
    assert denied.value.status_code == 422 and env["seen"] == []
    with db.transaction() as conn:
        assert conn.execute("SELECT count(*) n FROM jobs").fetchone()["n"] == 0
        assert conn.execute("SELECT coalesce(sum(held),0) n FROM credit_lots").fetchone()["n"] == 0


def test_source_policy_change_invalidates_an_unadmitted_quote(web_world):
    env = web_world; q = env["quote"]()
    raw = deepcopy(env["raw"]); raw["version"] = "changed-policy-v2"
    env["file"].write_text(json.dumps(raw))
    with pytest.raises(HTTPException) as denied:
        env["admit"](q)
    assert denied.value.status_code == 409 and denied.value.detail["code"] == "release_withdrawn"
    assert env["seen"] == []
    with db.transaction() as conn:
        assert conn.execute("SELECT count(*) n FROM jobs").fetchone()["n"] == 0


def test_disabled_source_policy_prevents_admission_without_a_hold(web_world, monkeypatch):
    env = web_world; q = env["quote"](); monkeypatch.setenv("TULSHE_RESEARCH_WEB_ENABLED","0")
    with pytest.raises(HTTPException):
        env["admit"](q)
    assert env["seen"] == []
    with db.transaction() as conn:
        assert conn.execute("SELECT coalesce(sum(held),0) n FROM credit_lots").fetchone()["n"] == 0


def test_canonical_mocked_search_page_evidence_durable_budget_and_one_settlement(web_world):
    env = web_world; q = env["quote"](); job = env["admit"](q)
    assert env["admit"](q)["id"] == job["id"]
    claim = worker.claim(queue="research"); assert claim["id"] == job["id"]
    worker.execute(claim)
    with db.transaction() as conn:
        value = jobs.get_job(conn,"workspaceA",job["id"])
        assert value["state"] == "partial", value
        assert value["charged_credits"] == 80 and value["released_credits"] == 0
        report = value["result"]["report"]
        assert report["component_pins"] == q["research_web_pins"]
        assert len(report["sources"]) == len(report["claims"]) == 2
        assert report["qualification"]["qualified"] is False and report["qualification"]["llm_synthesis"] is False
        for source, fact in zip(report["sources"],report["claims"]):
            assert source["digest"] == hashlib.sha256(source["passage"].encode()).hexdigest()
            assert fact["text"] == source["passage"] and fact["source_ids"] == [source["id"]]
        attempts = report["budget"]["durable_attempts"]
        assert attempts["search"]["used"] == 1 and attempts["page"]["used"] == 2
        assert attempts["evidence_unit"]["used"] > 0
        assert conn.execute("SELECT count(*) n FROM journals WHERE operation_id=%s",("settle:"+job["id"],)).fetchone()["n"] == 1
        assert conn.execute("SELECT coalesce(sum(held),0) n FROM credit_lots").fetchone()["n"] == 0
    assert len([url for url in env["seen"] if urlsplit(url).hostname=="search.example.test"]) == 1


def test_search_failure_consumes_attempt_and_releases_the_full_hold(web_world):
    env = web_world; env["state"]["unavailable"] = True
    q = env["quote"](); job = env["admit"](q); worker.execute(worker.claim(queue="research"))
    with db.transaction() as conn:
        value = jobs.get_job(conn,"workspaceA",job["id"])
        assert value["state"] == "partial" and value["result"]["report"]["coverage"] == "none"
        assert value["charged_credits"] == 0 and value["released_credits"] == 80
        assert conn.execute("SELECT used FROM research_tool_budgets WHERE job_id=%s AND kind='search'",(job["id"],)).fetchone()["used"] == 1
    assert len(env["seen"]) == 1


def test_post_admission_policy_withdrawal_fails_before_any_transfer(web_world, monkeypatch):
    env = web_world; q = env["quote"](); job = env["admit"](q)
    monkeypatch.setenv("TULSHE_RESEARCH_WEB_ENABLED","0")
    worker.execute(worker.claim(queue="research"))
    with db.transaction() as conn:
        value = jobs.get_job(conn,"workspaceA",job["id"])
        assert value["state"] == "failed" and value["charged_credits"] == 0 and value["released_credits"] == 80
        assert conn.execute("SELECT count(*) n FROM research_tool_budgets WHERE job_id=%s",(job["id"],)).fetchone()["n"] == 0
    assert env["seen"] == []


def test_withdrawal_during_output_check_cannot_publish_or_charge(web_world, monkeypatch):
    env=web_world; q=env['quote'](); job=env['admit'](q)
    def output(*_args,**_kwargs):
        monkeypatch.setenv('TULSHE_RESEARCH_WEB_ENABLED','0')
        return safety.Decision('allow','synthetic','policy-v1','scanner-v1',True)
    monkeypatch.setattr(safety,'check_output',output)
    worker.execute(worker.claim(queue='research'))
    with db.transaction() as conn:
        value=jobs.get_job(conn,'workspaceA',job['id'])
        assert value['state']=='failed' and value['result'] is None
        assert value['error']['code']=='research_source_unavailable'
        assert value['charged_credits']==0 and value['released_credits']==80
        assert conn.execute("SELECT count(*) n FROM job_events WHERE job_id=%s AND type='result'",(job['id'],)).fetchone()['n']==0


def test_report_cannot_claim_a_different_source_license(web_world, monkeypatch):
    env=web_world; original=web.run_web_research
    def forged(*args,**kwargs):
        report=original(*args,**kwargs)
        report['sources'][0]['license']='Unapproved replacement license'
        return report
    monkeypatch.setattr(web,'run_web_research',forged)
    job=env['admit'](env['quote']()); worker.execute(worker.claim(queue='research'))
    with db.transaction() as conn:
        value=jobs.get_job(conn,'workspaceA',job['id'])
        assert value['state']=='failed' and value['charged_credits']==0 and value['result'] is None
        assert value['error']['details']['reason_code']=='REPORT_POLICY'


def test_held_report_source_withdrawal_refunds_without_research_replay(web_world, monkeypatch):
    env=web_world; job=env['admit'](env['quote']())
    monkeypatch.setattr(safety,'scan',lambda *_a,**kw:safety.Decision('review','manual_review','policy-v1','scanner-v1',True) if kw.get('phase')=='output' else safety.Decision('allow','allowed','policy-v1','scanner-v1',True))
    worker.execute(worker.claim(queue='research'))
    requests=len(env['seen'])
    with db.transaction() as conn:
        value=jobs.get_job(conn,'workspaceA',job['id'])
        assert value['state']=='validating' and value['result'] is None
        case=conn.execute("SELECT * FROM safety_cases WHERE job_id=%s AND phase='output'",(job['id'],)).fetchone()
        assert case
    monkeypatch.setenv('TULSHE_RESEARCH_WEB_ENABLED','0')
    with db.transaction() as conn:
        worker.resolve_quarantined(conn,case,{'status':'allow','reason_code':'review_approved','policy_version':'policy-v1'})
        value=jobs.get_job(conn,'workspaceA',job['id'])
        assert value['state']=='failed' and value['charged_credits']==0 and value['released_credits']==80
        assert value['result'] is None
        assert conn.execute('SELECT count(*) n FROM quarantined_results WHERE job_id=%s',(job['id'],)).fetchone()['n']==0
    assert len(env['seen'])==requests
