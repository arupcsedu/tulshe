"""D1 actual S3-compatible quarantine, sealing and authorized delivery."""

import hashlib
import os
from pathlib import Path

import httpx
import psycopg
from psycopg.rows import dict_row
import pytest

from .conftest import Api
from .test_assets import reserve, put

ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture
def s3_owner(wallet_factory):
    url = os.environ.get("TULSHE_S3_API_URL")
    if not url:
        pytest.skip("D1 actual S3 API requires explicit TULSHE_S3_API_URL")
    owner = wallet_factory(allowance=100)
    with httpx.Client(base_url=url, timeout=20) as client:
        session = client.post("/v1/auth/dev-session", json={"user_id": owner.user_id})
        assert session.status_code == 200, session.text
        client.headers.update({"Authorization": f"Bearer {session.json()['token']}", "X-Workspace-ID": owner.workspace_id})
        yield Api(client, owner.user_id, owner.workspace_id)


def test_real_s3_upload_seal_cache_eviction_and_revocation(s3_owner, verification_dsn):
    owner = s3_owner
    payload = b"Synthetic independently checked S3 evidence.\n"
    _, reservation = reserve(owner, payload)
    assert "X-Amz-Signature" in reservation["upload_url"]
    response = put(reservation, payload)
    assert response.status_code in (200, 201, 204), response.text
    asset_id = reservation["asset"]["id"]
    complete = owner.request("POST", f"/v1/assets/{asset_id}/complete", json={})
    assert complete.status_code == 200 and complete.json()["state"] == "ready", complete.text
    # An old upload handle can only affect its original quarantine key.
    changed = b"Z" * len(payload)
    response = put(reservation, changed)
    assert response.status_code in (200, 201, 204, 403), response.text
    with psycopg.connect(verification_dsn, row_factory=dict_row) as conn:
        row = conn.execute("SELECT object_key FROM assets WHERE id=%s", (asset_id,)).fetchone()
        assert row["object_key"].startswith("validated/")
    cache_path = Path(os.getenv("TULSHE_DATA_ROOT", ROOT / ".data")) / "objects" / row["object_key"]
    cache_path.unlink(missing_ok=True)
    download = owner.request("GET", f"/v1/assets/{asset_id}/download")
    assert download.status_code == 200, download.text
    url = download.json()["url"]
    delivered = httpx.get(url, timeout=20)
    assert delivered.status_code == 200, delivered.text
    assert delivered.content == payload
    assert hashlib.sha256(delivered.content).hexdigest() == complete.json()["sha256"]
    assert owner.request("DELETE", f"/v1/assets/{asset_id}").status_code in (200, 204)
    assert httpx.get(url).status_code in (403, 404, 410)


def test_seal_uses_validated_bytes_even_if_quarantine_source_changes(s3_owner, verification_dsn, tmp_path):
    from services.api.object_store import S3Store
    original = b"Only these bytes were independently validated."
    _, reservation = reserve(s3_owner, original)
    assert put(reservation, original).status_code in (200, 201, 204)
    asset_id = reservation["asset"]["id"]
    with psycopg.connect(verification_dsn, row_factory=dict_row) as conn:
        row = conn.execute("SELECT * FROM assets WHERE id=%s", (asset_id,)).fetchone()
    store = S3Store()
    validated = tmp_path / "validated.txt"
    store.materialize(row, validated)
    assert hashlib.sha256(validated.read_bytes()).hexdigest() == row["checksum"]
    # Deterministic race injection after validation, before sealing.
    assert put(reservation, b"Z" * len(original)).status_code in (200, 201, 204)
    sealed = store.seal(row["object_key"], row["checksum"], validated, row["mime_type"])
    response = store.client.get_object(Bucket=store.bucket, Key=sealed)
    try:
        assert response["Body"].read() == original
    finally:
        response["Body"].close()
        store.delete(sealed)
