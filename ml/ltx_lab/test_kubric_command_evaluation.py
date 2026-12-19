"""Frozen prospective CPU controls; no dataset or native model is opened."""
import math

import cv2
import numpy as np
import pytest

from . import kubric_command_evaluation as candidate

K = np.array([[320., 0, 256], [0, 320., 192], [0, 0, 1.]])
SIZE = (512, 384)


def project(points, rotation=None, center=None, intrinsics=K):
    rotation = np.eye(3) if rotation is None else rotation
    center = np.zeros(3) if center is None else np.asarray(center)
    camera = (points - center) @ rotation
    pixels = camera @ intrinsics.T
    return pixels[:, :2] / pixels[:, 2:]


def point_control(*, axis=None, angle=0., center=None, focal=1., foreground=False):
    rng = np.random.default_rng(191219)
    x, y = np.meshgrid(np.linspace(40, 472, 12), np.linspace(30, 354, 12))
    first = np.c_[x.ravel(), y.ravel()]
    depth = rng.uniform(5, 14, len(first))
    world = np.c_[(first[:, 0]-256)/320*depth, (first[:, 1]-192)/320*depth, depth]
    vector = np.zeros(3)
    if axis is not None: vector[axis] = math.radians(angle)
    rotation = cv2.Rodrigues(vector)[0]
    last_k = K.copy(); last_k[0, 0] *= focal; last_k[1, 1] *= focal
    last = project(world, rotation, center, last_k)
    if foreground:
        inside = (first[:, 0] > 150) & (first[:, 0] < 362) & (first[:, 1] > 100) & (first[:, 1] < 284)
        last[inside, 0] += 24
    valid = (last[:, 0] > 3) & (last[:, 0] < 509) & (last[:, 1] > 3) & (last[:, 1] < 381)
    return first[valid], last[valid], last_k, rotation


def use_points(monkeypatch, a, b):
    monkeypatch.setattr(candidate, '_matches', lambda *_: (a, b, {'control': 'analytic-pinhole'}))


@pytest.mark.parametrize('axis,angle,label', [(0, 3., 'pitch_up'), (0, -3., 'pitch_down'),
    (1, 4., 'yaw_right'), (1, -4., 'yaw_left'), (2, 5., 'roll_clockwise'), (2, -5., 'roll_counterclockwise')])
def test_independent_optical_rotation_sign_controls(monkeypatch, axis, angle, label):
    a, b, kb, rotation = point_control(axis=axis, angle=angle)
    use_points(monkeypatch, a, b)
    frame = np.zeros((384, 512), np.uint8)
    result = candidate.recover_pair(frame, frame, K, kb)
    assert result['status'] == 'recovered', result
    assert candidate.rotation_angle(np.asarray(result['relative_rotation']) @ rotation) < .05
    assert result['conditional_command']['class'] == label
    assert not result['background_assignment_verified'] and not result['camera_command_qualified']


@pytest.mark.parametrize('center,label', [([.3, 0, 0], 'truck_right'), ([-.3, 0, 0], 'truck_left'),
    ([0, .3, 0], 'elevate_down'), ([0, -.3, 0], 'elevate_up'),
    ([0, 0, .4], 'dolly_forward'), ([0, 0, -.4], 'dolly_backward')])
def test_independent_translation_direction_controls(monkeypatch, center, label):
    a, b, kb, _ = point_control(center=center); use_points(monkeypatch, a, b)
    frame = np.zeros((384, 512), np.uint8)
    result = candidate.recover_pair(frame, frame, K, kb)
    assert result['status'] == 'recovered', result
    assert candidate.direction_angle(result['camera_displacement_direction_in_initial_frame'], center) < .1
    assert result['conditional_command']['class'] == label


@pytest.mark.parametrize('focal,label', [(1.10, 'declared_focal_increase'), (.90, 'declared_focal_decrease')])
def test_known_focal_change_is_separate_from_camera_displacement(monkeypatch, focal, label):
    a, b, kb, _ = point_control(focal=focal); use_points(monkeypatch, a, b)
    frame = np.zeros((384, 512), np.uint8)
    result = candidate.recover_pair(frame, frame, K, kb)
    assert result['status'] == 'recovered' and result['conditional_command']['class'] == label
    assert result['camera_displacement_direction_in_initial_frame'] is None
    assert candidate.rotation_angle(np.asarray(result['relative_rotation'])) < .05


def test_unknown_intrinsics_never_supply_a_camera_command(monkeypatch):
    a, b, kb, _ = point_control(focal=1.1); use_points(monkeypatch, a, b)
    frame = np.zeros((384, 512), np.uint8)
    result = candidate.recover_pair(frame, frame, K, kb, intrinsics_known=False)
    assert result['status'] != 'recovered'
    assert result.get('relative_rotation') is None and result.get('conditional_command') is None


def test_foreground_conflict_abstains_instead_of_claiming_a_camera(monkeypatch):
    a, b, kb, _ = point_control(foreground=True); use_points(monkeypatch, a, b)
    frame = np.zeros((384, 512), np.uint8)
    result = candidate.recover_pair(frame, frame, K, kb)
    # The central moving object is a minority. It may be rejected as outliers;
    # even then background identity is not promoted to an established fact.
    assert not result['background_assignment_verified'] and not result['camera_command_qualified']
    assert result.get('conditional_command', {}) in (None, {'class': 'stationary_bearings'})


def textured_frame(seed=711):
    rng = np.random.default_rng(seed)
    frame = rng.integers(0, 256, (384, 512), np.uint8)
    return cv2.GaussianBlur(frame, (3, 3), .6)


def test_actual_descriptor_path_recovers_stationary_and_pure_rotation():
    frame = textured_frame(); rotation = cv2.Rodrigues(np.array([0., math.radians(3), 0.]))[0]
    last = cv2.warpPerspective(frame, K @ rotation.T @ np.linalg.inv(K), SIZE)
    for image in [frame, last]:
        result = candidate.recover_pair(frame, image, K, K)
        assert result['status'] == 'recovered', result
    assert result['conditional_command']['class'] == 'yaw_right'
    assert candidate.rotation_angle(np.asarray(result['relative_rotation']) @ rotation) < .3


def test_returning_rotation_midpoint_does_not_become_static_window():
    frame = textured_frame(); rotation = cv2.Rodrigues(np.array([0., math.radians(3), 0.]))[0]
    frames = [frame.copy() for _ in range(17)]
    frames[8] = cv2.warpPerspective(frame, K @ rotation.T @ np.linalg.inv(K), SIZE)
    result = candidate.recover_sequence(frames, K)
    assert result['reason'] == 'returning_or_nonmonotone_path'
    assert result['conditional_command'] is None and result['metric_trajectory'] is None


@pytest.mark.parametrize('frame', [np.zeros((384, 512), np.uint8), np.zeros((384, 512), np.float32),
    np.zeros((8, 8), np.uint8), np.zeros((64, 64, 3), np.uint8)])
def test_featureless_or_invalid_pixels_fail_closed(frame):
    result = candidate.recover_pair(frame, frame, K, K)
    assert result['status'] == 'unrecoverable'
    assert result['conditional_command'] is None


@pytest.mark.parametrize('seed', [None, True, '1', -1, 2**31-1])
def test_invalid_sequence_options_are_bounded(seed):
    result = candidate.recover_sequence([np.zeros((64, 64), np.uint8)] * 17, K, seed=seed)
    assert result['status'] == 'unrecoverable'


def test_no_truth_pose_world_trajectory_or_background_claim_is_in_the_recovery_contract():
    import inspect
    assert set(inspect.signature(candidate.recover_sequence).parameters) == {
        'frames', 'intrinsics', 'intrinsics_known', 'seed', 'include_correspondences'}
    assert candidate.POLICY['translation_aggregation'] == 'none;endpoint-unit-direction-only'
    assert candidate.POLICY['qualified'] is False


@pytest.mark.parametrize('center', [[.3, 0, 0], [0, 0, -.4]])
def test_known_focal_plus_translation_remains_a_compound_command(monkeypatch, center):
    a, b, kb, _ = point_control(center=center, focal=1.1); use_points(monkeypatch, a, b)
    frame = np.zeros((384, 512), np.uint8)
    result = candidate.recover_pair(frame, frame, K.tolist(), kb.tolist())
    assert result['status'] == 'recovered', result
    assert result['conditional_command']['class'] == 'compound_focal_and_camera'
    assert candidate.direction_angle(result['camera_displacement_direction_in_initial_frame'], center) < .1


def test_source_axis_audit_is_independent_of_recovery_and_never_selects_a_hypothesis():
    from tools.ltx_camera_v3 import axis_audit
    a, _, _, _ = point_control()
    depth = np.random.default_rng(456).uniform(5, 14, len(a))
    initial = np.eye(4); initial[:3, 3] = [1, 2, 3]
    final = initial.copy(); final[:3, :3] = cv2.Rodrigues(np.array([.025, .05, .01]))[0]
    final[:3, 3] += [.2, .1, .2]
    world = np.c_[(a[:, 0]-256)/320*depth, (a[:, 1]-192)/320*depth, depth] + initial[:3, 3]
    b = project(world, final[:3, :3], final[:3, 3])
    result = axis_audit({'first': a.tolist(), 'last': b.tolist()}, [K, K], [initial, final], 2)
    assert result['hypotheses']['published_c2w']['median_pixels'] < 1e-8
    assert result['hypotheses']['blender_to_optical_hypothesis']['median_pixels'] > 1.
    assert result['selected_convention'] is None and not result['archive_axis_contract_verified']


def report_fixture():
    rows = []
    for scene in range(15):
        for camera in range(16):
            for frames in [17, 49]:
                for condition in ['known_intrinsics', 'assumed_intrinsics']:
                    rows.append({'sample_id': f'scn{scene:05d}-cam{camera:02d}', 'group_id': f'scn{scene:05d}',
                        'frame_count': frames, 'intrinsics_condition': condition,
                        'candidate': {}, 'truth': {'primary_camera_command': None}})
    return {'schema_version': 'kubric-camera-command-evaluation-v3', 'status': 'completed',
        'method_id': candidate.METHOD, 'policy_digest': candidate.policy_digest(),
        'dataset_manifest_digest': 'a'*64, 'source_sha256': {'fixture.py': 'b'*64},
        'controls': {'cases': 28, 'passed': 28, 'failed': 0, 'frozen_policy_sha256': candidate.policy_digest()},
        'validation': {'records': rows}}


def test_registration_adapter_recomputes_denominators_and_rejects_boolean_promotion():
    report = report_fixture(); report['qualified'] = True
    for row in report['validation']['records']:
        row['candidate']['camera_command'] = {'class': 'claimed_world_orbit'}
        row['truth']['primary_camera_command'] = {'class': 'claimed_world_orbit'}
    result = candidate.qualification_for_registration(report)
    assert not result['qualified'] and result['scope'] == 'primary-camera-command'
    assert result['derived_metrics']['known_intrinsics']['correct'] == 480
    assert 'independently_identified_background' in result['blockers']
    assert 'fresh_generated_unknown_intrinsics_assessment' in result['blockers']


@pytest.mark.parametrize('mutation', ['missing', 'duplicate', 'boolean-control'])
def test_registration_requires_complete_hash_bound_control_and_observation_contract(mutation):
    report = report_fixture()
    if mutation == 'missing': report['validation']['records'].pop()
    elif mutation == 'duplicate': report['validation']['records'][-1] = report['validation']['records'][0]
    else: report['controls']['passed'] = True
    with pytest.raises(ValueError, match='CAMERA_REPORT_'):
        candidate.qualification_for_registration(report)
