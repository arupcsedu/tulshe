"""Opt-in image-observable camera diagnostic, not a release metric.

Only pixels, declared pinhole matrices and a seed enter recovery. Endpoint
geometry is conditional on rigid support being background. No pose, subject
anchor, metric displacement or inferred world-orbit class enters this API.
"""
from __future__ import annotations

import hashlib
import json
import math

from . import kubric_temporal_evaluation as geometry

METHOD = 'kubric-mutual-sift-peripheral-command-diagnostic-v3'
POLICY = {
    'windows': [17, 49], 'seed': 191219, 'sift_features': 1800,
    'sift_contrast_threshold': .02, 'ratio_test': .72,
    'grid_rows': 3, 'grid_columns': 3, 'matches_per_cell': 24,
    'minimum_matches': 48, 'minimum_peripheral_matches': 32,
    'central_exclusion_fraction': .50,
    'maximum_rotation_disagreement_degrees': 2.5,
    'maximum_translation_disagreement_degrees': 25.,
    'essential_refinement': 'eight-point-on-robust-inliers;equal-singular-values',
    'refinement_maximum_median_residual_increase_pixels': .01,
    'rotation_command_threshold_degrees': .5,
    'dominant_axis_fraction': .85, 'return_motion_degrees': .5,
    'pairs': 'initial-to-midpoint-and-initial-to-endpoint',
    'geometry_policy_digest': geometry.policy_digest(),
    'coordinates': 'initial-optical-camera:x-right,y-down,z-forward',
    'unknown_intrinsics': 'abstain-camera-command;retain-conditional-geometry',
    'background_identity': 'unverified;peripheral-agreement-is-not-background-proof',
    'world_orbit': 'unobservable-without-independent-subject/world-anchor',
    'translation_aggregation': 'none;endpoint-unit-direction-only',
    'qualified': False,
}


def policy_digest():
    return hashlib.sha256(json.dumps(POLICY, sort_keys=True,
        separators=(',', ':'), allow_nan=False).encode()).hexdigest()


def failure(reason, **extra):
    return {'method_id': METHOD, 'status': 'unrecoverable', 'reason': reason,
        'relative_rotation': None, 'camera_displacement_direction_in_initial_frame': None,
        'conditional_command': None, 'background_assignment_verified': False,
        'camera_command_qualified': False, 'qualified': False, **extra}


def rotation_angle(value):
    import numpy as np
    return math.degrees(math.acos(float(np.clip((np.trace(value) - 1) / 2, -1, 1))))


def direction_angle(a, b):
    import numpy as np
    a, b = np.asarray(a, float), np.asarray(b, float)
    return math.degrees(math.acos(float(np.clip(np.dot(a, b) /
        max(float(np.linalg.norm(a) * np.linalg.norm(b)), 1e-12), -1, 1))))


def _matches(first, last):
    import cv2
    import numpy as np
    geometry._configure_cpu()
    sift = cv2.SIFT_create(nfeatures=POLICY['sift_features'],
                           contrastThreshold=POLICY['sift_contrast_threshold'])
    ka, da = sift.detectAndCompute(first, None); kb, db = sift.detectAndCompute(last, None)
    if da is None or db is None or min(len(da), len(db)) < POLICY['minimum_matches']:
        return None, None, {'reason': 'insufficient_descriptors'}
    matcher = cv2.BFMatcher(cv2.NORM_L2)
    def accepted(source, target):
        return {pair[0].queryIdx: pair[0] for pair in matcher.knnMatch(source, target, k=2)
                if len(pair) == 2 and pair[0].distance < POLICY['ratio_test'] * pair[1].distance}
    forward, backward = accepted(da, db), accepted(db, da)
    mutual = [match for match in forward.values() if match.trainIdx in backward
              and backward[match.trainIdx].trainIdx == match.queryIdx]
    height, width = first.shape; selected = []; cells = {}; seen_a = set(); seen_b = set()
    for match in sorted(mutual, key=lambda m: (m.distance, m.queryIdx, m.trainIdx)):
        a, b = ka[match.queryIdx].pt, kb[match.trainIdx].pt
        pa, pb = tuple(round(x) for x in a), tuple(round(x) for x in b)
        cell = (min(2, int(a[0] * 3 / width)), min(2, int(a[1] * 3 / height)))
        if pa in seen_a or pb in seen_b or cells.get(cell, 0) >= POLICY['matches_per_cell']:
            continue
        selected.append((a, b)); seen_a.add(pa); seen_b.add(pb); cells[cell] = cells.get(cell, 0) + 1
    if not selected: return None, None, {'reason': 'no_unique_balanced_matches'}
    points = np.asarray(selected, np.float64)
    return points[:, 0], points[:, 1], {'mutual_matches': len(mutual),
        'balanced_matches': len(selected), 'balanced_grid_cells': len(cells)}


def optical_command(rotation, direction, *, focal_ratio=1., moving=False):
    """Label only a conditional initial-optical endpoint, never a world orbit."""
    import cv2
    import numpy as np
    axis = cv2.Rodrigues(np.asarray(rotation, np.float64).T)[0].reshape(3)
    degrees = np.degrees(axis); norm = float(np.linalg.norm(degrees))
    if abs(math.log(focal_ratio)) >= math.log(1.02):
        if direction is not None or norm >= POLICY['rotation_command_threshold_degrees']:
            return {'class': 'compound_focal_and_camera',
                    'focal': 'increase' if focal_ratio > 1 else 'decrease',
                    'camera': optical_command(rotation, direction, moving=moving)}
        return {'class': 'declared_focal_increase' if focal_ratio > 1 else 'declared_focal_decrease'}
    if direction is not None:
        values = np.asarray(direction, np.float64); index = int(np.argmax(np.abs(values)))
        if abs(float(values[index])) < POLICY['dominant_axis_fraction']:
            return {'class': 'mixed_translation'}
        return {'class': [['truck_left', 'truck_right'], ['elevate_up', 'elevate_down'],
                          ['dolly_backward', 'dolly_forward']][index][int(values[index] > 0)]}
    if norm >= POLICY['rotation_command_threshold_degrees']:
        index = int(np.argmax(np.abs(degrees)))
        if abs(float(degrees[index])) / norm < POLICY['dominant_axis_fraction']:
            return {'class': 'mixed_rotation'}
        return {'class': [['pitch_down', 'pitch_up'], ['yaw_left', 'yaw_right'],
                          ['roll_counterclockwise', 'roll_clockwise']][index][int(degrees[index] > 0)]}
    return {'class': 'unresolved_motion' if moving else 'stationary_bearings'}


def _geometry(a, b, ka, kb, size, seed, known):
    """Refine an accepted nonplanar essential fit without weakening its gates."""
    import cv2
    import numpy as np
    result = geometry.estimate_tracks(a, b, ka, kb, size, seed=seed, intrinsics_known=known)
    if result.get('geometry_branch') != 'essential_rigid_conditional': return result
    an = cv2.undistortPoints(a[:, None], ka, None).reshape(-1, 2)
    bn = cv2.undistortPoints(b[:, None], kb, None).reshape(-1, 2)
    focal = float((ka[0, 0] + ka[1, 1] + kb[0, 0] + kb[1, 1]) / 4)
    try:
        with geometry._CV_LOCK:
            cv2.setRNGSeed(seed)
            _, robust = cv2.findEssentialMat(an, bn, np.eye(3), cv2.RANSAC, .999,
                geometry.POLICY['essential_ransac_pixels'] / focal,
                maxIters=geometry.POLICY['essential_iterations'])
        mask = robust.reshape(-1).astype(bool) if robust is not None else np.zeros(len(a), bool)
        if mask.sum() < geometry.POLICY['minimum_tracks']: return result
        fitted, _ = cv2.findFundamentalMat(an[mask], bn[mask], cv2.FM_8POINT)
        if fitted is None or fitted.shape != (3, 3): return result
        u, singular, vt = np.linalg.svd(fitted)
        refined = u @ np.diag([(singular[0] + singular[1]) / 2] * 2 + [0]) @ vt
        n, rotation, translation, positive, _ = cv2.recoverPose(refined, an, bn, np.eye(3),
            distanceThresh=geometry.POLICY['maximum_positive_depth_in_baseline_units'], mask=robust.copy())
        positive = positive.reshape(-1).astype(bool)
        if (n < result.get('positive_depth_inliers', len(a))
                or n / len(a) < geometry.POLICY['minimum_rigid_fraction']
                or not geometry._supported(a[positive], *size)[0]
                or not geometry._supported(b[positive], *size)[0]): return result
        old_r = np.asarray(result['relative_rotation'])
        old_t = -old_r @ np.asarray(result['camera_displacement_direction_in_initial_frame'])
        skew = np.array([[0, -old_t[2], old_t[1]], [old_t[2], 0, -old_t[0]], [-old_t[1], old_t[0], 0]])
        ah, bh = np.c_[an, np.ones(len(an))], np.c_[bn, np.ones(len(bn))]
        def residual(matrix):
            lines_b, lines_a = ah @ matrix.T, bh @ matrix
            numerator = np.sum(bh * lines_b, axis=1) ** 2
            denominator = np.sum(lines_b[:, :2] ** 2 + lines_a[:, :2] ** 2, axis=1)
            return float(np.median(np.sqrt(numerator[mask] / np.maximum(denominator[mask], 1e-20))) * focal)
        old_error, new_error = residual(skew @ old_r), residual(refined)
        if new_error > old_error + POLICY['refinement_maximum_median_residual_increase_pixels']: return result
        rays_a, rays_b = ah / np.linalg.norm(ah, axis=1)[:, None], bh / np.linalg.norm(bh, axis=1)[:, None]
        parallax = float(np.median(geometry._bearing_error(rays_a[positive], rays_b[positive], rotation)) * focal)
        if parallax < geometry.POLICY['minimum_parallax_pixels']: return result
        direction = -rotation.T @ translation.reshape(3); direction /= np.linalg.norm(direction)
        if not np.isfinite(direction).all() or not np.isfinite(rotation).all(): return result
        return {**result, 'relative_rotation': rotation.tolist(),
                'camera_displacement_direction_in_initial_frame': direction.tolist(),
                'positive_depth_inliers': int(n), 'geometry_refinement': POLICY['essential_refinement'],
                'median_rotation_compensated_parallax_pixels': parallax,
                'refinement_before_median_pixels': old_error, 'refinement_after_median_pixels': new_error}
    except (cv2.error, np.linalg.LinAlgError, ValueError, FloatingPointError):
        return result


def recover_pair(first, last, k_first, k_last, *, intrinsics_known=True, seed=191219,
                 include_correspondences=False):
    import numpy as np
    if (type(intrinsics_known) is not bool or type(include_correspondences) is not bool
            or type(seed) is not int or not 0 <= seed <= 2**31 - 1):
        return failure('invalid_options')
    if (not isinstance(first, np.ndarray) or first.ndim != 2 or first.dtype != np.uint8
            or not isinstance(last, np.ndarray) or last.shape != first.shape or last.dtype != np.uint8
            or min(first.shape) < 32 or max(first.shape) > 2048 or first.size > 1048576):
        return failure('invalid_gray_frames')
    if not geometry._valid_k(k_first) or not geometry._valid_k(k_last):
        return failure('invalid_intrinsics')
    k_first, k_last = np.asarray(k_first, np.float64), np.asarray(k_last, np.float64)
    a, b, counts = _matches(first, last)
    if a is None or len(a) < POLICY['minimum_matches']:
        return failure('insufficient_balanced_matches', matching=counts)
    height, width = first.shape
    border = lambda p: ((p[:, 0] < width * .25) | (p[:, 0] > width * .75)
                       | (p[:, 1] < height * .25) | (p[:, 1] > height * .75))
    peripheral = border(a) & border(b)
    full = _geometry(a, b, k_first, k_last, (width, height), seed, intrinsics_known)
    outer = _geometry(a[peripheral], b[peripheral], k_first, k_last, (width, height), seed + 1, intrinsics_known)
    diagnostics = {'matching': counts, 'peripheral_matches': int(peripheral.sum()),
                   'full_frame_geometry': full, 'peripheral_geometry': outer}
    if include_correspondences:
        diagnostics['correspondences'] = {'first': a[peripheral].tolist(), 'last': b[peripheral].tolist()}
    status = lambda result: result.get('conditional_status', result['status'])
    if status(full) != 'recovered' or status(outer) != 'recovered':
        return failure('insufficient_two_region_geometry', diagnostics=diagnostics)
    rf, ro = np.asarray(full['relative_rotation']), np.asarray(outer['relative_rotation'])
    disagreement = rotation_angle(rf @ ro.T)
    diagnostics['region_rotation_disagreement_degrees'] = disagreement
    if disagreement > POLICY['maximum_rotation_disagreement_degrees'] or (
            full.get('conditional_predicted_motion', full.get('predicted_motion')) !=
            outer.get('conditional_predicted_motion', outer.get('predicted_motion'))):
        return failure('foreground_or_multibody_conflict', status='ambiguous', diagnostics=diagnostics)
    tf, to = (result.get('camera_displacement_direction_in_initial_frame') for result in (full, outer))
    direction = None
    if tf is not None and to is not None:
        diagnostics['region_translation_disagreement_degrees'] = direction_angle(tf, to)
        if diagnostics['region_translation_disagreement_degrees'] > POLICY['maximum_translation_disagreement_degrees']:
            return failure('foreground_or_multibody_conflict', status='ambiguous', diagnostics=diagnostics)
        direction = to
    ratio = float(np.asarray(k_last)[0, 0] / np.asarray(k_first)[0, 0])
    moving = full.get('conditional_predicted_motion', full.get('predicted_motion')) == 'moving'
    command = optical_command(ro, direction, focal_ratio=ratio, moving=moving)
    return {'method_id': METHOD, 'status': 'recovered' if intrinsics_known else 'ambiguous',
        'reason': None if intrinsics_known else 'unknown_intrinsics_camera_focal_ambiguity',
        'relative_rotation': ro.tolist() if intrinsics_known else None,
        'conditional_relative_rotation': ro.tolist(),
        'camera_displacement_direction_in_initial_frame': direction if intrinsics_known else None,
        'conditional_command': command if intrinsics_known else None,
        'conditional_predicted_motion': 'moving' if moving else 'static',
        'intrinsics_known': intrinsics_known, 'diagnostics': diagnostics,
        'background_assignment_verified': False, 'camera_command_qualified': False, 'qualified': False}


def recover_sequence(frames, intrinsics, *, intrinsics_known=True, seed=191219,
                     include_correspondences=False):
    import numpy as np
    if (type(seed) is not int or not 0 <= seed <= 2**31 - 3
            or type(intrinsics_known) is not bool or type(include_correspondences) is not bool):
        return failure('invalid_options')
    if not isinstance(frames, (list, tuple, np.ndarray)) or len(frames) not in POLICY['windows']:
        return failure('invalid_window')
    try:
        matrices = np.asarray(intrinsics, np.float64)
        if matrices.shape == (3, 3): matrices = np.repeat(matrices[None], len(frames), axis=0)
        if matrices.shape != (len(frames), 3, 3): return failure('invalid_intrinsics')
    except (ValueError, TypeError): return failure('invalid_intrinsics')
    midpoint = (len(frames) - 1) // 2
    middle = recover_pair(frames[0], frames[midpoint], matrices[0], matrices[midpoint],
        intrinsics_known=intrinsics_known, seed=seed, include_correspondences=False)
    endpoint = recover_pair(frames[0], frames[-1], matrices[0], matrices[-1],
        intrinsics_known=intrinsics_known, seed=seed + 2, include_correspondences=include_correspondences)
    result = {**endpoint, 'policy_digest': policy_digest(), 'midpoint': middle,
              'endpoint_frame': len(frames) - 1, 'midpoint_frame': midpoint,
              'path_observable': False, 'temporal_aliasing_unresolved': True,
              'metric_trajectory': None, 'world_orbit': None}
    if middle.get('conditional_predicted_motion') == 'moving' and endpoint.get('conditional_predicted_motion') == 'static':
        result['conditional_command'] = None
        result['reason'] = 'returning_or_nonmonotone_path'
        result['path_observable'] = True
    return result


def qualification_for_registration(report):
    """Recompute the complete denominator; never promote this scoped diagnostic.

    A signed caller-supplied ``qualified`` flag is insufficient. This method
    lacks independently identified background, world/subject anchors and fresh
    generated-video assessment, irrespective of flags added to its report.
    """
    import re
    require = lambda condition, code: None if condition else (_ for _ in ()).throw(ValueError(code))
    require(type(report) is dict and report.get('schema_version') == 'kubric-camera-command-evaluation-v3'
            and report.get('method_id') == METHOD and report.get('status') == 'completed', 'CAMERA_REPORT_SCHEMA')
    require(report.get('policy_digest') == policy_digest()
            and re.fullmatch(r'[0-9a-f]{64}', str(report.get('dataset_manifest_digest'))), 'CAMERA_REPORT_POLICY')
    sources = report.get('source_sha256'); controls = report.get('controls', {})
    require(type(sources) is dict and sources and all(type(k) is str and re.fullmatch(r'[0-9a-f]{64}', str(v))
            for k, v in sources.items()), 'CAMERA_REPORT_SOURCES')
    require(type(controls) is dict and type(controls.get('cases')) is int and controls['cases'] >= 28
            and controls.get('passed') == controls['cases'] and type(controls.get('passed')) is int
            and type(controls.get('failed')) is int and controls['failed'] == 0
            and controls.get('frozen_policy_sha256') == policy_digest(), 'CAMERA_REPORT_CONTROLS')
    records = report.get('validation', {}).get('records')
    require(type(records) is list and len(records) == 960, 'CAMERA_REPORT_DENOMINATOR')
    identities = set(); groups = {}; counts = {}
    for row in records:
        require(type(row) is dict and re.fullmatch(r'scn[0-9]{5}-cam(?:0[0-9]|1[0-5])', str(row.get('sample_id')))
                and row.get('group_id') == row['sample_id'].split('-')[0]
                and type(row.get('frame_count')) is int and row['frame_count'] in [17, 49]
                and row.get('intrinsics_condition') in ['known_intrinsics', 'assumed_intrinsics'], 'CAMERA_REPORT_RECORD')
        key = (row['sample_id'], row['frame_count'], row['intrinsics_condition'])
        require(key not in identities, 'CAMERA_REPORT_DUPLICATE'); identities.add(key)
        groups.setdefault(row['group_id'], set()).add(row['sample_id'])
        predicted = row.get('candidate', {}).get('camera_command')
        truth = row.get('truth', {}).get('primary_camera_command')
        accepted = type(predicted) is dict and type(predicted.get('class')) is str
        correct = accepted and type(truth) is dict and predicted == truth
        part = counts.setdefault(row['intrinsics_condition'], {'total': 0, 'covered': 0, 'correct': 0})
        part['total'] += 1; part['covered'] += int(accepted); part['correct'] += int(correct)
    require(len(groups) == 15 and all(len(samples) == 16 for samples in groups.values())
            and all(part['total'] == 480 for part in counts.values()), 'CAMERA_REPORT_GROUPS')
    thresholds = {'minimum_coverage': .80, 'minimum_all_window_accuracy': .80}
    metrics = {name: {**part, 'coverage': part['covered']/part['total'],
                     'all_window_accuracy': part['correct']/part['total']} for name, part in counts.items()}
    requirements = {
        'complete_scene_clustered_denominator': True,
        'declared_coverage': all(p['coverage'] >= .8 for p in metrics.values()),
        'declared_command_accuracy': all(p['all_window_accuracy'] >= .8 for p in metrics.values()),
        'independently_identified_background': False,
        'verified_archive_optical_axis_contract': False,
        'world_orbit_subject_anchor_support': False,
        'fresh_generated_unknown_intrinsics_assessment': False,
    }
    return {'scope': 'primary-camera-command', 'qualified': all(requirements.values()),
        'method_id': METHOD, 'policy_digest': policy_digest(), 'source_sha256': report.get('source_sha256'),
        'dataset_manifest_digest': report['dataset_manifest_digest'], 'thresholds': thresholds,
        'requirements': requirements, 'blockers': [key for key, value in requirements.items() if not value],
        'derived_metrics': metrics, 'scene_groups': 15, 'window_observations': 960,
        'conditional_optical_diagnostic_is_primary_metric': False}
