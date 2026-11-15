"""D1 public API checks independent of API implementation internals.

Run against a fresh PostgreSQL CPU-dev database. These tests use and consume seeded
synthetic wallets; they must never run against a production deployment.
"""

from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import httpx
import pytest


def error_code(response):
    assert response.headers.get("content-type", "").startswith("application/json"), response.text
    payload = response.json()
    assert "error" in payload and isinstance(payload["error"].get("code"), str), payload
    return payload["error"]["code"]


def test_authentication_required_and_no_private_cache(api_url, alice):
    with httpx.Client(base_url=api_url) as client:
        response = client.get("/v1/projects", headers={"X-Workspace-ID": "workspace_alpha"})
    assert response.status_code == 401, response.text
    error_code(response)
    response = alice.request("GET", "/v1/me")
    assert response.status_code == 200, response.text
    assert "no-store" in response.headers.get("cache-control", ""), "Private account data must not be publicly cached"


def test_workspace_header_cannot_grant_access(alice, bob):
    project = alice.create_project()
    response = bob.request("GET", f"/v1/projects/{project['id']}")
    assert response.status_code in (403, 404), response.text
    response = bob.request("GET", f"/v1/projects/{project['id']}", headers={"X-Workspace-ID": "workspace_alpha"})
    assert response.status_code in (403, 404), response.text
    response = bob.request("GET", "/v1/projects")
    assert response.status_code == 200
    assert project["id"] not in [item["id"] for item in response.json()["items"]]


def test_viewer_cannot_create_project_or_spend(viewer, alice):
    response = viewer.request("POST", "/v1/projects", json={"name": "must-not-exist"})
    assert response.status_code == 403, response.text
    project = alice.create_project()
    response = viewer.request("POST", "/v1/quotes", json={
        "project_id": project["id"], "capability_id": alice.capability("text")["id"],
        "input": {"prompt": "viewer cannot spend"}, "parameters": {},
    })
    assert response.status_code == 403, response.text


def test_foreign_project_cannot_be_bound_to_quote(alice, bob):
    project = bob.create_project()
    response = alice.request("POST", "/v1/quotes", json={
        "project_id": project["id"], "capability_id": alice.capability("text")["id"],
        "input": {"prompt": "cross-tenant reference"}, "parameters": {},
    })
    assert response.status_code in (403, 404), response.text


def test_quote_does_not_reserve_or_debit(alice):
    before = alice.request("GET", "/v1/billing/credits").json()
    quote = alice.quote(alice.create_project())
    after = alice.request("GET", "/v1/billing/credits").json()
    assert before == after, "Quote creation must have no wallet side effects"
    assert quote["price_version"]
    assert quote["expires_at"]


def test_idempotent_admission_and_changed_body_conflict(alice):
    project = alice.create_project()
    first_quote = alice.quote(project)
    second_quote = alice.quote(project, prompt="Different quote-bound input")
    key = f"qa-idempotency-{uuid4().hex}"
    first = alice.submit(first_quote, key)
    assert first.status_code in (200, 201, 202), first.text
    second = alice.submit(first_quote, key)
    assert second.status_code in (200, 201, 202), second.text
    assert first.json()["id"] == second.json()["id"]
    conflict = alice.submit(second_quote, key)
    assert conflict.status_code == 409, conflict.text
    assert "idempot" in error_code(conflict).lower()
    job_id = first.json()["id"]
    assert alice.request("POST", f"/v1/jobs/{job_id}/cancel").status_code in (200, 202)


def test_concurrent_same_key_admits_one_logical_job(api_factory):
    owner = api_factory()
    quote = owner.quote(owner.create_project())
    key = f"qa-race-{uuid4().hex}"
    contenders = [api_factory() for _ in range(8)]
    with ThreadPoolExecutor(max_workers=8) as pool:
        responses = list(pool.map(lambda client: client.submit(quote, key), contenders))
    assert all(r.status_code in (200, 201, 202) for r in responses), [(r.status_code, r.text) for r in responses]
    job_ids = {r.json()["id"] for r in responses}
    assert len(job_ids) == 1
    job_id = next(iter(job_ids))
    response = owner.request("POST", f"/v1/jobs/{job_id}/cancel")
    assert response.status_code in (200, 202), response.text


def test_job_status_events_and_cancel_are_tenant_scoped(alice, bob):
    response = alice.submit(alice.quote(alice.create_project()))
    assert response.status_code in (200, 201, 202), response.text
    job = response.json()
    for method, suffix in [("GET", ""), ("GET", "/events"), ("POST", "/cancel")]:
        other = bob.request(method, f"/v1/jobs/{job['id']}{suffix}")
        assert other.status_code in (403, 404), other.text
    first = alice.request("POST", f"/v1/jobs/{job['id']}/cancel")
    second = alice.request("POST", f"/v1/jobs/{job['id']}/cancel")
    assert first.status_code in (200, 202), first.text
    assert second.status_code in (200, 202), second.text
    assert first.json()["id"] == second.json()["id"]


def test_unknown_model_and_unsupported_parameters_fail_before_admission(alice):
    project = alice.create_project()
    before = alice.request("GET", "/v1/billing/credits").json()
    body = {"project_id": project["id"], "capability_id": "not-a-model", "input": {"prompt": "test"}, "parameters": {}}
    response = alice.request("POST", "/v1/quotes", json=body)
    assert response.status_code in (404, 422), response.text
    body["capability_id"] = alice.capability("text")["id"]
    body["parameters"] = {"max_output_tokens": 99999999}
    response = alice.request("POST", "/v1/quotes", json=body)
    assert response.status_code == 422, response.text
    assert before == alice.request("GET", "/v1/billing/credits").json()


def test_free_cannot_quote_paid_video_or_deep_research(bob):
    project = bob.create_project()
    capabilities = bob.capabilities()
    paid = [c for c in capabilities if c["mode"] == "video" or "deep" in c["id"]]
    if not paid:
        return  # Filtering unavailable choices out of the catalog is permitted.
    wallet=bob.request('GET','/v1/billing/credits').json()
    for capability in paid:
        response = bob.request("POST", "/v1/quotes", json={
            "project_id": project["id"], "capability_id": capability["id"],
            "input": {"prompt": "free cannot fund this route"}, "parameters": {},
        })
        if response.status_code==503:
            assert capability['available'] is False and capability.get('unavailable_code')=='route_unavailable'
            assert error_code(response)=='route_unavailable',response.text
        else:assert response.status_code in (403,422),response.text
        assert bob.request('GET','/v1/billing/credits').json()==wallet


@pytest.mark.parametrize("malformed", [
    {"prompt": None},
    {"prompt": 123},
    {"prompt": "Valid synthetic prompt", "asset_ids": "not-a-list"},
    {"prompt": "Valid synthetic prompt", "asset_ids": [123]},
    {"prompt": "Valid synthetic prompt", "asset_ids": [{"id": "asset"}]},
    {"prompt": "Valid synthetic prompt", "lyrics": {"text": "not-a-string"}},
    {"prompt": "Valid synthetic prompt", "style": ["not-a-string"]},
    {"prompt": "Valid synthetic prompt", "master_offset_ms": True},
])
def test_malformed_nested_inputs_are_typed_422_without_wallet_side_effects(wallet_factory, malformed):
    owner = wallet_factory(allowance=100)
    project = owner.create_project()
    before = owner.request("GET", "/v1/billing/credits").json()
    response = owner.request("POST", "/v1/quotes", json={"project_id": project["id"], "capability_id": "text-standard", "input": malformed, "parameters": {}})
    assert response.status_code == 422, response.text
    assert error_code(response) == "invalid_request"
    assert owner.request("GET", "/v1/billing/credits").json() == before
