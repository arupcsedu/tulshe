"""Independent section/evidence/export invariants; no model, database or network."""
from copy import deepcopy
import json

import pytest

from .fixtures import THEMES, TITLES, VERSION, assert_layout, independent_report


def organized():
    from services.research.relations import annotate
    from services.research.report import attach_sections
    report = independent_report()
    report['evidence_relations'] = annotate(report['sources'], report['claims'])
    assert any(row['kind'] == 'possible_conflict' for row in report['evidence_relations'])
    categories = dict(zip([row['id'] for row in report['claims']],
                          ['background', 'methods', 'applications', 'timeline', 'timeline', 'risks', 'findings']))
    return attach_sections(report, categories=categories)


def test_all_six_trusted_themes_organize_existing_claims_without_rewriting_facts():
    from services.research.report import attach_sections, verify_sections
    report = independent_report()
    before = deepcopy(report)
    categories = dict(zip([row['id'] for row in report['claims']],
                          ['background', 'methods', 'applications', 'timeline', 'timeline', 'risks', 'findings']))
    returned = attach_sections(report, categories=categories)
    assert returned is report
    assert {key: value for key, value in report.items() if key not in {'layout_version', 'sections'}} == before
    assert_layout(report)
    assert {row['kind'] for row in report['sections']} >= set(THEMES)
    assert report['sections'][-1]['kind'] == 'limitations'
    verify_sections(report)


def test_possible_discrepancies_keep_only_recomputed_claim_and_relation_links():
    from services.research.engine import verify_report
    from services.research.report import verify_sections
    report = organized()
    assert_layout(report)
    verify_sections(report)
    verify_report(report)
    discrepancy = next(row for row in report['sections'] if row['kind'] == 'discrepancies')
    assert discrepancy['claim_ids'] and discrepancy['relation_ids']
    assert all(ident in {row['id'] for row in report['claims'] if row['conflict']}
               for ident in discrepancy['claim_ids'])


@pytest.mark.parametrize('fault', [
    'missing-version', 'missing-sections', 'unknown-version', 'unknown-kind',
    'wrong-id', 'wrong-title', 'unknown-claim', 'duplicate-claim', 'missing-theme-claim',
    'wrong-executive-order', 'extra-section-field', 'duplicate-section',
    'forged-relation', 'missing-conflict', 'changed-limitations', 'extra-note',
    'unsafe-note-type', 'omitted-limitations', 'wrong-section-order', 'unsupported-claim',
])
def test_tampered_layout_never_grants_organization_authority(fault):
    from services.research.report import verify_sections
    report = organized()
    executive = report['sections'][0]
    theme = next(row for row in report['sections'] if row['kind'] in THEMES)
    discrepancies = next(row for row in report['sections'] if row['kind'] == 'discrepancies')
    limits = report['sections'][-1]
    if fault == 'missing-version': del report['layout_version']
    elif fault == 'missing-sections': del report['sections']
    elif fault == 'unknown-version': report['layout_version'] = 'unapproved-v2'
    elif fault == 'unknown-kind': theme['kind'] = 'generated_facts'
    elif fault == 'wrong-id': theme['id'] = 'section_unsupported'
    elif fault == 'wrong-title': theme['title'] = '<script>Injected heading</script>'
    elif fault == 'unknown-claim': theme['claim_ids'].append('invented_claim')
    elif fault == 'duplicate-claim': theme['claim_ids'].append(theme['claim_ids'][0])
    elif fault == 'missing-theme-claim': theme['claim_ids'].clear()
    elif fault == 'wrong-executive-order': executive['claim_ids'].reverse()
    elif fault == 'extra-section-field': theme['source_url'] = 'https://blocked.invalid'
    elif fault == 'duplicate-section': report['sections'].insert(1, deepcopy(theme))
    elif fault == 'forged-relation': discrepancies['relation_ids'].append('invented_relation')
    elif fault == 'missing-conflict': discrepancies['claim_ids'].clear()
    elif fault == 'changed-limitations': limits['notes'] = ['A new unsupported conclusion.']
    elif fault == 'extra-note': theme['notes'] = ['Unapproved factual prose.']
    elif fault == 'unsafe-note-type': limits['notes'] = [True]
    elif fault == 'omitted-limitations': report['sections'].pop()
    elif fault == 'wrong-section-order': report['sections'][1:3] = reversed(report['sections'][1:3])
    else: report['claims'][0]['supported'] = False
    with pytest.raises(ValueError):
        verify_sections(report)


@pytest.mark.parametrize('fault', ['source-digest', 'source-removed', 'uncaptured-claim', 'source-relation'])
def test_evidence_verifier_rejects_corruption_even_when_layout_ids_look_valid(fault):
    from services.research.engine import verify_report
    report = organized()
    if fault == 'source-digest': report['sources'][0]['digest'] = '0' * 64
    elif fault == 'source-removed': report['sources'].pop(0)
    elif fault == 'uncaptured-claim': report['claims'][0]['text'] = 'This claim never appeared in any captured source.'
    else: report['evidence_relations'][0]['evidence'][0]['quote'] = 'Fabricated source relation'
    with pytest.raises(ValueError):
        verify_report(report)


def test_empty_report_and_jointly_absent_legacy_layout_are_explicitly_supported():
    from services.research.report import attach_sections, verify_sections
    legacy = independent_report()
    verify_sections(legacy)
    report = {**legacy, 'claims': [], 'sources': [], 'summary': '',
              'unresolved_questions': [], 'coverage': 'none'}
    attach_sections(report)
    assert_layout(report)
    assert report['sections'] == [{'id': 'section_limitations', 'kind': 'limitations',
        'title': TITLES['limitations'], 'claim_ids': [], 'relation_ids': [], 'notes': []}]


@pytest.mark.parametrize('fmt', ['md', 'pdf', 'html'])
def test_document_rejects_bad_layout_before_creating_output(tmp_path, fmt):
    from services.workers.media import documents
    report = organized()
    report['sections'][0]['title'] = 'An unapproved generated heading'
    target = tmp_path / ('bad.' + fmt)
    with pytest.raises(ValueError):
        if fmt == 'html': documents.html_document(report)
        else: documents.export(report, fmt, target)
    assert not target.exists()


def test_legacy_markdown_retains_original_unicode_and_exact_provenance_fence():
    from services.workers.media import documents
    report = independent_report()
    text = documents.markdown(report)
    assert 'বাংলা' in text and 'Executive findings' not in text
    appendix = text.split('```json\n', 1)[1].rsplit('\n```', 1)[0]
    assert json.loads(appendix) == report
    assert '<script>globalThis' not in text
