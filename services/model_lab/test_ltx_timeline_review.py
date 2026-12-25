"""Independent annotated CPU controls; no pixels, humans, GPU or qualification."""
from copy import deepcopy
import hashlib

import pytest

from services.workers.media.native import ltx_timeline as timeline
from . import ltx_timeline_review as review


def sha(text):
    return hashlib.sha256(text.encode()).hexdigest()


def case(duration=30, *, arm='A', reviewer='observer-1', seed=42):
    plan = timeline.compile_timeline(
        f'An original geometric hero and a red cube.\n0–10s: Hero approaches the cube.\n10–{duration}s: Hero carries the cube.', duration)
    n = duration*24
    expected = {'schema_version': review.EXPECTATIONS,
        'timeline_sha256': timeline.timeline_digest(plan), 'prompt_sha256': plan['prompt_sha256'],
        'identities': [{'id': 'hero', 'description': 'Original blue geometric hero'},
                       {'id': 'villain', 'description': 'Different original orange geometric actor'}],
        'required_events': [
            {'id': 'approach', 'beat_id': 'beat-001', 'actor_ids': ['hero'],
                'planned_occurrences': [{'start_frame': 24, 'end_frame': 72}]},
            {'id': 'carry', 'beat_id': 'beat-002', 'actor_ids': ['hero'],
                'planned_occurrences': [{'start_frame': 288, 'end_frame': 336}]}],
        'precedence': [{'before': 'approach', 'after': 'carry'}],
        'timing_tolerance_frames': 3, 'allowed_cut_frames': [], 'cut_tolerance_frames': 1,
        'requires_motion': True}
    packet = {'schema_version': review.OBSERVATIONS, 'review_id': arm+'-'+reviewer,
        'reviewer_id': reviewer, 'review_protocol_sha256': sha('synthetic-review-protocol'),
        'original_notes_sha256': sha('synthetic-notes-'+arm+'-'+reviewer),
        'expectations_sha256': review.digest(expected),
        'binding': {'sample_id': 'story-one', 'group_id': 'declared-story-group',
            'source_group_sha256': sha('original-source-group'), 'seed': seed,
            'artifact_sha256': sha('synthetic-encoded-'+arm), 'artifact_size_bytes': 123456,
            'canonical_job_id': 'synthetic-job-'+arm, 'native_receipt_sha256': sha('synthetic-native-'+arm),
            'decoder_receipt_sha256': sha('synthetic-decoder-'+arm),
            'source_sha256': sha('synthetic-source'), 'runtime_sha256': sha('synthetic-runtime'),
            'width': 854, 'height': 480, 'frame_pts_seconds': [i/24 for i in range(n)],
            'frame_sha256': [sha('synthetic-frame-'+str(i)) for i in range(n)]},
        'reviewed_ranges': [{'start_frame': 0, 'end_frame': n}],
        'event_assessments': [{'event_id': event, 'status': 'assessed', 'reason': None}
            for event in ['approach', 'carry']],
        'defect_assessments': [{'kind': kind, 'status': 'assessed', 'reason': None} for kind in sorted(review.DEFECTS)],
        'occurrences': [occurrence('a1', 'approach', 24, 72), occurrence('c1', 'carry', 288, 336)],
        'defects': [], 'window_references': []}
    return plan, expected, packet


def occurrence(ident, event, start, end, *, actors=None, status='observed'):
    return {'id': ident, 'event_id': event, 'actor_ids': actors or ['hero'],
        'start_frame': start, 'end_frame': end, 'status': status,
        'evidence_note_sha256': sha('synthetic-occurrence-'+ident)}


def defect(ident, kind, start, end, *, status='observed'):
    return {'id': ident, 'kind': kind, 'actor_ids': ['hero'], 'start_frame': start,
        'end_frame': end, 'status': status, 'evidence_note_sha256': sha('synthetic-defect-'+ident)}


def analyze(parts):
    return review.analyze_review(*parts)


@pytest.mark.parametrize('duration', range(20, 31))
def test_full_delivered_grid_is_supported_and_annotations_never_self_qualify(duration):
    parts = case(duration); before = deepcopy(parts); result = analyze(parts)
    assert parts == before
    assert result['coverage']['expected_frames'] == duration*24
    assert result['coverage']['final_frame_index'] == duration*24-1
    assert result['coverage']['final_frame_reviewed_declared'] is True
    assert result['coverage']['final_frame_coverage_verified'] is False
    assert result['review_evidence_authenticated'] is False
    assert result['automatic_pixel_measurement_performed'] is False
    assert result['quality_qualified'] is result['release_qualified'] is result['scientific_units_emitted'] is False
    assert result['events'][0]['observed_occurrences'][0]['onset_seconds'] == 1
    assert result['events'][0]['observed_occurrences'][0]['end_seconds'] == 3
    assert all(value == 0 for value in result['metrics'].values())


@pytest.mark.parametrize('damage', ['no_last_pts', 'no_last_hash', 'wrong_pts', 'nan_pts', 'bool_pts',
    'foreign_expectations', 'unknown_event', 'unknown_actor', 'extra_positive_flag', 'bool_tolerance',
    'overlapping_review', 'duplicate_occurrence', 'overlapping_occurrences', 'wrong_beat', 'reversed_plan'])
def test_closed_binding_and_review_schema_reject_incomplete_or_inconsistent_material(damage):
    plan, expected, packet = case()
    if damage == 'no_last_pts': packet['binding']['frame_pts_seconds'].pop()
    elif damage == 'no_last_hash': packet['binding']['frame_sha256'].pop()
    elif damage == 'wrong_pts': packet['binding']['frame_pts_seconds'][250] += .1
    elif damage == 'nan_pts': packet['binding']['frame_pts_seconds'][250] = float('nan')
    elif damage == 'bool_pts': packet['binding']['frame_pts_seconds'][0] = False
    elif damage == 'foreign_expectations': packet['expectations_sha256'] = '0'*64
    elif damage == 'unknown_event': packet['occurrences'][0]['event_id'] = 'invented-event'
    elif damage == 'unknown_actor': packet['occurrences'][0]['actor_ids'] = ['invented-actor']
    elif damage == 'extra_positive_flag': packet['independent'] = True
    elif damage == 'bool_tolerance': expected['timing_tolerance_frames'] = True
    elif damage == 'overlapping_review': packet['reviewed_ranges'].append({'start_frame': 700, 'end_frame': 720})
    elif damage == 'duplicate_occurrence': packet['occurrences'].append(deepcopy(packet['occurrences'][0]))
    elif damage == 'overlapping_occurrences': packet['occurrences'].append(occurrence('a2', 'approach', 60, 96))
    elif damage == 'wrong_beat': expected['required_events'][0]['beat_id'] = 'beat-999'
    else: expected['precedence'] = [{'before': 'carry', 'after': 'approach'}]
    with pytest.raises(review.ReviewError): review.analyze_review(plan, expected, packet)


def test_missing_actual_event_is_distinct_from_partial_review_or_occlusion():
    parts = case(); parts[2]['occurrences'].pop()
    result = analyze(parts)
    assert result['metrics']['missing_count'] == 1
    assert result['events'][1]['missing_count'] == 1
    assert result['metrics']['order_violations'] is None
    parts[2]['event_assessments'][1].update(status='unassessable', reason='Actor is occluded.')
    uncertain = analyze(parts)
    assert uncertain['events'][1]['missing_count'] is None
    assert uncertain['metrics']['missing_count'] is None


def test_final_frame_gap_is_explicit_and_never_a_zero_defect_score():
    parts = case(); parts[2]['reviewed_ranges'][0]['end_frame'] = 719
    result = analyze(parts)
    assert result['coverage']['reviewed_frames_declared'] == 719
    assert result['coverage']['missing_ranges'] == [{'start_frame': 719, 'end_frame': 720}]
    assert result['coverage']['final_frame_reviewed_declared'] is False
    assert result['coverage']['final_frame_coverage_verified'] is False
    assert all(value is None for value in result['metrics'].values())


def test_repeated_order_timing_and_wrong_actor_have_separate_observed_evidence():
    parts = case(); parts[2]['occurrences'].append(occurrence('a2', 'approach', 84, 96))
    repeated = analyze(parts)
    assert repeated['metrics']['repeated_count'] == 1
    assert len(repeated['events'][0]['observed_occurrences']) == 2
    parts = case(); parts[2]['occurrences'][0].update(start_frame=360, end_frame=408)
    reversed_result = analyze(parts)
    assert reversed_result['metrics']['order_violations'] == 1
    assert reversed_result['precedence'][0]['last_before_end_seconds'] == 17
    assert reversed_result['precedence'][0]['first_after_onset_seconds'] == 12
    parts = case(); parts[2]['occurrences'][0]['actor_ids'] = ['villain']
    wrong_actor = analyze(parts)
    assert wrong_actor['metrics']['actor_mismatch_count'] == 1
    assert wrong_actor['metrics']['missing_count'] == 1


@pytest.mark.parametrize('shift,expected_bad', [(3, 0), (4, 1), (-3, 0), (-4, 1)])
def test_explicit_onset_and_completion_tolerance_uses_inclusive_frame_bound(shift, expected_bad):
    parts = case(); parts[2]['occurrences'][0].update(start_frame=24+shift, end_frame=72+shift)
    result = analyze(parts)
    assert result['metrics']['timing_violations'] == expected_bad
    assert result['events'][0]['aligned_occurrences'][0]['onset_error_frames'] == shift
    assert result['events'][0]['aligned_occurrences'][0]['end_error_frames'] == shift


def test_uncertain_occurrence_is_preserved_but_not_converted_to_a_missing_event():
    parts = case(); parts[2]['occurrences'][0]['status'] = 'uncertain'
    result = analyze(parts)
    assert result['events'][0]['observed_occurrences'][0]['status'] == 'uncertain'
    assert result['metrics']['missing_count'] is None


def test_explicit_adjacent_repetitions_and_missing_first_occurrence_align_without_false_timing_error():
    plan, expected, packet = case()
    expected['required_events'][0]['planned_occurrences'] = [
        {'start_frame': 24, 'end_frame': 48}, {'start_frame': 48, 'end_frame': 72}]
    packet['expectations_sha256'] = review.digest(expected)
    packet['occurrences'] = [occurrence('a1', 'approach', 24, 48),
        occurrence('a2', 'approach', 48, 72), occurrence('c1', 'carry', 288, 336)]
    exact = review.analyze_review(plan, expected, packet)
    assert exact['metrics']['missing_count'] == exact['metrics']['repeated_count'] == exact['metrics']['timing_violations'] == 0
    packet['occurrences'].pop(0)
    missing = review.analyze_review(plan, expected, packet)
    assert missing['metrics']['missing_count'] == 1 and missing['metrics']['timing_violations'] == 0
    assert missing['events'][0]['unmatched_planned_occurrence_indices'] == [0]
    assert missing['events'][0]['aligned_occurrences'][0]['planned_occurrence_index'] == 1


def test_extra_early_repeat_does_not_move_the_correctly_timed_required_occurrence():
    parts = case(); parts[2]['occurrences'].insert(0, occurrence('extra', 'approach', 0, 12))
    result = analyze(parts)
    assert result['metrics']['repeated_count'] == 1 and result['metrics']['timing_violations'] == 0
    assert result['events'][0]['unmatched_observed_ids'] == ['extra']


def test_defect_intervals_use_clip_union_and_join_only_declared_native_references():
    parts = case(); packet = parts[2]
    packet['defects'] = [defect('drift1', 'identity_drift', 576, 600),
                         defect('drift2', 'identity_drift', 588, 624)]
    packet['window_references'] = [{'receipt_sha256': sha('synthetic-original-window'),
        'stage': 'stage_1', 'window_index': 6, 'start_frame': 576, 'end_frame': 697}]
    result = analyze(parts)
    assert result['metrics']['identity_drift_seconds'] == 2
    assert result['defects'][0]['onset_seconds'] == 24
    assert result['defects'][0]['computed_window_indices'] == [5, 6]
    assert result['defects'][0]['native_window_receipt_references'] == packet['window_references']
    assert result['defects'][0]['window_reference_authentication'] == 'not verified by this pure module'
    assert result['computed_layout_is_native_execution_evidence'] is False


def test_cut_intent_and_uncertain_defects_are_not_silently_scored_as_zero():
    plan, expected, packet = case(); expected['allowed_cut_frames'] = [120]
    packet['expectations_sha256'] = review.digest(expected)
    packet['defects'] = [defect('allowed', 'cut', 121, 122), defect('unplanned', 'cut', 123, 124)]
    result = review.analyze_review(plan, expected, packet)
    assert result['metrics']['unexpected_cuts'] == 1
    packet['defects'].append(defect('uncertain', 'cut', 400, 401, status='uncertain'))
    assert review.analyze_review(plan, expected, packet)['metrics']['unexpected_cuts'] is None


def test_omitted_or_unassessable_defect_screening_is_not_a_zero_identity_score():
    parts = case()
    next(r for r in parts[2]['defect_assessments'] if r['kind'] == 'identity_drift').update(
        status='unassessable', reason='The actor is not sufficiently visible.')
    assert analyze(parts)['metrics']['identity_drift_seconds'] is None
    parts[2]['defect_assessments'].pop()
    with pytest.raises(review.ReviewError, match='DEFECT_ASSESSMENTS'):
        analyze(parts)


@pytest.mark.parametrize('kind', ['occurrence', 'defect'])
def test_observation_outside_declared_reviewed_frames_is_not_accepted_as_pixel_evidence(kind):
    parts = case(); parts[2]['reviewed_ranges'] = [{'start_frame': 0, 'end_frame': 400}]
    if kind == 'occurrence':
        parts[2]['occurrences'].append(occurrence('a2', 'approach', 500, 520))
    else:
        parts[2]['defects'].append(defect('d1', 'identity_drift', 500, 520))
    with pytest.raises(review.ReviewError, match='ANNOTATION_OUTSIDE_REVIEW'):
        analyze(parts)


def test_native_receipt_reference_cannot_attach_an_arbitrary_window_or_shifted_frame_range():
    parts = case(); parts[2]['window_references'] = [{'receipt_sha256': sha('synthetic-receipt'),
        'stage': 'stage_1', 'window_index': 6, 'start_frame': 577, 'end_frame': 697}]
    with pytest.raises(review.ReviewError, match='WINDOW_RANGE_MAPPING'):
        analyze(parts)


def trusted_fixture_resolver(expected_review):
    """Synthetic AUTHENTICATION SEAM only; no genuine reviewer is represented."""
    def resolve(request):
        assert request['review_sha256'] == review.digest(expected_review)
        return review.AuthenticatedReviewEvidence(review.digest(expected_review), expected_review['reviewer_id'],
            review.digest(expected_review['binding']), expected_review['original_notes_sha256'],
            expected_review['expectations_sha256'],
            sha('synthetic-attestation'), sha('synthetic-verifier-source'))
    return resolve


def test_only_explicit_trusted_record_resolution_verifies_final_frame_coverage():
    plan, expected, packet = case()
    result = review.analyze_review(plan, expected, packet,
        resolve_authenticated_review=trusted_fixture_resolver(packet))
    assert result['review_evidence_authenticated'] is True
    assert result['coverage']['final_frame_coverage_verified'] is True
    assert result['quality_qualified'] is False
    with pytest.raises(review.ReviewError):
        review.analyze_review(plan, expected, packet, resolve_authenticated_review=lambda _: {'independent': True})
    proof = trusted_fixture_resolver(packet)({'review_sha256': review.digest(packet)})
    wrong = review.AuthenticatedReviewEvidence('0'*64, proof.reviewer_id, proof.binding_sha256,
        proof.original_notes_sha256, proof.expectations_sha256, proof.attestation_sha256, proof.verifier_source_sha256)
    with pytest.raises(review.ReviewError):
        review.analyze_review(plan, expected, packet, resolve_authenticated_review=lambda _: wrong)


def test_last_frame_record_can_be_verified_without_claiming_the_rest_of_the_clip_was_reviewed():
    plan, expected, packet = case(); packet['reviewed_ranges'] = [{'start_frame': 719, 'end_frame': 720}]
    packet['occurrences'] = []
    result = review.analyze_review(plan, expected, packet,
        resolve_authenticated_review=trusted_fixture_resolver(packet))
    assert result['coverage']['final_frame_coverage_verified'] is True
    assert result['coverage']['full_frame_grid_reviewed_declared'] is False
    assert all(value is None for value in result['metrics'].values())


def comparison_case(arm, *, seed=42, reviewer='observer-1'):
    plan, expected, packet = case(arm=arm, seed=seed, reviewer=reviewer)
    return {'timeline': plan, 'expectations': expected, 'review': packet, 'arm_id': arm,
        'model_label': 'LTX baseline' if arm == 'A' else 'Tulshe private adapter'}


def test_blind_pair_groups_compare_actual_annotations_without_a_model_winner():
    a, b = comparison_case('A'), comparison_case('B')
    b['review']['occurrences'].pop()
    result = review.compare_groups([a, b]); group = result['groups'][0]
    assert result['paired_case_count'] == result['distinct_declared_source_groups'] == 1
    assert all(arm['model_label'] is None for arm in group['arms'])
    assert group['second_minus_first_annotation_differences']['missing_count'] == 1
    assert result['model_ranking'] is None and result['quality_qualified'] is False
    revealed = review.compare_groups([a, b], reveal_model_labels=True)
    assert [arm['model_label'] for arm in revealed['groups'][0]['arms']] == ['LTX baseline', 'Tulshe private adapter']


def test_partial_arm_and_correlated_seeds_do_not_create_a_quality_gain_or_new_groups():
    a, b = comparison_case('A'), comparison_case('B')
    b['review']['reviewed_ranges'][0]['end_frame'] -= 1
    second_a, second_b = comparison_case('A', seed=43), comparison_case('B', seed=43)
    for item in [second_a, second_b]:
        item['review']['review_id'] += '-seed43'
        item['review']['binding']['group_id'] = 'renamed-same-source'
    result = review.compare_groups([a, b, second_a, second_b])
    assert result['paired_case_count'] == 2 and result['distinct_declared_source_groups'] == 1
    assert result['groups'][0]['second_minus_first_annotation_differences']['missing_count'] is None
    assert result['source_group_independence_not_certified'] is True and result['model_ranking'] is None


@pytest.mark.parametrize('damage', ['one_arm', 'same_job', 'duplicate_review', 'same_arm_different_artifact'])
def test_pairing_rejects_borrowed_jobs_replays_or_mixed_original_artifacts(damage):
    a, b = comparison_case('A'), comparison_case('B'); cases = [a, b]
    if damage == 'one_arm': cases.pop()
    elif damage == 'same_job': b['review']['binding']['canonical_job_id'] = a['review']['binding']['canonical_job_id']
    elif damage == 'duplicate_review': cases.append(deepcopy(a))
    else:
        another = comparison_case('A', reviewer='observer-2')
        another['review']['binding']['artifact_sha256'] = '0'*64
        cases.append(another)
    with pytest.raises(review.ReviewError): review.compare_groups(cases)


def test_blind_arm_ids_do_not_leak_model_names_and_fair_controls_cannot_differ():
    a, b = comparison_case('A'), comparison_case('B')
    b['arm_id'] = 'Tulshe'
    with pytest.raises(review.ReviewError, match='COMPARISON_CASE'):
        review.compare_groups([a, b])
    b['arm_id'] = 'B'; b['review']['binding']['runtime_sha256'] = sha('different-runtime')
    with pytest.raises(review.ReviewError, match='UNMATCHED_AB_CONTROLS'):
        review.compare_groups([a, b])


def test_identical_encoded_outputs_from_two_distinct_jobs_are_reported_without_inventing_a_gain():
    a, b = comparison_case('A'), comparison_case('B')
    b['review']['binding']['artifact_sha256'] = a['review']['binding']['artifact_sha256']
    result = review.compare_groups([a, b])
    assert result['groups'][0]['encoded_outputs_identical'] is True
    assert result['model_ranking'] is None


@pytest.mark.parametrize('duration,windows', [(20, 5), (25, 6), (30, 8)])
def test_schedule_includes_final_frame_and_actual_layout_but_never_claims_human_review(duration, windows):
    plan, _, _ = case(duration); schedule = review.review_schedule(plan)
    assert schedule['contact_frame_indices'][-1] == duration*24-1
    assert schedule['final_frame_index'] == duration*24-1
    assert len(schedule['computed_windows']) == windows
    assert schedule['full_clip_review_required'] is True
    assert schedule['contact_sheet_is_coverage_evidence'] is False
    assert schedule['computed_layout_is_native_execution_evidence'] is False


def control(kind):
    plan, expected, packet = case()
    if kind == 'missing_event': packet['occurrences'].pop()
    elif kind == 'repeated_event': packet['occurrences'].append(occurrence('a2', 'approach', 84, 96))
    elif kind == 'reversed_order': packet['occurrences'][0].update(start_frame=360, end_frame=408)
    elif kind == 'timing_error': packet['occurrences'][0]['start_frame'] += 4
    elif kind == 'actor_mismatch': packet['occurrences'][0]['actor_ids'] = ['villain']
    elif kind == 'unexpected_cut': packet['defects'] = [defect('cut1', 'cut', 120, 121)]
    elif kind == 'identity_drift': packet['defects'] = [defect('drift1', 'identity_drift', 240, 264)]
    elif kind == 'partial_final_frame': packet['reviewed_ranges'][0]['end_frame'] -= 1
    elif kind == 'unassessable_event': packet['event_assessments'][0].update(status='unassessable', reason='No visible action evidence.')
    return {'id': 'synthetic-'+kind, 'fixture_kind': 'synthetic_annotated_control',
        'control': kind, 'timeline': plan, 'expectations': expected, 'review': packet}


def test_all_prescribed_controls_validate_actual_annotation_features_not_only_tags():
    fixtures = [control(kind) for kind in sorted(review.CONTROL_KINDS)]
    result = review.validate_control_fixtures(fixtures)
    assert len(result['controls']) == 10 and result['synthetic_software_controls_only'] is True
    assert result['complete_software_control_set'] is True and result['missing_control_kinds'] == []
    assert result['quality_qualified'] is result['scientific_units_emitted'] is False
    benign = control('ordered'); benign['control'] = 'missing_event'
    with pytest.raises(review.ReviewError, match='CONTROL_FEATURE_NOT_PRESENT'):
        review.validate_control_fixtures([benign])
    benign['control'] = 'identity_drift'
    with pytest.raises(review.ReviewError, match='CONTROL_FEATURE_NOT_PRESENT'):
        review.validate_control_fixtures([benign])
