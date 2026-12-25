"""Full-grid annotated story diagnostics; no decoder, model or qualification.

Usage::

    report = analyze_review(timeline, expectations, human_review)
    comparison = compare_groups(cases)  # opaque A/B arms, no model winner
    schedule = review_schedule(timeline)

The native ``ltx-timeline-v1`` is preserved. Identities, required event IDs,
occurrence windows and precedence are separate explicit expectations, frozen
before output review by the caller's approved workflow. This module neither
approves that freeze nor extracts/invents expectations from prose. Every interval is half-open
in the DELIVERED 24 fps frame grid. Review records describe observations, not
proof that pixels or a person were inspected. A trusted application may supply
an authenticated-original-record resolver; a JSON positive flag cannot do so.

For a practical review, the operator should first bind the original encoded
SHA and an unchanged full FFprobe/FFmpeg decode (480..720 frames and all PTS),
then make a one-second contact sheet plus the final frame and boundary panels
from ``review_schedule``. Reviewers watch the WHOLE clip and inspect boundary
panels; contact sheets are navigation aids, never full-review evidence. Native
window references must come from original receipts mapped to delivered frames.
Computed layout is explicitly different from an authenticated native trace.

No HTTP, database, media access, filesystem writes, inference, ranking or
certificate issuance occurs here. Synthetic control fixtures test software,
not generated-domain qualification or genuine independent human judgment.
"""
from collections import defaultdict
from copy import deepcopy
from dataclasses import dataclass
import hashlib
import json
import math
import re

from services.workers.media.native import ltx_timeline as native

SCHEMA = 'ltx-long-video-timeline-review-v1'
EXPECTATIONS = SCHEMA+'-expectations'
OBSERVATIONS = SCHEMA+'-observations'
SHA = re.compile(r'^[a-f0-9]{64}$')
ID = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_.:-]{0,119}$')
DEFECTS = {'cut', 'identity_drift', 'geometry_morph', 'motion_discontinuity',
           'object_state_change', 'texture_flicker', 'freeze'}
CONTROL_KINDS = {'ordered', 'missing_event', 'repeated_event', 'reversed_order',
                 'timing_error', 'actor_mismatch', 'unexpected_cut',
                 'identity_drift', 'partial_final_frame', 'unassessable_event'}


class ReviewError(ValueError):
    pass


def require(value, code):
    if not value:
        raise ReviewError('LTX_TIMELINE_REVIEW_'+code)


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':'),
        ensure_ascii=True, allow_nan=False).encode()).hexdigest()


def _id(value):
    return type(value) is str and bool(ID.fullmatch(value))


def _sha(value):
    return type(value) is str and bool(SHA.fullmatch(value))


def _exact(value, fields, code):
    require(type(value) is dict and set(value) == set(fields), code)


def _text(value, maximum=2000):
    if type(value) is not str or not 1 <= len(value) <= maximum or '\0' in value:
        return False
    try:
        value.encode('utf-8')
        return True
    except UnicodeError:
        return False


def _range(value, n):
    _exact(value, {'start_frame', 'end_frame'}, 'RANGE')
    require(type(value['start_frame']) is int and type(value['end_frame']) is int
        and 0 <= value['start_frame'] < value['end_frame'] <= n, 'RANGE')
    return value['start_frame'], value['end_frame']


def _timeline(plan):
    try:
        result = native.validate_plan(plan)
    except (ValueError, KeyError, TypeError):
        raise ReviewError('LTX_TIMELINE_REVIEW_TIMELINE') from None
    require(20 <= result['duration_seconds'] <= 30, 'LONG_DURATION')
    return result, result['duration_seconds']*24


def validate_expectations(plan, value):
    """Validate explicit approved intent; never parse semantic facts from text."""
    plan, n = _timeline(plan)
    _exact(value, {'schema_version', 'timeline_sha256', 'prompt_sha256',
        'identities', 'required_events', 'precedence', 'timing_tolerance_frames',
        'allowed_cut_frames', 'cut_tolerance_frames', 'requires_motion'}, 'EXPECTATIONS')
    require(value['schema_version'] == EXPECTATIONS
        and value['timeline_sha256'] == native.timeline_digest(plan)
        and value['prompt_sha256'] == plan['prompt_sha256'], 'PLAN_BINDING')
    for field in ['timing_tolerance_frames', 'cut_tolerance_frames']:
        require(type(value[field]) is int and 0 <= value[field] <= 240, 'TOLERANCE')
    require(type(value['requires_motion']) is bool, 'MOTION_INTENT')
    people = value['identities']
    require(type(people) is list and len(people) <= 32, 'IDENTITIES')
    for person in people:
        _exact(person, {'id', 'description'}, 'IDENTITY')
        require(_id(person['id']) and _text(person['description']), 'IDENTITY')
    identities = {r['id'] for r in people}
    require(len(identities) == len(people), 'DUPLICATE_IDENTITY')
    events = value['required_events']
    require(type(events) is list and len(events) <= 64 and bool(people or events), 'EVENTS')
    beats = {b['id']: b for b in plan['beats']}
    for event in events:
        _exact(event, {'id', 'beat_id', 'actor_ids', 'planned_occurrences'}, 'EVENT')
        require(_id(event['id']) and _id(event['beat_id']) and event['beat_id'] in beats, 'EVENT_BEAT')
        actors = event['actor_ids']
        require(type(actors) is list and len(actors) <= 16
            and all(_id(a) and a in identities for a in actors) and len(set(actors)) == len(actors), 'EVENT_ACTORS')
        spans = event['planned_occurrences']
        require(type(spans) is list and 1 <= len(spans) <= 16, 'PLANNED_OCCURRENCES')
        previous = -1
        beat = beats[event['beat_id']]
        for span in spans:
            start, stop = _range(span, n)
            require(beat['start_frame'] <= start < stop <= beat['end_frame']
                and previous <= start, 'EVENT_WINDOW')
            previous = stop
    by_id = {r['id']: r for r in events}
    require(len(by_id) == len(events), 'DUPLICATE_EVENT')
    edges = value['precedence']
    require(type(edges) is list and len(edges) <= 256, 'PRECEDENCE')
    seen = set()
    for edge in edges:
        _exact(edge, {'before', 'after'}, 'PRECEDENCE_EDGE')
        pair = edge['before'], edge['after']
        require(all(_id(i) for i in pair) and pair[0] in by_id and pair[1] in by_id and pair[0] != pair[1]
            and pair not in seen, 'PRECEDENCE_EDGE')
        seen.add(pair)
        require(max(r['end_frame'] for r in by_id[pair[0]]['planned_occurrences'])
            <= min(r['start_frame'] for r in by_id[pair[1]]['planned_occurrences']), 'CONTRADICTORY_ORDER')
    cuts = value['allowed_cut_frames']
    require(type(cuts) is list and all(type(i) is int and 0 < i < n for i in cuts)
        and cuts == sorted(set(cuts)), 'ALLOWED_CUTS')
    return deepcopy(value)


def _coverage(ranges, n):
    require(type(ranges) is list and len(ranges) <= n, 'COVERAGE')
    covered = [False]*n
    previous = -1
    for span in ranges:
        start, stop = _range(span, n)
        require(previous <= start, 'OVERLAPPING_REVIEW_RANGES')
        covered[start:stop] = [True]*(stop-start)
        previous = stop
    gaps = []
    start = None
    for i, seen in enumerate(covered+[True]):
        if not seen and start is None:
            start = i
        elif seen and start is not None:
            gaps.append({'start_frame': start, 'end_frame': i})
            start = None
    return {'expected_frames': n, 'reviewed_frames_declared': sum(covered),
        'missing_ranges': gaps, 'full_frame_grid_reviewed_declared': all(covered),
        'final_frame_reviewed_declared': covered[-1], 'final_frame_index': n-1}


def validate_review(plan, expectations, value):
    plan, n = _timeline(plan)
    expected = validate_expectations(plan, expectations)
    _exact(value, {'schema_version', 'review_id', 'reviewer_id', 'review_protocol_sha256',
        'original_notes_sha256', 'expectations_sha256', 'binding', 'reviewed_ranges',
        'event_assessments', 'defect_assessments', 'occurrences', 'defects', 'window_references'}, 'REVIEW')
    require(value['schema_version'] == OBSERVATIONS and _id(value['review_id'])
        and _id(value['reviewer_id']) and _sha(value['review_protocol_sha256'])
        and _sha(value['original_notes_sha256']) and value['expectations_sha256'] == digest(expected), 'REVIEW_BINDING')
    binding = value['binding']
    _exact(binding, {'sample_id', 'group_id', 'source_group_sha256', 'seed', 'artifact_sha256',
        'canonical_job_id', 'native_receipt_sha256',
        'artifact_size_bytes', 'decoder_receipt_sha256', 'source_sha256', 'runtime_sha256',
        'width', 'height', 'frame_pts_seconds', 'frame_sha256'}, 'ARTIFACT_BINDING')
    require(_id(binding['sample_id']) and _id(binding['group_id']) and _id(binding['canonical_job_id'])
        and type(binding['seed']) is int and 0 <= binding['seed'] <= 2147483647
        and all(_sha(binding[k]) for k in ['source_group_sha256', 'artifact_sha256',
            'native_receipt_sha256', 'decoder_receipt_sha256', 'source_sha256', 'runtime_sha256'])
        and type(binding['artifact_size_bytes']) is int and 0 < binding['artifact_size_bytes'] <= 64*1024**2
        and all(type(binding[k]) is int and 1 <= binding[k] <= 8192 for k in ['width', 'height']), 'ARTIFACT_BINDING')
    pts, hashes = binding['frame_pts_seconds'], binding['frame_sha256']
    require(type(pts) is list and type(hashes) is list and len(pts) == len(hashes) == n
        and all(type(t) in {int, float} and math.isfinite(t) and abs(t-i/24) <= 1e-5 for i, t in enumerate(pts))
        and all(_sha(h) for h in hashes), 'FULL_CFR_FRAME_GRID')
    _coverage(value['reviewed_ranges'], n)
    reviewed_frames = {i for span in value['reviewed_ranges'] for i in range(span['start_frame'], span['end_frame'])}
    events = {e['id']: e for e in expected['required_events']}
    assessments = value['event_assessments']
    require(type(assessments) is list and len(assessments) == len(events), 'EVENT_ASSESSMENTS')
    for row in assessments:
        _exact(row, {'event_id', 'status', 'reason'}, 'EVENT_ASSESSMENT')
        require(_id(row['event_id']) and row['event_id'] in events and type(row['status']) is str and row['status'] in {'assessed', 'unassessable'}
            and (row['reason'] is None if row['status'] == 'assessed' else _text(row['reason'])), 'EVENT_ASSESSMENT')
    require(len({r['event_id'] for r in assessments}) == len(events), 'DUPLICATE_ASSESSMENT')
    identities = {p['id'] for p in expected['identities']}
    occurrences = value['occurrences']
    require(type(occurrences) is list and len(occurrences) <= 256, 'OCCURRENCES')
    by_event = defaultdict(list)
    for row in occurrences:
        _exact(row, {'id', 'event_id', 'actor_ids', 'start_frame', 'end_frame', 'status', 'evidence_note_sha256'}, 'OCCURRENCE')
        require(_id(row['id']) and _id(row['event_id']) and row['event_id'] in events
            and type(row['status']) is str and row['status'] in {'observed', 'uncertain'} and _sha(row['evidence_note_sha256']), 'OCCURRENCE')
        require(type(row['actor_ids']) is list and len(row['actor_ids']) <= 16
            and all(_id(a) and a in identities for a in row['actor_ids'])
            and len(set(row['actor_ids'])) == len(row['actor_ids']), 'OBSERVED_ACTORS')
        start, stop = _range({k: row[k] for k in ['start_frame', 'end_frame']}, n)
        require(all(i in reviewed_frames for i in range(start, stop)), 'ANNOTATION_OUTSIDE_REVIEW')
        by_event[row['event_id']].append(row)
    require(len({r['id'] for r in occurrences}) == len(occurrences), 'DUPLICATE_OCCURRENCE')
    for rows in by_event.values():
        rows = sorted(rows, key=lambda r: r['start_frame'])
        require(all(a['end_frame'] <= b['start_frame'] for a, b in zip(rows, rows[1:])), 'OVERLAPPING_OCCURRENCES')
    defect_assessments = value['defect_assessments']
    require(type(defect_assessments) is list and len(defect_assessments) == len(DEFECTS), 'DEFECT_ASSESSMENTS')
    for row in defect_assessments:
        _exact(row, {'kind', 'status', 'reason'}, 'DEFECT_ASSESSMENT')
        require(type(row['kind']) is str and row['kind'] in DEFECTS
            and type(row['status']) is str and row['status'] in {'assessed', 'unassessable'}
            and (row['reason'] is None if row['status'] == 'assessed' else _text(row['reason'])), 'DEFECT_ASSESSMENT')
    require(len({r['kind'] for r in defect_assessments}) == len(DEFECTS), 'DUPLICATE_DEFECT_ASSESSMENT')
    defects = value['defects']
    require(type(defects) is list and len(defects) <= 256, 'DEFECTS')
    for row in defects:
        _exact(row, {'id', 'kind', 'actor_ids', 'start_frame', 'end_frame', 'status', 'evidence_note_sha256'}, 'DEFECT')
        require(_id(row['id']) and type(row['kind']) is str and row['kind'] in DEFECTS
            and type(row['status']) is str and row['status'] in {'observed', 'uncertain'}
            and _sha(row['evidence_note_sha256']) and type(row['actor_ids']) is list and len(row['actor_ids']) <= 16
            and all(_id(a) and a in identities for a in row['actor_ids'])
            and len(set(row['actor_ids'])) == len(row['actor_ids']), 'DEFECT')
        start, stop = _range({k: row[k] for k in ['start_frame', 'end_frame']}, n)
        require(all(i in reviewed_frames for i in range(start, stop)), 'ANNOTATION_OUTSIDE_REVIEW')
        require(row['kind'] != 'cut' or start > 0 and stop == start+1, 'CUT_BOUNDARY')
    require(len({r['id'] for r in defects}) == len(defects), 'DUPLICATE_DEFECT')
    refs = value['window_references']
    require(type(refs) is list and len(refs) <= 64, 'WINDOW_REFERENCES')
    windows = native.native_windows(plan['duration_seconds'])
    for row in refs:
        _exact(row, {'receipt_sha256', 'stage', 'window_index', 'start_frame', 'end_frame'}, 'WINDOW_REFERENCE')
        require(_sha(row['receipt_sha256']) and type(row['stage']) is str and row['stage'] in {'stage_1', 'stage_2'}
            and type(row['window_index']) is int and 0 <= row['window_index'] <= 63, 'WINDOW_REFERENCE')
        _range({k: row[k] for k in ['start_frame', 'end_frame']}, n)
        require(row['window_index'] < len(windows)
            and all(row[k] == windows[row['window_index']][k] for k in ['start_frame', 'end_frame']), 'WINDOW_RANGE_MAPPING')
    require(len({(r['stage'], r['window_index']) for r in refs}) == len(refs), 'DUPLICATE_WINDOW_REFERENCE')
    return deepcopy(value)


@dataclass(frozen=True)
class AuthenticatedReviewEvidence:
    """Return type for a TRUSTED server resolver of genuine original records.

    The resolver must authenticate the current human identity, original notes,
    artifact/decode correspondence and original signed coverage/observations.
    Hash-shaped JSON alone cannot establish these facts. This type is not a
    certificate, and the default/no-resolver path never marks evidence verified.
    """
    review_sha256: str
    reviewer_id: str
    binding_sha256: str
    original_notes_sha256: str
    expectations_sha256: str
    attestation_sha256: str
    verifier_source_sha256: str


def _authenticated(review, resolver):
    if resolver is None:
        return None
    require(callable(resolver), 'TRUSTED_REVIEW_RESOLVER')
    proof = resolver({'review_sha256': digest(review), 'reviewer_id': review['reviewer_id'],
        'binding_sha256': digest(review['binding']), 'original_notes_sha256': review['original_notes_sha256'],
        'expectations_sha256': review['expectations_sha256']})
    require(type(proof) is AuthenticatedReviewEvidence
        and proof.review_sha256 == digest(review) and proof.reviewer_id == review['reviewer_id']
        and proof.binding_sha256 == digest(review['binding'])
        and proof.original_notes_sha256 == review['original_notes_sha256']
        and proof.expectations_sha256 == review['expectations_sha256']
        and _sha(proof.attestation_sha256) and _sha(proof.verifier_source_sha256), 'AUTHENTICATED_RECORD_MISMATCH')
    return proof


def _span(row):
    return {'start_frame': row['start_frame'], 'end_frame': row['end_frame'],
        'onset_seconds': row['start_frame']/24, 'end_seconds': row['end_frame']/24}


def _overlaps(row, ranges):
    return [r['index'] for r in ranges if max(row['start_frame'], r['start_frame']) < min(row['end_frame'], r['end_frame'])]


def _receipt_overlaps(row, references):
    return [deepcopy(r) for r in references if max(r['start_frame'], row['start_frame']) < min(r['end_frame'], row['end_frame'])]


def _align_occurrences(planned, observed):
    """Same-event, same-actor monotone matches; no retiming or event reordering.

    Maximize matched occurrence count, then minimize absolute onset+end frame
    error. Missing/repeated occurrences remain explicit separate diagnostics.
    This avoids assigning a correctly timed second occurrence to a missing
    first occurrence merely because their list positions shifted.
    """
    table = {(0, 0): (0, 0, ())}
    for i in range(len(planned)+1):
        for j in range(len(observed)+1):
            if i == j == 0:
                continue
            choices = []
            if i:
                choices.append(table[i-1, j])
            if j:
                choices.append(table[i, j-1])
            if i and j:
                count, error, pairs = table[i-1, j-1]
                cost = abs(planned[i-1]['start_frame']-observed[j-1]['start_frame'])+abs(planned[i-1]['end_frame']-observed[j-1]['end_frame'])
                choices.append((count+1, error+cost, pairs+((i-1, j-1),)))
            table[i, j] = min(choices, key=lambda result: (-result[0], result[1], result[2]))
    return table[len(planned), len(observed)][2]


def analyze_review(plan, expectations, review, *, resolve_authenticated_review=None):
    """Recompute annotated diagnostics; absent/uncertain review is never a zero."""
    plan, n = _timeline(plan)
    expected = validate_expectations(plan, expectations)
    review = validate_review(plan, expected, review)
    proof = _authenticated(review, resolve_authenticated_review)
    coverage = _coverage(review['reviewed_ranges'], n)
    coverage.update(final_frame_sha256=review['binding']['frame_sha256'][-1],
        final_frame_pts_seconds=review['binding']['frame_pts_seconds'][-1],
        final_frame_coverage_verified=bool(proof and coverage['final_frame_reviewed_declared']),
        verification_scope='authenticated original coverage record, not observed human gaze' if proof else 'declared annotations only')
    assessments = {r['event_id']: r for r in review['event_assessments']}
    windows = native.native_windows(plan['duration_seconds'])
    rows = []
    for event in expected['required_events']:
        seen = sorted((r for r in review['occurrences'] if r['event_id'] == event['id']), key=lambda r: r['start_frame'])
        good = [r for r in seen if r['status'] == 'observed' and set(r['actor_ids']) == set(event['actor_ids'])]
        uncertain = any(r['status'] == 'uncertain' for r in seen)
        assessable = coverage['full_frame_grid_reviewed_declared'] and assessments[event['id']]['status'] == 'assessed' and not uncertain
        planned = event['planned_occurrences']
        aligned = []
        matches = _align_occurrences(planned, good)
        for planned_index, observed_index in matches:
            wanted, actual = planned[planned_index], good[observed_index]
            delta_start, delta_end = actual['start_frame']-wanted['start_frame'], actual['end_frame']-wanted['end_frame']
            aligned.append({'planned_occurrence_index': planned_index, 'observed_id': actual['id'], 'planned': _span(wanted), 'observed': _span(actual),
                'onset_error_frames': delta_start, 'end_error_frames': delta_end,
                'within_tolerance': abs(delta_start) <= expected['timing_tolerance_frames'] and abs(delta_end) <= expected['timing_tolerance_frames']})
        rows.append({'event_id': event['id'], 'beat_id': event['beat_id'], 'actor_ids': deepcopy(event['actor_ids']),
            'status': 'assessed_annotation' if assessable else 'unassessable',
            'reason': None if assessable else assessments[event['id']]['reason'] or 'partial_review_or_uncertain_occurrence',
            'planned_occurrences': [_span(r) for r in planned],
            'observed_occurrences': [{**_span(r), 'id': r['id'], 'actor_ids': deepcopy(r['actor_ids']), 'status': r['status'],
                'computed_window_indices': _overlaps(r, windows),
                'native_window_receipt_references': _receipt_overlaps(r, review['window_references']),
                'evidence_note_sha256': r['evidence_note_sha256']} for r in seen],
            'expected_count': len(planned), 'actor_bound_observed_count': len(good),
            'missing_count': max(0, len(planned)-len(good)) if assessable else None,
            'repeated_count': max(0, len(good)-len(planned)) if assessable else None,
            'actor_mismatch_count': sum(r['status'] == 'observed' and set(r['actor_ids']) != set(event['actor_ids']) for r in seen) if assessable else None,
            'timing_violations': sum(not a['within_tolerance'] for a in aligned) if assessable else None,
            'aligned_occurrences': aligned,
            'unmatched_planned_occurrence_indices': [i for i in range(len(planned)) if i not in {a for a, _ in matches}],
            'unmatched_observed_ids': [r['id'] for i, r in enumerate(good) if i not in {b for _, b in matches}],
            'alignment_policy': 'same event/actors, monotone maximum-cardinality minimum absolute frame error; no retiming'})
    by_id = {r['event_id']: r for r in rows}
    order = []
    for edge in expected['precedence']:
        a, b = by_id[edge['before']], by_id[edge['after']]
        known = all(r['status'] == 'assessed_annotation' and r['missing_count'] == 0 for r in [a, b])
        def actor_bound(event_id):
            event = next(e for e in expected['required_events'] if e['id'] == event_id)
            return [r for r in review['occurrences'] if r['event_id'] == event_id and r['status'] == 'observed' and set(r['actor_ids']) == set(event['actor_ids'])]
        before, after = actor_bound(edge['before']), actor_bound(edge['after'])
        violated = max(r['end_frame'] for r in before) > min(r['start_frame'] for r in after) if known else None
        order.append({**edge, 'out_of_order': violated,
            'last_before_end_seconds': max(r['end_frame'] for r in before)/24 if before else None,
            'first_after_onset_seconds': min(r['start_frame'] for r in after)/24 if after else None})
    defects = []
    for row in review['defects']:
        unexpected = row['kind'] == 'cut' and not any(abs(row['start_frame']-i) <= expected['cut_tolerance_frames'] for i in expected['allowed_cut_frames'])
        refs = _receipt_overlaps(row, review['window_references'])
        defects.append({**_span(row), 'id': row['id'], 'kind': row['kind'], 'actor_ids': deepcopy(row['actor_ids']),
            'status': row['status'], 'unexpected_cut': unexpected,
            'computed_window_indices': _overlaps(row, windows), 'native_window_receipt_references': deepcopy(refs),
            'window_reference_authentication': 'not verified by this pure module', 'evidence_note_sha256': row['evidence_note_sha256']})
    durations = {}
    for kind in DEFECTS:
        indexes = set()
        for row in review['defects']:
            if row['kind'] == kind and row['status'] == 'observed':
                indexes.update(range(row['start_frame'], row['end_frame']))
        durations[kind] = len(indexes)/24
    defect_assessments = {r['kind']: r for r in review['defect_assessments']}
    full_review = coverage['full_frame_grid_reviewed_declared']
    all_events = full_review and all(r['status'] == 'assessed_annotation' for r in rows)
    metrics = {field: sum(r[field] for r in rows) if all_events else None
        for field in ['missing_count', 'repeated_count', 'actor_mismatch_count', 'timing_violations']}
    metrics.update(order_violations=sum(r['out_of_order'] for r in order) if full_review and all(r['out_of_order'] is not None for r in order) else None,
        unexpected_cuts=sum(r['unexpected_cut'] and r['status'] == 'observed' for r in defects)
            if full_review and defect_assessments['cut']['status'] == 'assessed'
                and not any(r['kind'] == 'cut' and r['status'] == 'uncertain' for r in defects) else None,
        identity_drift_seconds=durations['identity_drift']
            if full_review and defect_assessments['identity_drift']['status'] == 'assessed'
                and not any(r['kind'] == 'identity_drift' and r['status'] == 'uncertain' for r in defects) else None)
    return {'schema_version': SCHEMA+'-result', 'timeline_sha256': native.timeline_digest(plan),
        'expectations_sha256': digest(expected), 'review_sha256': digest(review), 'reviewer_id': review['reviewer_id'],
        'requires_motion': expected['requires_motion'],
        'requires_motion_scope': 'planned intent only; no automatic motion detector or inferred freeze',
        'binding': {k: deepcopy(v) for k, v in review['binding'].items() if k not in {'frame_pts_seconds', 'frame_sha256'}},
        'frame_grid_sha256': digest({'pts': review['binding']['frame_pts_seconds'], 'hashes': review['binding']['frame_sha256']}),
        'review_protocol_sha256': review['review_protocol_sha256'], 'coverage': coverage,
        'review_evidence_authenticated': proof is not None,
        'authentication_receipt_sha256': proof.attestation_sha256 if proof else None,
        'events': rows, 'precedence': order, 'defects': defects, 'defect_assessments': deepcopy(review['defect_assessments']),
        'defect_duration_seconds': durations,
        'defect_duration_scope': 'union of clip frames per kind, not actor totals; observed-annotation lower bounds under partial or uncertain review',
        'metrics': metrics, 'computed_windows': deepcopy(windows),
        'native_window_receipt_references': deepcopy(review['window_references']),
        'window_reference_authentication': 'not verified by this pure module',
        'computed_layout_is_native_execution_evidence': False, 'automatic_pixel_measurement_performed': False,
        'quality_qualified': False, 'release_qualified': False, 'scientific_units_emitted': False}


def compare_groups(cases, *, resolve_authenticated_review=None, reveal_model_labels=False):
    """Align paired annotations, never select a model-quality winner.

    Multiple seeds/views/reviewers are reported within declared source groups;
    they do not create additional independent groups or a power claim. Actual
    independent blinded review and an approved decision rule remain external.
    """
    require(type(cases) is list and 1 <= len(cases) <= 256 and type(reveal_model_labels) is bool, 'COMPARISON')
    grouped = defaultdict(list)
    hashes = set()
    for case in cases:
        require(type(case) is dict and set(case) in ({'timeline', 'expectations', 'review', 'arm_id'},
            {'timeline', 'expectations', 'review', 'arm_id', 'model_label'})
            and type(case['arm_id']) is str and case['arm_id'] in {'A', 'B'}, 'COMPARISON_CASE')
        if 'model_label' in case:
            require(_text(case['model_label'], 200), 'MODEL_LABEL')
        result = analyze_review(case['timeline'], case['expectations'], case['review'], resolve_authenticated_review=resolve_authenticated_review)
        require(result['review_sha256'] not in hashes, 'REPLAYED_REVIEW')
        hashes.add(result['review_sha256'])
        b = result['binding']
        key = (b['source_group_sha256'], b['sample_id'], b['seed'], result['timeline_sha256'], result['expectations_sha256'])
        grouped[key].append((case, result))
    groups = []
    for key, records in sorted(grouped.items()):
        arms = defaultdict(list)
        for case, result in records:
            arms[case['arm_id']].append((case, result))
        require(len(arms) == 2, 'EXACT_TWO_ARMS')
        summaries = []
        for arm, items in sorted(arms.items()):
            reports = [r for _, r in items]
            require(len({(r['binding']['artifact_sha256'], r['binding']['native_receipt_sha256'],
                    r['binding']['decoder_receipt_sha256'], r['frame_grid_sha256']) for r in reports}) == 1
                and len({r['reviewer_id'] for r in reports}) == len(reports), 'ARM_BINDING_OR_DUPLICATE_REVIEWER')
            labels = {c.get('model_label') for c, _ in items}
            require(len(labels) == 1, 'ARM_LABEL_BINDING')
            measured = {}
            for metric in reports[0]['metrics']:
                values = [r['metrics'][metric] for r in reports]
                measured[metric] = {'values': values, 'mean': sum(values)/len(values) if all(v is not None for v in values) else None}
            summaries.append({'arm_id': arm, 'model_label': next(iter(labels)) if reveal_model_labels else None,
                'review_count': len(reports), 'authenticated_review_count': sum(r['review_evidence_authenticated'] for r in reports),
                'full_frame_review_count': sum(r['coverage']['full_frame_grid_reviewed_declared'] for r in reports),
                'verified_final_frame_review_count': sum(r['coverage']['final_frame_coverage_verified'] for r in reports),
                'metrics': measured, 'review_sha256': [r['review_sha256'] for r in reports]})
        jobs = {arm: {r['binding']['canonical_job_id'] for _, r in items} for arm, items in arms.items()}
        require(all(len(values) == 1 for values in jobs.values()) and len(set.union(*jobs.values())) == 2, 'SAME_JOB_BOTH_ARMS')
        require(len({(r['binding']['source_sha256'], r['binding']['runtime_sha256'], r['binding']['width'], r['binding']['height'])
            for _, r in records}) == 1, 'UNMATCHED_AB_CONTROLS')
        metrics = summaries[0]['metrics']
        differences = {name: (summaries[1]['metrics'][name]['mean']-metrics[name]['mean'])
            if metrics[name]['mean'] is not None and summaries[1]['metrics'][name]['mean'] is not None else None for name in metrics}
        groups.append({'source_group_sha256': key[0], 'sample_id': key[1], 'seed': key[2],
            'timeline_sha256': key[3], 'expectations_sha256': key[4], 'arms': summaries,
            'encoded_outputs_identical': len({r['binding']['artifact_sha256'] for _, r in records}) == 1,
            'second_minus_first_annotation_differences': differences})
    return {'schema_version': SCHEMA+'-comparison', 'paired_case_count': len(groups),
        'distinct_declared_source_groups': len({g['source_group_sha256'] for g in groups}),
        'source_group_independence_not_certified': True, 'groups': groups,
        'blind_model_labels': not reveal_model_labels, 'model_ranking': None,
        'ranking_reason': 'Diagnostic annotation differences are not an independent model-quality decision.',
        'quality_qualified': False, 'release_qualified': False, 'scientific_units_emitted': False}


def review_schedule(plan, *, context_frames=24, contact_stride_frames=24):
    """Read-only extraction specification for root; never opens or creates media."""
    plan, n = _timeline(plan)
    require(type(context_frames) is int and 1 <= context_frames <= 120
        and type(contact_stride_frames) is int and 1 <= contact_stride_frames <= 120, 'REVIEW_SCHEDULE')
    windows = native.native_windows(plan['duration_seconds'])
    boundaries = sorted({b['start_frame'] for b in plan['beats'][1:]} |
        {w['start_frame'] for w in windows[1:]} | {min(n-1, w['carry_end_frame']) for w in windows[1:]})
    return {'schema_version': SCHEMA+'-schedule', 'timeline_sha256': native.timeline_digest(plan),
        'full_clip_review_required': True, 'contact_sheet_is_coverage_evidence': False,
        'contact_frame_indices': sorted(set(range(0, n, contact_stride_frames)) | {n-1}),
        'final_frame_index': n-1, 'final_frame_pts_seconds': (n-1)/24,
        'boundary_panels': [{'boundary_frame': i, 'start_frame': max(0, i-context_frames),
            'end_frame': min(n, i+context_frames+1)} for i in boundaries],
        'computed_windows': windows, 'computed_layout_is_native_execution_evidence': False,
        'duration_seconds': plan['duration_seconds'], 'frame_rate': 24, 'expected_frames': n}


def validate_control_fixtures(fixtures):
    """Check prescribed annotated software controls, never qualify real pixels."""
    require(type(fixtures) is list and 1 <= len(fixtures) <= 128, 'CONTROLS')
    rows = []
    for fixture in fixtures:
        _exact(fixture, {'id', 'fixture_kind', 'control', 'timeline', 'expectations', 'review'}, 'CONTROL')
        require(_id(fixture['id']) and fixture['fixture_kind'] == 'synthetic_annotated_control'
            and type(fixture['control']) is str and fixture['control'] in CONTROL_KINDS, 'CONTROL_KIND')
        result = analyze_review(fixture['timeline'], fixture['expectations'], fixture['review'])
        m, control = result['metrics'], fixture['control']
        condition = {
            'ordered': bool(result['events']) and all(m[k] == 0 for k in ['missing_count', 'repeated_count', 'actor_mismatch_count', 'timing_violations', 'order_violations']),
            'missing_event': m['missing_count'] is not None and m['missing_count'] > 0,
            'repeated_event': m['repeated_count'] is not None and m['repeated_count'] > 0,
            'reversed_order': m['order_violations'] is not None and m['order_violations'] > 0,
            'timing_error': m['timing_violations'] is not None and m['timing_violations'] > 0,
            'actor_mismatch': m['actor_mismatch_count'] is not None and m['actor_mismatch_count'] > 0,
            'unexpected_cut': m['unexpected_cuts'] is not None and m['unexpected_cuts'] > 0,
            'identity_drift': m['identity_drift_seconds'] is not None and m['identity_drift_seconds'] > 0,
            'partial_final_frame': not result['coverage']['final_frame_reviewed_declared'] and m['missing_count'] is None,
            'unassessable_event': any(r['status'] == 'unassessable' for r in result['events']) and m['missing_count'] is None,
        }[control]
        require(condition, 'CONTROL_FEATURE_NOT_PRESENT')
        rows.append({'id': fixture['id'], 'control': control, 'review_sha256': result['review_sha256'], 'implementation_control_passed': True})
    require(len({r['id'] for r in rows}) == len(rows), 'DUPLICATE_CONTROL')
    return {'schema_version': SCHEMA+'-controls', 'controls': rows,
        'missing_control_kinds': sorted(CONTROL_KINDS-{r['control'] for r in rows}),
        'complete_software_control_set': {r['control'] for r in rows} == CONTROL_KINDS,
        'synthetic_software_controls_only': True, 'quality_qualified': False,
        'release_qualified': False, 'scientific_units_emitted': False}
