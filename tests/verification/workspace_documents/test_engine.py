"""Independent bounded private-byte research checks, no services or models."""
from copy import deepcopy
from datetime import datetime, timezone
import hashlib

import pytest

from .fixtures import DOCS, assert_sources, original
from tests.verification.research_sections.fixtures import assert_layout

NOW = datetime(2026, 11, 25, tzinfo=timezone.utc)


def document(key='a', *, ident=None, raw=None):
    value = original(key)
    raw = value['bytes'] if raw is None else raw
    return {'id': ident or 'asset_original_' + key, 'checksum': hashlib.sha256(raw).hexdigest(),
            'size_bytes': len(raw), 'mime_type': 'text/plain',
            'expires_at': '2026-11-26T00:00:00Z', 'filename': value['filename'], 'content': raw}


def run(values=None, *, mode='research_brief', question='Original laboratory study method measured samples', **kwargs):
    from services.research.documents import run_document_research
    return run_document_research(question, mode, values or [document('a'), document('b')],
                                 now=lambda: NOW, **kwargs)


@pytest.mark.parametrize('mode,maximum', [('research_brief', 12), ('deep_research', 24)])
def test_real_original_bytes_define_all_excerpt_hashes_ranges_and_sections(mode, maximum):
    values = [document('a'), document('b')]
    report = run(values, mode=mode)
    retained = assert_sources(report, {row['id']: row['content'] for row in values})
    assert retained and len(retained) <= maximum
    assert_layout(report)
    assert all(all(value['filename'] not in claim['text'] for value in values) for claim in report['claims'])
    budget = report['budget']
    assert set(budget) == {'kind', 'documents_used', 'documents_limit', 'input_bytes_used',
        'input_bytes_limit', 'captured_passages_used', 'captured_passages_limit',
        'captured_chars_used', 'captured_chars_limit'}
    assert budget == {'kind': 'workspace_text', 'documents_used': 2, 'documents_limit': 8,
        'input_bytes_used': sum(row['size_bytes'] for row in values), 'input_bytes_limit': 1048576,
        'captured_passages_used': len(report['sources']), 'captured_passages_limit': maximum,
        'captured_chars_used': sum(len(row['passage']) for row in report['sources']),
        'captured_chars_limit': maximum * 1600}
    assert report['qualification']['llm_synthesis'] is False and report['qualification']['live_search'] is False
    assert not report.get('model_stages') and not report.get('retrieval_usage')


def test_maximum_original_file_bytes_remain_distinct_from_capture_character_cap():
    raw = (b'Original laboratory evidence. ' * 10000)[:262144]
    report = run([document(raw=raw)])
    assert_sources(report, {'asset_original_a': raw})
    assert report['budget']['input_bytes_used'] == 262144
    assert report['budget']['captured_passages_used'] <= 12
    assert report['budget']['captured_chars_used'] <= 12 * 1600


@pytest.mark.parametrize('fault', ['invalid-utf8', 'nul', 'oversize', 'bad-checksum',
                                  'bad-size', 'boolean-size', 'mime', 'duplicate-id',
                                  'too-many', 'aggregate', 'expired', 'unknown-field'])
def test_invalid_document_input_fails_before_any_excerpt(fault):
    from services.research.documents import run_document_research
    rows = [document()]
    if fault == 'invalid-utf8': rows = [document(raw=b'\xff')]
    elif fault == 'nul': rows = [document(raw=b'Original\x00laboratory')]
    elif fault == 'oversize': rows = [document(raw=b'x' * 262145)]
    elif fault == 'bad-checksum': rows[0]['checksum'] = '0' * 64
    elif fault == 'bad-size': rows[0]['size_bytes'] += 1
    elif fault == 'boolean-size': rows[0]['size_bytes'] = True
    elif fault == 'mime': rows[0]['mime_type'] = 'text/html'
    elif fault == 'duplicate-id': rows *= 2
    elif fault == 'too-many': rows = [document(ident='asset_many_' + str(i)) for i in range(9)]
    elif fault == 'aggregate': rows = [document(ident='asset_large_' + str(i), raw=b'x' * 262144) for i in range(5)]
    elif fault == 'expired': rows[0]['expires_at'] = '2026-11-24T23:59:59Z'
    else: rows[0]['endpoint'] = 'https://blocked.invalid'
    with pytest.raises(ValueError):
        run_document_research('Original laboratory', 'research_brief', rows, now=lambda: NOW)


@pytest.mark.parametrize('question', ['x' * 7873, '\ud800', 'Original\x00laboratory', '   '])
def test_question_is_a_bounded_strict_utf8_local_input(question):
    with pytest.raises(ValueError):
        run(question=question)


def test_no_overlap_and_early_cancel_never_invent_findings_or_new_model_work():
    report = run(question='quasarunrelatedtokennevermentioned')
    assert report['claims'] == [] and report['sources'] == [] and report['coverage'] == 'none'
    assert_layout(report)
    cancelled = run(cancelled=lambda: True)
    assert not cancelled['claims'] and not cancelled['sources']
    assert cancelled['completion_reason'] == 'cancelled'
    assert_layout(cancelled)


@pytest.mark.parametrize('field', ['url', 'digest', 'full_asset_sha256', 'start_byte',
                                  'end_byte', 'passage', 'source_kind', 'id'])
def test_local_source_metadata_cannot_substitute_urls_ranges_or_content_identity(field):
    from services.research.documents import verify_source
    report = run()
    source = deepcopy(report['sources'][0])
    if field == 'url': source[field] = 'https://blocked.invalid/source'
    elif field in {'digest', 'full_asset_sha256'}: source[field] = '0' * 64
    elif field in {'start_byte', 'end_byte'}: source[field] += 1
    elif field == 'passage': source[field] += ' Uncaptured addition.'
    elif field == 'source_kind': source[field] = 'external_web'
    else: source[field] = 'fabricated_source'
    with pytest.raises(ValueError):
        verify_source(source)
