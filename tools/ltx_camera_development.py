"""Frozen, validation-only comparison of two CPU camera diagnostics.

This never qualifies a metric, model, cohort, technique or release. Published
camera-axis interpretation is an explicit sensitivity, not a selected answer.
"""
from __future__ import annotations

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import stat
import time

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = 'tulshe-camera-development-comparison-v1'
POLICY = {
    'records': 240, 'windows': [17, 49], 'workers': 2,
    'intrinsics_conditions': ['known_intrinsics', 'assumed_intrinsics'],
    'assumed_focal_width_ratio': .8, 'seed': 1729,
    'max_wall_seconds': 1800, 'rotation_error_limit_degrees': 5.,
    'segment_direction_limit_degrees': 30.,
    'pose_axis_sensitivities': ['published_c2w', 'blender_to_optical_hypothesis'],
    'primary_camera_command_metric': None,
    'subset_selection': 'all-240-already-exposed-validation-records',
    'all_failures_retained': True, 'qualified': False,
}


def packed(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()


def digest(value):
    return hashlib.sha256(packed(value)).hexdigest()


def source_files():
    names = ['tools/ltx_camera_development.py',
             'ml/ltx_lab/kubric_temporal_evaluation.py',
             'ml/ltx_lab/kubric_evaluation.py',
             'ml/ltx_lab/kubric_validation_scope.py',
             'ml/ltx_lab/kubric.py', 'ml/ltx_lab/kubric_camera.py']
    return {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest() for name in names}


def assert_imported_sources():
    from ml.ltx_lab import kubric, kubric_camera, kubric_evaluation
    from ml.ltx_lab import kubric_temporal_evaluation, kubric_validation_scope
    for module in [kubric, kubric_camera, kubric_evaluation,
                   kubric_temporal_evaluation, kubric_validation_scope]:
        relative = module.__name__.replace('.', '/') + '.py'
        if Path(module.__file__).resolve() != (ROOT / relative).resolve():
            raise ValueError('CAMERA_IMPORTED_SOURCE_CHANGED')


def private_json(path):
    path = Path(path)
    if not path.is_absolute() or path.resolve() != path:
        raise ValueError('CAMERA_PLAN_PATH')
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, 'rb') as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077 or info.st_nlink != 1 or not 0 < info.st_size <= 1024**2:
            raise ValueError('CAMERA_PLAN_PRIVATE')
        raw = stream.read(1024**2 + 1)
        after = os.fstat(stream.fileno())
        if len(raw) != info.st_size or (info.st_ino, info.st_mtime_ns, info.st_ctime_ns) != (after.st_ino, after.st_mtime_ns, after.st_ctime_ns):
            raise ValueError('CAMERA_PLAN_CHANGED')
    return json.loads(raw), hashlib.sha256(raw).hexdigest()


def write(path, value):
    path = Path(path)
    if (not path.is_absolute() or path.parent.resolve() != path.parent
            or path.parent.stat().st_uid != os.getuid() or path.parent.stat().st_mode & 0o077):
        raise ValueError('CAMERA_OUTPUT_PRIVATE')
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'wb') as stream:
        stream.write(packed(value)); stream.flush(); os.fsync(stream.fileno())


def plan(root, import_id, expected_manifest_digest):
    from ml.ltx_lab import kubric_temporal_evaluation as candidate
    import cv2
    import numpy as np
    assert_imported_sources()
    if not isinstance(expected_manifest_digest, str) or len(expected_manifest_digest) != 64 or any(c not in '0123456789abcdef' for c in expected_manifest_digest):
        raise ValueError('CAMERA_MANIFEST_PIN')
    if not isinstance(import_id, str) or len(import_id) != 64 or any(c not in '0123456789abcdef' for c in import_id):
        raise ValueError('CAMERA_IMPORT_ID')
    if not Path(root).is_absolute(): raise ValueError('CAMERA_DATASET_ROOT')
    value = {'schema_version': SCHEMA + '-plan', 'policy': POLICY,
             'source_sha256': source_files(), 'candidate_policy_digest': candidate.policy_digest(),
             'dataset_root': str(Path(root)), 'import_id': import_id,
             'expected_manifest_digest': expected_manifest_digest,
             'packages': {'numpy': np.__version__, 'opencv': cv2.__version__},
             'human_review_substitution': False, 'fresh_assessment_claim': False,
             'generation_or_training_admitted': False}
    return {**value, 'digest': digest(value)}


def pose_truth(extrinsics, start, end, convention):
    """Assessment only; none of these transforms reaches either recovery API."""
    import numpy as np
    conversion = (np.eye(4) if convention == 'published_c2w'
                  else np.diag([1., -1., -1., 1.]))
    if convention not in POLICY['pose_axis_sensitivities']:
        raise ValueError('CAMERA_AXIS_SENSITIVITY')
    initial, final = extrinsics[start] @ conversion, extrinsics[end] @ conversion
    relative = np.linalg.inv(final) @ initial
    displacement = initial[:3, :3].T @ (final[:3, 3] - initial[:3, 3])
    scale = max(float(np.linalg.norm(initial[:3, 3])), 1e-8)
    return relative[:3, :3], displacement, float(np.linalg.norm(displacement)) / scale >= .001


def errors(recovered, truth):
    import numpy as np
    from ml.ltx_lab import kubric_evaluation as control
    rotation, displacement, translation_material = truth
    estimated = recovered.get('relative_rotation')
    rot_error = (control._rotation_angle(np.asarray(estimated) @ rotation.T)
                 if estimated is not None else None)
    direction = recovered.get('camera_displacement_direction_in_initial_frame')
    direction_error = (control._angle(np.asarray(direction), displacement)
                       if direction is not None and translation_material else None)
    accepted = recovered.get('status') == 'recovered'
    return {'geometry_status': recovered.get('status'), 'accepted_estimate': accepted,
            'rotation_error_degrees': rot_error,
            'rotation_within_5_degrees': bool(accepted and rot_error is not None and rot_error <= 5.),
            'translation_material': bool(translation_material),
            'direction_error_degrees': direction_error,
            'direction_within_30_degrees': bool(accepted and direction_error is not None and direction_error <= 30.)}


def assess(root, row):
    import cv2
    import numpy as np
    from ml.ltx_lab import kubric_evaluation as control
    from ml.ltx_lab import kubric_temporal_evaluation as candidate
    try:
        frames = control._frames(root / row['video'], set(range(49)))
        frame_list = [frames[index] for index in range(49)]
    except (ValueError, RuntimeError, cv2.error):
        frame_list = None
    with np.load(root / row['pose'], allow_pickle=False) as arrays:
        k, e = arrays['intrinsics'], arrays['extrinsics']
    outputs = []
    for count in POLICY['windows']:
        for condition in POLICY['intrinsics_conditions']:
            known = condition == 'known_intrinsics'
            focal = POLICY['assumed_focal_width_ratio'] * row['width']
            matrices = (k[:count] if known else np.repeat(np.array(
                [[focal, 0, row['width'] / 2], [0, focal, row['height'] / 2], [0, 0, 1]])[None], count, axis=0))
            seed = int(hashlib.sha256((row['sample_id'] + str(count)).encode()).hexdigest()[:6], 16)
            failed = {'status': 'unrecoverable', 'reason': 'video_decode_failed', 'relative_rotation': None}
            base = (control.recover_pair(frame_list[0], frame_list[count - 1], matrices[0], matrices[-1], seed=seed)
                    if frame_list is not None else dict(failed))
            new = (candidate.recover_sequence(frame_list[:count], matrices, intrinsics_known=known, seed=seed)
                   if frame_list is not None else {**failed, 'segments': []})
            # Every scheduled segment is an observation even if decoding or
            # an early input check prevents candidate recovery from starting.
            by_segment = {(s['start_frame'], s['end_frame']): s for s in new.get('segments', [])}
            expected_segments = [(i, i + candidate.POLICY['segment_stride'])
                                 for i in range(0, count - 1, candidate.POLICY['segment_stride'])]
            if set(by_segment) - set(expected_segments) or len(by_segment) != len(new.get('segments', [])):
                raise ValueError('CAMERA_SEGMENT_SCHEDULE_CHANGED')
            new['segments'] = [by_segment.get((start, end), {
                'start_frame': start, 'end_frame': end, 'status': 'unrecoverable',
                'reason': new.get('reason') or 'scheduled_segment_not_returned',
                'relative_rotation': None}) for start, end in expected_segments]
            result = {'sample_id': row['sample_id'], 'group_id': row['group_id'],
                      'frame_count': count, 'intrinsics_condition': condition,
                      'control': base, 'candidate': new, 'assessment': {}}
            for convention in POLICY['pose_axis_sensitivities']:
                truth = pose_truth(e, 0, count - 1, convention)
                # Per-segment direction is scored in that segment's start frame.
                segments = [{'start_frame': s['start_frame'], 'end_frame': s['end_frame'],
                             **errors(s, pose_truth(e, s['start_frame'], s['end_frame'], convention))}
                            for s in new.get('segments', [])]
                result['assessment'][convention] = {'control': errors(base, truth),
                                                   'candidate': errors(new, truth),
                                                   'candidate_segments': segments}
            outputs.append(result)
    return outputs


def aggregate(rows):
    """Descriptive development aggregates; no confidence/power qualification."""
    result = {}
    for condition in POLICY['intrinsics_conditions']:
        part = [r for r in rows if r['intrinsics_condition'] == condition]
        summary = {'window_observations': len(part), 'scene_groups': len({r['group_id'] for r in part}),
                   'pose_axis_sensitivities': {}}
        for method in ['control', 'candidate']:
            counts = Counter(r[method].get('status', 'missing') for r in part)
            reasons = Counter(r[method].get('reason') for r in part if r[method].get('reason'))
            summary[method] = {'status_counts': dict(counts), 'failure_reasons': dict(reasons),
                               'whole_window_recovery_fraction': counts.get('recovered', 0) / len(part) if part else None}
        for convention in POLICY['pose_axis_sensitivities']:
            entry = {}
            for method in ['control', 'candidate']:
                errors_list = [r['assessment'][convention][method] for r in part]
                entry[method] = {'rotation_success_observations': sum(e['rotation_within_5_degrees'] for e in errors_list),
                                 'rotation_success_all_windows': sum(e['rotation_within_5_degrees'] for e in errors_list) / len(part) if part else None}
            segments = [s for r in part for s in r['assessment'][convention]['candidate_segments']]
            material = [s for s in segments if s['translation_material']]
            entry['candidate_segment_direction'] = {'observations': len(material),
                'within_30_degrees': sum(s['direction_within_30_degrees'] for s in material),
                'independent_scene_count_not_segment_count': len({r['group_id'] for r in part})}
            summary['pose_axis_sensitivities'][convention] = entry
        result[condition] = summary
    return result


def run(plan_path, output):
    from ml.ltx_lab import kubric_validation_scope as scope
    frozen, plan_sha = private_json(plan_path)
    expected = plan(frozen['dataset_root'], frozen['import_id'], frozen['expected_manifest_digest'])
    if frozen != expected: raise ValueError('CAMERA_DEVELOPMENT_PLAN_CHANGED')
    output = Path(output)
    if output.exists(): raise ValueError('CAMERA_OUTPUT_EXISTS')
    started = time.monotonic(); rows = []; input_scope = None; snapshot_root = None
    try:
        with scope.prepare(Path(frozen['dataset_root']), frozen['import_id'],
                           expected_manifest_digest=frozen['expected_manifest_digest']) as inputs:
            input_scope = dict(inputs['input_scope'])
            snapshot_root = inputs['assessment_root']
            if len(inputs['selected_records']) != 240: raise ValueError('CAMERA_RECORD_SCOPE')
            pool = ThreadPoolExecutor(max_workers=POLICY['workers'])
            try:
                # At most two records are in flight. A timeout never leaves
                # the remaining corpus queued for work during executor cleanup.
                records = inputs['selected_records']
                for offset in range(0, len(records), POLICY['workers']):
                    remaining = POLICY['max_wall_seconds'] - (time.monotonic() - started)
                    if remaining <= 0: raise TimeoutError('CAMERA_DEVELOPMENT_DEADLINE')
                    pending = [pool.submit(assess, inputs['assessment_root'], row)
                               for row in records[offset:offset + POLICY['workers']]]
                    for future in pending:
                        remaining = POLICY['max_wall_seconds'] - (time.monotonic() - started)
                        if remaining <= 0: raise TimeoutError('CAMERA_DEVELOPMENT_DEADLINE')
                        rows.extend(future.result(timeout=remaining))
                    if offset % 16 == 14:
                        print(json.dumps({'completed_records': offset + len(pending), 'total_records': 240}), flush=True)
            finally:
                pool.shutdown(wait=True, cancel_futures=True)
            scope.assert_sources(inputs['input_scope']['source_sha256'])
        input_scope['snapshot_cleanup_completed'] = True
        if source_files() != frozen['source_sha256']:
            raise ValueError('CAMERA_SOURCE_CHANGED')
        report = {'schema_version': SCHEMA, 'status': 'completed', 'plan_sha256': plan_sha,
                  'source_sha256': frozen['source_sha256'], 'policy': POLICY,
                  'input_scope': input_scope, 'completed_records': len(rows) // 4,
                  'cpu_wall_seconds': time.monotonic() - started, 'physical_gpu_use': [],
                  'summary': aggregate(rows), 'raw_records': rows,
                  'qualified': False, 'quality_qualified': False, 'release_qualified': False,
                  'limitations': ['All fifteen validation groups were exposed previously; these are development diagnostics.',
                     'Neither camera-axis hypothesis is selected or independently qualified.',
                     'Unknown intrinsics remain ambiguous; segment directions are not metric trajectories.',
                     'Background identity, human source review and generated-command validity remain unqualified.']}
        write(output, report)
        return {k: v for k, v in report.items() if k != 'raw_records'}
    except BaseException as error:
        if not output.exists():
            write(output, {'schema_version': SCHEMA, 'status': 'failed', 'error_class': type(error).__name__,
                           'completed_window_observations': len(rows), 'plan_sha256': plan_sha,
                           'raw_records': rows, 'input_scope': input_scope,
                           'snapshot_cleanup_completed': snapshot_root is not None and not snapshot_root.exists(),
                           'qualified': False, 'release_qualified': False})
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['plan', 'run'])
    parser.add_argument('--root', type=Path); parser.add_argument('--import-id')
    parser.add_argument('--expected-manifest-digest'); parser.add_argument('--plan', type=Path)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args(); os.umask(0o077)
    if args.action == 'plan':
        value = plan(args.root, args.import_id, args.expected_manifest_digest)
        write(args.output, value); print(json.dumps({'plan_digest': value['digest']}))
    else:
        print(json.dumps(run(args.plan, args.output), sort_keys=True))


if __name__ == '__main__':
    main()
