"""Independent OIDC issuer fixtures; no live identity provider is contacted."""

import json
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import parse_qs
from uuid import uuid4

from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import HTTPException
import httpx
import jwt
import psycopg
from psycopg.rows import dict_row
import pytest

from services.api.oidc import OIDCAdapter, bind_identity

ISSUER = "https://issuer.example.test"
CLIENT = "qa-native-client"
REDIRECT = "tulshe://callback"
NONCE = "independent-nonce-for-oidc"


@pytest.fixture(autouse=True)
def synthetic_issuer_endpoint_policy(monkeypatch):
    # A configured local issuer may deliberately allow localhost only. These
    # tests own a separate MockTransport issuer and must isolate its allowlist.
    monkeypatch.setenv("OIDC_ENDPOINT_HOSTS", "issuer.example.test")


@pytest.fixture(scope="module")
def signing_key():
    private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(private.public_key()))
    jwk.update(kid="qa-signing-key", use="sig", alg="RS256")
    return private, jwk


def request_body():
    return {"client_id": CLIENT, "redirect_uri": REDIRECT, "code": "synthetic-single-use-code", "code_verifier": "a" * 43, "nonce": NONCE}


def claims(**changes):
    return {"iss": ISSUER, "aud": CLIENT, "sub": "qa-issuer-subject", "nonce": NONCE, "iat": int(time.time()), "exp": int(time.time()) + 300, "email": "oidc-synthetic@example.test", "email_verified": True, **changes}


def issuer_adapter(signing_key, claim_changes=None, fail_path=None):
    private, jwk = signing_key
    observed = []
    token = jwt.encode(claims(**(claim_changes or {})), private, algorithm="RS256", headers={"kid": jwk["kid"]})
    def handler(request):
        observed.append(request)
        if request.url.path == fail_path:
            raise httpx.ReadTimeout("Synthetic issuer unavailable", request=request)
        if request.url.path == "/token":
            return httpx.Response(200, json={"id_token": token, "access_token": "synthetic-access-token"})
        if request.url.path == "/jwks":
            return httpx.Response(200, json={"keys": [jwk]})
        raise AssertionError(f"Unexpected issuer endpoint {request.url}")
    http = httpx.Client(transport=httpx.MockTransport(handler))
    adapter = OIDCAdapter(issuer=ISSUER, token_endpoint=ISSUER + "/token", jwks_url=ISSUER + "/jwks", clients={CLIENT: [REDIRECT]}, http=http)
    return adapter, http, observed


def test_valid_signed_oidc_exchange_forwards_exact_pkce_and_redirect(signing_key):
    adapter, http, observed = issuer_adapter(signing_key)
    try:
        result = adapter.exchange(request_body())
    finally:
        http.close()
    assert result["sub"] == "qa-issuer-subject"
    assert len(observed) == 2
    sent = parse_qs(observed[0].content.decode())
    assert sent["code_verifier"] == ["a" * 43]
    assert sent["redirect_uri"] == [REDIRECT] and sent["client_id"] == [CLIENT]
    assert all(request.url.host == "issuer.example.test" for request in observed)


@pytest.mark.parametrize("change", [{"iss": "https://another-issuer.example.test"}, {"aud": "someone-else"}, {"nonce": "wrong-nonce-which-is-long"}, {"exp": 1}, {"azp": "someone-else"}, {"aud": [CLIENT, "another-client"]}, {"sub": ""}])
def test_signed_but_ineligible_identity_claims_are_rejected(signing_key, change):
    adapter, http, _ = issuer_adapter(signing_key, claim_changes=change)
    try:
        with pytest.raises(HTTPException) as failure:
            adapter.exchange(request_body())
        assert failure.value.status_code == 401
        assert failure.value.detail["code"] == "invalid_identity_token"
    finally:
        http.close()


@pytest.mark.parametrize("field,value", [("redirect_uri", "https://attacker.example.test/callback"), ("client_id", "unregistered"), ("code_verifier", "short"), ("nonce", "short")])
def test_unregistered_redirect_and_invalid_pkce_fail_before_issuer_call(signing_key, field, value):
    adapter, http, observed = issuer_adapter(signing_key)
    body = {**request_body(), field: value}
    try:
        with pytest.raises(HTTPException) as failure:
            adapter.exchange(body)
        assert failure.value.status_code == 422
        assert observed == []
    finally:
        http.close()


@pytest.mark.parametrize("path", ["/token", "/jwks"])
def test_issuer_timeout_is_a_typed_retryable_identity_error(signing_key, path):
    adapter, http, _ = issuer_adapter(signing_key, fail_path=path)
    try:
        with pytest.raises(HTTPException) as failure:
            adapter.exchange(request_body())
        assert failure.value.status_code in (401, 503)
        assert isinstance(failure.value.detail["code"], str)
    finally:
        http.close()


def test_persisted_identity_reuses_stable_user_and_rejects_code_replay(verification_dsn):
    suffix = uuid4().hex
    identity_claims = claims(sub=f"qa-sub-{suffix}", email=f"{suffix}@example.test")
    code = f"qa-authorization-code-{suffix}"
    with psycopg.connect(verification_dsn, row_factory=dict_row) as conn:
        first = bind_identity(conn, identity_claims, code)
    with psycopg.connect(verification_dsn, row_factory=dict_row) as conn:
        second = bind_identity(conn, identity_claims, code + "-new")
    assert first["user"]["id"] == second["user"]["id"]
    assert first["token"] != second["token"]
    with pytest.raises(HTTPException) as failure:
        with psycopg.connect(verification_dsn, row_factory=dict_row) as conn:
            bind_identity(conn, identity_claims, code)
    assert failure.value.status_code == 409
    assert failure.value.detail["code"] == "authorization_code_replayed"


def test_matching_email_cannot_silently_merge_an_external_identity(wallet_factory, verification_dsn):
    owner = wallet_factory(allowance=100)
    with psycopg.connect(verification_dsn, row_factory=dict_row) as conn:
        email = conn.execute("SELECT email FROM users WHERE id=%s", (owner.user_id,)).fetchone()["email"]
    with pytest.raises(HTTPException) as failure:
        with psycopg.connect(verification_dsn, row_factory=dict_row) as conn:
            bind_identity(conn, claims(sub=f"qa-new-sub-{uuid4().hex}", email=email), f"qa-code-{uuid4().hex}")
    assert failure.value.status_code == 409
    assert failure.value.detail["code"] == "identity_link_required"


def test_concurrent_first_workspaces_issue_one_identity_wide_free_allowance(api_factory, verification_dsn):
    suffix = uuid4().hex
    with psycopg.connect(verification_dsn, row_factory=dict_row) as conn:
        signed_in = bind_identity(conn, claims(sub=f"qa-onboarding-{suffix}", email=f"onboarding-{suffix}@example.test"), f"qa-onboarding-code-{suffix}")
    user_id = signed_in["user"]["id"]
    clients = [api_factory(user_id, "") for _ in range(8)]
    with ThreadPoolExecutor(max_workers=8) as pool:
        responses = list(pool.map(lambda api: api.request("POST", "/v1/workspaces", json={"name": "Synthetic onboarding workspace"}), clients))
    assert all(r.status_code == 201 for r in responses), [(r.status_code, r.text) for r in responses]
    workspace_ids = [r.json()["id"] for r in responses]
    balances = [clients[0].request("GET", "/v1/billing/credits", headers={"X-Workspace-ID": workspace}).json() for workspace in workspace_ids]
    assert sum(balance["available_credits"] for balance in balances) == 100
    assert sum(balance["available_credits"] == 100 for balance in balances) == 1
    with psycopg.connect(verification_dsn, row_factory=dict_row) as conn:
        lot = conn.execute("SELECT * FROM credit_lots WHERE origin=%s", (f"onboarding:{user_id}",)).fetchall()
        assert len(lot) == 1 and lot[0]["source"] == "allowance"
