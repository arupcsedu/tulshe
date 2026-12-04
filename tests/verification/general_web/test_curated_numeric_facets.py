"""Original quantitative retrieval fixtures; no source or quality approval."""
import re

import pytest

from services.research import curated


def _passage(subject, finding):
    # Repeated subject/method vocabulary used to outrank a compact numerical
    # answer, even when the question explicitly requested its precision.
    paragraphs = [
        (f'{subject} measurement method review {index} discusses calibration design, '
         'instrument comparison and measurement procedures. '
         'The review describes how researchers check the method and compare observations. ')
        for index in range(18)
    ]
    return ''.join(paragraphs) + finding


def _literal(passage, rows):
    assert 0 < len(rows) <= 8
    assert len(rows) == len(set(rows))
    for row in rows:
        assert 20 <= len(row) <= 640 and row in passage
        start = passage.index(row)
        end = start + len(row)
        assert start == 0 or passage[start - 1].isspace()
        assert end == len(passage) or passage[end].isspace()
    # Keep the existing pairwise overlap constraint, not just exact dedup.
    spans = [(passage.index(row), passage.index(row) + len(row)) for row in rows]
    for i, (left, right) in enumerate(spans):
        for other_left, other_right in spans[:i]:
            overlap = max(0, min(right, other_right) - max(left, other_left))
            assert overlap / min(right - left, other_right - other_left) <= .7


@pytest.mark.parametrize('subject,value,unit,error,year', [
    ('Aster', '18.6', 'kilohertz', '0.7', '2024'),
    ('Quillon', '52.8', 'mV', '1.1', '2031'),
    ('Nacre', '1.4e-3', 'V', '0.08', '2017'),
])
@pytest.mark.parametrize('precision_first', [False, True])
def test_new_questions_keep_changed_measurements_and_precision(
        subject, value, unit, error, year, precision_first):
    finding = (
        f'With {error}% uncertainty, the {subject} calibrated estimate in {year} was {value} {unit}. '
        if precision_first else
        f'The {subject} calibrated estimate in {year} was {value} {unit} (with {error}% uncertainty). '
    )
    passage = _passage(subject, finding)
    rows = curated.excerpts(
        passage, f'Compare the numerical {subject} measurements, methods and precision.',
        source_title=f'{subject} method review')
    _literal(passage, rows)
    assert finding.strip() in rows[0]
    assert value + ' ' + unit in rows[0] and error + '%' in rows[0] and year in rows[0]


def test_quantity_priority_requires_explicit_quantitative_question():
    finding = 'The Aster calibrated frequency was 18.6 kilohertz (with 0.7% uncertainty). '
    passage = _passage('Aster', finding)
    numeric = curated.excerpts(passage, 'Compare numerical Aster measurements and precision.')
    methods = curated.excerpts(passage, 'Explain Aster calibration design and instrument comparison.')
    _literal(passage, numeric)
    _literal(passage, methods)
    assert '18.6 kilohertz' in numeric[0]
    # An ordinary lexical match can still legitimately retrieve the finding;
    # it receives no quantitative preference for a non-quantitative question.
    assert 0 < curated.numeric_bundle_priority('Compare numerical Aster measurements and precision.', finding) <= 8
    assert curated.numeric_bundle_priority('Explain Aster calibration design and instrument comparison.', finding) == 0


@pytest.mark.parametrize('text', [
    'Aster method review page 73, figure 24, published in 2024.',
    'Aster researchers report a value of 18.6; its uncertainty was not supplied.',
    'Aster researchers report an uncertainty of 0.7 percent.',
    'Aster researchers report 0.7% uncertainty.',
    'Aster researchers describe calibration, with no measured result.',
    'Aster method review lists 18.6 instruments and 0.7 reports.',
])
def test_page_dates_bare_numbers_and_precision_alone_are_not_measurements(text):
    keys, score = curated._numeric_bundle(text, {'aster'}, 0)
    assert keys == frozenset() and score == 0


def test_unrelated_quantity_and_navigation_cannot_displace_subject_measurement():
    unrelated = ('Visitor counter registers 250 kilograms of unrelated material. ' * 12)
    navigation = ('Home Menu Search Aster Privacy Contact calibration 99 kilohertz. ')
    finding = 'The Aster calibrated frequency was 18.6 kilohertz (with 0.7% uncertainty). '
    passage = unrelated + navigation + _passage('Aster', finding)
    rows = curated.excerpts(passage, 'Give numerical Aster measurements and uncertainty.')
    _literal(passage, rows)
    assert finding.strip() in rows[0]
    assert all('Visitor counter' not in row and 'Home Menu Search' not in row for row in rows)
    assert curated._numeric_bundle(unrelated, {'aster'}, 0) == (frozenset(), 0)


def test_missing_precision_stays_missing_and_all_output_stays_literal():
    finding = 'The Pelora method measured a temperature of 286 kelvins in 2022. '
    passage = _passage('Pelora', finding)
    rows = curated.excerpts(passage, 'What numerical Pelora measurement and uncertainty were reported?')
    _literal(passage, rows)
    assert finding.strip() in rows[0]
    assert not any(re.search(r'uncertaint|precision|\+/-|±', row, re.I) for row in rows)


def test_percentage_can_be_a_primary_rate_without_becoming_an_error_measurement():
    text = 'The Cobalt method measured a conversion rate of 12.7 percent in 2021.'
    keys, score = curated._numeric_bundle(text, {'cobalt'}, 100)
    assert keys and all(100 <= left < right <= 100 + len(text) for left, right in keys)
    assert score == 3  # Method/date context; no uncertainty was supplied.


def test_distinct_methods_keep_both_changed_value_precision_bundles():
    passage = (
        _passage('Serein', 'The Serein optical method measured 11.2 km/s with 0.6% uncertainty in 2022. ')
        + _passage('Serein', 'The Serein timing method measured 14.8 km/s with 0.9% uncertainty in 2025. ')
    )
    rows = curated.excerpts(passage, 'Compare Serein numerical measurement rates, methods and uncertainties.')
    _literal(passage, rows)
    assert all(any(value in row and error in row for row in rows)
               for value, error in [('11.2 km/s', '0.6%'), ('14.8 km/s', '0.9%')])
    assert sum(any(value in row for value in ('11.2 km/s', '14.8 km/s')) for row in rows[:2]) == 2


def test_no_number_source_preserves_existing_exact_answer_without_fabrication():
    passage = ('Vesper calibration uses a reference oscillator. '
               'Its method compares independent runs and describes environmental effects. ')
    rows = curated.excerpts(passage, 'What numerical Vesper measurement and precision are available?')
    _literal(passage, rows)
    assert not any(re.search(r'\d', row) for row in rows)
    assert curated.excerpts(passage, 'What numerical unrelatedwidget measurement is available?') == []


def test_shared_query_terms_exclude_instructions_and_keep_subject():
    terms = curated.query_terms('Give a concise explanation with citations about the Quillon measurements.')
    assert 'quillon' in terms
    assert not terms.intersection(curated._retrieval_terms('give concise explanation citation'))
    assert curated.numeric_bundle_priority('Compare Quillon numerical rates.', 'Another system measured 18.6 kHz.') == 0
