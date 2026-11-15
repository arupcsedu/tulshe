"""D1: independent injected wallets and actual PostgreSQL journal reconciliation."""

from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4
import time

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from .test_public_api import error_code


def reconcile(dsn, workspace):
    with psycopg.connect(dsn, row_factory=dict_row) as conn:
        conn.execute("SET TRANSACTION READ ONLY")
        journals = conn.execute("SELECT j.id,count(p.id) AS count,coalesce(sum(p.credits),0) AS balance FROM journals j LEFT JOIN postings p ON p.journal_id=j.id WHERE j.workspace_id=%s GROUP BY j.id", (workspace,)).fetchall()
        assert journals
        assert all(j["count"] >= 2 and j["balance"] == 0 for j in journals), journals
        lots = conn.execute("SELECT l.id,l.source,l.available,l.held,coalesce(sum(p.credits) FILTER(WHERE p.account='available'),0) AS projected_available,coalesce(sum(p.credits) FILTER(WHERE p.account='held'),0) AS projected_held FROM credit_lots l LEFT JOIN postings p ON p.lot_id=l.id WHERE l.workspace_id=%s GROUP BY l.id", (workspace,)).fetchall()
        for lot in lots:
            assert lot["available"] == lot["projected_available"], lot
            assert lot["held"] == lot["projected_held"], lot
            assert lot["available"] >= 0 and lot["held"] >= 0
        crossed = conn.execute("SELECT r.job_id FROM reservations r JOIN jobs j ON j.id=r.job_id JOIN credit_lots l ON l.id=r.lot_id WHERE j.workspace_id=%s AND j.workspace_id<>l.workspace_id", (workspace,)).fetchall()
        assert not crossed
        jobs = conn.execute("SELECT * FROM jobs WHERE workspace_id=%s", (workspace,)).fetchall()
        for job in jobs:
            reserve = conn.execute("SELECT coalesce(sum(credits),0) AS units FROM reservations WHERE job_id=%s", (job["id"],)).fetchone()["units"]
            assert reserve == job["max_credits"]
            if job["charge_state"] in {"settled", "released"}:
                assert job["charged_credits"] + job["released_credits"] == job["max_credits"]
            assert job["charged_credits"] <= job["max_credits"]
        return lots, jobs


def test_concurrent_80_credit_holds_cannot_spend_a_100_credit_wallet(wallet_factory, api_factory, verification_dsn):
    owner = wallet_factory(allowance=100, paid=0)
    project = owner.create_project()
    capability = next(c for c in owner.capabilities() if c["id"] == "research-brief")
    quotes = [owner.quote(project, capability, prompt=f"Synthetic research {i}") for i in range(2)]
    contenders = [api_factory(owner.user_id, owner.workspace_id) for _ in quotes]
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(lambda pair: pair[0].submit(pair[1]), zip(contenders, quotes)))
    success = [r for r in responses if r.status_code in (200, 201, 202)]
    assert len(success) == 1, [(r.status_code, r.text) for r in responses]
    failed = next(r for r in responses if r not in success)
    assert failed.status_code == 402, failed.text
    assert error_code(failed) == "insufficient_credits"
    job_id = success[0].json()["id"]
    before_cancel = owner.request("GET", "/v1/billing/credits").json()
    assert before_cancel["available_credits"] + before_cancel["held_credits"] <= 100
    owner.request("POST", f"/v1/jobs/{job_id}/cancel")
    reconcile(verification_dsn, owner.workspace_id)


def test_cancel_releases_original_lots_once_and_journal_matches(wallet_factory, verification_dsn):
    owner = wallet_factory(allowance=10, paid=50)
    quote = owner.quote(owner.create_project())
    response = owner.submit(quote, f"qa-lots-{uuid4().hex}")
    assert response.status_code in (200, 201, 202), response.text
    job_id = response.json()["id"]
    for _ in range(4):
        cancelled = owner.request("POST", f"/v1/jobs/{job_id}/cancel")
        assert cancelled.status_code in (200, 202), cancelled.text
    lots, jobs = reconcile(verification_dsn, owner.workspace_id)
    job = jobs[0]
    assert len(jobs) == 1
    assert job["charge_state"] in {"released", "settled"}
    assert sum(l["held"] for l in lots) == 0
    assert sum(l["available"] for l in lots) + job["charged_credits"] == 60
    with psycopg.connect(verification_dsn, row_factory=dict_row) as conn:
        count = conn.execute("SELECT count(*) AS count FROM journals WHERE operation_id=%s", (f"settle:{job_id}",)).fetchone()["count"]
        assert count == 1


def test_premium_cannot_spend_allowance_and_missing_consent_cannot_reserve(wallet_factory):
    owner = wallet_factory(allowance=500, paid=0)
    project = owner.create_project()
    body = {"project_id": project["id"], "capability_id": "external-video", "input": {"prompt": "A synthetic test scene"}, "parameters": {}}
    before = owner.request("GET", "/v1/billing/credits").json()
    response = owner.request("POST", "/v1/quotes", json=body)
    assert response.status_code in (403, 422), response.text
    assert before == owner.request("GET", "/v1/billing/credits").json()
    body["consent"] = {"accepted": True, "provider": "fixture-provider", "region": "us", "policy_version": "fixture-consent-v1"}
    quote = owner.request("POST", "/v1/quotes", json=body)
    assert quote.status_code in (200, 201), quote.text
    response = owner.submit(quote.json())
    assert response.status_code == 402, response.text
    assert error_code(response) == "insufficient_credits"
    assert before == owner.request("GET", "/v1/billing/credits").json()


def test_entitlement_is_rechecked_after_waiting_for_admission_lock(wallet_factory, verification_dsn):
    owner = wallet_factory(allowance=500, paid=0, plan="team")
    project = owner.create_project()
    video = next(c for c in owner.capabilities() if c["id"] == "video-draft")
    quote = owner.quote(project, video)
    with psycopg.connect(verification_dsn, row_factory=dict_row) as blocker:
        blocker.execute("SELECT id FROM workspaces WHERE id=%s FOR UPDATE", (owner.workspace_id,))
        blocker_pid = blocker.info.backend_pid
        with ThreadPoolExecutor(max_workers=1) as pool:
            pending = pool.submit(owner.submit, quote)
            deadline = time.monotonic() + 5
            waiting = False
            with psycopg.connect(verification_dsn, autocommit=True) as observer:
                while time.monotonic() < deadline:
                    waiting = observer.execute("SELECT EXISTS(SELECT 1 FROM pg_stat_activity WHERE %s=ANY(pg_blocking_pids(pid)))", (blocker_pid,)).fetchone()[0]
                    if waiting:
                        break
                    time.sleep(0.02)
            blocker.execute("UPDATE workspaces SET plan='free' WHERE id=%s", (owner.workspace_id,))
            blocker.commit()
            response = pending.result(timeout=10)
    if response.status_code in (200, 201, 202):
        owner.request("POST", f"/v1/jobs/{response.json()['id']}/cancel")
    assert waiting, "Could not synchronize admission at its database lock"
    assert response.status_code == 403, f"Paid capability was admitted after plan revocation: {response.status_code} {response.text}"
    assert error_code(response) == "entitlement_required"
    balance = owner.request("GET", "/v1/billing/credits").json()
    assert balance["held_credits"] == 0


def test_expired_immutable_quote_cannot_reserve_or_create_a_job(wallet_factory, verification_dsn):
    owner = wallet_factory(allowance=100)
    original = owner.quote(owner.create_project())
    expired = {**original, "id": f"qa_expired_quote_{uuid4().hex}", "expires_at": "2000-01-01T00:00:00Z"}
    with psycopg.connect(verification_dsn) as conn:
        conn.execute("INSERT INTO quotes(id,workspace_id,user_id,project_id,payload,expires_at) VALUES(%s,%s,%s,%s,%s,%s)", (expired["id"], owner.workspace_id, owner.user_id, original["project_id"], Jsonb(expired), expired["expires_at"]))
    before = owner.request("GET", "/v1/billing/credits").json()
    response = owner.submit(expired)
    assert response.status_code == 409, response.text
    assert error_code(response) == "stale_quote"
    assert owner.request("GET", "/v1/billing/credits").json() == before
    assert owner.request("GET", "/v1/jobs").json()["items"] == []
