"""Synthetic traces only: streaming validation and posthoc event custody."""
from copy import deepcopy
import hashlib
import io
import json
import os

import pytest

from infra.gpu import kernel_extract as extract
from infra.gpu.attribution import AttributionError, summarize_kernel_trace

GPU4 = 'GPU-00000000-0000-0000-0000-000000000004'
IDENT = 'synthetic-attempt'


def events():
    return [
        {'cat': 'user_annotation', 'name': 'tulshe.attempt.' + IDENT, 'ph': 'X', 'ts': 1000000, 'dur': 100000},
        {'cat': 'cpu_op', 'ph': 'X', 'name': 'omitted', 'args': {'unicode': 'মূল্য😀', 'nested': [{'a': True}, None]}},
        {'cat': 'kernel', 'name': 'synthetic-one', 'ph': 'X', 'ts': 1001000, 'dur': 20000, 'args': {'device': 0}},
        {'cat': 'kernel', 'name': 'synthetic-two', 'ph': 'X', 'ts': 1011000, 'dur': 20000, 'args': {'device': 0}},
        {'name': 'metadata', 'ph': 'M', 'args': {'detail': 'omitted'}},
    ]


def raw_trace():
    return json.dumps({'schemaVersion': 1, 'traceEvents': events(), 'tail': {'unicode': '😀', 'number': 1.25e-15}},
        ensure_ascii=False, separators=(',', ':')).encode()


@pytest.fixture
def paths(tmp_path):
    tmp_path.chmod(0o700); source = tmp_path / 'source.json'; source.write_bytes(raw_trace()); source.chmod(0o600)
    return source, tmp_path / 'derivative.json'


def run(paths, **kwargs):
    return extract.extract(paths[0], paths[1], {0: GPU4}, IDENT, **kwargs)


@pytest.mark.parametrize('chunk_size', [1, 2, 3, 7, 31, 64, 65536])
def test_arbitrary_boundaries_scan_complete_source_and_preserve_selected_values(paths, chunk_size):
    original = paths[0].read_bytes(); report = run(paths, chunk_size=chunk_size); derived = paths[1].read_bytes()
    expected = [dict((name, event[name]) for name in ['cat', 'name', 'ph', 'ts', 'dur']) if event['cat'] == 'user_annotation'
        else {**dict((name, event[name]) for name in ['cat', 'ph', 'ts', 'dur']), 'args': {'device': event['args']['device']}}
        for event in events() if event.get('cat') in extract.SELECTED]
    assert json.loads(derived) == {'traceEvents': expected}
    assert paths[0].read_bytes() == original and paths[1].stat().st_mode & 0o777 == 0o600
    assert report['raw_sha256'] == hashlib.sha256(original).hexdigest()
    assert report['derived_sha256'] == hashlib.sha256(derived).hexdigest()
    assert report['raw_size_bytes'] == len(original) and report['derived_size_bytes'] == len(derived)
    assert report['full_source_scanned'] and report['source_event_count'] == 5 and report['selected_event_count'] == 3
    assert report['source_category_counts'] == {'<missing>': 1, 'cpu_op': 1, 'kernel': 2, 'user_annotation': 1}
    assert report['selected_category_counts'] == {'kernel': 2, 'user_annotation': 1}
    assert report['omitted_root_metadata_fields'] == 2 and report['kernel_gpu_seconds'] == pytest.approx(.03)
    assert report['kernel_duration_sum_seconds'] == pytest.approx(.04)
    assert report['original_profiler_pass'] is report['web_request_attribution'] is report['derivative_is_raw_trace'] is False
    assert not report['production_qualified']


def test_selected_event_json_lexemes_are_copied_without_reencoding(paths):
    value = raw_trace().replace(b'"dur":20000', b'"dur":2.0000e+04')
    paths[0].write_bytes(value); run(paths, chunk_size=2); derived = paths[1].read_bytes()
    assert derived.count(b'"dur":2.0000e+04') == 2


@pytest.mark.parametrize('kind', ['truncated', 'trailing-object', 'trailing-garbage', 'duplicate-root', 'duplicate-nested-omitted',
    'malformed-omitted', 'malformed-tail', 'nonobject-event', 'nan-omitted', 'invalid-utf8', 'trailing-comma'])
def test_every_omitted_event_and_tail_is_validated_before_publication(paths, kind):
    raw = raw_trace()
    if kind == 'truncated': raw = raw[:-4]
    elif kind == 'trailing-object': raw += b' {}'
    elif kind == 'trailing-garbage': raw += b' forbidden'
    elif kind == 'duplicate-root': raw = raw.replace(b'"schemaVersion":1', b'"schemaVersion":1,"schemaVersion":2')
    elif kind == 'duplicate-nested-omitted': raw = raw.replace(b'{"a":true}', b'{"a":true,"a":false}')
    elif kind == 'malformed-omitted': raw = raw.replace(b'"a":true', b'"a":wrong')
    elif kind == 'malformed-tail': raw = raw.replace(b'"number":1.25e-15', b'"number":[1,]')
    elif kind == 'nonobject-event': raw = raw.replace(b'"traceEvents":[', b'"traceEvents":[1,')
    elif kind == 'nan-omitted': raw = raw.replace(b'"a":true', b'"a":NaN')
    elif kind == 'invalid-utf8': raw = raw.replace('মূল্য'.encode(), b'\xff')
    else: raw = raw.replace(b'"schemaVersion":1,', b'"schemaVersion":1,,')
    paths[0].write_bytes(raw)
    with pytest.raises(ValueError): run(paths, chunk_size=3)
    assert not paths[1].exists() and paths[0].read_bytes() == raw
    assert not list(paths[0].parent.glob('.kernel-derivative-*'))


@pytest.mark.parametrize('limit', ['source', 'event', 'events', 'derived'])
def test_resource_limits_fail_closed_without_derivative(paths, monkeypatch, limit):
    if limit == 'source': monkeypatch.setattr(extract, 'MAX_SOURCE', len(paths[0].read_bytes()) - 1)
    elif limit == 'event':
        raw = raw_trace().replace(b'"name":"omitted"', b'"name":"' + b'x' * 500 + b'"')
        paths[0].write_bytes(raw); monkeypatch.setattr(extract, 'MAX_EVENT', 256)
    elif limit == 'events': monkeypatch.setattr(extract, 'MAX_SOURCE_EVENTS', 4)
    else: monkeypatch.setattr(extract, 'MAX_DERIVED', 100)
    with pytest.raises(ValueError): run(paths)
    assert not paths[1].exists()


def test_reader_memory_window_does_not_grow_with_omitted_event_count():
    source_events = [{'cat': 'cpu_op', 'args': {'original': 'x' * 100}} for _ in range(10000)]
    raw = json.dumps({'traceEvents': [*events(), *source_events]}).encode()
    output = io.BytesIO(); report = extract.scan(io.BytesIO(raw), output, ident=IDENT, chunk_size=511)
    assert report['source_event_count'] == 10005 and report['source_category_counts']['cpu_op'] == 10001
    assert report['maximum_reader_buffer_chars'] < 2048 and len(output.getvalue()) < 1000


def test_large_cpu_inventory_has_separate_bound_from_unchanged_selected_guard():
    assert extract.MAX_SOURCE_EVENTS == 2000000 and extract.MAX_SELECTED_EVENTS == 500000
    selected = json.dumps(events()).encode()[1:-1]
    raw = b'{"traceEvents":[' + selected + b',' + b','.join([b'{"cat":"cpu_op"}'] * 500001) + b']}'
    output = io.BytesIO(); report = extract.scan(io.BytesIO(raw), output, ident=IDENT)
    assert report['source_event_count'] == 500006 and report['selected_event_count'] == 3
    assert len(json.loads(output.getvalue())['traceEvents']) == 3
    assert report['maximum_reader_buffer_chars'] < extract.MAX_EVENT


def test_selected_event_limit_remains_independent_and_closed(paths, monkeypatch):
    monkeypatch.setattr(extract, 'MAX_SELECTED_EVENTS', 2)
    with pytest.raises(extract.ExtractionError, match='TRACE_SELECTED_EVENT_LIMIT'): run(paths)
    assert not paths[1].exists()


def test_projected_union_matches_full_trace_and_omits_unrelated_annotations(paths):
    value = {'traceEvents': events() + [{'cat': 'user_annotation', 'name': 'unrelated', 'ph': 'X', 'ts': 1, 'dur': 2,
        'args': {'verbose': 'x' * 10000}}]}
    paths[0].write_text(json.dumps(value)); report = run(paths); derivative = json.loads(paths[1].read_bytes())
    assert summarize_kernel_trace(value, {0: GPU4}, IDENT) == summarize_kernel_trace(derivative, {0: GPU4}, IDENT)
    assert report['source_category_counts']['user_annotation'] == 2 and report['selected_category_counts']['user_annotation'] == 1
    assert b'verbose' not in paths[1].read_bytes() and b'synthetic-one' not in paths[1].read_bytes()
    assert report['projection_policy']['measurement_json_tokens_copied_exactly'] is True


@pytest.mark.parametrize('field', ['ph', 'ts', 'dur', 'args', 'device'])
def test_projection_cannot_hide_missing_required_source_kernel_fields(paths, field):
    value = {'traceEvents': events()}
    if field == 'device': del value['traceEvents'][2]['args']['device']
    else: del value['traceEvents'][2][field]
    paths[0].write_text(json.dumps(value))
    with pytest.raises(ValueError): run(paths)
    assert not paths[1].exists()


@pytest.mark.parametrize('kind', ['missing', 'duplicate', 'foreign-device', 'outside'])
def test_attempt_span_and_device_assignment_remain_existing_strict_checks(paths, kind):
    value = {'traceEvents': events()}
    if kind == 'missing': value['traceEvents'].pop(0)
    elif kind == 'duplicate': value['traceEvents'].append(deepcopy(value['traceEvents'][0]))
    elif kind == 'foreign-device': value['traceEvents'][2]['args']['device'] = 1
    else: value['traceEvents'][2]['ts'] = 999999
    paths[0].write_text(json.dumps(value))
    with pytest.raises(AttributionError): run(paths)
    assert not paths[1].exists()


def test_source_change_after_full_scan_prevents_publication(paths, monkeypatch):
    scan = extract.scan
    def changed(*args, **kwargs):
        report = scan(*args, **kwargs); paths[0].write_bytes(paths[0].read_bytes() + b' '); return report
    monkeypatch.setattr(extract, 'scan', changed)
    with pytest.raises(extract.ExtractionError, match='TRACE_SOURCE_CHANGED'): run(paths)
    assert not paths[1].exists()


@pytest.mark.parametrize('kind', ['source-symlink', 'source-hardlink', 'source-public', 'existing-output', 'output-symlink', 'overwrite-source'])
def test_private_nofollow_sources_and_exclusive_destination(paths, kind):
    source, output = paths; original = source.read_bytes()
    if kind == 'source-symlink':
        actual = source.with_name('actual.json'); source.rename(actual); source.symlink_to(actual)
    elif kind == 'source-hardlink': os.link(source, source.with_name('source-alias'))
    elif kind == 'source-public': source.chmod(0o644)
    elif kind == 'existing-output': output.write_bytes(b'foreign output')
    elif kind == 'output-symlink': output.symlink_to(source)
    else: paths = source, source
    with pytest.raises(ValueError): run(paths)
    assert source.read_bytes() == original
    if kind == 'existing-output': assert output.read_bytes() == b'foreign output'

