"""D1 durable CPU worker checks through real process restarts and public SSE.

Output is explicitly synthetic; this lane proves delivery/billing mechanics only.
"""

from contextlib import contextmanager
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import subprocess
import sys
import time

import httpx
import psycopg
from psycopg.rows import dict_row

from .test_ledger_integration import reconcile
from .test_runtime_contract import validate

ROOT = Path(__file__).resolve().parents[3]
TERMINAL = {"completed", "partial", "failed", "cancelled"}


@contextmanager
def worker(dsn, **env_overrides):
    env = {**os.environ, "DATABASE_URL": dsn, "TULSHE_PROFILE": "cpu-dev", **env_overrides}
    process = subprocess.Popen([sys.executable, "-m", "services.api.worker", "--drain"], cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    try:
        yield process
    finally:
        if process.poll() is None:
            process.terminate()
        try:
            process.communicate(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.communicate()


def wait_for(owner, ident, predicate, timeout=20):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        response = owner.request("GET", f"/v1/jobs/{ident}")
        assert response.status_code == 200, response.text
        job = response.json()
        if predicate(job):
            return job
        time.sleep(0.025)
    raise AssertionError(f"Job did not reach expected state: {job}")


def events(owner, ident, after=None):
    headers = {"Last-Event-ID": after} if after else {}
    response = owner.request("GET", f"/v1/jobs/{ident}/events?follow=false", headers=headers)
    assert response.status_code == 200, response.text
    values = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]
    for item in values:
        validate(item, "JobEvent")
    assert [item["sequence"] for item in values] == sorted({item["sequence"] for item in values})
    return values


def submit_text(owner):
    quote = owner.quote(owner.create_project(), prompt="Synthetic Unicode stream: বাংলা ☀️. " + "Continuity fixture. " * 170)
    response = owner.submit(quote)
    assert response.status_code in (200, 201, 202), response.text
    return response.json()


def test_disconnect_continues_job_and_sse_resume_preserves_one_output(wallet_factory, verification_dsn):
    owner = wallet_factory(allowance=100)
    job = submit_text(owner)
    with worker(verification_dsn):
        with owner.client.stream("GET", f"/v1/jobs/{job['id']}/events") as response:
            assert response.status_code == 200
            first_token = None
            for line in response.iter_lines():
                if line.startswith("data: "):
                    event = json.loads(line[6:])
                    if event["type"] == "token":
                        first_token = event
                        break
            assert first_token is not None
        # Closing the SSE transport is not a generation cancellation.
        completed = wait_for(owner, job["id"], lambda j: j["state"] in TERMINAL)
    assert completed["state"] == "completed", completed
    replay = events(owner, job["id"])
    assert "".join(e["data"]["text"] for e in replay if e["type"] == "token") == completed["output_text"]
    resumed = events(owner, job["id"], first_token["id"])
    assert all(e["sequence"] > first_token["sequence"] for e in resumed)
    assert [e["type"] for e in replay].count("terminal") == 1
    assert completed["charged_credits"] == 20 and completed["released_credits"] == 0
    future = owner.request("GET", f"/v1/jobs/{job['id']}/events?follow=false", headers={"Last-Event-ID": f"{job['id']}:999999"})
    assert future.status_code == 410
    wrong_job = owner.request("GET", f"/v1/jobs/{job['id']}/events?follow=false", headers={"Last-Event-ID": "another-job:1"})
    assert wrong_job.status_code == 400
    reconcile(verification_dsn, owner.workspace_id)


def test_killed_worker_recovery_resumes_persisted_prefix_and_settles_once(wallet_factory, verification_dsn):
    owner = wallet_factory(allowance=100)
    job = submit_text(owner)
    with worker(verification_dsn) as process:
        partial = wait_for(owner, job["id"], lambda j: len(j["output_text"]) >= 64)
        process.kill()
        process.wait(timeout=5)
    with psycopg.connect(verification_dsn) as conn:
        # Advance only this test job's lease, modeling expiry without a 120s wait.
        conn.execute("UPDATE outbox SET lease_until=now()-interval '1 second' WHERE job_id=%s", (job["id"],))
    with worker(verification_dsn):
        completed = wait_for(owner, job["id"], lambda j: j["state"] in TERMINAL)
    assert completed["state"] == "completed", completed
    assert completed["output_text"].startswith(partial["output_text"])
    replay = events(owner, job["id"])
    assert "".join(e["data"]["text"] for e in replay if e["type"] == "token") == completed["output_text"]
    with psycopg.connect(verification_dsn, row_factory=dict_row) as conn:
        outbox = conn.execute("SELECT * FROM outbox WHERE job_id=%s", (job["id"],)).fetchone()
        assert outbox["attempts"] == 2 and outbox["done"] is True
        assert conn.execute("SELECT count(*) AS n FROM journals WHERE operation_id=%s", (f"settle:{job['id']}",)).fetchone()["n"] == 1
    reconcile(verification_dsn, owner.workspace_id)


def test_saved_partial_spends_allowance_before_older_paid_lot(wallet_factory, verification_dsn):
    owner = wallet_factory(allowance=10, paid=100, allowance_newer=True)
    job = submit_text(owner)
    with worker(verification_dsn):
        wait_for(owner, job["id"], lambda j: 0 < len(j["output_text"]) < 200)
        response = owner.request("POST", f"/v1/jobs/{job['id']}/stop")
        assert response.status_code == 200, response.text
        partial = response.json()
    assert partial["state"] == "partial", partial
    assert 0 < partial["charged_credits"] <= 10
    assert partial["result"]["text"] == partial["output_text"]
    balance = owner.request("GET", "/v1/billing/credits").json()
    assert balance["allowance_credits"] == 10 - partial["charged_credits"], "Partial first-party spend must preserve allowance-first priority even when paid lots are older"
    assert balance["paid_credits"] == 100
    assert balance["held_credits"] == 0
    reconcile(verification_dsn, owner.workspace_id)


def test_scheduler_claim_and_queued_cancel_do_not_deadlock(wallet_factory, verification_dsn, monkeypatch):
    from services.api import config
    from services.api.worker import claim
    monkeypatch.setattr(config, "DATABASE_URL", verification_dsn)
    owner = wallet_factory(allowance=100)
    job = submit_text(owner)
    with psycopg.connect(verification_dsn) as conn:
        conn.execute("UPDATE outbox SET created_at=now()-interval '1 day' WHERE job_id=%s", (job["id"],))
    claim_failure = None
    with psycopg.connect(verification_dsn) as blocker:
        blocker.execute("SELECT id FROM jobs WHERE id=%s FOR UPDATE", (job["id"],))
        blocker_pid = blocker.info.backend_pid
        with ThreadPoolExecutor(max_workers=2) as pool:
            cancelling = pool.submit(owner.request, "POST", f"/v1/jobs/{job['id']}/cancel")
            with psycopg.connect(verification_dsn, autocommit=True) as observer:
                deadline = time.monotonic() + 3
                while time.monotonic() < deadline:
                    count = observer.execute("SELECT count(*) FROM pg_stat_activity WHERE %s=ANY(pg_blocking_pids(pid))", (blocker_pid,)).fetchone()[0]
                    if count:
                        break
                    time.sleep(0.01)
                assert count, "Could not synchronize queued cancellation at job lock"
                claiming = pool.submit(claim)
                deadline = time.monotonic() + 2
                while time.monotonic() < deadline and not claiming.done():
                    count = observer.execute("SELECT count(*) FROM pg_stat_activity WHERE %s=ANY(pg_blocking_pids(pid))", (blocker_pid,)).fetchone()[0]
                    if count >= 2:
                        break
                    time.sleep(0.01)
            blocker.commit()
            cancelled = cancelling.result(timeout=10)
            try:
                claiming.result(timeout=10)
            except Exception as failure:
                claim_failure = failure
    if cancelled.status_code >= 400:
        owner.request("POST", f"/v1/jobs/{job['id']}/cancel")
    assert cancelled.status_code in (200, 202), f"Cancellation failed in scheduler lock race: {cancelled.status_code} {cancelled.text}"
    assert claim_failure is None, f"Scheduler claim failed in cancellation lock race: {claim_failure!r}"
    reconcile(verification_dsn, owner.workspace_id)
