"""D0 provider simulator state-machine checks. No vendor is contacted."""

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import hashlib
import hmac
import json

import pytest

from services.provider_gateway.gateway import ProviderError, ProviderGateway

NOW = 1800000000
SECRET = b"independent-qa-callback-key"


def envelope(request="qa-provider-request"):
    return {
        "schema_version": "1.0.0", "request_id": request, "attempt_id": "qa-attempt", "job_id": "qa-job",
        "reservation_id": "qa-reservation", "provider_id": "fixture-provider", "model_id": "external-video-fixture",
        "region": "us", "rate_revision": "fixture-rate-v1", "max_spend_minor": 65, "currency": "USD",
        "max_units": 5, "unit": "seconds", "consent": {"accepted": True, "provider": "fixture-provider", "region": "us", "policy_version": "fixture-consent-v1"},
        "asset_refs": [], "input": {"prompt": "A synthetic field station at sunrise."}, "deadline": "2030-01-01T00:00:00Z",
    }


@pytest.fixture
def gateway(tmp_path):
    return ProviderGateway(tmp_path / "provider.sqlite", clock=lambda: NOW, callback_secret=SECRET)


def callback(gateway, event, timestamp=NOW):
    raw = json.dumps(event, sort_keys=True).encode()
    signature = hmac.new(SECRET, str(timestamp).encode() + b"." + raw, hashlib.sha256).hexdigest()
    return gateway.callback(raw, signature, timestamp)


def test_uncertain_submit_survives_restart_and_many_retries_without_resubmit(gateway):
    unknown = gateway.submit(envelope(), simulate_lost_ack=True)
    assert unknown["state"] == "external_unknown" and unknown["reconciling"]
    restarted = ProviderGateway(gateway.database_path, clock=lambda: NOW, callback_secret=SECRET)
    for _ in range(10):
        assert restarted.submit(envelope())["state"] == "external_unknown"
    recovered = restarted.poll(envelope()["request_id"])
    assert recovered["remote_id"] and recovered["state"] == "processing"
    assert restarted.audit()["remote_submits"] == 1


def test_concurrent_submit_race_has_one_remote_acceptance(gateway):
    with ThreadPoolExecutor(max_workers=12) as pool:
        responses = list(pool.map(lambda _: gateway.submit(envelope()), range(40)))
    assert len({r["request_id"] for r in responses}) == 1
    assert gateway.audit()["attempts"] == 1
    assert gateway.audit()["remote_submits"] == 1


@pytest.mark.parametrize("field,value", [("region", "eu"), ("max_spend_minor", 66), ("max_units", 6), ("consent", None), ("provider_id", "unreviewed-live-provider"), ("rate_revision", "unverified-rate"), ("schema_version", "999.0.0")])
def test_preflight_denial_makes_no_attempt_or_remote_operation(gateway, field, value):
    request = envelope()
    request[field] = value
    with pytest.raises(ProviderError):
        gateway.submit(request)
    assert gateway.audit() == {"attempts": 0, "remote_submits": 0, "callbacks": 0}


def test_duplicate_and_out_of_order_callbacks_have_one_terminal_winner(gateway):
    initial = gateway.submit(envelope())
    event = {"event_id": "qa-completion", "request_id": initial["request_id"], "remote_id": initial["remote_id"], "state": "completed", "usage_units": 4, "amount_minor": 52, "currency": "USD"}
    completed = callback(gateway, event)
    duplicate = callback(gateway, event)
    assert completed["state"] == duplicate["state"] == "completed"
    assert duplicate["duplicate"] is True
    late = {**event, "event_id": "qa-late-progress", "state": "processing", "usage_units": 0, "amount_minor": 0}
    final = callback(gateway, late)
    assert final["state"] == "completed" and final["amount_minor"] == 52
    changed = {**event, "amount_minor": 53}
    with pytest.raises(ProviderError) as failure:
        callback(gateway, changed)
    assert failure.value.code == "CALLBACK_CONFLICT"


def test_bad_signature_expired_signature_and_cross_operation_callback_do_not_change_state(gateway):
    initial = gateway.submit(envelope())
    event = {"event_id": "qa-event", "request_id": initial["request_id"], "remote_id": "someone-elses-operation", "state": "completed", "usage_units": 4, "amount_minor": 52, "currency": "USD"}
    with pytest.raises(ProviderError):
        gateway.callback(b"{}", "invalid-signature", NOW)
    with pytest.raises(ProviderError) as failure:
        callback(gateway, event, NOW - 301)
    assert failure.value.code == "CALLBACK_EXPIRED"
    with pytest.raises(ProviderError) as failure:
        callback(gateway, event)
    assert failure.value.code == "CALLBACK_SCOPE"
    assert gateway.status(initial["request_id"])["state"] == "processing"
    assert gateway.audit()["callbacks"] == 0


def test_unknown_cancel_reconciles_original_and_late_result_stays_cancelled(gateway):
    gateway.submit(envelope(), simulate_lost_ack=True)
    result = gateway.cancel(envelope()["request_id"])
    assert result["cancel_requested"] and result["reconciling"]
    assert gateway.poll(envelope()["request_id"])["state"] == "cancelled"
    assert gateway.complete_fixture(envelope()["request_id"])["state"] == "cancelled"
    assert gateway.audit()["remote_submits"] == 1


def test_spend_cap_rejects_supplier_variance_without_rewriting_usage(gateway):
    initial = gateway.submit(envelope())
    with pytest.raises(ProviderError) as failure:
        gateway.complete_fixture(initial["request_id"], amount_minor=66)
    assert failure.value.code == "USAGE_CAP"
    status = gateway.status(initial["request_id"])
    assert status["amount_minor"] == 0 and status["state"] == "processing"
