"""D1 actual local Temporal workflow server, public API and PostgreSQL outbox."""

import asyncio
import os

import psycopg
from psycopg.rows import dict_row
import pytest
from temporalio.client import Client

from .test_ledger_integration import reconcile


@pytest.mark.asyncio
async def test_real_temporal_relay_recovers_duplicate_dispatch_without_duplicate_charge(wallet_factory, verification_dsn, monkeypatch):
    address = os.environ.get("TULSHE_TEMPORAL_ADDRESS")
    if not address:
        pytest.skip("D1 actual Temporal requires explicit TULSHE_TEMPORAL_ADDRESS and interactive worker")
    from services.api import config
    from services.worker_control.temporal_worker import relay_once
    monkeypatch.setattr(config, "DATABASE_URL", verification_dsn)
    owner = wallet_factory(allowance=100)
    quote = owner.quote(owner.create_project(), prompt="Temporal durable dispatch fixture. " * 140)
    response = owner.submit(quote)
    assert response.status_code in (200, 201, 202), response.text
    job = response.json()
    client = await Client.connect(address)
    assert await relay_once(client, job["id"]) is True
    workflow_id = f"tulshe-{job['id']}"
    handle = client.get_workflow_handle(workflow_id)
    original_run = (await handle.describe()).run_id
    with psycopg.connect(verification_dsn) as conn:
        # Model lost acknowledgement after durable workflow acceptance.
        conn.execute("UPDATE outbox SET dispatched_at=NULL WHERE job_id=%s", (job["id"],))
    assert await relay_once(client, job["id"]) is True
    assert (await handle.describe()).run_id == original_run
    outcome = await asyncio.wait_for(handle.result(), timeout=20)
    assert outcome == "completed"
    final = owner.request("GET", f"/v1/jobs/{job['id']}").json()
    assert final["state"] == "completed" and final["charged_credits"] == 20
    assert final["release_id"] == quote["release_id"]
    with psycopg.connect(verification_dsn, row_factory=dict_row) as conn:
        outbox = conn.execute("SELECT * FROM outbox WHERE job_id=%s", (job["id"],)).fetchone()
        assert outbox["workflow_id"] == workflow_id and outbox["done"] is True
        assert outbox["dispatched_at"] is not None
        assert conn.execute("SELECT count(*) AS n FROM journals WHERE operation_id=%s", (f"settle:{job['id']}",)).fetchone()["n"] == 1
    reconcile(verification_dsn, owner.workspace_id)
