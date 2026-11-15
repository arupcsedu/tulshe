"""D1 browser session, role-revocation and account deletion checks."""

import httpx
import psycopg
from psycopg.rows import dict_row

from .test_assets import put, reserve


def test_cookie_session_requires_csrf_and_checks_browser_origin(api_url):
    with httpx.Client(base_url=api_url, timeout=10) as client:
        response = client.post("/v1/auth/dev-session", json={"user_id": "user_alice"})
        assert response.status_code == 200
        assert "httponly" in response.headers.get("set-cookie", "").lower()
        csrf = response.json()["csrf_token"]
        client.headers["X-Workspace-ID"] = "workspace_alpha"
        missing = client.post("/v1/projects", json={"name": "CSRF must reject"})
        assert missing.status_code == 403
        client.headers["X-CSRF-Token"] = csrf
        invalid_origin = client.post("/v1/projects", json={"name": "Origin must reject"}, headers={"Origin": "https://attacker.example.test"})
        assert invalid_origin.status_code == 403
        allowed = client.post("/v1/projects", json={"name": "Synthetic browser session"}, headers={"Origin": "http://localhost:5173"})
        assert allowed.status_code == 201, allowed.text


def test_refresh_rotation_and_logout_revoke_previous_authority(wallet_factory):
    owner = wallet_factory(allowance=100)
    old_token = owner.client.headers["Authorization"]
    response = owner.request("POST", "/v1/auth/refresh")
    assert response.status_code == 200, response.text
    new_token = f"Bearer {response.json()['token']}"
    assert old_token != new_token
    assert owner.request("GET", "/v1/me").status_code == 401
    owner.client.headers["Authorization"] = new_token
    assert owner.request("GET", "/v1/me").status_code == 200
    assert owner.request("POST", "/v1/auth/logout").status_code in (200, 204)
    assert owner.request("GET", "/v1/me").status_code == 401


def test_membership_revocation_blocks_prior_session_and_object_handles(wallet_factory, verification_dsn):
    owner = wallet_factory(allowance=100)
    project = owner.create_project()
    with psycopg.connect(verification_dsn) as conn:
        conn.execute("DELETE FROM memberships WHERE workspace_id=%s AND user_id=%s", (owner.workspace_id, owner.user_id))
    response = owner.request("GET", f"/v1/projects/{project['id']}")
    assert response.status_code in (403, 404), response.text
    assert owner.request("GET", "/v1/projects").status_code in (403, 404)
    assert owner.request("GET", "/v1/me").status_code == 200
    assert owner.workspace_id not in [w["id"] for w in owner.request("GET", "/v1/me").json()["workspaces"]]


def test_account_deletion_revokes_sessions_downloads_and_active_work_but_retains_journal(wallet_factory, verification_dsn, api_url):
    owner = wallet_factory(allowance=100)
    project, reservation = reserve(owner, b"Synthetic account deletion evidence.")
    assert put(reservation, b"Synthetic account deletion evidence.").status_code in (200, 201, 204)
    asset_id = reservation["asset"]["id"]
    assert owner.request("POST", f"/v1/assets/{asset_id}/complete", json={}).status_code == 200
    download = owner.request("GET", f"/v1/assets/{asset_id}/download").json()["url"]
    quote = owner.quote(project)
    admitted = owner.submit(quote)
    assert admitted.status_code in (200, 201, 202), admitted.text
    assert owner.request("POST", "/v1/auth/step-up").status_code == 200
    export = owner.request("GET", "/v1/account/export")
    assert export.status_code == 200 and export.json()["training_opt_in"] is False
    deleted = owner.request("DELETE", "/v1/account")
    assert deleted.status_code in (200, 204), deleted.text
    assert owner.request("GET", "/v1/me").status_code == 401
    assert httpx.get(download).status_code in (403, 404, 410)
    with httpx.Client(base_url=api_url) as client:
        assert client.post("/v1/auth/dev-session", json={"user_id": owner.user_id}).status_code == 401
    with psycopg.connect(verification_dsn, row_factory=dict_row) as conn:
        user = conn.execute("SELECT * FROM users WHERE id=%s", (owner.user_id,)).fetchone()
        assert user["deleted_at"] is not None and user["name"] == "Deleted account"
        job = conn.execute("SELECT * FROM jobs WHERE id=%s", (admitted.json()["id"],)).fetchone()
        assert job["state"] == "cancelled" and job["charge_state"] == "released"
        assert conn.execute("SELECT count(*) AS n FROM journals WHERE workspace_id=%s", (owner.workspace_id,)).fetchone()["n"] >= 3
        assert conn.execute("SELECT status FROM assets WHERE id=%s", (asset_id,)).fetchone()["status"] == "deleted"


def test_project_deletion_cancels_holds_and_hides_prior_job_and_asset_handles(wallet_factory, verification_dsn):
    owner = wallet_factory(allowance=100)
    payload = b"Synthetic project deletion fixture."
    project, reservation = reserve(owner, payload)
    assert put(reservation, payload).status_code in (200, 201, 204)
    asset_id = reservation["asset"]["id"]
    assert owner.request("POST", f"/v1/assets/{asset_id}/complete", json={}).status_code == 200
    url = owner.request("GET", f"/v1/assets/{asset_id}/download").json()["url"]
    admitted = owner.submit(owner.quote(project))
    assert admitted.status_code in (200, 201, 202), admitted.text
    job_id = admitted.json()["id"]
    assert owner.request("DELETE", f"/v1/projects/{project['id']}").status_code in (200, 204)
    assert owner.request("GET", f"/v1/projects/{project['id']}").status_code == 404
    assert owner.request("GET", f"/v1/jobs/{job_id}").status_code == 404
    assert owner.request("GET", f"/v1/jobs/{job_id}/events?follow=false").status_code == 404
    assert job_id not in [j["id"] for j in owner.request("GET", "/v1/jobs").json()["items"]]
    assert httpx.get(url).status_code in (403, 404, 410)
    assert owner.request("GET", "/v1/billing/credits").json()["held_credits"] == 0
    with psycopg.connect(verification_dsn, row_factory=dict_row) as conn:
        row = conn.execute("SELECT state,charge_state FROM jobs WHERE id=%s", (job_id,)).fetchone()
        assert row["state"] == "cancelled" and row["charge_state"] == "released"
