import math
import pytest
try:
    import numpy as np
    import cv2
except ImportError:
    np = cv2 = None

from . import kubric_evaluation as ev


@pytest.fixture
def vision():
    if cv2 is None or np is None: pytest.skip('optional CPU evaluator environment')
    return np, cv2


def test_blank_images_fail_instead_of_becoming_static(vision):
    np, _ = vision
    frame = np.zeros((384, 576), np.uint8)
    result = ev.recover_pair(frame, frame, np.eye(3), np.eye(3))
    assert result['status'] == 'unrecoverable'
    assert result['reason'] == 'insufficient_features'
    assert result['predicted_motion'] is None


def test_textured_identical_images_static(vision):
    np, _ = vision
    frame = np.random.default_rng(1729).integers(0, 256, size=(384, 576), dtype=np.uint8)
    result = ev.recover_pair(frame, frame.copy(), np.eye(3), np.eye(3))
    assert result['status'] == 'recovered'
    assert result['predicted_motion'] == 'static'
    assert result['static_fraction'] == 1


def test_small_moving_foreground_does_not_create_camera_motion(vision):
    np, _ = vision
    frame = np.random.default_rng(1729).integers(0, 256, size=(384, 576), dtype=np.uint8)
    changed = frame.copy(); changed[140:220, 200:280] = np.roll(frame[140:220, 200:280], 10, axis=1)
    result = ev.recover_pair(frame, changed, np.eye(3), np.eye(3))
    assert result['predicted_motion'] == 'static'
    assert result['feature_grid_cells'] == 9


def test_whole_image_motion_is_not_static(vision):
    np, cv2 = vision
    frame = np.random.default_rng(1729).integers(0, 256, size=(384, 576), dtype=np.uint8)
    moved = cv2.warpAffine(frame, np.array([[1., 0., 8.], [0., 1., 4.]]), (576, 384))
    k = np.array([[460., 0, 288], [0, 460., 192], [0, 0, 1]])
    result = ev.recover_pair(frame, moved, k, k)
    assert result['predicted_motion'] != 'static'


def test_parallel_cpu_recovery_is_reproducible(vision):
    from concurrent.futures import ThreadPoolExecutor
    np, cv2 = vision
    frame = np.random.default_rng(1729).integers(0, 256, size=(384, 576), dtype=np.uint8)
    moved = cv2.warpAffine(frame, np.array([[1., 0., 8.], [0., 1., 4.]]), (576, 384))
    k = np.array([[460., 0, 288], [0, 460., 192], [0, 0, 1]])
    with ThreadPoolExecutor(max_workers=3) as pool:
        rows = list(pool.map(lambda _: ev.recover_pair(frame, moved, k, k, seed=1729), range(3)))
    assert rows[0] == rows[1] == rows[2]


def test_pose_truth_uses_relative_camera_frame(vision):
    np, _ = vision
    k = np.tile(np.eye(3), (60, 1, 1)); e = np.tile(np.eye(4), (60, 1, 1))
    e[:, 0, 3] = np.linspace(10, 11, 60)
    result = ev._truth(k, e, 49)
    assert result['motion'] == 'moving'
    assert result['rotation_degrees'] == 0
    assert result['camera_displacement_direction_in_initial_frame'][0] > 0
    assert result['focal_changed'] is False
    e[:, 0, 3] = 10; k[:, 0, 0] = np.linspace(400, 500, 60)
    result = ev._truth(k, e, 49)
    assert result['focal_changed'] is True
    assert result['motion'] == 'moving'


def test_direction_angle_preserves_sign(vision):
    np, _ = vision
    assert ev._angle(np.array([1, 0, 0]), np.array([-1, 0, 0])) == 180
    assert ev._angle(np.zeros(3), np.ones(3)) is None
    assert ev._rotation_angle(np.eye(3)) == 0


def test_camera_type_uses_expected_world_directions(vision):
    np, _ = vision
    first = np.array([10, 0, 0]); last = first + np.array([0, 1, 0])
    result = ev._camera_type_direction(last - first, first, last)
    assert result['class'] == 'orbit'
    assert result['azimuth_sign'] == 1
    result = ev._camera_type_direction(np.array([-1, 0, 0]), first, last)
    assert result['class'] == 'radial'
    assert result['radial_sign'] == -1


def test_failures_remain_in_summary_denominator():
    base = {'group_id': 'scene1', 'ground_truth_motion': 'moving', 'motion_correct': True,
        'pose_correct': True, 'type_direction_correct': True, 'focal_changed': False,
        'recovered': {'status': 'recovered', 'reason': None, 'predicted_motion': 'moving'}}
    failure = {**base, 'motion_correct': False, 'pose_correct': False, 'type_direction_correct': False,
        'recovered': {'status': 'unrecoverable', 'reason': 'insufficient_features', 'predicted_motion': None}}
    result = ev.summary([base, failure])
    assert result['n_evaluations'] == 2
    assert result['coverage'] == result['motion_accuracy'] == result['pose_success'] == .5
    assert result['scene_clustered_95_intervals'] == {}
    assert result['failure_reasons']['insufficient_features'] == 1


def test_grid_support_requires_multiple_regions():
    assert ev._coverage([(10, 10), (20, 20), (30, 30)], 576, 384) == 1
    assert ev._coverage([(10, 10), (560, 10), (10, 370), (560, 370)], 576, 384) == 4


def test_returning_to_start_does_not_erase_camera_motion(vision):
    np, _ = vision
    k = np.tile(np.eye(3), (60, 1, 1)); e = np.tile(np.eye(4), (60, 1, 1))
    e[:, 0, 3] = 10
    e[1:16, 1, 3] = np.sin(np.linspace(0, math.pi, 15))
    result = ev._truth(k, e, 17)
    assert result['relative_displacement'] == 0
    assert result['motion'] == 'moving'


def test_decode_failures_become_failed_evaluations(vision, tmp_path, monkeypatch):
    np, _ = vision
    k = np.tile(np.eye(3), (60, 1, 1)); e = np.tile(np.eye(4), (60, 1, 1)); e[:, 0, 3] = 10
    np.savez(tmp_path / 'pose.npz', intrinsics=k, extrinsics=e)
    def fail(*args): raise ValueError('decode failed')
    monkeypatch.setattr(ev, '_frames', fail)
    result = ev.assess_record(tmp_path, {'video': 'corrupt.mp4', 'pose': 'pose.npz',
        'sample_id': 'one', 'group_id': 'group', 'width': 576, 'height': 384})
    assert len(result) == 4
    assert all(not row['pose_correct'] and not row['motion_correct'] for row in result)
    assert all(row['recovered']['reason'] == 'video_open_or_decode_failure' for row in result)
