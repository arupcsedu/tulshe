"""Opt-in CPU short-baseline camera diagnostic; never a release qualifier.

Recovery receives pixels and declared intrinsics only. Its optical coordinates
are x-right, y-down, z-forward. World-orbit labels and metric translation are
not outputs. Every scheduled segment is retained, including failures.
"""
from __future__ import annotations

import hashlib
import json
import math
import threading

METHOD = 'kubric-lk-short-baseline-optical-diagnostic-v2'
POLICY = {
    'windows': [17, 49], 'segment_stride': 4, 'seed': 1729,
    'grid_rows': 3, 'grid_columns': 3, 'corners_per_cell': 24,
    'corner_quality': .02, 'corner_minimum_distance': 7,
    'lk_window': 21, 'lk_levels': 3, 'lk_iterations': 30,
    'lk_epsilon': .01, 'maximum_forward_backward_pixels': .75,
    'maximum_lk_error': 25., 'frame_border': 3,
    'minimum_tracks': 32, 'minimum_grid_cells': 6,
    'minimum_hull_fraction': .20, 'static_pixel_threshold': .35,
    'static_fraction': .80, 'rotation_ransac_iterations': 128,
    'rotation_pixel_threshold': 1., 'rotation_minimum_fraction': .80,
    'moving_rotation_degrees': .1, 'essential_ransac_pixels': 1.5,
    'essential_probability': .999, 'essential_iterations': 2000,
    'maximum_positive_depth_in_baseline_units': 200.,
    'minimum_rigid_fraction': .65, 'minimum_parallax_pixels': .6,
    'homography_pixel_threshold': 1.5, 'planar_fraction': .90,
    'maximum_frame_pixels': 1048576, 'maximum_dimension': 2048,
    'coordinates': 'initial-optical-camera:x-right,y-down,z-forward',
    'translation_aggregation': 'none;unit-directions-only-per-segment',
    'subsegment_return': 'intermediate-LK-motion-above-static-threshold-prevents-static-label',
    'unknown_intrinsics': 'conditional-estimate-only;camera-status-ambiguous',
    'background_identity': 'unverified-even-with-distributed-rigid-support',
    'qualified': False,
}
_CV_LOCK = threading.RLock()
_CV_CONFIGURED = False


def _configure_cpu():
    import cv2
    global _CV_CONFIGURED
    with _CV_LOCK:
        if not _CV_CONFIGURED:
            cv2.setNumThreads(1); cv2.ocl.setUseOpenCL(False)
            _CV_CONFIGURED = True


def policy_digest():
    return hashlib.sha256(json.dumps(POLICY, sort_keys=True,
        separators=(',', ':'), allow_nan=False).encode()).hexdigest()


def _failure(reason, **extra):
    return {'status': 'unrecoverable', 'reason': reason, 'predicted_motion': None,
        'relative_rotation': None,
        'camera_displacement_direction_in_initial_frame': None,
        'background_assignment_verified': False, 'qualified': False, **extra}


def _angle(rotation):
    import numpy as np
    return math.degrees(math.acos(float(np.clip((np.trace(rotation) - 1) / 2, -1, 1))))


def _support(points, width, height):
    import cv2
    import numpy as np
    cells = {(min(2, max(0, int(x * 3 / width))),
              min(2, max(0, int(y * 3 / height)))) for x, y in points}
    hull = cv2.convexHull(np.asarray(points, np.float32)) if len(points) >= 3 else None
    fraction = float(cv2.contourArea(hull) / (width * height)) if hull is not None else 0.
    return {'grid_cells': len(cells), 'hull_fraction': fraction}


def _supported(points, width, height):
    support = _support(points, width, height)
    return (support['grid_cells'] >= POLICY['minimum_grid_cells']
        and support['hull_fraction'] >= POLICY['minimum_hull_fraction']), support


def _valid_k(value):
    import numpy as np
    try:
        k = np.asarray(value, dtype=np.float64)
        return (k.shape == (3, 3) and np.isfinite(k).all()
            and k[0, 0] > 0 and k[1, 1] > 0
            and np.allclose(k[2], [0, 0, 1], atol=1e-9)
            and abs(k[0, 1]) < 1e-8 and abs(k[1, 0]) < 1e-8
            and float(np.linalg.cond(k)) < 1e8)
    except (ValueError, TypeError, OverflowError, np.linalg.LinAlgError):
        return False


def _fit_rotation(a, b):
    import numpy as np
    u, _, vt = np.linalg.svd(b.T @ a)
    correction = np.eye(3); correction[2, 2] = np.linalg.det(u @ vt)
    return u @ correction @ vt


def _bearing_error(a, b, rotation):
    import numpy as np
    return np.arccos(np.clip(np.sum((a @ rotation.T) * b, axis=1), -1, 1))


def _rotation_model(a, b, focal, seed):
    import numpy as np
    generator = np.random.default_rng(seed)
    threshold = POLICY['rotation_pixel_threshold'] / focal
    best = np.zeros(len(a), dtype=bool)
    for _ in range(POLICY['rotation_ransac_iterations']):
        subset = generator.choice(len(a), 3, replace=False)
        rotation = _fit_rotation(a[subset], b[subset])
        mask = _bearing_error(a, b, rotation) <= threshold
        if int(mask.sum()) > int(best.sum()): best = mask
    if best.sum() >= 3:
        rotation = _fit_rotation(a[best], b[best])
        # Re-score after fitting; never report the stale hypothesis support.
        best = _bearing_error(a, b, rotation) <= threshold
        return rotation, best
    return np.eye(3), best


def estimate_tracks(first_points, last_points, k_first, k_last, image_size,
                    *, seed=1729, intrinsics_known=True):
    """Conditional rigid estimate from matched pixels, without any truth poses.

    image_size is (width, height). Unknown K must be marked explicitly even if
    a numerical assumed matrix is supplied. All non-static geometry remains
    conditional on the rigid support belonging to the background.
    """
    import cv2
    import numpy as np
    _configure_cpu()
    if type(intrinsics_known) is not bool or type(seed) is not int or not 0 <= seed <= 2**31-1:
        return _failure('invalid_options')
    if not _valid_k(k_first) or not _valid_k(k_last): return _failure('invalid_intrinsics')
    try:
        a = np.asarray(first_points, dtype=np.float64)
        b = np.asarray(last_points, dtype=np.float64)
        width, height = image_size
        valid = (a.ndim == 2 and a.shape[1:] == (2,) and b.shape == a.shape
            and len(a) <= 9 * POLICY['corners_per_cell']
            and np.isfinite(a).all() and np.isfinite(b).all()
            and type(width) is int and type(height) is int
            and 32 <= width <= POLICY['maximum_dimension']
            and 32 <= height <= POLICY['maximum_dimension']
            and width * height <= POLICY['maximum_frame_pixels'])
    except (ValueError, TypeError, OverflowError): valid = False
    if not valid: return _failure('invalid_tracks')
    if len(a) < POLICY['minimum_tracks']: return _failure('insufficient_tracks', tracks=len(a))
    if not ((a >= 0).all() and (b >= 0).all() and (a[:, 0] < width).all()
            and (b[:, 0] < width).all() and (a[:, 1] < height).all() and (b[:, 1] < height).all()):
        return _failure('tracks_outside_frame')
    ka = np.asarray(k_first, np.float64); kb = np.asarray(k_last, np.float64)
    counts = {'tracks': len(a), 'first_support': _support(a, width, height),
        'last_support': _support(b, width, height), 'intrinsics_known': intrinsics_known}
    if not (_supported(a, width, height)[0] and _supported(b, width, height)[0]):
        return _failure('tracks_not_distributed_in_both_frames', **counts)
    an = cv2.undistortPoints(a[:, None], ka, None).reshape(-1, 2)
    bn = cv2.undistortPoints(b[:, None], kb, None).reshape(-1, 2)
    rays_a = np.c_[an, np.ones(len(an))]; rays_b = np.c_[bn, np.ones(len(bn))]
    rays_a /= np.linalg.norm(rays_a, axis=1)[:, None]
    rays_b /= np.linalg.norm(rays_b, axis=1)[:, None]
    focal = float((ka[0, 0] + ka[1, 1] + kb[0, 0] + kb[1, 1]) / 4)
    normalized_flow = np.linalg.norm(bn - an, axis=1) * focal
    counts.update(median_raw_flow_pixels=float(np.median(np.linalg.norm(b - a, axis=1))),
        median_normalized_flow_pixels=float(np.median(normalized_flow)),
        stationary_bearing_fraction=float(np.mean(normalized_flow <= POLICY['static_pixel_threshold'])))
    focal_changed = not np.allclose(ka, kb, rtol=1e-5, atol=1e-6)

    def finish(result):
        result = {**counts, 'qualified': False, 'background_assignment_verified': False,
                  'intrinsics_changed': focal_changed, **result}
        if not intrinsics_known:
            result['conditional_status'] = result['status']
            result['conditional_reason'] = result.get('reason')
            result['status'] = 'ambiguous'; result['reason'] = 'unknown_intrinsics_camera_focal_ambiguity'
            result['conditional_predicted_motion'] = result.get('predicted_motion')
            result['predicted_motion'] = None
        return result

    if counts['stationary_bearing_fraction'] >= POLICY['static_fraction']:
        return finish({'status': 'recovered', 'reason': None,
            'predicted_motion': 'moving' if focal_changed else 'static',
            'geometry_branch': 'intrinsics_change_consistent' if focal_changed else 'stationary_bearings',
            'relative_rotation': np.eye(3).tolist(),
            'camera_displacement_direction_in_initial_frame': None,
            'translation_observable': False,
            'translation_limitation': 'Below image-motion threshold does not establish physically zero translation.'})
    rotation, rotation_mask = _rotation_model(rays_a, rays_b, focal, seed)
    counts['rotation_inliers'] = int(rotation_mask.sum())
    counts['rotation_inlier_fraction'] = float(rotation_mask.mean())
    if (rotation_mask.sum() >= POLICY['minimum_tracks']
            and rotation_mask.mean() >= POLICY['rotation_minimum_fraction']
            and _supported(a[rotation_mask], width, height)[0]
            and _supported(b[rotation_mask], width, height)[0]):
        angle = _angle(rotation)
        moving = angle >= POLICY['moving_rotation_degrees']
        return finish({'status': 'recovered' if moving else 'ambiguous',
            'reason': None if moving else 'low_parallax_below_rotation_threshold',
            'predicted_motion': 'moving' if moving else None,
            'geometry_branch': 'bearing_rotation_consistent',
            'relative_rotation': rotation.tolist(),
            'rotation_degrees': angle,
            'camera_displacement_direction_in_initial_frame': None,
            'translation_observable': False,
            'translation_limitation': 'Rotation-consistent bearings do not exclude small or planar translation.'})
    try:
        # OpenCV's RNG and thread controls are process-global: serialize seeded
        # geometry calls so parallel assessment cannot perturb these choices.
        with _CV_LOCK:
            cv2.setRNGSeed(seed)
            _, homography_mask = cv2.findHomography(a, b, cv2.RANSAC,
                POLICY['homography_pixel_threshold'], maxIters=POLICY['essential_iterations'])
            essential, mask = cv2.findEssentialMat(an, bn, np.eye(3), cv2.RANSAC,
                POLICY['essential_probability'], POLICY['essential_ransac_pixels'] / focal,
                maxIters=POLICY['essential_iterations'])
            if essential is None or essential.shape != (3, 3) or mask is None:
                return finish(_failure('essential_matrix_unavailable', **counts))
            rigid = mask.reshape(-1).astype(bool)
            counts['essential_inliers'] = int(rigid.sum())
            counts['homography_inlier_fraction'] = float(homography_mask.mean()) if homography_mask is not None else 0.
            if counts['homography_inlier_fraction'] >= POLICY['planar_fraction']:
                return finish(_failure('planar_or_focal_geometry_ambiguous', status='ambiguous', **counts))
            if (rigid.sum() < POLICY['minimum_tracks'] or rigid.mean() < POLICY['minimum_rigid_fraction']
                    or not _supported(a[rigid], width, height)[0]
                    or not _supported(b[rigid], width, height)[0]):
                return finish(_failure('insufficient_distributed_rigid_support', **counts))
            # OpenCV's default depth cutoff is only 50 unit baselines, which
            # can discard well-tracked short-baseline points as infinitely far.
            # This fixed unit-baseline cap is not a world-distance estimate;
            # independent angular-parallax/support gates still apply below.
            n, rotation, translation, positive, _ = cv2.recoverPose(essential, an, bn,
                np.eye(3), distanceThresh=POLICY['maximum_positive_depth_in_baseline_units'],
                mask=mask.copy())
    except cv2.error:
        return finish(_failure('opencv_geometry_failure', **counts))
    counts['positive_depth_inliers'] = int(n)
    positive = positive.reshape(-1).astype(bool)
    if (n < POLICY['minimum_tracks'] or n / len(a) < POLICY['minimum_rigid_fraction']
            or not _supported(a[positive], width, height)[0]
            or not _supported(b[positive], width, height)[0]):
        return finish(_failure('insufficient_distributed_positive_depth_support', **counts))
    parallax = _bearing_error(rays_a[positive], rays_b[positive], rotation) * focal
    counts['median_rotation_compensated_parallax_pixels'] = float(np.median(parallax))
    if counts['median_rotation_compensated_parallax_pixels'] < POLICY['minimum_parallax_pixels']:
        return finish(_failure('translation_parallax_insufficient', status='ambiguous', **counts))
    direction = -rotation.T @ translation.reshape(3)
    if not np.isfinite(direction).all() or not np.isfinite(rotation).all():
        return finish(_failure('nonfinite_recovery', **counts))
    direction /= np.linalg.norm(direction)
    return finish({'status': 'recovered', 'reason': None, 'predicted_motion': 'moving',
        'geometry_branch': 'essential_rigid_conditional', 'relative_rotation': rotation.tolist(),
        'rotation_degrees': _angle(rotation), 'translation_observable': True,
        'camera_displacement_direction_in_initial_frame': direction.tolist(),
        'translation_limitation': 'Unit direction conditional on rigid scene support; no distance or world-axis label.'})


def _corners(frame):
    import cv2
    import numpy as np
    height, width = frame.shape; points = []
    for row in range(3):
        for column in range(3):
            x0, x1 = column * width // 3, (column + 1) * width // 3
            y0, y1 = row * height // 3, (row + 1) * height // 3
            found = cv2.goodFeaturesToTrack(frame[y0:y1, x0:x1],
                POLICY['corners_per_cell'], POLICY['corner_quality'],
                POLICY['corner_minimum_distance'], blockSize=5)
            if found is not None:
                found = found.reshape(-1, 2); found += [x0, y0]; points.extend(found)
    return np.asarray(points, np.float32).reshape(-1, 1, 2)


def _track_segment(frames):
    import cv2
    import numpy as np
    height, width = frames[0].shape
    first = _corners(frames[0]); current = first.copy()
    diagnostics = {'initial_corners': len(first), 'tracked_through_frames': len(frames),
        'survivors_per_step': [], 'median_step_flow_pixels': [],
        'required_track_lifetime_steps': len(frames) - 1}
    options = dict(winSize=(POLICY['lk_window'], POLICY['lk_window']),
        maxLevel=POLICY['lk_levels'], criteria=(cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT,
        POLICY['lk_iterations'], POLICY['lk_epsilon']))
    for previous, following in zip(frames, frames[1:]):
        if len(current) < POLICY['minimum_tracks']:
            return None, None, {**diagnostics, 'tracking_failure': 'insufficient_track_survivors'}
        forward, good_forward, error = cv2.calcOpticalFlowPyrLK(previous, following, current, None, **options)
        if forward is None:
            return None, None, {**diagnostics, 'tracking_failure': 'forward_tracking_failed'}
        backward, good_backward, _ = cv2.calcOpticalFlowPyrLK(following, previous, forward, None, **options)
        if backward is None:
            return None, None, {**diagnostics, 'tracking_failure': 'backward_tracking_failed'}
        q = forward.reshape(-1, 2); border = POLICY['frame_border']
        valid = (good_forward.reshape(-1).astype(bool) & good_backward.reshape(-1).astype(bool)
            & np.isfinite(q).all(axis=1) & np.isfinite(backward.reshape(-1, 2)).all(axis=1)
            & (error.reshape(-1) <= POLICY['maximum_lk_error'])
            & (np.linalg.norm(backward.reshape(-1, 2) - current.reshape(-1, 2), axis=1)
               <= POLICY['maximum_forward_backward_pixels'])
            & (q[:, 0] >= border) & (q[:, 0] < width - border)
            & (q[:, 1] >= border) & (q[:, 1] < height - border))
        if valid.any():
            diagnostics['median_step_flow_pixels'].append(float(np.median(
                np.linalg.norm(q[valid] - current.reshape(-1, 2)[valid], axis=1))))
        first = first[valid]; current = forward[valid]
        diagnostics['survivors_per_step'].append(int(valid.sum()))
    return first.reshape(-1, 2), current.reshape(-1, 2), diagnostics


def recover_sequence(frames, intrinsics, *, intrinsics_known=True, seed=1729):
    """Return every fixed 4-frame segment and a rotation-only sequence summary.

    Supply exactly 17 or 49 equally indexed uint8 gray frames and one 3x3 K per
    frame (a single constant K is also accepted). No GT pose, scene origin or
    desired command is accepted. Relative rotation maps initial rays into final
    optical coordinates. Translation directions belong to each segment's start
    camera frame; no endpoint translation is constructed.
    """
    import cv2
    import numpy as np
    _configure_cpu()
    try:
        valid = (isinstance(frames, (list, tuple, np.ndarray)) and len(frames) in POLICY['windows']
            and type(intrinsics_known) is bool and type(seed) is int and 0 <= seed <= 2**31-1)
        if not valid: return _failure('invalid_sequence')
        shape = frames[0].shape; height, width = shape
        valid = (32 <= width <= POLICY['maximum_dimension'] and 32 <= height <= POLICY['maximum_dimension']
            and width * height <= POLICY['maximum_frame_pixels']
            and all(isinstance(f, np.ndarray) and f.shape == shape and f.dtype == np.uint8 for f in frames))
        if not valid: return _failure('invalid_sequence')
        matrices = np.asarray(intrinsics, np.float64)
        if matrices.shape == (3, 3): matrices = np.repeat(matrices[None], len(frames), axis=0)
        if matrices.shape != (len(frames), 3, 3) or not all(_valid_k(k) for k in matrices):
            return _failure('invalid_intrinsics')
    except (ValueError, TypeError, AttributeError, IndexError):
        return _failure('invalid_sequence')
    segments = []; cumulative = np.eye(3); rotation_complete = True; rotation_travel = 0.
    for start in range(0, len(frames) - 1, POLICY['segment_stride']):
        end = start + POLICY['segment_stride']
        try:
            a, b, tracking = _track_segment(frames[start:end + 1])
            result = (_failure(tracking['tracking_failure']) if a is None else
                estimate_tracks(a, b, matrices[start], matrices[end], (width, height),
                    seed=seed + start, intrinsics_known=intrinsics_known))
            # A path can leave and return between the segment's endpoints.
            # Endpoint stationarity must not erase its tracked pixel motion.
            if (result.get('predicted_motion') == 'static'
                    and max(tracking.get('median_step_flow_pixels', [0.]))
                        > POLICY['static_pixel_threshold']):
                result = {**result, 'status': 'ambiguous',
                    'reason': 'returning_or_subsegment_image_motion',
                    'predicted_motion': None, 'relative_rotation': None}
        except (cv2.error, np.linalg.LinAlgError):
            result = _failure('opencv_tracking_or_geometry_failure'); tracking = {}
        segment = {'start_frame': start, 'end_frame': end, **tracking, **result}
        rotation = result.get('relative_rotation')
        if result['status'] == 'recovered' and rotation is not None and rotation_complete:
            rotation = np.asarray(rotation); cumulative = rotation @ cumulative
            rotation_travel += _angle(rotation)
            segment['cumulative_relative_rotation'] = cumulative.tolist()
        else:
            rotation_complete = False; segment['cumulative_relative_rotation'] = None
        segments.append(segment)
    recovered = sum(s['status'] == 'recovered' for s in segments)
    all_recovered = recovered == len(segments)
    # Intermediate movement is retained when net endpoint rotation returns to I.
    predicted = ('moving' if any(s['predicted_motion'] == 'moving' for s in segments)
        else 'static' if all_recovered and all(s['predicted_motion'] == 'static' for s in segments) else None)
    return {'method_id': METHOD, 'policy_digest': policy_digest(), 'qualified': False,
        'status': 'recovered' if all_recovered else 'partial' if recovered else 'unrecoverable',
        'reason': None if all_recovered else 'one_or_more_segments_unresolved',
        'frame_count': len(frames), 'segments': segments, 'recovered_segments': recovered,
        'scheduled_segments': len(segments), 'predicted_motion': predicted,
        'relative_rotation': cumulative.tolist() if rotation_complete else None,
        'cumulative_rotation_travel_degrees': rotation_travel if rotation_complete else None,
        'camera_displacement_direction_in_initial_frame': None,
        'metric_translation_trajectory': None, 'world_camera_type': None,
        'background_assignment_verified': False, 'intrinsics_known': intrinsics_known,
        'limitations': ['Rigid support is not verified background; moving foreground may dominate.',
            'Movement returning within a segment is retained as ambiguity, not classified as static.',
            'Unit segment directions are never summed into an endpoint or metric trajectory.',
            'No world-origin orbit/elevation/dolly command score is supplied.',
            'Unknown intrinsics remain ambiguous; synthetic tests do not establish camera qualification.']}
