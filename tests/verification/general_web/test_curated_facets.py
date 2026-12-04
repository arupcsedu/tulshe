"""Original renamed source fixtures only; no native, network or quality proof."""
import pytest

from services.research import curated


def _noise(subject, count=18):
    return ''.join(
        f'{subject} observation calibration report {index} reviews measurement methods, '
        'uncertainty, repeated positions and instrument comparison. '
        'Researchers discuss the same observing method and explain how the analysis was checked. '
        for index in range(count))


def _literal(passage, rows):
    assert 0 < len(rows) <= curated.MAX_CLAIMS_PER_SOURCE == 8
    assert len(set(rows)) == len(rows)
    spans = []
    for row in rows:
        assert 20 <= len(row) <= curated.MAX_CLAIM_CHARS == 640 and row in passage
        left = passage.index(row); right = left + len(row)
        assert left == 0 or passage[left-1].isspace()
        assert right == len(passage) or passage[right].isspace()
        for a, b in spans:
            assert max(0, min(right, b)-max(left, a))/min(right-left, b-a) <= .7
        spans.append((left, right))


@pytest.mark.parametrize('left,right', [('Copper Lantern', 'Indigo Compass'), ('Velora Prism', 'Nacre Rotor')])
def test_explicit_named_article_focus_uses_collection_unique_title_terms(left, right):
    entries = (
        curated.Entry(left+' calibration', 'https://example.invalid/approved-a', ('calibration',)),
        curated.Entry(right+' calibration', 'https://example.invalid/approved-b', ('calibration',)),
        curated.Entry('Instrument overview', 'https://example.invalid/approved-c', ('calibration',)),
    )
    assert curated.candidates(entries, f'Using the {left} calibration article, explain the reported measurements.') == [
        {'url':entries[0].url, 'title':entries[0].title}]
    both = curated.candidates(entries, f'Compare {left} and {right} calibration.')
    assert {row['url'] for row in both} == {entries[0].url, entries[1].url}
    # One distinctive title word is not enough to narrow a broad collection.
    broad = curated.candidates(entries, left.split()[1]+' calibration')
    assert {row['url'] for row in broad} == {entry.url for entry in entries}
    assert curated.candidates(entries, 'unrelatedwidget https://outside.invalid/unreviewed') == []


def test_strong_normalized_title_focus_is_not_dropped_by_legacy_literal_word_scoring():
    entries=(curated.Entry('Archived Monitoring','https://example.invalid/approved-a',('instrument',)),
             curated.Entry('General Overview','https://example.invalid/approved-b',('overview',)))
    question='Explain archive monitored records.'
    assert not (curated.words(question)-curated.words(curated.QUERY_FRAMING)) & curated.words(entries[0].title)
    assert curated.candidates(entries,question)==[{'url':entries[0].url,'title':entries[0].title}]


@pytest.mark.parametrize('subject,lower,upper,unit,cadence', [
    ('Aster', '41', '97', 'kilometers', 'seventy times a minute every seven weeks for three years'),
    ('Niobe', '700', '900', 'metres', 'every two days for five years'),
    ('Caldera', '0.8', '1.9', 'kiloparsecs', 'forty times a minute every eleven months for six years'),
])
def test_requested_sample_distance_and_cadence_survive_dense_method_prefaces(subject, lower, upper, unit, cadence):
    sample = (f'The {subject} calibration measured the parallax of newly selected markers. '
              f'These markers lie between {lower} {unit} and {upper} {unit} from the instrument. ')
    schedule = (f'The {subject} observers used a scanning method that measured each marker position '
                f'{cadence}. ')
    precision = f'The {subject} method measured a frequency of 24.8 kilohertz with 0.9% uncertainty. '
    passage = _noise(subject)+sample+_noise(subject)+schedule+_noise(subject)+precision
    question = (f'What did the {subject} parallax calibration measure and how were repeated positions obtained? '
                'Give sample distances, observing cadence and the reported numerical uncertainty separately.')
    rows = curated.excerpts(passage, question, source_title=subject+' calibration report')
    _literal(passage, rows)
    assert any(f'{lower} {unit} and {upper} {unit}' in row for row in rows)
    assert any(cadence in row for row in rows)
    assert any('24.8 kilohertz' in row and '0.9%' in row for row in rows)
    assert rows == curated.excerpts(passage, question, source_title=subject+' calibration report')


@pytest.mark.parametrize('subject,conditions', [
    ('Beryl', 'If the measured delays are shorter, the circulation is faster. If they are longer, the circulation is slower.'),
    ('Oriole', 'The longer the travel delay, the slower the observed cycle. The shorter the delay, the faster the cycle.'),
    ('Quillon', 'When the pressure is higher, the response is slower. When pressure is lower, the response is faster.'),
])
def test_requested_directional_conditions_survive_repeated_observational_details(subject, conditions):
    finding = f'{subject} observations retain the following conditional comparison. {conditions} '
    passage = _noise(subject)+finding+_noise(subject)
    question = f'Explain the {subject} observation and which direction of delay or pressure corresponds to a faster or slower response.'
    rows = curated.excerpts(passage, question, source_title=subject+' observations')
    _literal(passage, rows)
    assert any(conditions in row for row in rows)
    # Selecting the condition must never invert or rewrite its wording.
    assert all(row in passage for row in rows)


@pytest.mark.parametrize('speed', ['18.6 km/s', '18.6 km / s', '18.6 kilometers per second', '18.6 metres per millisecond'])
def test_speed_numerator_is_not_a_sample_distance_facet(speed):
    text = f'The Aster method measured a speed of {speed}.'
    assert curated._source_facets(text, {'distance'}, {'aster'}) == frozenset()
    assert curated._source_facets(text, {'cadence'}, {'aster'}) == frozenset()


def test_sample_distance_does_not_prioritize_a_unit_definition_or_scale_analogy():
    terms=curated.query_terms('Aster')
    scale='For every 2.7 million light-years farther away, the Aster field expands at 61 kilometers per second.'
    analogy='The apparent Aster displacement resembles a grain of sand seen 85 miles away.'
    assert curated._source_facets(scale, {'distance','cadence'}, terms, sample_distance=True) == frozenset()
    assert curated._source_facets(analogy, {'distance'}, terms, sample_distance=True) == frozenset()
    assert curated._source_facets('The Aster marker is located 85 miles away.', {'distance'}, terms, sample_distance=True) == {'distance'}


def test_complete_direction_and_repeated_cadence_details_outrank_half_conditions():
    short='Aster observers scan every seven months. The response is faster if delays are shorter.'
    complete=short+' If the delays are longer, the response is slower. They scan fifty times a minute every seven months.'
    assert curated._facet_detail(complete, {'direction','cadence'}) > curated._facet_detail(short, {'direction','cadence'})


def test_distinct_observation_samples_keep_both_distance_groups_with_their_context():
    earlier='Previous Aster observations placed selected markers between 120 kilometers and 240 kilometers away. '
    later='The revised Aster sample used different markers between 860 kilometers and 1300 kilometers away. '
    cadence='Aster observers measured positions seventy times a minute every eight months. '
    primary='The Aster calibration measured a frequency of 39.7 kilohertz with 1.4% uncertainty. '
    passage=_noise('Aster')+earlier+_noise('Aster')+later+_noise('Aster')+cadence+_noise('Aster')+primary
    rows=curated.excerpts(passage,'Give Aster sample distances and the observing cadence, retaining different calibration samples and the reported numerical uncertainty.')
    _literal(passage,rows)
    assert any(earlier.strip()in row for row in rows)
    assert any(later.strip()in row for row in rows)
    assert any(cadence.strip()in row for row in rows)
    assert any(primary.strip()in row for row in rows)


def test_facet_preferences_require_requested_facets_and_source_local_domain_context():
    finding = ('The Oriole markers were measured at 38 kilometers. '
               'Oriole observers scanned every nine months. '
               'If the delay is shorter the response is faster.')
    domain = curated.query_terms('Oriole')
    assert curated._source_facets(finding, set(), domain) == frozenset()
    assert curated._source_facets(finding, {'distance','cadence','direction'}, {'unrelatedwidget'}) == frozenset()
    assert curated._source_facets(finding, {'distance','cadence','direction'}, domain) == {'distance','cadence','direction'}
    assert curated._source_facets('Oriole observers report faster response only.', {'direction'}, domain) == frozenset()


def test_missing_requested_distance_cadence_or_direction_remain_missing():
    passage = ('The Velora method uses an oscillator and repeated independent checks. '
               'Its original calibration notes describe how the measurements were compared. ')
    rows = curated.excerpts(passage, 'Give Velora sample distances, observing cadence and the direction of faster or slower response.')
    _literal(passage, rows)
    assert not any(curated._source_facets(row, {'distance','cadence','direction'}, {'velora'}) for row in rows)
    assert not any(char.isdigit() for row in rows for char in row)


def test_navigation_and_unpunctuated_windows_keep_existing_literal_bounds():
    navigation = 'Home Menu Search Privacy Contact Aster every three days faster shorter. '
    body = ('originalcontext '*45+'Aster scanning measured sample distances of 56 kilometers '
            'and 92 kilometers every seven months with the same position instrument '+'capturedcontext '*65)
    passage = navigation+body
    rows = curated.excerpts(passage, 'Give Aster sample distances and observing cadence.')
    _literal(passage, rows)
    assert all('Home Menu Search' not in row for row in rows)
    assert any('56 kilometers' in row and 'every seven months' in row for row in rows)
