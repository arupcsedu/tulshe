"""CPU-only, conservative camera-recovery qualification on Kubric validation.

Ground-truth poses label the assessment, never the image-based recovery. Known
intrinsics and assumed intrinsics are separate conditions. This is diagnostic
qualification work, not a qualified generated-video release metric.
"""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import math
from pathlib import Path
import threading
import time

METHOD = 'kubric-orb-essential-camera-diagnostic-v1'
_CPU_LOCK = threading.Lock()
_CPU_CONFIGURED = False
POLICY = {'orb_features': 3500, 'ratio_test': .78, 'minimum_matches': 32,
    'minimum_grid_cells': 4, 'grid_rows': 3, 'grid_columns': 3,
    'minimum_inliers': 24, 'minimum_inlier_fraction': .45,
    'static_pixel_threshold': .35, 'static_fraction': .75,
    'essential_ransac_pixel_threshold': 1.5, 'ransac_probability': .999,
    'direction_acceptance_degrees': 30., 'rotation_acceptance_degrees': 5.,
    'assumed_focal_width_ratio': .8, 'windows': [17, 49],
    'seed': 1729, 'known_intrinsics': 'use-each-frame-published-pinhole',
    'assumed_intrinsics': 'fx=fy=.8*width;principal-point=image-center;fixed',
    'all_failures_count': True, 'qualification_split': '7-calibration-8-assessment-scenes'}


def packed(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()


def digest(value): return hashlib.sha256(packed(value)).hexdigest()


def _angle(a, b):
    import numpy as np
    na, nb = float(np.linalg.norm(a)), float(np.linalg.norm(b))
    if na < 1e-8 or nb < 1e-8: return None
    return math.degrees(math.acos(float(np.clip(np.dot(a, b) / (na * nb), -1., 1.))))


def _rotation_angle(rotation):
    import numpy as np
    return math.degrees(math.acos(float(np.clip((np.trace(rotation) - 1) / 2, -1., 1.))))


def _coverage(points, width, height):
    cells = {(min(2, int(x * 3 / width)), min(2, int(y * 3 / height))) for x, y in points}
    return len(cells)


def recover_pair(first, last, k_first, k_last, *, seed=1729):
    """Estimate relative rotation/translation using pixels and declared K only."""
    import cv2
    import numpy as np
    global _CPU_CONFIGURED
    # OpenCV's process-global thread configuration must not be changed by
    # concurrent workers. RNG seed belongs to the calling worker's RNG state.
    with _CPU_LOCK:
        if not _CPU_CONFIGURED:
            cv2.setNumThreads(1); cv2.ocl.setUseOpenCL(False)
            _CPU_CONFIGURED = True
    cv2.setRNGSeed(seed)
    failure = lambda reason, **extra: {'status': 'unrecoverable', 'reason': reason,
                                       'predicted_motion': None, **extra}
    if (first.ndim != 2 or last.shape != first.shape or first.dtype != np.uint8
            or last.dtype != np.uint8):
        return failure('invalid_gray_frames')
    height, width = first.shape
    orb = cv2.ORB_create(nfeatures=POLICY['orb_features'], fastThreshold=8)
    ka, da = orb.detectAndCompute(first, None); kb, db = orb.detectAndCompute(last, None)
    if da is None or db is None or len(da) < POLICY['minimum_matches'] or len(db) < POLICY['minimum_matches']:
        return failure('insufficient_features')
    matcher = cv2.BFMatcher(cv2.NORM_HAMMING)
    forward = matcher.knnMatch(da, db, k=2); backward = matcher.knnMatch(db, da, k=2)
    reverse = {p[0].queryIdx: p[0].trainIdx for p in backward
               if len(p) == 2 and p[0].distance < POLICY['ratio_test'] * p[1].distance}
    matches = [p[0] for p in forward if len(p) == 2
               and p[0].distance < POLICY['ratio_test'] * p[1].distance
               and reverse.get(p[0].trainIdx) == p[0].queryIdx]
    if len(matches) < POLICY['minimum_matches']:
        return failure('insufficient_mutual_matches', matches=len(matches))
    a = np.array([ka[x.queryIdx].pt for x in matches], dtype=np.float64)
    b = np.array([kb[x.trainIdx].pt for x in matches], dtype=np.float64)
    counts = {'matches': len(matches), 'feature_grid_cells': _coverage(a, width, height)}
    if counts['feature_grid_cells'] < POLICY['minimum_grid_cells']:
        return failure('features_not_spatially_distributed', **counts)
    distances = np.linalg.norm(b - a, axis=1)
    static_fraction = float(np.mean(distances <= POLICY['static_pixel_threshold']))
    counts.update(static_fraction=static_fraction, median_flow_pixels=float(np.median(distances)))
    if static_fraction >= POLICY['static_fraction']:
        return {'status': 'recovered', 'reason': None, 'predicted_motion': 'static',
                'relative_rotation': np.eye(3).tolist(), 'translation_direction': None,
                'camera_displacement_direction_in_initial_frame': None, **counts}
    # Normalize separately: a focal-length change must not be interpreted as
    # translation when real per-frame intrinsics are available.
    an = cv2.undistortPoints(a[:, None, :], k_first, None).reshape(-1, 2)
    bn = cv2.undistortPoints(b[:, None, :], k_last, None).reshape(-1, 2)
    focal = float((k_first[0, 0] + k_first[1, 1] + k_last[0, 0] + k_last[1, 1]) / 4)
    try:
        essential, mask = cv2.findEssentialMat(an, bn, np.eye(3), method=cv2.RANSAC,
            prob=POLICY['ransac_probability'],
            threshold=POLICY['essential_ransac_pixel_threshold'] / focal, maxIters=5000)
        if essential is None or essential.shape != (3, 3) or mask is None:
            return failure('essential_matrix_unavailable', **counts)
        counts['epipolar_inliers'] = int(mask.sum())
        if mask.sum() < POLICY['minimum_inliers'] or float(mask.mean()) < POLICY['minimum_inlier_fraction']:
            return failure('insufficient_rigid_inlier_support', **counts)
        inlier_a = a[mask.reshape(-1).astype(bool)]
        if _coverage(inlier_a, width, height) < POLICY['minimum_grid_cells']:
            return failure('rigid_support_not_spatially_distributed', **counts)
        n, rotation, translation, cheirality = cv2.recoverPose(essential, an, bn,
            np.eye(3), mask=mask.copy())
    except cv2.error:
        return failure('opencv_geometry_failure', **counts)
    counts['cheirality_inliers'] = int(n)
    if n < POLICY['minimum_inliers'] or n / len(matches) < POLICY['minimum_inlier_fraction']:
        return failure('insufficient_positive_depth_support', **counts)
    direction = translation.reshape(3)
    displacement = -rotation.T @ direction
    if not np.isfinite(rotation).all() or not np.isfinite(displacement).all():
        return failure('nonfinite_recovery', **counts)
    return {'status': 'recovered', 'reason': None, 'predicted_motion': 'moving',
            'relative_rotation': rotation.tolist(), 'translation_direction': direction.tolist(),
            'camera_displacement_direction_in_initial_frame': displacement.tolist(), **counts}


def _frames(path, indexes):
    import cv2
    capture = cv2.VideoCapture(str(path), cv2.CAP_FFMPEG)
    if not capture.isOpened(): raise ValueError('video_open_failed')
    result = {}; index = 0
    try:
        while index <= max(indexes):
            ok, frame = capture.read()
            if not ok: raise ValueError('video_decode_failed')
            if index in indexes: result[index] = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            index += 1
    finally: capture.release()
    return result


def _truth(k, e, frame_count):
    import numpy as np
    initial, final = e[0], e[frame_count - 1]
    relative = np.linalg.inv(final) @ initial
    delta = final[:3, 3] - initial[:3, 3]
    scale = max(float(np.linalg.norm(initial[:3, 3])), 1e-8)
    radial_scale = float(np.linalg.norm(delta)) / scale
    path_scale = float(np.linalg.norm(np.diff(e[:frame_count, :3, 3], axis=0), axis=1).sum()) / scale
    angle = _rotation_angle(relative[:3, :3])
    focal = float(k[frame_count - 1, 0, 0] / k[0, 0, 0])
    maximum_rotation = max(_rotation_angle((np.linalg.inv(view) @ initial)[:3, :3])
                           for view in e[:frame_count])
    focal_values = k[:frame_count, 0, 0] / k[0, 0, 0]
    focal_changed = float(np.max(np.abs(focal_values - 1))) >= .02
    moving = path_scale >= .001 or maximum_rotation >= .1 or float(np.max(np.abs(focal_values - 1))) >= .001
    return {'motion': 'moving' if moving else 'static', 'relative_rotation': relative[:3, :3],
        'camera_displacement_direction_in_initial_frame': initial[:3, :3].T @ delta,
        'relative_displacement': radial_scale, 'rotation_degrees': angle,
        'path_length_relative_to_radius': path_scale,
        'focal_length_ratio': focal, 'focal_changed': focal_changed}


def _camera_type_direction(displacement, initial, final):
    """Coarse world components for calibration ONLY; requires initial GT alignment."""
    import numpy as np
    delta = np.asarray(displacement)
    norm = float(np.linalg.norm(delta))
    if norm < 1e-8: return {'class': 'static', 'azimuth_sign': 0, 'radial_sign': 0, 'vertical_sign': 0}
    delta = delta / norm; radius = max(float(np.linalg.norm(initial)), 1e-8)
    radial = float(np.dot(initial / radius, delta))
    tangent = float(np.dot(np.array([-initial[1], initial[0], 0]) / max(
        float(np.linalg.norm(initial[:2])), 1e-8), delta))
    vertical = float(delta[2])
    threshold = .5
    sign = lambda x: 1 if x > threshold else -1 if x < -threshold else 0
    components = [abs(radial), abs(tangent), abs(vertical)]
    index = int(np.argmax(components))
    category = ['radial', 'orbit', 'elevate'][index] if components[index] >= .75 else 'mixed'
    return {'class': category, 'azimuth_sign': sign(tangent), 'radial_sign': sign(radial),
            'vertical_sign': sign(vertical)}


def assess_record(root, row):
    import cv2
    import numpy as np
    decode_failure = None
    try: frames = _frames(root / row['video'], {0, 16, 48})
    except (ValueError, cv2.error):
        frames = None; decode_failure = 'video_open_or_decode_failure'
    with np.load(root / row['pose'], allow_pickle=False) as arrays:
        k = arrays['intrinsics']; e = arrays['extrinsics']
    result = []
    for count in POLICY['windows']:
        truth = _truth(k, e, count)
        for condition in ['known_intrinsics', 'assumed_intrinsics']:
            if condition == 'known_intrinsics': ka, kb = k[0], k[count - 1]
            else:
                focal = POLICY['assumed_focal_width_ratio'] * row['width']
                ka = kb = np.array([[focal, 0, row['width'] / 2],
                    [0, focal, row['height'] / 2], [0, 0, 1]], dtype=np.float64)
            seed = int(hashlib.sha256((row['sample_id'] + str(count)).encode()).hexdigest()[:6], 16)
            recovered = (recover_pair(frames[0], frames[count - 1], ka, kb, seed=seed)
                if frames is not None else {'status': 'unrecoverable', 'reason': decode_failure,
                                           'predicted_motion': None})
            errors = {'rotation_error_degrees': None, 'translation_direction_error_degrees': None,
                      'type_direction_correct': False}
            gt_type = _camera_type_direction(e[count - 1, :3, 3] - e[0, :3, 3],
                                            e[0, :3, 3], e[count - 1, :3, 3])
            estimate_type = None
            if recovered['status'] == 'recovered':
                rotation = np.array(recovered['relative_rotation'])
                errors['rotation_error_degrees'] = _rotation_angle(rotation @ truth['relative_rotation'].T)
                displacement = recovered['camera_displacement_direction_in_initial_frame']
                if displacement is not None and truth['relative_displacement'] >= .001:
                    errors['translation_direction_error_degrees'] = _angle(np.array(displacement),
                        truth['camera_displacement_direction_in_initial_frame'])
                    world_direction = e[0, :3, :3] @ np.array(displacement)
                    estimate_type = _camera_type_direction(world_direction, e[0, :3, 3], e[count - 1, :3, 3])
                    errors['type_direction_correct'] = estimate_type == gt_type
                elif truth['motion'] == recovered['predicted_motion'] == 'static':
                    estimate_type = gt_type; errors['type_direction_correct'] = True
            translation_ok = (truth['motion'] == 'static' and recovered.get('predicted_motion') == 'static'
                or errors['translation_direction_error_degrees'] is not None
                and errors['translation_direction_error_degrees'] <= POLICY['direction_acceptance_degrees'])
            pose_ok = (recovered['status'] == 'recovered' and translation_ok
                and errors['rotation_error_degrees'] <= POLICY['rotation_acceptance_degrees'])
            result.append({'sample_id': row['sample_id'], 'group_id': row['group_id'],
                'frame_count': count, 'intrinsics_condition': condition,
                'ground_truth_motion': truth['motion'], 'ground_truth_type': gt_type,
                'focal_changed': truth['focal_changed'], 'focal_length_ratio': truth['focal_length_ratio'],
                'estimate_type': estimate_type, 'recovered': recovered,
                'motion_correct': recovered.get('predicted_motion') == truth['motion'],
                'pose_correct': bool(pose_ok), **errors})
    return result


def _wilson(successes, total):
    if not total: return None
    p = successes / total; z = 1.959963984540054; d = 1 + z * z / total
    center = (p + z * z / (2 * total)) / d
    radius = z * math.sqrt((p * (1 - p) + z * z / (4 * total)) / total) / d
    return [max(0., center - radius), min(1., center + radius)]


def summary(rows):
    n = len(rows); reasons = Counter(row['recovered']['reason'] for row in rows if row['recovered']['reason'])
    counts = Counter((row['ground_truth_motion'], row['recovered'].get('predicted_motion') or 'unrecoverable')
                     for row in rows)
    type_counts = Counter((row.get('ground_truth_type', {}).get('class', 'unknown'),
        (row.get('estimate_type') or {}).get('class', 'unrecoverable')) for row in rows)
    grouped = {}
    for group in sorted({row['group_id'] for row in rows}):
        part = [row for row in rows if row['group_id'] == group]
        grouped[group] = {name: sum(bool(row[name]) for row in part) / len(part)
                          for name in ['motion_correct', 'pose_correct', 'type_direction_correct']}
    # Whole-scene resampling preserves correlated views/windows. Return no CI
    # when only one group is present; an independent frame CI would be false.
    intervals = {}
    if len(grouped) >= 2:
        import numpy as np
        generator = np.random.default_rng(POLICY['seed'])
        for name in ['motion_correct', 'pose_correct', 'type_direction_correct']:
            values = np.array([grouped[group][name] for group in sorted(grouped)])
            draws = generator.choice(values, size=(5000, len(values)), replace=True).mean(axis=1)
            intervals[name] = np.quantile(draws, [.025, .975]).tolist()
    return {'n_evaluations': n, 'n_scene_groups': len(grouped),
        'coverage': sum(row['recovered']['status'] == 'recovered' for row in rows) / n if n else None,
        'motion_accuracy': sum(row['motion_correct'] for row in rows) / n if n else None,
        'pose_success': sum(row['pose_correct'] for row in rows) / n if n else None,
        'type_direction_accuracy': sum(row['type_direction_correct'] for row in rows) / n if n else None,
        'scene_clustered_95_intervals': intervals, 'failure_reasons': dict(reasons),
        'confusion': [{'truth': a, 'prediction': b, 'count': count}
                      for (a, b), count in sorted(counts.items())],
        'coarse_type_confusion': [{'truth': a, 'prediction': b, 'count': count}
                                 for (a, b), count in sorted(type_counts.items())],
        'focal_change_evaluations': sum(row['focal_changed'] for row in rows)}


def calibrate(root, import_id, output, *, expected_manifest_digest, workers=2, maximum_records=None, progress=lambda *_: None):
    import cv2
    import numpy as np
    from ml.ltx_lab.kubric_validation_scope import prepare as prepare_inputs,assert_sources
    if type(workers) is not int or not 1 <= workers <= 8:
        raise ValueError('EVALUATOR_WORKER_BOUNDS')
    if maximum_records is not None and (type(maximum_records) is not int or not 1 <= maximum_records <= 240):
        raise ValueError('EVALUATOR_RECORD_BOUNDS')
    root = Path(root); output = Path(output)
    source_digest = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    if output.exists(): raise ValueError('EVALUATOR_OUTPUT_EXISTS')
    with prepare_inputs(root,import_id,expected_manifest_digest=expected_manifest_digest,maximum_records=maximum_records)as inputs:
        manifest=inputs['manifest']
        groups = sorted({row['group_id'] for row in inputs['validation_records']}, key=lambda g: digest({'fold_seed': 1729, 'group': g}))
        if len(groups) != 15: raise ValueError('EVALUATOR_VALIDATION_GROUP_COUNT')
        calibration_groups = set(groups[:7]); assessment_groups = set(groups[7:])
        records=inputs['selected_records'];assessment_root=inputs['assessment_root']
        start = time.perf_counter(); outputs = []
        with ThreadPoolExecutor(max_workers=workers) as pool:
            for index, rows in enumerate(pool.map(lambda row: assess_record(assessment_root, row), records)):
                outputs.extend(rows); progress(index + 1, len(records))
        by_fold = {}
        for fold, selected in [('calibration', calibration_groups), ('assessment', assessment_groups)]:
            by_fold[fold] = {}
            for condition in ['known_intrinsics', 'assumed_intrinsics']:
                by_fold[fold][condition] = summary([row for row in outputs
                    if row['group_id'] in selected and row['intrinsics_condition'] == condition])
        assert_sources(inputs['input_scope']['source_sha256'])
        input_scope=dict(inputs['input_scope'])
    # Cleanup finishes before a report can claim the temporary input lifecycle.
    input_scope['snapshot_cleanup_completed']=True
    if hashlib.sha256(Path(__file__).read_bytes()).hexdigest() != source_digest:
        raise ValueError('EVALUATOR_SOURCE_CHANGED_DURING_RUN')
    report = {'schema_version': METHOD, 'method_id': METHOD, 'policy': POLICY,
        'policy_digest': digest(POLICY), 'evaluator_source_sha256': source_digest,
        'dataset_manifest_digest': manifest['manifest_digest'], 'import_id': import_id,
        'input_scope':input_scope,
        'source_split': 'validation_only', 'calibration_groups': sorted(calibration_groups),
        'assessment_groups': sorted(assessment_groups), 'test_records_used': 0,
        'packages': {'opencv': cv2.__version__, 'numpy': np.__version__},
        'cpu_seconds_wall': time.perf_counter() - start, 'physical_gpu_use': [],
        'assessment': by_fold, 'qualification': {'qualified': False,
            'scope': 'diagnostic-rigid-recovery-calibration-only',
            'reasons': ['Generated-video unknown intrinsics and initial world alignment are not qualified.',
                'Rigid background support cannot guarantee separation of moving objects.',
                'Small validation cohort cannot establish broad camera-command evaluator validity.',
                'Type/direction outputs require ground-truth initial alignment for calibration only.',
                'Focal-change behavior is unqualified without source examples.',
                'Two-frame endpoints do not establish full trajectory coherence.']},
        'partial_run': maximum_records is not None, 'raw_records': outputs}
    report['report_digest'] = digest(report)
    output.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with output.open('xb') as stream: stream.write(packed(report))
    output.chmod(0o600)
    return {key: value for key, value in report.items() if key != 'raw_records'}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, required=True)
    parser.add_argument('--import-id', required=True); parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--expected-manifest-digest',required=True,
                        help='Exact SHA256 from a trusted registered dataset-import receipt or pinned operator record, not this manifest.')
    parser.add_argument('--workers', type=int, default=2)
    parser.add_argument('--maximum-records', type=int)
    args = parser.parse_args(argv)
    def progress(current, total):
        if current % 20 == 0 or current == total:
            print(json.dumps({'camera_clips_assessed': current, 'total': total}), flush=True)
    result = calibrate(args.root, args.import_id, args.output,expected_manifest_digest=args.expected_manifest_digest,workers=args.workers,
                       maximum_records=args.maximum_records, progress=progress)
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == '__main__': main()
