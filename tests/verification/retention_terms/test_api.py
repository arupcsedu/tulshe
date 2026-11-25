"""Actual API retention metadata checks; controlled encrypted ready inputs only.

The reused browser campaign independently proves genuine public decoder uploads.
These fresh-schema cases never admit a job or invoke a model/decoder.
"""
from datetime import datetime, timedelta

import pytest

from tests.verification.workspace_documents.test_api import counts, quote, store


def instant(value):
    return datetime.fromisoformat(value.replace('Z', '+00:00'))


def policy(h, value):
    with h.db.transaction() as conn:
        conn.execute("UPDATE workspaces SET retention_days=%s WHERE id='sections_alpha'", (value,))


def local_capabilities(h):
    response = h.client.get('/v1/capabilities')
    assert response.status_code == 200, response.text
    return [cap for cap in response.json()['capabilities']
            if cap['id'] in {'research-documents-brief', 'research-documents-deep'}]


@pytest.mark.parametrize('workspace_days,expected', [(None, 30), (1, 1), (7, 7), (180, 30)])
def test_authenticated_catalog_displays_effective_workspace_retention_without_holds(studio, workspace_days, expected):
    h = studio
    policy(h, workspace_days)
    caps = local_capabilities(h)
    assert {cap['id'] for cap in caps} == {'research-documents-brief', 'research-documents-deep'}
    assert all(cap['retention_days'] == expected for cap in caps)
    assert all(cap['route'] == 'workspace-documents-readonly' and cap['available'] for cap in caps)
    assert counts(h) == {'jobs': 0, 'holds': 0, 'settlements': 0, 'model_stages': 0, 'inference_attempts': 0}


@pytest.mark.parametrize('workspace_days,source_seconds,expected_days', [(1, 10 * 86400, 1),
    (None, 600, 30), (180, 40 * 86400, 30)])
def test_real_quote_deadline_is_exact_shortest_source_or_effective_retention(studio, workspace_days, source_seconds, expected_days):
    h = studio
    ident = store(h)
    policy(h, workspace_days)
    with h.db.transaction() as conn:
        conn.execute("UPDATE assets SET expires_at=clock_timestamp()+(%s * interval '1 second') WHERE id=%s", (source_seconds, ident))
    response = quote(h, [ident])
    assert response.status_code == 201, response.text
    value = response.json()
    assert value['retention_days'] == expected_days
    original_expiry = instant(value['document_sources'][0]['expires_at'])
    assert instant(value['document_source_expires_at']) == min(
        instant(value['created_at']) + timedelta(days=expected_days), original_expiry)
    assert counts(h)['jobs'] == counts(h)['holds'] == 0


def test_short_retention_never_makes_an_expired_input_usable_or_accepts_public_authority(studio):
    h = studio
    ident = store(h)
    policy(h, 1)
    assert quote(h, [ident], retention_days=30).status_code == 422
    with h.db.transaction() as conn:
        conn.execute("UPDATE assets SET expires_at=clock_timestamp()-interval '1 second' WHERE id=%s", (ident,))
    response = quote(h, [ident])
    assert response.status_code == 422, response.text
    assert counts(h) == {'jobs': 0, 'holds': 0, 'settlements': 0, 'model_stages': 0, 'inference_attempts': 0}
