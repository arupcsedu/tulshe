"""D1 signed local sandbox. No Stripe, StoreKit or Play sandbox is claimed."""

from concurrent.futures import ThreadPoolExecutor
import hashlib
import hmac
import json
import os
import time
from uuid import uuid4

import psycopg
from psycopg.rows import dict_row

from .test_ledger_integration import reconcile
from .test_runtime_contract import validate


def checkout(owner, product="pack_1000"):
    response = owner.request("POST", "/v1/billing/checkout", json={"product_id": product})
    assert response.status_code in (200, 201), response.text
    return response.json()


def verify(owner, purchase):
    return owner.request("POST", "/v1/purchases/verify", json={key: purchase[key] for key in ("channel", "transaction_id", "product_id", "receipt")})


def webhook(owner, purchase, state, version, event_id=None, timestamp=None):
    event = {"event_id": event_id or f"qa-payment-{uuid4().hex}", "transaction_id": purchase["transaction_id"], "version": version, "state": state}
    raw = json.dumps(event, separators=(",", ":")).encode()
    stamp = int(time.time()) if timestamp is None else timestamp
    secret = os.getenv("TULSHE_FIXTURE_WEBHOOK_SECRET", "fixture-webhook-secret-local-only")
    signature = hmac.new(secret.encode(), str(stamp).encode() + b"." + raw, hashlib.sha256).hexdigest()
    return owner.request("POST", "/webhooks/fixture", content=raw, headers={"Content-Type": "application/json", "X-Fixture-Signature": f"t={stamp},v1={signature}"})


def test_client_checkout_and_receipt_never_grant_before_verified_server_event(wallet_factory):
    owner = wallet_factory(allowance=100, paid=0)
    before = owner.request("GET", "/v1/billing/credits").json()
    purchase = checkout(owner)
    assert purchase["status"] == "pending"
    for _ in range(3):
        response = verify(owner, purchase)
        assert response.status_code == 200, response.text
        assert response.json()["status"] == "pending"
        validate(response.json(), "Purchase")
    after = owner.request("GET", "/v1/billing/credits").json()
    assert after["available_credits"] == before["available_credits"]
    assert after["paid_credits"] == 0


def test_verified_replay_refund_and_late_renewal_converge_without_duplicate_value(wallet_factory, verification_dsn):
    owner = wallet_factory(allowance=100, paid=0)
    purchase = checkout(owner)
    event_id = f"qa-same-event-{uuid4().hex}"
    for _ in range(4):
        response = webhook(owner, purchase, "verified", 1, event_id)
        assert response.status_code == 200, response.text
    balance = owner.request("GET", "/v1/billing/credits").json()
    assert balance["paid_credits"] == 1000
    assert all(lot["expires_at"] is None for lot in balance["lots"] if lot["source"] == "paid")
    assert verify(owner, purchase).json()["status"] == "verified"
    response = webhook(owner, purchase, "refunded", 3)
    assert response.status_code == 200, response.text
    for version in (2, 4, 1):
        assert webhook(owner, purchase, "verified", version).status_code == 200
    final = owner.request("GET", "/v1/billing/credits").json()
    assert final["available_credits"] == 100 and final["paid_credits"] == 0
    assert verify(owner, purchase).json()["status"] == "refunded"
    reconcile(verification_dsn, owner.workspace_id)
    with psycopg.connect(verification_dsn, row_factory=dict_row) as conn:
        lots = conn.execute("SELECT * FROM credit_lots WHERE origin=%s", (f"purchase:{purchase['transaction_id']}",)).fetchall()
        assert len(lots) == 1 and lots[0]["available"] == 0
        fiat = conn.execute("SELECT kind,amount_minor FROM fiat_events WHERE transaction_id=%s ORDER BY amount_minor", (purchase["transaction_id"],)).fetchall()
        assert sorted(row["amount_minor"] for row in fiat) == [-1000, 1000]


def test_purchase_receipt_is_bound_to_verified_account_and_workspace(wallet_factory, api_factory):
    owner = wallet_factory(allowance=100)
    other = wallet_factory(allowance=100)
    purchase = checkout(owner)
    response = verify(other, purchase)
    assert response.status_code == 409, response.text
    assert response.json()["error"]["code"] == "purchase_ownership_conflict"
    tampered = {**purchase, "product_id": "pack_3000"}
    assert verify(owner, tampered).status_code == 422
    assert owner.request("GET", "/v1/billing/credits").json()["paid_credits"] == 0


def test_invalid_and_expired_webhook_signatures_have_no_financial_effect(wallet_factory):
    owner = wallet_factory(allowance=100)
    purchase = checkout(owner)
    invalid = owner.request("POST", "/webhooks/fixture", content=b"{}", headers={"X-Fixture-Signature": "t=0,v1=invalid"})
    assert invalid.status_code == 401, invalid.text
    expired = webhook(owner, purchase, "verified", 1, timestamp=int(time.time()) - 301)
    assert expired.status_code == 401, expired.text
    assert verify(owner, purchase).json()["status"] == "pending"
    assert owner.request("GET", "/v1/billing/credits").json()["paid_credits"] == 0


def test_refund_before_grant_never_resurrects_credits(wallet_factory):
    owner = wallet_factory(allowance=100)
    purchase = checkout(owner)
    assert webhook(owner, purchase, "refunded", 2).status_code == 200
    assert webhook(owner, purchase, "verified", 1).status_code == 200
    assert webhook(owner, purchase, "verified", 3).status_code == 200
    assert owner.request("GET", "/v1/billing/credits").json()["paid_credits"] == 0
    assert verify(owner, purchase).json()["status"] == "refunded"


def test_concurrent_duplicate_callbacks_grant_one_lot(wallet_factory, api_factory, verification_dsn):
    owner = wallet_factory(allowance=100)
    purchase = checkout(owner)
    contenders = [api_factory(owner.user_id, owner.workspace_id) for _ in range(8)]
    event_id = f"qa-race-event-{uuid4().hex}"
    with ThreadPoolExecutor(max_workers=8) as pool:
        responses = list(pool.map(lambda api: webhook(api, purchase, "verified", 1, event_id), contenders))
    assert all(response.status_code == 200 for response in responses), [(r.status_code, r.text) for r in responses]
    assert owner.request("GET", "/v1/billing/credits").json()["paid_credits"] == 1000
    reconcile(verification_dsn, owner.workspace_id)


def test_refunding_replaced_plan_preserves_the_current_verified_subscription(wallet_factory):
    owner = wallet_factory(allowance=0, paid=0, plan="free")
    creator = checkout(owner, "plan_creator")
    assert webhook(owner, creator, "verified", 1).status_code == 200
    pro = checkout(owner, "plan_pro")
    assert webhook(owner, pro, "verified", 1).status_code == 200
    assert owner.request("GET", "/v1/billing/credits").json()["plan"] == "pro"
    refunded = webhook(owner, creator, "refunded", 2)
    assert refunded.status_code == 200, refunded.text
    assert owner.request("GET", "/v1/billing/credits").json()["plan"] == "pro", "A refund for a replaced plan cannot revoke a newer verified plan"


def test_late_verification_of_older_plan_cannot_downgrade_newer_verified_plan(wallet_factory):
    owner = wallet_factory(allowance=0, paid=0, plan="free")
    old_creator = checkout(owner, "plan_creator")
    new_pro = checkout(owner, "plan_pro")
    assert webhook(owner, new_pro, "verified", 1).status_code == 200
    assert owner.request("GET", "/v1/billing/credits").json()["plan"] == "pro"
    assert webhook(owner, old_creator, "verified", 1).status_code == 200
    assert owner.request("GET", "/v1/billing/credits").json()["plan"] == "pro", "Current plan projection must converge by canonical subscription order rather than notification arrival"
