"""Synthetic metadata fixtures; no source pixels, poses or model calls."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path

import pytest

from . import model_lab_official_review as review


def packed(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()


def put(path, raw):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    path.write_bytes(raw); path.chmod(0o600)


@pytest.fixture
def metadata(tmp_path, monkeypatch):
    """3200 tiny synthetic metadata units, not a genuine qualified corpus."""
    groups = ['scn' + str(index).zfill(5) for index in range(9600, 9800)]
    fingerprints = {group: hashlib.sha256(group.encode()).hexdigest() for group in groups}
    rows = [{'group_id': group, 'provenance': {'metadata_sha256': fingerprints[group]},
        'frame_rate': 10, 'container_frame_rate': '10/1', 'publisher_readme_frame_rate': 24,
        'num_frames': 2, 'timestamps': [0, .1], 'timing_policy': 'synthetic-preserve-clock',
        'timing_review_status': 'pending-independent-review',
        'caption_review_status': 'geometry_only_pending_visual_review'}
        for group in groups for _ in range(16)]
    record_path = 'imports/' + 'a' * 64 + '/validation.jsonl'
    raw = b''.join(packed(row) + b'\n' for row in rows)
    put(tmp_path / record_path, raw)
    urls = {'index.json': review.official.tiny.BASE_URL + 'Kubric5D_index.json',
        'README.md': review.official.tiny.README_URL,
        'NOTICE': review.official.tiny.README_URL.rsplit('/', 1)[0] + '/NOTICE',
        'CC-BY-4.0.txt': review.official.tiny.LICENSE_URL,
        **{name + '.sha256': review.official.tiny.BASE_URL + pin['archive'] + '.sha256'
           for name, pin in review.official.SPLITS.items()}}
    sources = {}
    for name, url in urls.items():
        data = b'2 frames per camera at 24 fps\n' if name == 'README.md' else b'synthetic retained publisher text'
        put(tmp_path / 'source' / name, data)
        sources[name] = {'url': url, 'path': 'source/' + name, 'sha256': hashlib.sha256(data).hexdigest(),
            'size_bytes': len(data), 'retrieved_at': '2026-12-19T00:00:00+00:00'}
    manifest = {'official_split': 'validation', 'test_media_opened': False,
        'training': {'manifest_digest': 'b' * 64}, 'source': {'documents': sources},
        'evaluation': {'records_file': record_path, 'sha256': hashlib.sha256(raw).hexdigest(),
            'records': 3200, 'groups': 200, 'group_ids': groups, 'source_fingerprints': sorted(fingerprints.values())}}
    record = {'official_split': 'validation', 'dataset_digest': 'b' * 64, 'import_id': 'a' * 64,
        'manifest_digest': 'c' * 64, 'records_digest': hashlib.sha256(raw).hexdigest(),
        'group_ids': groups, 'source_fingerprints': fingerprints}
    calls = []
    def verify(root, ident, *, expected_manifest_digest):
        calls.append((root, ident, expected_manifest_digest))
        assert ident == 'a' * 64
        if expected_manifest_digest != 'c' * 64:
            raise ValueError('OFFICIAL_MANIFEST_PIN')
        return deepcopy(manifest)
    monkeypatch.setattr(review.official, 'verify_manifest', verify)
    return {'root': tmp_path, 'record': record, 'manifest': manifest, 'rows': rows, 'calls': calls}


def test_complete_review_context_has_real_clock_disagreement_and_no_approval_or_paths(metadata):
    value = review.build_context(metadata['root'], metadata['record'])
    assert metadata['calls'] == [(metadata['root'], 'a' * 64, 'c' * 64)]
    assert value['publisher_scene_groups'] == 200 and value['records'] == 3200
    timing = value['timing']
    assert timing['metadata_frame_rate_counts'] == timing['container_frame_rate_counts'] == {'10.0': 3200}
    assert timing['readme_vs_metadata_disagreement_records'] == 3200
    assert timing['metadata_vs_container_disagreement_records'] == timing['timestamp_vs_metadata_disagreement_records'] == 0
    assert timing['timestamp_interval_seconds'] == {'minimum': .1, 'maximum': .1}
    assert timing['first_to_last_frame_span_seconds'] == {'minimum': .1, 'maximum': .1}
    assert timing['nominal_container_duration_seconds'] == {'minimum': .2, 'maximum': .2}
    assert value['captions']['geometry_only_pending_visual_review_records'] == 3200
    assert value['captions']['independent_visual_review_not_verified_records'] == 3200
    assert len(value['source_document_citations']) == 6
    for key in ['source_timing_approved', 'source_independence_approved', 'caption_quality_approved', 'metric_qualified', 'media_reopened', 'test_archive_opened']:
        assert value[key] is False
    exported = packed(value)
    assert str(metadata['root']).encode() not in exported
    assert b'"path"' not in exported and b'caption_structured' not in exported


@pytest.mark.parametrize('field,value', [('official_split', 'test'), ('dataset_digest', 'f' * 64),
    ('manifest_digest', 'f' * 64), ('records_digest', 'f' * 64), ('group_ids', ['other'])])
def test_canonical_scope_or_immutable_manifest_tamper_rejected(metadata, field, value):
    metadata['record'][field] = value
    with pytest.raises((ValueError, AssertionError)):
        review.build_context(metadata['root'], metadata['record'])


def test_changed_records_bytes_rejected_even_after_initial_verifier_returns(metadata):
    target = metadata['root'] / metadata['manifest']['evaluation']['records_file']
    target.write_bytes(target.read_bytes() + b'{}\n')
    with pytest.raises(ValueError, match='RECORDS_HASH'):
        review.build_context(metadata['root'], metadata['record'])


@pytest.mark.parametrize('damage', ['bytes', 'url', 'path', 'size'])
def test_source_document_hash_url_and_scope_are_rechecked(metadata, damage):
    source = metadata['manifest']['source']['documents']['README.md']
    if damage == 'bytes':
        (metadata['root'] / source['path']).write_bytes(b'changed retained README')
    elif damage == 'url': source['url'] = 'https://unapproved.invalid/source'
    elif damage == 'path': source['path'] = 'raw/video.mp4'
    else: source['size_bytes'] += 1
    with pytest.raises(ValueError, match='SOURCE'):
        review.build_context(metadata['root'], metadata['record'])


@pytest.mark.parametrize('damage', ['reversed', 'missing', 'boolean', 'bad-rate'])
def test_invalid_timestamp_and_clock_metadata_rejected(metadata, damage):
    row = metadata['rows'][0]
    if damage == 'reversed': row['timestamps'] = [0, -.1]
    elif damage == 'missing': row['timestamps'] = [0]
    elif damage == 'boolean': row['timestamps'] = [0, True]
    else: row['container_frame_rate'] = '0/0'
    raw = b''.join(packed(row) + b'\n' for row in metadata['rows'])
    metadata['manifest']['evaluation']['sha256'] = metadata['record']['records_digest'] = hashlib.sha256(raw).hexdigest()
    put(metadata['root'] / metadata['manifest']['evaluation']['records_file'], raw)
    with pytest.raises(ValueError): review.build_context(metadata['root'], metadata['record'])


def test_context_has_no_dependency_on_media_arrays_or_references(metadata, monkeypatch):
    actual = review.official.read_private
    opened = []
    def guarded(path, *args):
        path = Path(path); opened.append(path)
        assert not set(path.parts) & {'raw', 'references', 'downloads'}
        assert path.suffix not in {'.mp4', '.npz', '.png', '.gz'}
        return actual(path, *args)
    monkeypatch.setattr(review.official, 'read_private', guarded)
    review.build_context(metadata['root'], metadata['record'])
    assert len(opened) == 7


@pytest.mark.parametrize('kind', ['source_timing', 'source_independence'])
def test_blank_official_design_target_contains_verified_context_without_assessment(metadata, monkeypatch, kind):
    from . import model_lab_campaign_assessments as assessments, model_lab_campaign_evidence as evidence
    row = {'id': 'synthetic-campaign', 'workspace_id': 'synthetic-workspace', 'head_epoch': 1}
    reference = {'evidence_id': 'synthetic-official', 'digest': 'd' * 64}
    monkeypatch.setattr(assessments.core, '_operator_campaign', lambda *_: row)
    monkeypatch.setattr(evidence, '_proof', lambda *_: {'dataset_digest': 'b' * 64, 'evidence_reference': reference})
    monkeypatch.setattr(evidence, '_imported', lambda *_: {'manifest_digest': 'b' * 64, 'import_id': 'a' * 64})
    monkeypatch.setattr(evidence, '_training_import_id', lambda *_: 'a' * 64)
    monkeypatch.setattr(evidence, '_ref', lambda *_args, **_kwargs: {
        'kind': 'official_evaluation_import', 'content': metadata['record'], 'content_sha256': 'd' * 64})
    monkeypatch.setattr(review.official, 'audit_cross_import_overlap', lambda *_: {
        'audit_digest': 'e' * 64, 'independence_from_tiny_verified': False})
    monkeypatch.setattr(assessments, 'jsonb', lambda value: value)
    class Conn:
        def __init__(self): self.inserts = []
        def execute(self, sql, args):
            if sql.startswith('INSERT'):
                assert 'model_lab_campaign_review_targets' in sql
                self.inserts.append(args)
            else:
                assert sql.startswith('SELECT')
            return self
        def fetchone(self): return None
    conn = Conn()
    result = assessments.prepare_design_target(conn, row['id'], workspace_id=row['workspace_id'],
        operator_id='synthetic-operator', kind=kind, document_sha256='f' * 64,
        authority={'dataset_roots': {'training': str(metadata['root']), 'official_evaluation': str(metadata['root'])}})
    assert len(conn.inserts) == 1 and result['target_digest'] == ('d' if kind == 'source_timing' else 'e') * 64
    context = conn.inserts[0][5]['review_document']['content']['official_review_context']
    assert context['records'] == 3200 and context['timing']['readme_vs_metadata_disagreement_records'] == 3200
    assert context['source_timing_approved'] is context['source_independence_approved'] is False
