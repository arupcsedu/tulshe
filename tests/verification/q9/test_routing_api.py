"""Independent route/quote/admission checks through actual HTTP + PostgreSQL."""

from uuid import uuid4

import psycopg
import pytest

from q0.test_public_api import error_code


def quote(owner, project, group="text", difficulty="standard", capability="auto", **extras):
    return owner.request("POST", "/v1/quotes", json={
        "project_id": project["id"], "capability_id": capability,
        "mode_group": group, "difficulty": difficulty,
        "input": {"prompt": "Independent automatic routing fixture."}, "parameters": {}, **extras,
    })


@pytest.mark.parametrize("group,difficulty,expected,maximum", [
    ("text", "simple", "text-standard", 20),
    ("text", "standard", "text-standard", 20),
    ("text", "advanced", "text-standard", 20),
    ("music", "simple", "song-standard", 50),
    ("music", "advanced", "song-standard", 50),
    ("video", "simple", "video-draft", 225),
    ("video", "standard", "video-draft", 225),
    ("video", "advanced", "video-quality", 500),
    ("research", "simple", "research-brief", 80),
    ("research", "standard", "research-brief", 80),
    ("research", "advanced", "research-deep", 350),
])
def test_paid_auto_routing_is_deterministic_and_never_selects_a_vendor(wallet_factory, group, difficulty, expected, maximum):
    owner = wallet_factory(allowance=2000, paid=1000, plan="team")
    project = owner.create_project()
    before = owner.request("GET", "/v1/billing/credits").json()
    feed=owner.request("GET","/v1/capabilities").json()
    task={"music":"song"}.get(group,group)
    advertised=next(row for row in feed["routing"]["auto_routes"] if row["mode_group"]==group and row["task_type"]==task and row["difficulty"]==difficulty)
    cap=next(row for row in feed["capabilities"] if row["id"]==advertised["capability_id"])
    allowed_native={"text":"text-qwen35-9b","music":"song-acestep15","video":"video-kandinsky6-lite"}
    assert cap["id"] in {expected,allowed_native.get(group,expected)} and not cap["external"]
    response = quote(owner, project, group, difficulty)
    assert response.status_code in (200, 201), response.text
    resolved = response.json()
    assert resolved["capability_id"] == cap["id"]
    assert resolved["max_credits"] == cap["price_credits"]
    assert resolved["release_id"]==cap["release_id"] and resolved["model_id"]==cap["model_id"]
    if cap["id"]==expected:assert resolved["max_credits"]==maximum
    assert resolved["routing"]["selection"] == "auto"
    assert resolved["routing"]["mode_group"] == group
    assert resolved["routing"]["difficulty"] == difficulty
    assert not resolved["route"].startswith("fixture-provider")
    assert resolved["consent"] is None
    assert owner.request("GET", "/v1/billing/credits").json() == before


def test_free_advanced_research_uses_available_brief_and_video_cannot_route(wallet_factory):
    owner = wallet_factory(allowance=100, plan="free")
    project = owner.create_project()
    research = quote(owner, project, "research", "advanced")
    assert research.status_code in (200, 201), research.text
    assert research.json()["capability_id"] == "research-brief"
    video = quote(owner, project, "video", "advanced")
    assert video.status_code == 403, video.text
    assert owner.request("GET", "/v1/billing/credits").json()["held_credits"] == 0


@pytest.mark.parametrize("task,expected", [("song", "song-standard"), ("speech", "speech-standard"), ("effects", "effects-standard")])
def test_auto_preserves_the_canonical_music_task(wallet_factory, task, expected):
    owner = wallet_factory(allowance=2000)
    response = quote(owner, owner.create_project(), "music", "advanced", task_type=task)
    assert response.status_code in (200, 201), response.text
    feed=owner.request("GET","/v1/capabilities").json()
    advertised=next(row for row in feed["routing"]["auto_routes"] if row["task_type"]==task and row["difficulty"]=="advanced")
    assert response.json()["capability_id"] == advertised["capability_id"]
    assert response.json()["capability_id"] in {expected,{"song":"song-acestep15","speech":"speech-qwen3-06b","effects":"effects-moss"}[task]}
    assert response.json()["mode"] == task


def test_explicit_override_remains_exact_even_when_difficulty_prefers_a_different_route(wallet_factory):
    owner = wallet_factory(allowance=2000)
    response = quote(owner, owner.create_project(), "video", "advanced", "video-draft", selection="explicit")
    assert response.status_code in (200, 201), response.text
    assert response.json()["capability_id"] == "video-draft"
    assert response.json()["max_credits"] == 225


def test_unavailable_explicit_route_never_falls_back_to_an_affordable_model(wallet_factory):
    owner = wallet_factory(allowance=100, plan="free")
    response = quote(owner, owner.create_project(), "research", "simple", "research-deep", selection="explicit")
    assert response.status_code == 403, response.text


@pytest.mark.parametrize("changes", [
    {"difficulty": "impossible"},
    {"difficulty": True},
    {"mode_group": "unregistered"},
    {"selection": "explicit"},
    {"capability_id": "text-standard", "selection": "auto"},
    {"mode_group": "music", "task_type": "text"},
])
def test_invalid_or_contradictory_route_requests_are_typed_422(wallet_factory, changes):
    owner = wallet_factory(allowance=100)
    response = quote(owner, owner.create_project(), **changes)
    assert response.status_code == 422, response.text
    error_code(response)


def test_explicit_vendor_requires_scoped_consent_and_auto_never_inherits_it(wallet_factory):
    owner = wallet_factory(allowance=2000, paid=1000)
    project = owner.create_project()
    denied = quote(owner, project, "video", "standard", "external-video", selection="explicit")
    assert denied.status_code == 422, denied.text
    consent = {"accepted": True, "provider": "fixture-provider", "region": "us", "policy_version": "fixture-consent-v1"}
    explicit = quote(owner, project, "video", "standard", "external-video", selection="explicit", consent=consent)
    assert explicit.status_code in (200, 201), explicit.text
    assert explicit.json()["capability_id"] == "external-video" and explicit.json()["funding_source"] == "paid"
    automatic = quote(owner, project, "video", "standard", consent=consent)
    assert automatic.status_code in (200, 201), automatic.text
    assert automatic.json()["capability_id"] in {"video-draft","video-kandinsky6-lite"}
    assert not automatic.json()["route"].startswith("fixture-provider")


def test_auto_quote_and_idempotent_job_pin_the_resolved_route(wallet_factory):
    owner = wallet_factory(allowance=2000)
    project = owner.create_project()
    response = quote(owner, project, "research", "standard")
    assert response.status_code in (200, 201), response.text
    resolved = response.json()
    key = f"q9-{uuid4().hex}"
    first = owner.submit(resolved, key)
    second = owner.submit(resolved, key)
    assert first.status_code in (200, 201, 202), first.text
    assert second.status_code in (200, 201, 202), second.text
    assert first.json()["id"] == second.json()["id"]
    assert first.json()["capability_id"] == "research-brief"
    assert first.json()["release_id"] == resolved["release_id"]
    other = quote(owner, project, "research", "advanced").json()
    conflict = owner.submit(other, key)
    assert conflict.status_code == 409, conflict.text
    assert error_code(conflict) == "idempotency_conflict"
    owner.request("POST", f"/v1/jobs/{first.json()['id']}/cancel")


def test_admission_keeps_a_quoted_auto_brief_when_upgrade_would_prefer_deep(wallet_factory, verification_dsn):
    owner = wallet_factory(allowance=1000, plan="free")
    response = quote(owner, owner.create_project(), "research", "advanced")
    assert response.status_code in (200, 201), response.text
    before_upgrade = response.json()
    assert before_upgrade["capability_id"] == "research-brief"
    with psycopg.connect(verification_dsn) as conn:
        conn.execute("UPDATE workspaces SET plan='team' WHERE id=%s", (owner.workspace_id,))
    admitted = owner.submit(before_upgrade)
    assert admitted.status_code in (200, 201, 202), admitted.text
    assert admitted.json()["capability_id"] == "research-brief"
    assert admitted.json()["max_credits"] == 80
    owner.request("POST", f"/v1/jobs/{admitted.json()['id']}/cancel")


def test_revoked_deep_entitlement_does_not_silently_reroute_an_admitted_quote(wallet_factory, verification_dsn):
    owner = wallet_factory(allowance=1000, plan="team")
    response = quote(owner, owner.create_project(), "research", "advanced")
    assert response.status_code in (200, 201), response.text
    paid_quote = response.json()
    assert paid_quote["capability_id"] == "research-deep"
    with psycopg.connect(verification_dsn) as conn:
        conn.execute("UPDATE workspaces SET plan='free' WHERE id=%s", (owner.workspace_id,))
    admitted = owner.submit(paid_quote)
    assert admitted.status_code == 403, admitted.text
    assert owner.request("GET", "/v1/billing/credits").json()["held_credits"] == 0
