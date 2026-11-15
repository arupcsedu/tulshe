"""Independent Images HTTP checks; no private or cross-tenant image is dispatched."""
import hashlib
import io
import json
import os
import time
from pathlib import Path
from uuid import uuid4

from PIL import Image
import httpx
import psycopg
from psycopg.rows import dict_row
import pytest

from q0.test_public_api import error_code
from q0.test_runtime_contract import validate

PRIMARY = "image-flux-klein"
CANDIDATE = "image-z-turbo"


def image_quote(owner, project, *, capability="auto", difficulty="standard", parameters=None, asset_ids=None):
    return owner.request("POST", "/v1/quotes", json={
        "project_id": project["id"], "capability_id": capability,
        "mode_group": "image", "task_type": "image", "difficulty": difficulty,
        "selection": "auto" if capability == "auto" else "explicit",
        "input": {"prompt": "A simple red ceramic cup on a white desk, synthetic verification prompt.", "asset_ids": asset_ids or []},
        "parameters": parameters or {},
    })


def seed_png_asset(owner, project):
    output = io.BytesIO()
    Image.new("RGB", (64, 64), color=(220, 20, 35)).save(output, "PNG")
    payload = output.getvalue()
    response = owner.request("POST", "/v1/assets/uploads", json={"project_id": project["id"], "filename": "synthetic-reference.png", "mime_type": "image/png", "size_bytes": len(payload), "sha256": hashlib.sha256(payload).hexdigest()})
    assert response.status_code in (200, 201), response.text
    upload = response.json()
    sent = httpx.put(upload["upload_url"], content=payload, headers=upload.get("headers", {}), timeout=20)
    assert sent.status_code in (200, 201, 204), sent.text
    asset_id = upload["asset"]["id"]
    completed = owner.request("POST", f"/v1/assets/{asset_id}/complete", json={})
    assert completed.status_code == 200 and completed.json()["state"] == "ready", completed.text
    return completed.json()


def test_image_catalog_declares_real_compatibility_and_separate_qualification(wallet_factory):
    owner = wallet_factory(allowance=1000)
    feed = owner.request("GET", "/v1/capabilities").json()
    validate(feed, "Capabilities")
    choices = {cap["id"]: cap for cap in feed["capabilities"] if cap["mode"] == "image"}
    assert PRIMARY in choices and CANDIDATE in choices
    primary, candidate = choices[PRIMARY], choices[CANDIDATE]
    assert primary["inputs"] == ["text"] and primary["outputs"] == ["image"]
    assert primary["available"] is True
    assert primary["qualified"] is False or primary["readiness"] in {"staging_qualified", "production_eligible"}
    assert candidate["available"] is False and candidate["unavailable_reason"]
    assert not primary["external"]


@pytest.mark.parametrize("difficulty", ["simple", "standard", "advanced"])
def test_auto_image_uses_available_first_party_model_and_has_no_wallet_effect(wallet_factory, difficulty):
    owner = wallet_factory(allowance=1000)
    project = owner.create_project()
    before = owner.request("GET", "/v1/billing/credits").json()
    response = image_quote(owner, project, difficulty=difficulty)
    assert response.status_code in (200, 201), response.text
    quote = response.json()
    validate(quote, "Quote")
    assert quote["capability_id"] == PRIMARY and quote["mode"] == "image"
    assert quote["routing"]["selection"] == "auto" and quote["routing"]["difficulty"] == difficulty
    assert isinstance(quote["max_credits"], int) and quote["max_credits"] > 0
    assert not quote["route"].startswith("fixture-provider")
    assert owner.request("GET", "/v1/billing/credits").json() == before


def test_manual_compatible_model_is_exact_and_unqualified_candidate_cannot_fallback(wallet_factory):
    owner = wallet_factory(allowance=1000)
    project = owner.create_project()
    selected = image_quote(owner, project, capability=PRIMARY, difficulty="advanced")
    assert selected.status_code in (200, 201), selected.text
    assert selected.json()["capability_id"] == PRIMARY
    unavailable = image_quote(owner, project, capability=CANDIDATE)
    assert unavailable.status_code in (403, 503), unavailable.text
    error_code(unavailable)


@pytest.mark.parametrize("parameters", [
    {"width": True}, {"height": 0}, {"width": 513}, {"width": 16384},
    {"seed": -1}, {"seed": True}, {"seed": 2147483648},
    {"num_inference_steps": 0}, {"num_inference_steps": 999999},
    {"output_format": "svg"}, {"num_images": 100},
])
def test_invalid_image_inputs_fail_before_any_reservation(wallet_factory, parameters):
    owner = wallet_factory(allowance=1000)
    project = owner.create_project()
    before = owner.request("GET", "/v1/billing/credits").json()
    response = image_quote(owner, project, parameters=parameters)
    assert response.status_code == 422, response.text
    error_code(response)
    assert owner.request("GET", "/v1/billing/credits").json() == before
    assert owner.request("GET", "/v1/jobs").json()["items"] == []


def test_reference_images_are_rejected_for_this_text_only_route_including_cross_tenant(wallet_factory):
    owner = wallet_factory(allowance=1000)
    other = wallet_factory(allowance=1000)
    project, other_project = owner.create_project(), other.create_project()
    owned = seed_png_asset(owner, project)
    foreign = seed_png_asset(other, other_project)
    before = owner.request("GET", "/v1/billing/credits").json()
    for asset_id in (owned["id"], foreign["id"], "asset_missing"):
        response = image_quote(owner, project, asset_ids=[asset_id])
        assert response.status_code == 422, response.text
        error_code(response)
    assert owner.request("GET", "/v1/billing/credits").json() == before
    assert owner.request("GET", "/v1/jobs").json()["items"] == []


def test_image_admission_reuses_one_job_and_pins_quoted_model(wallet_factory, verification_dsn):
    owner = wallet_factory(allowance=1000)
    response = image_quote(owner, owner.create_project())
    assert response.status_code in (200, 201), response.text
    quote = response.json(); key = f"q10-image-{uuid4().hex}"
    first, second = owner.submit(quote, key), owner.submit(quote, key)
    assert first.status_code in (200, 201, 202), first.text
    assert second.status_code in (200, 201, 202), second.text
    assert first.json()["id"] == second.json()["id"]
    assert first.json()["capability_id"] == quote["capability_id"]
    assert first.json()["release_id"] == quote["release_id"]
    assert first.json()["max_credits"] == quote["max_credits"]
    owner.request("POST", f"/v1/jobs/{first.json()['id']}/cancel")
    with psycopg.connect(verification_dsn, row_factory=dict_row) as conn:
        assert conn.execute("SELECT count(*) AS n FROM jobs WHERE workspace_id=%s", (owner.workspace_id,)).fetchone()["n"] == 1


@pytest.mark.skipif(os.environ.get("TULSHE_VERIFY_IMAGE_OUTPUT") != "1", reason="Explicit bounded GPU output lane requires TULSHE_VERIFY_IMAGE_OUTPUT=1")
def test_actual_image_publication_matches_pinned_quote_and_download_bytes(wallet_factory, verification_dsn):
    from q0.test_ledger_integration import reconcile
    owner = wallet_factory(allowance=1000)
    quote_response = image_quote(owner, owner.create_project(), parameters={"width":256,"height":256,"seed":123})
    assert quote_response.status_code in (200,201),quote_response.text
    quote = quote_response.json()
    assert quote["environment_profile"] == "gpu-staging"
    submitted = owner.submit(quote)
    assert submitted.status_code in (200,201,202),submitted.text
    ident=submitted.json()["id"];deadline=time.monotonic()+180
    while time.monotonic()<deadline:
        current=owner.request("GET",f"/v1/jobs/{ident}")
        assert current.status_code==200,current.text
        job=current.json()
        if job["state"] in {"completed","partial","cancelled","failed"}:break
        time.sleep(.2)
    assert job["state"]=="completed",job
    validate(job,"Job")
    assert job["charged_credits"]==quote["max_credits"] and job["released_credits"]==0
    assert len(job["result"]["assets"])==1
    manifest=job["result"]["assets"][0]
    assert manifest["mime_type"]=="image/png" and manifest["width"]==256 and manifest["height"]==256
    assert manifest["color_mode"]=="RGB" and manifest["synthetic"] is False
    assert manifest["environment_profile"]=="gpu-staging"
    for name in ["model_id","release_id","checkpoint_digest","runtime_image_digest"]:
        assert manifest[name]==quote[name],name
    assert manifest["upstream_revision"]==quote["checkpoint_revision"]
    link=owner.request("GET",f"/v1/assets/{manifest['asset_id']}/download")
    assert link.status_code==200,link.text
    downloaded=httpx.get(link.json()["url"],timeout=30)
    assert downloaded.status_code==200,downloaded.text
    assert downloaded.headers["content-type"].split(";")[0]=="image/png"
    assert len(downloaded.content)==manifest["size_bytes"]
    assert hashlib.sha256(downloaded.content).hexdigest()==manifest["sha256"]
    with Image.open(io.BytesIO(downloaded.content)) as decoded:
        decoded.load()
        assert decoded.format=="PNG" and decoded.mode=="RGB" and decoded.size==(256,256)
    other=wallet_factory()
    assert other.request("GET",f"/v1/assets/{manifest['asset_id']}/download").status_code==404
    assert owner.request("GET","/v1/billing/credits").json()["held_credits"]==0
    reconcile(verification_dsn,owner.workspace_id)
    folder=os.getenv('TULSHE_VERIFY_EVIDENCE_DIR')
    if folder:
        target=Path(folder);target.mkdir(parents=True,exist_ok=True)
        (target/'public-image.json').write_text(json.dumps({'synthetic_public_prompt':True,'user_id':owner.user_id,'workspace_id':owner.workspace_id,'job_id':ident,'quote':quote,'manifest':manifest,'independent_full_png_decode':True,'sha256':hashlib.sha256(downloaded.content).hexdigest(),'charged_credits':job['charged_credits'],'quality_qualified':False},indent=2)+'\n')
