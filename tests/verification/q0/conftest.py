"""Public API fixtures. Only synthetic, disposable CPU-dev identities are used."""

import os
from dataclasses import dataclass
from uuid import uuid4

import httpx
import pytest


@dataclass
class Api:
    client: httpx.Client
    user_id: str
    workspace_id: str

    def request(self, method: str, path: str, **kwargs) -> httpx.Response:
        return self.client.request(method, path, **kwargs)

    def create_project(self, name: str | None = None) -> dict:
        response = self.request("POST", "/v1/projects", json={"name": name or f"qa-{uuid4().hex}"})
        assert response.status_code in (200, 201), response.text
        return response.json()

    def capabilities(self) -> list[dict]:
        response = self.request("GET", "/v1/capabilities")
        assert response.status_code == 200, response.text
        payload = response.json()
        return payload["capabilities"] if "capabilities" in payload else payload["items"]

    def capability(self, mode: str) -> dict:
        eligible = [c for c in self.capabilities() if c["mode"] == mode and c.get("available", True)]
        assert eligible, f"No CPU-dev capability for mode {mode}"
        return eligible[0]

    def quote(self, project: dict, capability: dict | None = None, prompt: str = "Write a short synthetic test sentence.", **extra) -> dict:
        capability = capability or self.capability("text")
        response = self.request("POST", "/v1/quotes", json={
            "project_id": project["id"], "capability_id": capability["id"],
            "input": {"prompt": prompt}, "parameters": {}, **extra,
        })
        assert response.status_code in (200, 201), response.text
        return response.json()

    def submit(self, quote: dict, key: str | None = None) -> httpx.Response:
        return self.request("POST", "/v1/jobs", json={"quote_id": quote["id"]}, headers={"Idempotency-Key": key or uuid4().hex})


@pytest.fixture(scope="session")
def api_url():
    url = os.environ.get("TULSHE_API_URL")
    if not url:
        pytest.skip("D1 requires explicit TULSHE_API_URL for disposable PostgreSQL-backed CPU-dev API")
    return url.rstrip("/")


@pytest.fixture(scope="session")
def api_factory(api_url):
    clients = []

    def create(user="user_alice", workspace="workspace_alpha"):
        client = httpx.Client(base_url=api_url, timeout=20)
        response = client.post("/v1/auth/dev-session", json={"user_id": user})
        assert response.status_code == 200, response.text
        session = response.json()
        token = session.get("access_token", session.get("token"))
        headers = {"X-Workspace-ID": workspace}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        if session.get("csrf_token"):
            headers["X-CSRF-Token"] = session["csrf_token"]
        client.headers.update(headers)
        clients.append(client)
        return Api(client, user, workspace)

    yield create
    for client in clients:
        client.close()


@pytest.fixture
def alice(api_factory):
    return api_factory()


@pytest.fixture
def bob(api_factory):
    return api_factory("user_bob", "workspace_beta")


@pytest.fixture
def viewer(api_factory):
    return api_factory("user_viewer", "workspace_alpha")
