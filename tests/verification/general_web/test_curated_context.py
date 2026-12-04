"""Source-local context regressions; fixtures grant no real source approval."""
from services.research import curated


def assert_literal_windows(passage, rows):
    assert 0 < len(rows) <= 8
    assert len(rows) == len(set(rows))
    assert all(20 <= len(row) <= 640 and row in passage for row in rows)


def test_formal_definitions_keep_abbreviations_and_neighbor_context():
    passage = (
        'Home Menu Search Privacy Contact. '
        'Weather is defined as the state of the atmosphere at a particular place and time. '
        'Its variables include temperature, moisture, wind and pressure. '
        'Climate is defined as the expected frequency of atmospheric and ocean conditions. '
        'Climate forecasts are probabilistic (e.g. the chance of wetter than average conditions) '
        'and describe periods of weeks or seasons. '
        'They never predict a specific weather event on a particular date.'
    )
    rows = curated.excerpts(passage, 'Distinguish weather and climate definitions and forecasts.',
                            source_title='Weather and Climate')
    assert_literal_windows(passage, rows)
    assert any('Weather is defined as' in row and 'temperature, moisture' in row for row in rows)
    assert any('Climate is defined as' in row for row in rows)
    assert any('e.g. the chance of wetter than average conditions)' in row for row in rows)
    assert any('never predict a specific weather event' in row for row in rows)
    assert 'Home Menu Search Privacy Contact' not in rows[0]


def test_causal_context_keeps_antecedent_and_result_together():
    passage = (
        'The Lumen system formed 4.6 billion years ago. '
        'A cloud of gas and dust collapsed under gravity and became a spinning disk. '
        'Most material accumulated in the center. '
        'That is where the central star formed, retaining more than 99% of available matter. '
        'Farther from the center, remaining material assembled into planets.'
    )
    rows = curated.excerpts(passage, 'How did the Lumen system form and where did most matter go?',
                            source_title='Lumen System Facts')
    assert_literal_windows(passage, rows)
    assert any('4.6 billion years' in row and 'gas and dust collapsed' in row for row in rows)
    assert any('Most material accumulated in the center.' in row and '99%' in row for row in rows)


def test_specific_structure_and_boundary_beats_repeated_topic_preface():
    passage = (
        'System facts explore the system. System facts introduce the system. '
        'System facts describe many interesting objects. '
        'Only rock could survive the heat near the central star. '
        'For this reason the inner planets have solid rocky surfaces. '
        'Farther out, colder conditions allowed ice and gas to assemble into giant planets. '
        'The wind bubble ends before the remote shell of icy objects. '
        'A probe crossed the wind boundary in 2012, but it needs thousands of years to exit the shell. '
        'Home Menu Search Privacy Contact. System facts.'
    )
    rows = curated.excerpts(passage, 'Why do inner and outer system planets differ, '
                            'and does the wind boundary equal the remote shell?',
                            source_title='System Facts')
    assert_literal_windows(passage, rows)
    assert any('Only rock could survive' in row and 'solid rocky surfaces' in row for row in rows)
    assert any('colder conditions allowed ice and gas' in row for row in rows)
    assert any('wind boundary in 2012' in row and 'thousands of years' in row for row in rows)
    assert 'System facts introduce' not in rows[0]


def test_abbreviation_decimal_and_initials_preserve_original_sentence():
    passage = ('Dr. A. Chen reported 67.4 units per year, i.e. the calibrated rate. '
               'Another method reported 73.2 units per year. '
               'The two rates are method-dependent estimates, not exact constants.')
    rows = curated.excerpts(passage, 'Compare the calibrated rates and methods.')
    assert_literal_windows(passage, rows)
    assert any('Dr. A. Chen reported 67.4 units per year, i.e.' in row for row in rows)
    assert any('73.2 units per year' in row for row in rows)


def test_unpunctuated_passage_does_not_hide_late_specific_match():
    passage = ('General material ' * 70 + 'specialized polarimeter calibration records '
               + 'specific observations ' * 70)
    rows = curated.excerpts(passage, 'specialized polarimeter calibration')
    assert_literal_windows(passage, rows)
    assert any('specialized polarimeter calibration records' in row for row in rows)


def test_many_details_are_bounded_and_complete_without_one_claim_per_sentence():
    passage = ' '.join('Evidence detail '+str(i)+' is a distinct original bounded finding.'
                       for i in range(12))
    rows = curated.excerpts(passage, 'List the distinct evidence details.')
    assert_literal_windows(passage, rows)
    assert all(any('Evidence detail '+str(i)+' is' in row for row in rows) for i in range(12))
    assert rows == curated.excerpts(passage, 'List the distinct evidence details.')


def test_absent_question_terms_leave_no_claim_and_discovery_unchanged():
    passage = 'Calibrated instruments measure the radiation field at this location.'
    assert curated.excerpts(passage, 'unmatchedxyzzy') == []
    entries = (curated.Entry('Radiation observations', 'https://example.invalid/approved', ('radiation',)),)
    assert curated.candidates(entries, 'unmatchedxyzzy https://elsewhere.invalid/') == []
    assert curated.candidates(entries, 'Radiation')[0]['url'] == 'https://example.invalid/approved'


def test_long_navigation_preamble_cannot_hide_markers_across_short_windows():
    navigation=('Home Forecast '+('weather navigation item '*12)+'Search '+('climate navigation item '*12)+
                'Contact '+('weather navigation item '*12)+'Privacy '+('climate navigation item '*12)+
                'Glossary '+('weather navigation item '*12)+'Careers. ')
    body=('Weather is defined as conditions at a place and time. '
          'Climate is defined as the frequency of conditions over seasons. '
          'Weather forecasts describe particular events. Climate forecasts express probabilities over longer periods.')
    passage=navigation+body
    rows=curated.excerpts(passage,'Give a concise explanation of the difference between weather and climate with citations.',source_title='Climate versus Weather')
    assert_literal_windows(passage,rows)
    assert all('navigation item' not in row for row in rows)
    assert any('Weather is defined as' in row for row in rows)
    assert any('Climate is defined as' in row for row in rows)


def test_long_windows_end_on_source_word_boundaries_without_invented_text():
    passage=('unrelatedmaterial '*60+'specializedcalibration '+ 'specificobservations '*70)
    rows=curated.excerpts(passage,'specializedcalibration')
    assert_literal_windows(passage,rows)
    for row in rows:
        start=passage.index(row);end=start+len(row)
        assert start==0 or passage[start-1].isspace()
        assert end==len(passage) or passage[end].isspace()


def test_context_retains_both_method_values_uncertainties_and_all_twelve_facts():
    passage=('Method Alpha measures a local rate of67.4units with2.3percent uncertainty. '
             'It calibrates nearby markers using parallax before extending the distance ladder. '
             'Method Beta uses gravitational-lens time delays and finds73.2units with2.4percent uncertainty. '
             'The estimates use different methods and assumptions; their difference alone is not a logical contradiction. '+
             ' '.join('Evidence detail '+str(i)+' is a distinct original bounded finding.'for i in range(12)))
    rows=curated.excerpts(passage,'Compare the local and gravitational-lens methods, rates, uncertainties and distinct evidence details.')
    assert_literal_windows(passage,rows)
    assert all(any(token in row for row in rows)for token in ['67.4','2.3percent','73.2','2.4percent'])
    assert all(any('Evidence detail '+str(i)+' is' in row for row in rows)for i in range(12))
