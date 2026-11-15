"""D1 public jobs -> validated manifests -> signed delivery -> real codec decode."""

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess

import httpx
import pytest

from .test_ledger_integration import reconcile
from .test_runtime_contract import validate
from .test_worker_recovery import TERMINAL, wait_for, worker

ROOT = Path(__file__).resolve().parents[3]


def codec(name):
    explicit = os.getenv(f"TULSHE_{name.upper()}") or shutil.which(name)
    if explicit:
        return explicit
    candidates = sorted((ROOT / ".tools").glob(f"ffmpeg-*-static/{name}"))
    assert candidates, f"Real codec verification requires {name} from make tools"
    return str(candidates[-1])


@pytest.mark.parametrize("capability_id,parameters,expected_mime", [
    ("song-standard", {"duration_seconds": 1}, "audio/wav"),
    ("speech-standard", {"duration_seconds": 1}, "audio/wav"),
    ("effects-standard", {"duration_seconds": 1}, "audio/wav"),
    ("video-draft", {"duration_seconds": 1, "aspect_ratio": "9:16"}, "video/mp4"),
    ("video-quality", {"duration_seconds": 1, "aspect_ratio": "1:1"}, "video/mp4"),
    ("external-video", {"duration_seconds": 1}, "video/mp4"),
    ("external-audio", {"duration_seconds": 1}, "audio/wav"),
])
def test_public_media_jobs_publish_only_decodable_scoped_artifacts(wallet_factory, verification_dsn, tmp_path, capability_id, parameters, expected_mime):
    owner = wallet_factory(allowance=2000, paid=1000)
    project = owner.create_project()
    body = {"project_id": project["id"], "capability_id": capability_id, "input": {"prompt": "A synthetic codec qualification sample."}, "parameters": parameters}
    external = capability_id.startswith("external-")
    if external:
        body["consent"] = {"accepted": True, "provider": "fixture-provider", "region": "us", "policy_version": "fixture-consent-v1"}
    response = owner.request("POST", "/v1/quotes", json=body)
    assert response.status_code in (200, 201), response.text
    quote = response.json()
    response = owner.submit(quote)
    assert response.status_code in (200, 201, 202), response.text
    job = response.json()
    with worker(verification_dsn, TULSHE_PROVIDER_LOST_ACK="1" if external else "0"):
        complete = wait_for(owner, job["id"], lambda j: j["state"] in TERMINAL, timeout=30)
    assert complete["state"] == "completed", complete
    validate(complete, "Job")
    assert complete["charged_credits"] == quote["max_credits"]
    manifests = complete["result"].get("assets", [])
    assert len(manifests) == 1, "A charged media result must include a usable validated artifact"
    manifest = manifests[0]
    validate(manifest, "ArtifactManifest")
    assert manifest["workspace_id"] == owner.workspace_id
    assert manifest["project_id"] == project["id"] and manifest["job_id"] == job["id"]
    assert manifest["synthetic"] is True and manifest["environment_profile"] == "cpu-dev"
    assert manifest["release_id"] == quote["release_id"] and manifest["mime_type"] == expected_mime
    assert 950 <= manifest["duration_ms"] <= 1100
    assert manifest["audio_present"] is True and manifest["channels"] == 2
    response = owner.request("GET", f"/v1/assets/{manifest['asset_id']}/download")
    assert response.status_code == 200, response.text
    delivered = httpx.get(response.json()["url"], timeout=20)
    assert delivered.status_code == 200
    assert len(delivered.content) == manifest["size_bytes"]
    assert hashlib.sha256(delivered.content).hexdigest() == manifest["sha256"]
    path = tmp_path / ("output.mp4" if expected_mime == "video/mp4" else "output.wav")
    path.write_bytes(delivered.content)
    probe = subprocess.run([codec("ffprobe"), "-v", "error", "-show_format", "-show_streams", "-of", "json", str(path)], capture_output=True, text=True, check=True, timeout=15)
    metadata = json.loads(probe.stdout)
    streams = metadata["streams"]
    assert len([s for s in streams if s["codec_type"] == "audio"]) == 1
    if expected_mime == "video/mp4":
        video = next(s for s in streams if s["codec_type"] == "video")
        assert video["width"] == manifest["width"] and video["height"] == manifest["height"]
        if parameters.get("aspect_ratio") == "9:16":
            assert video["width"] * 16 == video["height"] * 9
        if parameters.get("aspect_ratio") == "1:1":
            assert video["width"] == video["height"] == 1080
    subprocess.run([codec("ffmpeg"), "-v", "error", "-nostdin", "-i", str(path), "-f", "null", "-"], capture_output=True, check=True, timeout=20)
    if external:
        balance = owner.request("GET", "/v1/billing/credits").json()
        assert balance["allowance_credits"] == 2000
        assert balance["paid_credits"] == 1000 - quote["max_credits"]
        assert complete["result"]["provenance"]["remote_id"]
    reconcile(verification_dsn, owner.workspace_id)


@pytest.mark.parametrize("prompt,coverage,state,charged", [
    ("solar observatory", "complete", "completed", 80),
    ("wind electricity", "partial", "partial", 80),
    ("unfindable neutronium quasar", "none", "partial", 0),
])
def test_public_research_jobs_keep_provenance_partial_reason_and_charge_policy(wallet_factory, verification_dsn, prompt, coverage, state, charged):
    owner = wallet_factory(allowance=100)
    capability = next(c for c in owner.capabilities() if c["id"] == "research-brief")
    quote = owner.quote(owner.create_project(), capability, prompt=prompt)
    response = owner.submit(quote)
    assert response.status_code in (200, 201, 202), response.text
    job = response.json()
    with worker(verification_dsn):
        complete = wait_for(owner, job["id"], lambda j: j["state"] in TERMINAL)
    assert complete["state"] == state, complete
    assert complete["charged_credits"] == charged
    report = complete["result"]["report"]
    validate(report, "ResearchReport")
    assert report["coverage"] == coverage
    sources = {s["id"]: s for s in report["sources"]}
    for claim in report["claims"]:
        assert all(ident in sources for ident in claim["source_ids"])
        assert any(claim["text"] in sources[ident]["passage"] for ident in claim["source_ids"])
    assert report["budget"]["searches_used"] <= 12 and report["budget"]["pages_used"] <= 10
    if coverage != "complete":
        assert report["unresolved_questions"]
    if coverage == "none":
        assert complete["released_credits"] == 80
    reconcile(verification_dsn, owner.workspace_id)
