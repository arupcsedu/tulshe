import math

import pytest

np = pytest.importorskip('numpy')
cv2 = pytest.importorskip('cv2')

from . import kubric_temporal_evaluation as ev


WIDTH, HEIGHT = 576, 384
K = np.array([[460., 0, WIDTH / 2], [0, 460., HEIGHT / 2], [0, 0, 1]])


def yaw(degrees):
    a = math.radians(degrees)
    return np.array([[math.cos(a), 0, math.sin(a)], [0, 1, 0],
                     [-math.sin(a), 0, math.cos(a)]])


def points(depth_varies=True):
    rng = np.random.default_rng(23)
    # Independent original 3D points, not a dataset or copied source sequence.
    x = rng.uniform(-2.9, 2.9, (216, 3))
    x[:, 2] = rng.uniform(5.5, 10.5, len(x)) if depth_varies else 7.
    return x


def projected(x, k=K):
    pix = x @ k.T
    return pix[:, :2] / pix[:, 2:]


def correspondence(shift=(0., 0., 0.), rotation=None, *, planar=False, last_k=K):
    x = points(not planar); rotation = np.eye(3) if rotation is None else rotation
    a, b = projected(x), projected((x - shift) @ rotation.T, last_k)
    keep = ((a > 10).all(axis=1) & (a < [WIDTH-10, HEIGHT-10]).all(axis=1)
        & (b > 10).all(axis=1) & (b < [WIDTH-10, HEIGHT-10]).all(axis=1))
    return a[keep], b[keep]


def texture():
    raw = np.random.default_rng(84).integers(30, 225, (HEIGHT, WIDTH), np.uint8)
    return cv2.GaussianBlur(raw, (3, 3), .65)


def pixel_rotations(angles):
    first = texture()
    return [cv2.warpPerspective(first, K @ yaw(a) @ np.linalg.inv(K),
                               (WIDTH, HEIGHT)) for a in angles]


def pixel_translation():
    # A new synthetic nonplanar static point scene, viewed by a translating
    # optical camera. Persistent independently textured markers keep identity.
    rng = np.random.default_rng(111)
    u, v = np.meshgrid(np.arange(35, WIDTH-35, 22), np.arange(35, HEIGHT-35, 22))
    depth = rng.uniform(4., 12., len(u.ravel()))
    cloud = np.c_[(u.ravel() - K[0, 2]) * depth / K[0, 0],
                  (v.ravel() - K[1, 2]) * depth / K[1, 1], depth]
    patches = rng.integers(50, 240, (len(cloud), 7, 7), dtype=np.uint8)
    frames = []
    for displacement in np.linspace(0, .48, 17):
        f = np.full((HEIGHT, WIDTH), 15, np.uint8)
        for (x, y), patch in zip(projected(cloud - [displacement, 0, 0]), patches):
            x, y = round(x), round(y)
            if 4 <= x < WIDTH-4 and 4 <= y < HEIGHT-4: f[y-3:y+4, x-3:x+4] = patch
        frames.append(f)
    return frames


def test_analytic_rightward_camera_translation_preserves_camera_not_image_sign():
    a, b = correspondence((.45, 0, 0))
    result = ev.estimate_tracks(a, b, K, K, (WIDTH, HEIGHT))
    assert result['status'] == 'recovered', result
    assert result['geometry_branch'] == 'essential_rigid_conditional'
    direction = np.array(result['camera_displacement_direction_in_initial_frame'])
    assert np.dot(direction, [1, 0, 0]) > math.cos(math.radians(5))
    assert np.median(b[:, 0] - a[:, 0]) < 0  # image moves opposite the camera
    assert ev._angle(np.array(result['relative_rotation'])) < .5
    assert result['qualified'] is False


@pytest.mark.parametrize('shift', [(0, .4, 0), (0, 0, .6), (-.45, 0, 0)])
def test_analytic_nonplanar_camera_translation_directions(shift):
    a, b = correspondence(shift)
    result = ev.estimate_tracks(a, b, K, K, (WIDTH, HEIGHT))
    assert result['status'] == 'recovered', result
    estimated = np.array(result['camera_displacement_direction_in_initial_frame'])
    expected = np.array(shift) / np.linalg.norm(shift)
    assert float(np.dot(expected, estimated)) > math.cos(math.radians(5))


@pytest.mark.parametrize('degrees', [-3., 3.])
def test_analytic_pure_rotation_does_not_require_fictitious_translation(degrees):
    a, b = correspondence(rotation=yaw(degrees))
    result = ev.estimate_tracks(a, b, K, K, (WIDTH, HEIGHT))
    assert result['status'] == 'recovered', result
    assert result['geometry_branch'] == 'bearing_rotation_consistent'
    assert ev._angle(np.array(result['relative_rotation']) @ yaw(degrees).T) < .01
    assert result['camera_displacement_direction_in_initial_frame'] is None
    assert result['translation_observable'] is False


def test_planar_translation_does_not_claim_recoverable_camera_depth():
    a, b = correspondence((.8, 0, 0), planar=True)
    result = ev.estimate_tracks(a, b, K, K, (WIDTH, HEIGHT))
    assert result['status'] == 'ambiguous', result
    assert result['reason'] == 'planar_or_focal_geometry_ambiguous'
    assert result['camera_displacement_direction_in_initial_frame'] is None


def test_low_parallax_cannot_become_a_metric_trajectory():
    a, b = correspondence((.00001, 0, 0))
    result = ev.estimate_tracks(a, b, K, K, (WIDTH, HEIGHT))
    assert result['camera_displacement_direction_in_initial_frame'] is None
    assert result['translation_observable'] is False
    assert result['qualified'] is False


def test_known_focal_change_normalizes_each_frame_separately():
    changed = K.copy(); changed[0, 0] *= 1.06; changed[1, 1] *= 1.06
    a, b = correspondence(last_k=changed)
    result = ev.estimate_tracks(a, b, K, changed, (WIDTH, HEIGHT))
    assert result['status'] == 'recovered', result
    assert result['geometry_branch'] == 'intrinsics_change_consistent'
    assert result['median_raw_flow_pixels'] > 2
    assert result['median_normalized_flow_pixels'] < 1e-7
    assert result['camera_displacement_direction_in_initial_frame'] is None


def test_unknown_focal_or_wrong_constant_k_never_grants_camera_qualification():
    changed = K.copy(); changed[0, 0] *= 1.06; changed[1, 1] *= 1.06
    a, b = correspondence(last_k=changed)
    result = ev.estimate_tracks(a, b, K, K, (WIDTH, HEIGHT), intrinsics_known=False)
    assert result['status'] == 'ambiguous'
    assert result['reason'] == 'unknown_intrinsics_camera_focal_ambiguity'
    assert result['predicted_motion'] is None
    assert result['qualified'] is False


def test_dominant_moving_rigid_foreground_is_not_verified_as_background():
    a, moving = correspondence((.45, 0, 0))
    b = moving.copy(); b[::6] = a[::6]
    result = ev.estimate_tracks(a, b, K, K, (WIDTH, HEIGHT))
    # Observationally ambiguous: a rigid foreground may explain a majority.
    # A good numerical fit cannot establish that its support is background.
    assert result['background_assignment_verified'] is False
    assert result['qualified'] is False


def test_stationary_texture_has_real_tracked_static_support():
    first = texture()
    result = ev.recover_sequence([first.copy() for _ in range(17)], K)
    assert result['status'] == 'recovered', result
    assert result['predicted_motion'] == 'static'
    assert result['scheduled_segments'] == result['recovered_segments'] == 4
    for segment in result['segments']:
        assert segment['initial_corners'] <= 216
        assert segment['required_track_lifetime_steps'] == 4
        assert len(segment['survivors_per_step']) == 4
        assert segment['first_support']['grid_cells'] >= 6
        assert segment['last_support']['grid_cells'] >= 6


def test_small_moving_foreground_does_not_erase_stationary_background():
    first = texture(); frames = []
    for index in range(17):
        f = first.copy()
        f[155:205, 230:300] = np.roll(first[155:205, 230:300], index, axis=1)
        frames.append(f)
    result = ev.recover_sequence(frames, K)
    assert result['status'] == 'recovered', result
    assert result['predicted_motion'] == 'static'
    assert result['background_assignment_verified'] is False


def test_pixel_pure_rotation_tracks_every_intermediate_frame():
    result = ev.recover_sequence(pixel_rotations(np.linspace(0, 6, 17)), K)
    assert result['status'] == 'recovered', result
    assert result['predicted_motion'] == 'moving'
    assert ev._angle(np.array(result['relative_rotation']) @ yaw(6).T) < .35
    assert result['cumulative_rotation_travel_degrees'] > 5.5
    assert result['camera_displacement_direction_in_initial_frame'] is None
    assert result['metric_translation_trajectory'] is None
    assert result['world_camera_type'] is None


def test_pixel_nonplanar_translation_recovers_segment_camera_directions():
    result = ev.recover_sequence(pixel_translation(), K)
    assert result['status'] == 'recovered', result
    assert result['predicted_motion'] == 'moving'
    for segment in result['segments']:
        direction = segment['camera_displacement_direction_in_initial_frame']
        assert direction is not None, segment
        assert direction[0] > math.cos(math.radians(15))
    assert result['camera_displacement_direction_in_initial_frame'] is None
    assert result['metric_translation_trajectory'] is None


def test_49_frame_window_retains_twelve_fixed_segments():
    first = texture()
    result = ev.recover_sequence([first.copy() for _ in range(49)], K)
    assert result['status'] == 'recovered'
    assert [(x['start_frame'], x['end_frame']) for x in result['segments']] == [(i, i+4) for i in range(0, 48, 4)]


def test_returning_pixel_camera_path_stays_moving_with_zero_net_rotation():
    angles = np.sin(np.linspace(0, 2 * math.pi, 17)) * 3
    result = ev.recover_sequence(pixel_rotations(angles), K)
    assert result['status'] == 'recovered', result
    assert result['predicted_motion'] == 'moving'
    assert ev._angle(np.array(result['relative_rotation'])) < .4
    assert result['cumulative_rotation_travel_degrees'] > 10.


def test_return_within_every_segment_cannot_become_static():
    angles = np.sin(np.arange(17) * math.pi / 2) * 1.
    result = ev.recover_sequence(pixel_rotations(angles), K)
    assert result['predicted_motion'] is None
    assert result['status'] == 'unrecoverable'
    assert all(s['reason'] == 'returning_or_subsegment_image_motion' for s in result['segments'])


def test_pixel_focal_zoom_known_k_retains_no_translation():
    first = texture(); ks = []; frames = []
    for ratio in np.linspace(1, 1.12, 17):
        k = K.copy(); k[0, 0] *= ratio; k[1, 1] *= ratio
        ks.append(k); frames.append(cv2.warpPerspective(first, k @ np.linalg.inv(K), (WIDTH, HEIGHT)))
    result = ev.recover_sequence(frames, np.array(ks))
    assert result['status'] == 'recovered', result
    assert result['predicted_motion'] == 'moving'
    assert all(x['geometry_branch'] == 'intrinsics_change_consistent' for x in result['segments'])
    assert all(x['camera_displacement_direction_in_initial_frame'] is None for x in result['segments'])
    unknown = ev.recover_sequence(frames, K, intrinsics_known=False)
    assert unknown['status'] != 'recovered'
    assert unknown['predicted_motion'] is None
    assert all(x['status'] == 'ambiguous' for x in unknown['segments'])


def test_featureless_sequence_keeps_every_failure_in_denominator():
    frames = [np.zeros((HEIGHT, WIDTH), np.uint8) for _ in range(49)]
    result = ev.recover_sequence(frames, K)
    assert result['scheduled_segments'] == len(result['segments']) == 12
    assert result['recovered_segments'] == 0
    assert result['relative_rotation'] is None
    assert result['predicted_motion'] is None
    assert all(x['reason'] == 'insufficient_track_survivors' for x in result['segments'])


def test_occluded_middle_frame_breaks_segment_not_replaced_by_endpoint_pair():
    first = texture(); frames = [first.copy() for _ in range(17)]
    frames[2] = np.zeros_like(first)
    result = ev.recover_sequence(frames, K)
    assert len(result['segments']) == 4
    assert result['segments'][0]['status'] != 'recovered'
    assert result['recovered_segments'] == 3
    assert result['relative_rotation'] is None
    assert result['status'] == 'partial'


@pytest.mark.parametrize('frames', [[], [np.zeros((40, 40), np.uint8)] * 16,
    [np.zeros((40, 40, 3), np.uint8)] * 17,
    [np.zeros((40, 40), np.float32)] * 17,
    [np.zeros((2049, 40), np.uint8)] * 17])
def test_invalid_sequences_fail_without_synthetic_success(frames):
    result = ev.recover_sequence(frames, K)
    assert result['status'] == 'unrecoverable'
    assert result['qualified'] is False


@pytest.mark.parametrize('k', [np.zeros((3, 3)), np.full((3, 3), np.nan),
    np.eye(4), np.array([[-1., 0, 10], [0, 100, 10], [0, 0, 1]])])
def test_bad_intrinsics_are_rejected(k):
    a, b = correspondence()
    assert ev.estimate_tracks(a, b, k, K, (WIDTH, HEIGHT))['reason'] == 'invalid_intrinsics'


def test_tracks_require_support_in_both_frames():
    a, b = correspondence()
    b = b / 10 + [200, 120]
    result = ev.estimate_tracks(a, b, K, K, (WIDTH, HEIGHT))
    assert result['status'] == 'unrecoverable'
    assert result['reason'] == 'tracks_not_distributed_in_both_frames'


def test_policy_and_parallel_recovery_are_deterministic():
    from concurrent.futures import ThreadPoolExecutor
    a, b = correspondence((.45, 0, 0))
    with ThreadPoolExecutor(max_workers=3) as pool:
        rows = list(pool.map(lambda _: ev.estimate_tracks(a, b, K, K, (WIDTH, HEIGHT)), range(3)))
    assert rows[0] == rows[1] == rows[2]
    assert len(ev.policy_digest()) == 64


def test_recovery_api_has_no_truth_or_desired_command_arguments():
    import inspect
    signature = inspect.signature(ev.recover_sequence)
    assert set(signature.parameters) == {'frames', 'intrinsics', 'intrinsics_known', 'seed'}
