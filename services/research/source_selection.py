"""Model-selected source windows; generated prose never becomes a finding.

The model chooses IDs, not factual text. The server constructs and rechecks every
paragraph from the exact evidence supplied to that one metered model stage.
Literal provenance does not establish relevance, truth or independent support.
"""
from copy import deepcopy
import hashlib
import re

from .engine import ResearchError

POLICY = 'exact-source-selection-v2'
VERSION = 'citation-bound-source-selection-v2'
CITATION_CHECK = 'exact_model_evidence_quote_equality'
SYNTHESIS = 'model-selected-source-quotations'
DISCLOSURE = ('Model-selected source quotations — wording is copied exactly from the captured evidence below. '
              'Relevance, context and independent corroboration have not been independently assessed.')
SCHEMA = {
    'version': VERSION,
    'section_kinds': ['overview', 'comparison', 'limitations'],
    'fields': ['sections', 'open_questions'],
    'section_fields': ['kind', 'claim_ids'],
    'max_sections': 3,
    'max_selected_claims_total': 4,
    'max_open_questions': 0,
    'generated_factual_text': False,
    'semantic_verification': 'not_independently_assessed',
}


def _need(condition):
    if not condition:
        raise ResearchError('MODEL_REASONING_INVALID', 'The selected source quotations could not be verified.')


def safe_quote(value):
    return (isinstance(value, str) and bool(value.strip()) and len(value) <= 640
            and not any(ord(char) < 32 or ord(char) == 127 or 0xD800 <= ord(char) <= 0xDFFF for char in value)
            and not re.search(r'https?://|www\.', value, re.I))


def bindings(evidence):
    """The stage's bounded exact windows, in stable ID order, including no text from the model."""
    _need(isinstance(evidence, list) and len(evidence) <= 8)
    result = []
    seen = set()
    for row in evidence:
        _need(isinstance(row, dict) and isinstance(row.get('claim_id'), str)
              and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.:-]{0,159}', row['claim_id']) is not None
              and row['claim_id'] not in seen and safe_quote(row.get('quote')))
        seen.add(row['claim_id'])
        result.append({'claim_id': row['claim_id'], 'text': row['quote'],
                       'sha256': hashlib.sha256(row['quote'].encode('utf-8')).hexdigest()})
    return sorted(result, key=lambda row: row['claim_id'])


def _bound_map(rows):
    _need(isinstance(rows, list) and 1 <= len(rows) <= 8)
    evidence = [{'claim_id': row.get('claim_id'), 'quote': row.get('text')}
                for row in rows if isinstance(row, dict)]
    _need(len(evidence) == len(rows) and bindings(evidence) == rows
          and all(set(row) == {'claim_id', 'text', 'sha256'} for row in rows))
    return {row['claim_id']: row['text'] for row in rows}


def from_model(value, rows):
    """Accept only ID selection. Reject even source-like generated text or extra keys."""
    source = _bound_map(rows)
    _need(isinstance(value, dict) and set(value) == {'sections', 'open_questions'}
          and value['open_questions'] == [] and isinstance(value['sections'], list)
          and 1 <= len(value['sections']) <= 3)
    kinds = set()
    selected = set()
    texts = set()
    result = {'sections': [], 'open_questions': []}
    for section in value['sections']:
        _need(isinstance(section, dict) and set(section) == {'kind', 'claim_ids'}
              and isinstance(section['kind'], str) and section['kind'] in SCHEMA['section_kinds']
              and section['kind'] not in kinds and isinstance(section['claim_ids'], list)
              and 1 <= len(section['claim_ids']) <= 4)
        kinds.add(section['kind'])
        paragraphs = []
        for ident in section['claim_ids']:
            _need(isinstance(ident, str) and ident in source and ident not in selected
                  and len(selected) < 4 and source[ident] not in texts)
            selected.add(ident)
            texts.add(source[ident])
            paragraphs.append({'text': source[ident], 'claim_ids': [ident]})
        result['sections'].append({'kind': section['kind'], 'paragraphs': paragraphs})
    return result


def checked_value(value, rows):
    """Recheck reconstructed checkpoints and reports; never trust stored prose alone."""
    _need(isinstance(value, dict) and set(value) == {'sections', 'open_questions'}
          and isinstance(value['sections'], list) and 1 <= len(value['sections']) <= 3
          and value['open_questions'] == [])
    selection = {'sections': [], 'open_questions': []}
    for section in value['sections']:
        _need(isinstance(section, dict) and set(section) == {'kind', 'paragraphs'}
              and isinstance(section['paragraphs'], list) and 1 <= len(section['paragraphs']) <= 4)
        ids = []
        for paragraph in section['paragraphs']:
            _need(isinstance(paragraph, dict) and set(paragraph) == {'text', 'claim_ids'}
                  and isinstance(paragraph['claim_ids'], list) and len(paragraph['claim_ids']) == 1)
            ids.extend(paragraph['claim_ids'])
        selection['sections'].append({'kind': section['kind'], 'claim_ids': ids})
    expected = from_model(selection, rows)
    _need(value == expected)
    return deepcopy(expected)
