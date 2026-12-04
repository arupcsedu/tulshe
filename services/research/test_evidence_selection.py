"""Original renamed-source fixtures; no live collection or model answers."""
from copy import deepcopy

import pytest

from . import curated
from .evidence_selection import select_claims
from .source_focus import focus_ids


def source(ident, title, texts):
    return {'id': ident, 'title': title, 'passage': ' '.join(texts)}


def claim(ident, text, sid):
    return {'id': ident, 'text': text, 'source_ids': [sid], 'supported': True, 'conflict': False}


def report(groups):
    sources, claims = [], []
    for sid, title, texts in groups:
        sources.append(source(sid, title, texts))
        claims.extend(claim(sid + '_' + str(i), text, sid) for i, text in enumerate(texts))
    return {'sources': sources, 'claims': claims, 'evidence_relations': []}


def focus(question, titles):
    return focus_ids(curated.query_terms(question),
                     [{'id': ident, 'terms': frozenset(curated.query_terms(title))} for ident, title in titles])


@pytest.mark.parametrize('prefix, subject, objects', [
    ('Copper', 'reservoir', ('Violet Calibration Ledger', 'Amber Pressure Survey')),
    ('Ivory', 'turbine', ('Crimson Sensor Notebook', 'Indigo Rotor Register')),
])
def test_renamed_single_and_two_source_focus_uses_only_unique_title_terms(prefix, subject, objects):
    titles = [('a', prefix + ' ' + subject + ' ' + objects[0]),
              ('b', prefix + ' ' + subject + ' ' + objects[1]),
              ('c', prefix + ' ' + subject + ' Overview')]
    assert focus('Use ' + objects[0] + ' for the ' + subject + ' method.', titles) == {'a'}
    assert focus('Compare ' + objects[0] + ' with ' + objects[1] + '.', titles) == {'a', 'b'}
    assert focus('Describe the ' + prefix + ' ' + subject + '.', titles) == set()


def test_one_unique_term_and_shared_title_words_cannot_silently_narrow_scope():
    titles = [('first', 'Shared Basin Calibration Register'), ('second', 'Shared Basin Release Ledger')]
    assert focus('Shared basin calibration uncertainty', titles) == set()
    assert focus('Shared basin calibration register uncertainty', titles) == {'first'}
    assert focus('Shared basin release ledger and calibration register', titles) == {'first', 'second'}


def test_focus_accepts_opaque_literal_url_ids_and_empty_title_terms():
    ident = 'https://approved.example.test/' + 'long-approved-path-' * 12
    assert focus_ids(frozenset({'copper', 'ledger'}), [
        {'id': ident, 'terms': frozenset({'copper', 'ledger'})},
        {'id': 'empty', 'terms': frozenset()}]) == {ident}


@pytest.mark.parametrize('rows', [
    [{'id': 'a', 'terms': {'word'}}],
    [{'id': 'a', 'terms': frozenset({'word'})}, {'id': 'a', 'terms': frozenset({'other'})}],
    [{'id': 'a', 'terms': frozenset({'word'}), 'extra': True}],
])
def test_focus_rejects_ambiguous_or_non_normalized_input(rows):
    with pytest.raises(ValueError):
        focus_ids(frozenset({'word'}), rows)


def test_explicit_source_focus_keeps_exact_existing_claim_objects():
    value = report([
        ('one', 'Violet Calibration Ledger', ['Sensor drift is measured monthly.', 'The reference lamp requires cooling.']),
        ('two', 'Amber Pressure Survey', ['Sensor drift is measured hourly.']),
        ('three', 'General Instrument Overview', ['Sensor drift can affect pressure readings.'])])
    before = deepcopy(value)
    selected = select_claims('Use Violet Calibration Ledger to describe sensor drift and reference cooling.', value)
    assert {c['source_ids'][0] for c in selected} == {'one'}
    assert all(any(c is old for old in value['claims']) for c in selected)
    assert value == before


def test_two_named_sources_remain_comparable_without_general_overview():
    value = report([
        ('a', 'Violet Calibration Ledger', ['The sensor uses repeated lamp calibration.']),
        ('b', 'Amber Pressure Survey', ['The sensor uses a sealed pressure reference.']),
        ('c', 'General Instrument Overview', ['The sensor uses several calibration methods.'])])
    selected = select_claims('Compare Violet Calibration Ledger and Amber Pressure Survey methods.', value)
    assert {c['source_ids'][0] for c in selected} == {'a', 'b'}


@pytest.mark.parametrize('group_count, expected_quota', [(3, 2), (4, 2), (6, 1)])
def test_generic_questions_preserve_original_source_diversity_quota(group_count, expected_quota):
    value = report([(str(i), 'Shared Basin Study ' + str(i),
                     ['The basin flow method uses repeated sampling at station ' + str(i) + '.',
                      'The basin flow uncertainty is documented at station ' + str(i) + '.',
                      'The basin flow instrument needs cooling at station ' + str(i) + '.'])
                    for i in range(group_count)])
    selected = select_claims('Describe basin flow methods and uncertainty.', value)
    prefix = selected[:min(group_count * expected_quota, 8)]
    for i in range(group_count):
        assert sum(c['source_ids'][0] == str(i) for c in prefix) >= expected_quota
    assert len(selected) == 8


def test_late_distinct_question_facet_displaces_repeated_early_context():
    repeated = ['The violet calibration lamp measures sensor drift with repeated measurements.'] * 9
    late = 'Cooling stability is checked before each independent calibration session.'
    value = report([('a', 'Violet Calibration Ledger', repeated + [late])])
    selected = select_claims('Use Violet Calibration Ledger: explain sensor drift and cooling stability.', value, maximum=2)
    assert len(selected) == 2
    assert any(c['text'] == late for c in selected)


def test_overlapping_windows_are_softly_discounted_without_losing_needed_adjacent_context():
    a = 'The sensor uses a repeated calibration lamp to measure drift. '
    b = 'The reference lamp is observed before the sample. '
    c = 'Cooling stability is measured independently before each session.'
    passage = a + b + c
    first = (a + b).strip()
    overlap = (b + c).strip()
    distinct = 'Operator training follows a separate documented safety procedure.'
    value = {'sources': [{'id': 's', 'title': 'Violet Calibration Ledger', 'passage': passage + ' ' + distinct}],
             'claims': [claim('first', first, 's'), claim('overlap', overlap, 's'), claim('distinct', distinct, 's')]}
    selected = select_claims('In Violet Calibration Ledger describe sensor drift, cooling stability and operator training.', value)
    assert {c['id'] for c in selected} == {'first', 'overlap', 'distinct'}
    assert selected[1]['id'] == 'distinct'


@pytest.mark.parametrize('rate, error', [(19, 3.7), (113, 0.6)])
def test_numeric_values_are_captured_data_not_selection_constants(rate, error):
    method = f'The basin sensor estimates a flow rate of {rate} liters per second with {error} percent uncertainty.'
    context = 'The basin sensor requires an independent calibration session before sampling.'
    value = report([('s', 'Violet Calibration Ledger', [method, context])])
    selected = select_claims('Use Violet Calibration Ledger to give the measured flow rate, uncertainty and calibration method.', value, maximum=2)
    assert {c['text'] for c in selected} == {method, context}
    assert all(c['supported'] is True and c['conflict'] is False for c in selected)


def test_unasked_comparison_relation_does_not_override_question_facets():
    value = report([('s', 'Violet Calibration Ledger', [
        'The calibration method uses repeated lamp samples and cooling control.',
        'The instrument uncertainty remains documented in its operating manual.',
        'The basin pressure has a different reported estimate in another study.'])])
    value['evidence_relations'] = [{'kind': 'possible_conflict', 'evidence': [
        {'source_id': 's', 'quote': value['claims'][2]['text']}]}]
    with_relation = select_claims('Use Violet Calibration Ledger: explain calibration method and cooling control.', value, maximum=1)
    without = select_claims('Use Violet Calibration Ledger: explain calibration method and cooling control.',
                            {**value, 'evidence_relations': []}, maximum=1)
    assert with_relation == without and with_relation[0]['id'] == 's_0'


def test_even_comparison_questions_do_not_gain_an_unbounded_blanket_relation_bonus():
    relevant = 'Repeated sensor sampling and temperature control explain uncertainty in flow estimates.'
    unrelated = 'The old archive has a different capacity estimate.'
    value = report([('s', 'Violet Calibration Ledger', [unrelated, relevant])])
    value['evidence_relations'] = [{'kind': 'possible_conflict', 'evidence': [{'source_id': 's', 'quote': unrelated}]}]
    selected = select_claims('Compare uncertainty in flow estimates using sensor sampling and temperature control.', value, maximum=1)
    assert selected[0]['text'] == relevant


def test_source_relevant_comparison_bonus_is_bounded_and_never_adds_evidence():
    texts = ['The basin flow estimate is different from the earlier basin estimate.',
             'The basin flow estimate requires calibrated sampling and temperature control.']
    value = report([('s', 'Basin Flow Measurements', texts)])
    value['evidence_relations'] = [{'kind': 'possible_conflict', 'evidence': [{'source_id': 's', 'quote': texts[0]}]}]
    selected = select_claims('Compare basin flow estimate methods and calibrated sampling with temperature control.', value, maximum=1)
    assert selected[0]['text'] == texts[1]
    assert value['evidence_relations'][0]['evidence'][0]['quote'] == texts[0]


def test_selection_is_deterministic_for_ties_and_does_not_mutate_claim_flags():
    value = report([('s', 'Unlabelled Measurements', ['Repeated observation.', 'Repeated observation.', 'Another observation.'])])
    value['claims'][1]['supported'] = False
    before = deepcopy(value)
    first = select_claims('What observations were recorded?', value, maximum=2)
    assert [c['id'] for c in first] == [c['id'] for c in select_claims('What observations were recorded?', value, maximum=2)]
    assert value == before


@pytest.mark.parametrize('maximum', [True, -1, 9, 1.5])
def test_envelope_rejects_invalid_or_larger_native_budgets(maximum):
    with pytest.raises(ValueError):
        select_claims('Describe observations.', report([]), maximum)


def test_zero_budget_and_empty_valid_evidence_do_not_create_claims():
    assert select_claims('Describe observations.', report([])) == []
    assert select_claims('Describe observations.', report([('s', 'Sample Ledger', ['One observation.'])]), maximum=0) == []


@pytest.mark.parametrize('fault', ['duplicate_claim', 'duplicate_source', 'unknown_source'])
def test_malformed_evidence_is_not_silently_rebound(fault):
    value = report([('s', 'Sample Ledger', ['One observation.'])])
    if fault == 'duplicate_claim':
        value['claims'].append(deepcopy(value['claims'][0]))
    elif fault == 'duplicate_source':
        value['sources'].append(deepcopy(value['sources'][0]))
    else:
        value['claims'][0]['source_ids'] = ['unknown']
    with pytest.raises(ValueError):
        select_claims('Describe observations.', value)
