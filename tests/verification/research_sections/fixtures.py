"""Independent original synthetic evidence and fixed layout-contract literals."""
from copy import deepcopy
import hashlib
import json

VERSION = 'verified-evidence-sections-v1'
TITLES = {
    'executive_summary': 'Executive findings',
    'background': 'Background', 'findings': 'Findings', 'methods': 'Methods',
    'applications': 'Applications', 'timeline': 'Timeline',
    'risks': 'Risks and tradeoffs',
    'discrepancies': 'Possible source discrepancies',
    'limitations': 'Limitations and open questions',
}
THEMES = ('background', 'findings', 'methods', 'applications', 'timeline', 'risks')
TEXT = 'Original synthetic evidence · বাংলা e\u0301 🙂 <script>globalThis.__researchSectionsXss=1</script>'
CORPUS = [
    {'id': 'qa-background', 'title': 'Original synthetic background',
     'passage': 'Synthetic solar panels are controlled examples for a research fixture.'},
    {'id': 'qa-methods', 'title': 'Original synthetic method',
     'passage': 'The synthetic experiment measures current using a controlled laboratory method.'},
    {'id': 'qa-applications', 'title': 'Original synthetic application',
     'passage': 'Synthetic applications include classroom demonstrations of solar power.'},
    {'id': 'qa-timeline-a', 'title': 'Original synthetic chronology A',
     'passage': 'Example Observatory was founded in 1901. This is original synthetic evidence A.'},
    {'id': 'qa-timeline-b', 'title': 'Original synthetic chronology B',
     'passage': 'Example Observatory was founded in 1902. This is original synthetic evidence B.',
     'contradicts': 'qa-timeline-a'},
    {'id': 'qa-risks', 'title': 'Original synthetic risk',
     'passage': 'Synthetic evidence has limitations and uncertain risk tradeoffs.'},
    {'id': 'qa-findings', 'title': 'Original synthetic finding <img src=x>',
     'passage': 'The synthetic measured result is 42 units. ' + TEXT},
]
for _row in CORPUS:
    _row.update(url='https://evidence.example.test/sections/' + _row['id'],
                topic='synthetic research evidence sections solar',
                published_at='2026-11-01T00:00:00Z')


def packed(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'),
                      ensure_ascii=False, allow_nan=False)


def digest(value):
    return hashlib.sha256(packed(value).encode()).hexdigest()


def independent_report():
    """All-theme pure fixture, separate from production offline classification."""
    rows = deepcopy(CORPUS)
    claims, sources = [], []
    for index, row in enumerate(rows):
        source = {key: row[key] for key in ('id', 'title', 'url', 'passage', 'published_at')}
        source.update(digest=hashlib.sha256(source['passage'].encode()).hexdigest(),
                      retrieved_at='2026-11-25T00:00:00Z', conflict=False)
        sources.append(source)
        claims.append({'id': 'claim_' + str(index + 1), 'text': row['passage'],
                       'source_ids': [row['id']], 'supported': True, 'conflict': False})
    return {'title': 'Original synthetic evidence sections',
            'summary': '\n\n'.join(row['text'] for row in claims),
            'sources': sources, 'claims': claims, 'coverage': 'partial',
            'completion_reason': 'synthetic_source_scope',
            'unresolved_questions': ['This original synthetic corpus is not independent real-world research.'],
            'qualification': {'profile': 'cpu-dev', 'synthetic_corpus': True,
                              'live_search': False, 'llm_synthesis': False}}


def assert_layout(report):
    """Independent invariant checker; never calls the production section builder."""
    assert report['layout_version'] == VERSION
    sections = report['sections']
    assert isinstance(sections, list) and 1 <= len(sections) <= 10
    ids = [row['id'] for row in sections]
    assert len(ids) == len(set(ids))
    by_kind = {row['kind']: row for row in sections}
    claims = [row['id'] for row in report['claims']]
    assert len(claims) == len(set(claims))
    for row in sections:
        assert set(row) == {'id', 'kind', 'title', 'claim_ids', 'relation_ids', 'notes'}
        assert row['kind'] in TITLES
        assert row['id'] == 'section_' + row['kind']
        assert row['title'] == TITLES[row['kind']]
        assert len(row['claim_ids']) <= 200 and len(row['relation_ids']) <= 128
        assert len(row['claim_ids']) == len(set(row['claim_ids']))
        assert len(row['relation_ids']) == len(set(row['relation_ids']))
        assert set(row['claim_ids']) <= set(claims)
        assert len(row['notes']) <= 64 and all(isinstance(note, str) and len(note) <= 2000 for note in row['notes'])
    if claims:
        assert by_kind['executive_summary']['claim_ids'] == claims[:3]
    else:
        assert 'executive_summary' not in by_kind
    grouped = [ident for row in sections if row['kind'] in THEMES for ident in row['claim_ids']]
    assert len(grouped) == len(claims) and set(grouped) == set(claims)
    assert all(row['claim_ids'] for row in sections if row['kind'] in THEMES)
    assert by_kind['limitations']['notes'] == report['unresolved_questions']
    conflicts = [row['id'] for row in report['claims'] if row.get('conflict')]
    relations = [row['id'] for row in report.get('evidence_relations', []) if row['kind'] == 'possible_conflict']
    if conflicts or relations:
        assert by_kind['discrepancies']['claim_ids'] == conflicts
        assert by_kind['discrepancies']['relation_ids'] == relations
    else:
        assert 'discrepancies' not in by_kind
    return report
