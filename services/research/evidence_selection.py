"""Choose existing research claims within a fixed native evidence envelope.

Lexical source focus and marginal query coverage rank captured windows only.
They do not create evidence, change support flags, or establish answer quality.
"""
from collections import Counter
import math
import re

from . import curated
from .source_focus import focus_ids


_COMPARISON = re.compile(r'\b(?:compar\w*|contrast\w*|disagree\w*|agreement|conflicts?|tension|'
                         r'contradict\w*|different|difference|versus|vs|discrepanc\w*|consistent)\b', re.I)
_COMPARISON_WORDS = frozenset(curated.query_terms(
    'compare comparison contrast disagreement agreement conflict tension contradiction different difference versus consistent discrepancy'))


def _inputs(question, report, maximum):
    if not isinstance(question, str) or not question.strip() or len(question) > 32000:
        raise ValueError('A bounded research question is required')
    if type(maximum) is not int or not 0 <= maximum <= 8:
        raise ValueError('The native evidence envelope is at most8 claims')
    if not isinstance(report, dict) or not isinstance(report.get('claims'), list) or not isinstance(report.get('sources'), list):
        raise ValueError('Captured claims and sources are required')
    if len(report['claims']) > 200 or len(report['sources']) > 128:
        raise ValueError('Captured evidence exceeds its report bound')
    sources = {}
    for source in report['sources']:
        if (not isinstance(source, dict) or not isinstance(source.get('id'), str) or not source['id']
                or source['id'] in sources or not isinstance(source.get('title', ''), str)):
            raise ValueError('Captured sources need unique IDs and scalar titles')
        sources[source['id']] = source
    seen = set()
    for claim in report['claims']:
        if (not isinstance(claim, dict) or not isinstance(claim.get('id'), str) or not claim['id']
                or claim['id'] in seen or not isinstance(claim.get('text'), str) or not claim['text']
                or not isinstance(claim.get('source_ids'), list) or not claim['source_ids']
                or not all(isinstance(s, str) and s in sources for s in claim['source_ids'])
                or len(claim['source_ids']) != len(set(claim['source_ids']))):
            raise ValueError('Captured claims need unique IDs and existing source references')
        seen.add(claim['id'])
    return sources


def _intervals(claim, sources):
    result = {}
    for ident in claim['source_ids']:
        passage = sources[ident].get('passage')
        if isinstance(passage, str):
            start = passage.find(claim['text'])
            if start >= 0:
                result[ident] = (start, start + len(claim['text']))
    return result


def _overlap(candidate, selected):
    """A soft penalty; adjacent context is allowed and never rewritten."""
    result = 0.0
    for other in selected:
        if candidate['claim']['text'] == other['claim']['text']:
            result = max(result, 1.0)
        for ident, (left, right) in candidate['intervals'].items():
            if ident in other['intervals']:
                old_left, old_right = other['intervals'][ident]
                intersection = max(0, min(right, old_right) - max(left, old_left))
                result = max(result, intersection / min(right - left, old_right - old_left))
    return result


def _comparison_bonus(question, terms, claim, sources, report):
    if not _COMPARISON.search(question):
        return 0.0
    subject = terms - _COMPARISON_WORDS
    relations = report.get('evidence_relations', [])
    if not isinstance(relations, list):
        return 0.0
    for relation in relations[:128]:
        if not isinstance(relation, dict) or relation.get('kind') not in {'possible_conflict', 'source_agreement'}:
            continue
        evidence = relation.get('evidence', [])
        if not isinstance(evidence, list):
            continue
        for fact in evidence[:4]:
            if not isinstance(fact, dict) or fact.get('source_id') not in claim['source_ids']:
                continue
            quote = fact.get('quote')
            source = sources[fact['source_id']]
            if (isinstance(quote, str) and quote and quote in claim['text']
                    and len(subject & curated.query_terms(quote)) >= 2
                    and bool(subject & curated.query_terms(source.get('title', '')))):
                return 0.75
    return 0.0


def select_claims(question, report, maximum=8):
    """Return original claim objects, deterministically, without mutating a report.

    Strong named-title cues constrain sources. Otherwise the first rounds retain
    the existing two-per-source quota for up tofour groups, one for larger sets.
    Within those constraints each pick values uncovered question facets and
    discounts repeated windows. A numeric/context hint or relevant comparison
    has a bounded bonus and cannot dominate missing facets by fiat.
    """
    sources = _inputs(question, report, maximum)
    if not maximum or not report['claims']:
        return []
    terms = curated.query_terms(question)
    title_rows = [{'id': ident, 'terms': frozenset(curated.query_terms(source.get('title', '')))}
                  for ident, source in sources.items()]
    focused = focus_ids(terms, title_rows)
    candidates = []
    for index, claim in enumerate(report['claims']):
        if focused and not focused.intersection(claim['source_ids']):
            continue
        candidates.append({'claim': claim, 'index': index, 'terms': terms & curated.query_terms(claim['text']),
                           'intervals': _intervals(claim, sources),
                           'numeric': min(1.5, curated.numeric_bundle_priority(question, claim['text']) / 4),
                           'comparison': _comparison_bonus(question, terms, claim, sources, report)})
    if not candidates:
        return []
    title_terms = set().union(*(row['terms'] for row in title_rows if not focused or row['id'] in focused))
    frequencies = Counter(term for candidate in candidates for term in candidate['terms'])
    weights = {term: (1 + math.log((len(candidates) + 1) / (count + 1))) * (0.35 if term in title_terms else 1)
               for term, count in frequencies.items()}
    selected = []
    covered = set()
    remaining = {row['index']: row for row in candidates}

    def pick(pool):
        def score(row):
            novelty = sum(weights[t] for t in row['terms'] - covered)
            coverage = sum(weights[t] for t in row['terms'])
            value = (3 * novelty + 0.5 * coverage + row['numeric'] + row['comparison']
                     - 4 * _overlap(row, selected))
            return value, -row['index']
        chosen = max(pool, key=score)
        selected.append(chosen)
        covered.update(chosen['terms'])
        del remaining[chosen['index']]

    if not focused:
        groups = {}
        for candidate in candidates:
            groups.setdefault(candidate['claim']['source_ids'][0], []).append(candidate['index'])
        quota = 2 if len(groups) <= 4 else 1
        for _ in range(quota):
            for indices in groups.values():
                available = [remaining[i] for i in indices if i in remaining]
                if available and len(selected) < maximum:
                    pick(available)
    while remaining and len(selected) < maximum:
        pick(list(remaining.values()))
    return [row['claim'] for row in selected]
