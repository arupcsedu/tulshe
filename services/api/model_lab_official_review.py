"""Hash-bound official validation context for blank independent assignments.

Reads retained JSON/JSONL and publisher text only.  It opens no source media,
pose arrays, references or sealed test archive and grants no human approval.
"""
from collections import Counter
from fractions import Fraction
import hashlib
import math
from pathlib import Path
import re

from ml.ltx_lab import kubric_official as official


def require(value, code):
    if not value:
        raise ValueError(code)


def _number(value):
    require(type(value) in {int, float} and math.isfinite(value), 'OFFICIAL_REVIEW_FINITE_NUMBER')
    return float(value)


def _rate(value):
    if type(value) is str:
        require(re.fullmatch(r'[1-9][0-9]{0,8}/[1-9][0-9]{0,8}', value), 'OFFICIAL_REVIEW_RATE')
        value = float(Fraction(value))
    value = _number(value)
    require(0 < value <= 1000, 'OFFICIAL_REVIEW_RATE')
    return value


def _counts(values):
    return dict(sorted(Counter(str(value) for value in values).items()))


def _range(values):
    return {'minimum': min(values), 'maximum': max(values)}


def build_context(root, record):
    """Resolve an already canonical import record; never accepts a media path."""
    require(record.get('official_split') == 'validation', 'OFFICIAL_REVIEW_VALIDATION_ONLY')
    root = Path(root)
    manifest = official.verify_manifest(root, record['import_id'], expected_manifest_digest=record['manifest_digest'])
    entry = manifest['evaluation']
    require(manifest['official_split'] == 'validation' and manifest['test_media_opened'] is False
        and manifest['training']['manifest_digest'] == record['dataset_digest']
        and entry['sha256'] == record['records_digest'] and entry['group_ids'] == record['group_ids']
        and sorted(record['source_fingerprints'].values()) == entry['source_fingerprints'],
        'OFFICIAL_REVIEW_CANONICAL_IMPORT_BINDING')
    raw = official.read_private(root / entry['records_file'])
    require(hashlib.sha256(raw).hexdigest() == entry['sha256'], 'OFFICIAL_REVIEW_RECORDS_HASH')
    rows = [official.document(line) for line in raw.splitlines()]
    require(len(rows) == entry['records'] == 3200 and len(record['group_ids']) == entry['groups'] == 200,
        'OFFICIAL_REVIEW_COMPLETE_RECORDS')
    fingerprints = {}
    for row in rows:
        group = row['group_id']; fingerprint = row['provenance']['metadata_sha256']
        require(group not in fingerprints or fingerprints[group] == fingerprint, 'OFFICIAL_REVIEW_GROUP_ALIAS')
        fingerprints[group] = fingerprint
    require(fingerprints == record['source_fingerprints'], 'OFFICIAL_REVIEW_GROUP_BINDING')

    urls = {'index.json': official.tiny.BASE_URL + 'Kubric5D_index.json',
        'README.md': official.tiny.README_URL,
        'NOTICE': official.tiny.README_URL.rsplit('/', 1)[0] + '/NOTICE',
        'CC-BY-4.0.txt': official.tiny.LICENSE_URL,
        **{name + '.sha256': official.tiny.BASE_URL + pin['archive'] + '.sha256'
           for name, pin in official.SPLITS.items()}}
    sources = manifest['source']['documents']
    require(set(sources) == set(urls), 'OFFICIAL_REVIEW_SOURCE_SET')
    citations = []; readme = None
    for name in sorted(urls):
        source = sources[name]
        require(source['url'] == urls[name] and source['path'] == 'source/' + name,
            'OFFICIAL_REVIEW_PUBLISHER_SOURCE')
        data = official.read_private(root / source['path'], official.CAPS['metadata_bytes'])
        require(hashlib.sha256(data).hexdigest() == source['sha256'] and len(data) == source['size_bytes'],
            'OFFICIAL_REVIEW_SOURCE_HASH')
        citations.append({'name': name, 'url': source['url'], 'sha256': source['sha256'],
            'size_bytes': len(data), 'retrieved_at': source['retrieved_at']})
        if name == 'README.md':
            readme = data.decode('utf-8')
    claims = [(number, match) for number, line in enumerate(readme.splitlines(), 1)
        if (match := re.search(r'([0-9]+) frames per camera at ([0-9]+(?:\.[0-9]+)?) fps', line))]
    require(len(claims) == 1, 'OFFICIAL_REVIEW_README_TIMING_CLAIM')
    line_number, claim = claims[0]
    declared_frames, declared_rate = int(claim.group(1)), _rate(float(claim.group(2)))

    metadata_rates = []; container_rates = []; frames = []; starts = []; ends = []; intervals = []
    spans = []; nominal_durations = []; readme_disagreements = 0; clock_disagreements = 0; timestamp_disagreements = 0
    for row in rows:
        rate, container, claimed = _rate(row['frame_rate']), _rate(row['container_frame_rate']), _rate(row['publisher_readme_frame_rate'])
        count = row['num_frames']
        require(type(count) is int and 2 <= count <= 10000 and claimed == declared_rate,
            'OFFICIAL_REVIEW_FRAME_CLOCK')
        stamps = row['timestamps']
        require(type(stamps) is list and len(stamps) == count, 'OFFICIAL_REVIEW_TIMESTAMPS')
        stamps = [_number(value) for value in stamps]
        delta = [right - left for left, right in zip(stamps, stamps[1:])]
        require(abs(stamps[0]) <= 1e-9 and all(value > 0 for value in delta), 'OFFICIAL_REVIEW_TIMESTAMP_ORDER')
        metadata_rates.append(rate); container_rates.append(container); frames.append(count)
        starts.append(stamps[0]); ends.append(stamps[-1]); intervals.extend(delta)
        spans.append(stamps[-1] - stamps[0]); nominal_durations.append(count / container)
        readme_disagreements += int(not math.isclose(rate, declared_rate) or count != declared_frames)
        clock_disagreements += int(not math.isclose(rate, container, rel_tol=1e-9))
        timestamp_disagreements += int(any(not math.isclose(value, 1 / rate, rel_tol=1e-8, abs_tol=1e-9) for value in delta))
        require(all(type(row[key]) is str and 1 <= len(row[key]) <= 240
            for key in ['timing_policy', 'timing_review_status', 'caption_review_status']),
            'OFFICIAL_REVIEW_STATUS_METADATA')
    return {'schema_version': 'ltx-official-validation-review-context-v1',
        'manifest_digest': record['manifest_digest'], 'records_sha256': entry['sha256'],
        'official_split': 'validation', 'publisher_scene_groups': 200, 'records': len(rows),
        'source_document_citations': citations,
        'timing': {'publisher_readme_claim': {'frame_count': declared_frames, 'frames_per_second': declared_rate,
            'readme_line': line_number, 'readme_sha256': sources['README.md']['sha256']},
            'metadata_frame_rate_counts': _counts(metadata_rates), 'container_frame_rate_counts': _counts(container_rates),
            'frame_count_counts': _counts(frames), 'timestamp_start_seconds': _range(starts),
            'timestamp_end_seconds': _range(ends), 'timestamp_interval_seconds': _range(intervals),
            'first_to_last_frame_span_seconds': _range(spans),
            'nominal_container_duration_seconds': _range(nominal_durations),
            'readme_vs_metadata_disagreement_records': readme_disagreements,
            'metadata_vs_container_disagreement_records': clock_disagreements,
            'timestamp_vs_metadata_disagreement_records': timestamp_disagreements,
            'timing_policy_counts': _counts(row['timing_policy'] for row in rows),
            'timing_review_status_counts': _counts(row['timing_review_status'] for row in rows),
            'resampling_performed_by_this_review': False},
        'captions': {'review_status_counts': _counts(row['caption_review_status'] for row in rows),
            'geometry_only_pending_visual_review_records': sum(row['caption_review_status'] == 'geometry_only_pending_visual_review' for row in rows),
            'independent_visual_review_not_verified_records': len(rows),
            'caption_text_exported': False},
        'metadata_only': True, 'media_reopened': False, 'test_archive_opened': False,
        'source_timing_approved': False, 'source_independence_approved': False,
        'caption_quality_approved': False, 'metric_qualified': False,
        'limits': 'Recorded metadata and importer observations require independent timing, caption and object/source-independence review. Hash separation does not establish semantic independence. This document records no human verdict.'}
