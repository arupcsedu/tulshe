"""CPU controls for frozen comparison, coordinate math and accounting."""
import json
import os
from pathlib import Path

import pytest

np = pytest.importorskip('numpy')
pytest.importorskip('cv2')

from tools import ltx_camera_development as development


def test_camera_coordinate_sensitivities_are_declared_not_selected():
    e = np.repeat(np.eye(4)[None], 2, axis=0)
    e[:, 2, 3] = 5.
    e[1, :3, 3] += [0., 1., 2.]
    _, direct, moving = development.pose_truth(e, 0, 1, 'published_c2w')
    _, optical, other_moving = development.pose_truth(e, 0, 1, 'blender_to_optical_hypothesis')
    np.testing.assert_equal(direct, [0, 1, 2])
    np.testing.assert_equal(optical, [0, -1, -2])
    assert moving and other_moving
    with pytest.raises(ValueError): development.pose_truth(e, 0, 1, 'best-sign')


def test_zero_or_ambiguous_error_does_not_become_accepted_geometry():
    truth = np.eye(3), np.array([1., 0, 0]), True
    values = {'status': 'ambiguous', 'relative_rotation': np.eye(3),
              'camera_displacement_direction_in_initial_frame': [1., 0, 0]}
    result = development.errors(values, truth)
    assert result['rotation_error_degrees'] == result['direction_error_degrees'] == 0.
    assert not result['rotation_within_5_degrees'] and not result['direction_within_30_degrees']
    values['status'] = 'recovered'
    result = development.errors(values, truth)
    assert result['rotation_within_5_degrees'] and result['direction_within_30_degrees']


def test_unavailable_estimate_stays_in_denominator():
    truth = np.eye(3), np.array([1., 0, 0]), True
    good = development.errors({'status': 'recovered', 'relative_rotation': np.eye(3)}, truth)
    bad = development.errors({'status': 'unrecoverable'}, truth)
    rows = []
    for status, values in [('recovered', good), ('unrecoverable', bad)]:
        rows.append({'group_id': 'same-scene', 'intrinsics_condition': 'known_intrinsics',
            'control': {'status': status}, 'candidate': {'status': status},
            'assessment': {name: {'control': values, 'candidate': values, 'candidate_segments': []}
                           for name in development.POLICY['pose_axis_sensitivities']}})
    summary = development.aggregate(rows)['known_intrinsics']
    assert summary['scene_groups'] == 1 and summary['window_observations'] == 2
    assert summary['candidate']['whole_window_recovery_fraction'] == .5
    assert summary['pose_axis_sensitivities']['published_c2w']['candidate']['rotation_success_all_windows'] == .5


def test_private_output_is_immutable_and_link_or_fifo_input_rejected(tmp_path):
    tmp_path.chmod(0o700)
    path = tmp_path / 'report.json'
    development.write(path, {'status': 'completed', 'qualified': False})
    assert path.stat().st_mode & 0o777 == 0o600
    assert development.private_json(path)[0]['qualified'] is False
    with pytest.raises(FileExistsError): development.write(path, {'status': 'replacement'})
    path.chmod(0o644)
    with pytest.raises(ValueError): development.private_json(path)
    link = tmp_path / 'link.json'; link.symlink_to(path)
    with pytest.raises(ValueError): development.private_json(link)
    fifo = tmp_path / 'fifo'; os.mkfifo(fifo, 0o600)
    with pytest.raises(ValueError): development.private_json(fifo)


def test_changed_frozen_plan_is_rejected_before_any_dataset_open(tmp_path, monkeypatch):
    tmp_path.chmod(0o700)
    frozen = {'schema_version': 'tampered', 'dataset_root': str(tmp_path),
              'import_id': 'a' * 64, 'expected_manifest_digest': 'b' * 64}
    path = tmp_path / 'plan.json'; development.write(path, frozen)
    monkeypatch.setattr(development, 'plan', lambda *_: {'schema_version': 'expected'})
    from ml.ltx_lab import kubric_validation_scope
    monkeypatch.setattr(kubric_validation_scope, 'prepare', lambda *_a, **_kw: pytest.fail('dataset opened'))
    with pytest.raises(ValueError, match='CAMERA_DEVELOPMENT_PLAN_CHANGED'):
        development.run(path, tmp_path / 'output.json')
    assert not (tmp_path / 'output.json').exists()


def test_decode_failure_keeps_all_scheduled_segment_denominators(tmp_path, monkeypatch):
    from ml.ltx_lab import kubric_evaluation
    monkeypatch.setattr(kubric_evaluation, '_frames', lambda *_: (_ for _ in ()).throw(ValueError('decode')))
    k = np.repeat(np.array([[100., 0, 64.], [0, 100., 64.], [0, 0, 1.]])[None], 60, axis=0)
    e = np.repeat(np.eye(4)[None], 60, axis=0)
    e[:, 2, 3] = 5.; e[:, 0, 3] = np.arange(60) * .1
    np.savez(tmp_path / 'pose.npz', intrinsics=k, extrinsics=e)
    values = development.assess(tmp_path, {'video': 'failed.mp4', 'pose': 'pose.npz',
        'sample_id': 'sample', 'group_id': 'one-scene', 'width': 128, 'height': 128})
    assert len(values) == 4
    assert [len(v['candidate']['segments']) for v in values] == [4, 4, 12, 12]
    summary = development.aggregate(values)
    for condition in development.POLICY['intrinsics_conditions']:
        for convention in development.POLICY['pose_axis_sensitivities']:
            result = summary[condition]['pose_axis_sensitivities'][convention]['candidate_segment_direction']
            assert result['observations'] == 16 and result['within_30_degrees'] == 0


def test_source_pin_binds_executed_module_location(monkeypatch):
    from ml.ltx_lab import kubric_evaluation
    monkeypatch.setattr(kubric_evaluation, '__file__', '/unrelated/kubric_evaluation.py')
    with pytest.raises(ValueError, match='CAMERA_IMPORTED_SOURCE_CHANGED'):
        development.assert_imported_sources()


def test_fatal_comparison_preserves_partial_observations_and_cleanup(tmp_path, monkeypatch):
    from contextlib import contextmanager
    from ml.ltx_lab import kubric_validation_scope
    tmp_path.chmod(0o700); snapshot = tmp_path / 'snapshot'
    frozen = {'dataset_root': str(tmp_path), 'import_id': 'a' * 64,
        'expected_manifest_digest': 'b' * 64, 'source_sha256': {}}
    plan = tmp_path / 'plan.json'; development.write(plan, frozen)
    monkeypatch.setattr(development, 'plan', lambda *_: frozen)
    @contextmanager
    def prepared(*_a, **_kw):
        snapshot.mkdir()
        try:
            yield {'assessment_root': snapshot, 'selected_records': list(range(240)),
                   'input_scope': {'selected_validation_records': 240}}
        finally: snapshot.rmdir()
    def assess(_root, row):
        if row >= 2: raise ValueError('injected_after_two_records')
        return [{'retained_observation': row}]
    monkeypatch.setattr(kubric_validation_scope, 'prepare', prepared)
    monkeypatch.setattr(development, 'assess', assess)
    output = tmp_path / 'failed.json'
    with pytest.raises(ValueError, match='injected_after_two_records'):
        development.run(plan, output)
    result = json.loads(output.read_text())
    assert result['status'] == 'failed' and len(result['raw_records']) == 2
    assert result['snapshot_cleanup_completed'] is True
    assert result['input_scope']['selected_validation_records'] == 240
