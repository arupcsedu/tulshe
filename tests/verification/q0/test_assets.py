"""D1 quarantine, integrity, authorization and download revocation checks."""

import hashlib
import io
import wave
from concurrent.futures import ThreadPoolExecutor

import httpx

from .test_runtime_contract import validate


def reserve(owner, payload, mime="text/plain", filename="evidence.txt", checksum=None):
    project = owner.create_project()
    response = owner.request("POST", "/v1/assets/uploads", json={
        "project_id": project["id"], "filename": filename, "mime_type": mime,
        "size_bytes": len(payload), "sha256": checksum or hashlib.sha256(payload).hexdigest(),
    })
    assert response.status_code in (200, 201), response.text
    reservation = response.json()
    validate(reservation, "UploadReservation")
    return project, reservation


def put(reservation, payload):
    return httpx.put(reservation["upload_url"], content=payload, headers=reservation.get("headers", {}), timeout=20)


def test_checksum_mismatch_never_exposes_download(alice):
    payload = b"Synthetic evidence fixture."
    _, reservation = reserve(alice, payload, checksum="0" * 64)
    asset = reservation["asset"]
    response = put(reservation, payload)
    assert response.status_code in (200, 201, 204, 400, 422), response.text
    complete = alice.request("POST", f"/v1/assets/{asset['id']}/complete", json={})
    assert complete.status_code in (200, 409, 422), complete.text
    current = alice.request("GET", f"/v1/assets/{asset['id']}")
    assert current.status_code == 200
    assert current.json()["state"] != "ready"
    assert alice.request("GET", f"/v1/assets/{asset['id']}/download").status_code in (404, 409, 410, 422)


def test_declared_audio_with_text_bytes_is_not_published(alice):
    payload = b"This is text content rather than a valid WAV file."
    _, reservation = reserve(alice, payload, mime="audio/wav", filename="invalid.wav")
    response = put(reservation, payload)
    assert response.status_code in (200, 201, 204), response.text
    asset_id = reservation["asset"]["id"]
    complete = alice.request("POST", f"/v1/assets/{asset_id}/complete", json={})
    assert complete.status_code in (200, 409, 422), complete.text
    current = alice.request("GET", f"/v1/assets/{asset_id}").json()
    assert current["state"] == "rejected", current
    assert alice.request("GET", f"/v1/assets/{asset_id}/download").status_code in (404, 409, 410, 422)


def test_decodable_wav_cannot_be_published_with_an_mp3_declaration(alice):
    output = io.BytesIO()
    with wave.open(output, "wb") as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(16000)
        audio.writeframes(b"\0\0" * 16000)
    _, reservation = reserve(alice, output.getvalue(), mime="audio/mpeg", filename="wrong.mp3")
    response = put(reservation, output.getvalue())
    assert response.status_code in (200, 201, 204), response.text
    asset_id = reservation["asset"]["id"]
    complete = alice.request("POST", f"/v1/assets/{asset_id}/complete", json={})
    assert complete.status_code in (200, 409, 422), complete.text
    current = alice.request("GET", f"/v1/assets/{asset_id}").json()
    assert current["state"] == "rejected", "Decode success alone must not permit MIME disagreement"


def test_ready_upload_replay_is_safe_and_deletion_revokes_signed_download(alice, bob):
    payload = b"The synthetic field station opened in 2024.\n"
    _, reservation = reserve(alice, payload)
    asset_id = reservation["asset"]["id"]
    response = put(reservation, payload)
    assert response.status_code in (200, 201, 204), response.text
    for _ in range(2):
        complete = alice.request("POST", f"/v1/assets/{asset_id}/complete", json={})
        assert complete.status_code == 200, complete.text
        assert complete.json()["state"] == "ready", complete.text
        validate(complete.json(), "Asset")
    for method, suffix in [("GET", ""), ("GET", "/download"), ("POST", "/complete"), ("DELETE", "")]:
        other = bob.request(method, f"/v1/assets/{asset_id}{suffix}")
        assert other.status_code in (403, 404), other.text
    download = alice.request("GET", f"/v1/assets/{asset_id}/download")
    assert download.status_code == 200, download.text
    validate(download.json(), "AssetDownload")
    url = download.json()["url"]
    downloaded = httpx.get(url, timeout=20)
    assert downloaded.status_code == 200
    assert downloaded.content == payload
    deleted = alice.request("DELETE", f"/v1/assets/{asset_id}")
    assert deleted.status_code in (200, 204), deleted.text
    stale_url = httpx.get(url, timeout=20)
    assert stale_url.status_code in (403, 404, 410), "Deletion must invalidate already-issued signed delivery handles"


def test_uploading_asset_cannot_be_used_in_quote(alice):
    project, reservation = reserve(alice, b"Never uploaded")
    response = alice.request("POST", "/v1/quotes", json={
        "project_id": project["id"], "capability_id": "text-standard",
        "input": {"prompt": "Use this evidence", "asset_ids": [reservation["asset"]["id"]]}, "parameters": {},
    })
    assert response.status_code in (409, 422), response.text


def test_concurrent_upload_completion_cannot_regress_a_ready_asset(wallet_factory, api_factory):
    owner = wallet_factory(allowance=100)
    payload = b"Concurrent completion synthetic fixture."
    _, reservation = reserve(owner, payload)
    assert put(reservation, payload).status_code in (200, 201, 204)
    asset_id = reservation["asset"]["id"]
    clients = [api_factory(owner.user_id, owner.workspace_id) for _ in range(8)]
    with ThreadPoolExecutor(max_workers=8) as pool:
        responses = list(pool.map(lambda api: api.request("POST", f"/v1/assets/{asset_id}/complete", json={}), clients))
    assert all(r.status_code == 200 and r.json()["state"] == "ready" for r in responses), [(r.status_code, r.text) for r in responses]
    final = owner.request("GET", f"/v1/assets/{asset_id}").json()
    assert final["state"] == "ready" and final["sha256"] == hashlib.sha256(payload).hexdigest()
