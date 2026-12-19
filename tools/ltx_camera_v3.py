"""Frozen exposed-validation experiment for the opt-in v3 camera diagnostic."""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import time

from tools import ltx_camera_development as old
from ml.ltx_lab import kubric_command_evaluation as candidate

ROOT = Path(__file__).resolve().parents[1]
POLICY = {'records': 240, 'windows': [17, 49], 'workers': 2, 'max_wall_seconds': 2400,
    'intrinsics_conditions': ['known_intrinsics', 'assumed_intrinsics'],
    'assumed_focal_width_ratio': .8, 'rotation_limit_degrees': 5.,
    'axis_invariant_rotation_angle_limit_degrees': 2.,
    'axis_hypotheses': ['published_c2w', 'blender_to_optical_hypothesis'],
    'axis_audit_pixel_threshold': 1.5, 'cluster_unit': 'scene',
    'cohort': 'all-240-previously-exposed-validation-records',
    'primary_metric_qualification': 'derived-by-method-adapter;never-inferred-from-endpoint-gain'}


def sources():
    names = list(old.source_files()) + ['ml/ltx_lab/kubric_command_evaluation.py',
        'ml/ltx_lab/test_kubric_command_evaluation.py', 'tools/ltx_camera_v3.py']
    return {name: hashlib.sha256((ROOT/name).read_bytes()).hexdigest() for name in sorted(set(names))}


def plan(root, import_id, manifest, controls, controls_sha):
    import cv2
    import numpy as np
    old.plan(root, import_id, manifest)  # Existing strict metadata/path syntax checks; no corpus reads.
    control, observed = old.private_json(Path(controls))
    if observed != controls_sha or control.get('frozen_policy_sha256') != candidate.policy_digest():
        raise ValueError('CAMERA_CONTROL_PIN')
    if control.get('source_sha256') != sources() or control.get('failed') != 0 or control.get('passed') != control.get('cases'):
        raise ValueError('CAMERA_CONTROL_SOURCE_OR_RESULT')
    return {'schema_version': 'kubric-camera-command-plan-v3', 'dataset_root': str(root),
        'import_id': import_id, 'dataset_manifest_digest': manifest,
        'controls_path': str(controls), 'controls_sha256': controls_sha, 'policy': POLICY,
        'candidate_policy_digest': candidate.policy_digest(), 'source_sha256': sources(),
        'packages': {'numpy': np.__version__, 'opencv': cv2.__version__},
        'fresh_independent_assessment': False, 'human_review_substitution': False,
        'gpu_or_model_calls_admitted': False}


def axis_audit(points, matrices, extrinsics, count):
    """Assess fixed source conventions; never send these poses to recovery."""
    import numpy as np
    if not points or len(points['first']) < 32: return {'status': 'insufficient_matches'}
    a, b = np.asarray(points['first']), np.asarray(points['last'])
    ah, bh = np.c_[a, np.ones(len(a))], np.c_[b, np.ones(len(b))]
    ka, kb = matrices[0], matrices[count-1]; result = {}
    for name in POLICY['axis_hypotheses']:
        rotation, direction, translated = old.pose_truth(extrinsics, 0, count-1, name)
        if translated:
            t = -rotation @ direction
            skew = np.array([[0, -t[2], t[1]], [t[2], 0, -t[0]], [-t[1], t[0], 0]])
            fundamental = np.linalg.inv(kb).T @ skew @ rotation @ np.linalg.inv(ka)
            lb, la = ah @ fundamental.T, bh @ fundamental
            residual = np.sqrt(np.sum(bh * lb, axis=1)**2 /
                np.maximum(np.sum(lb[:, :2]**2 + la[:, :2]**2, axis=1), 1e-20))
            kind = 'published-pose-sampson-residual'
        else:
            projected = ah @ (kb @ rotation @ np.linalg.inv(ka)).T
            residual = np.linalg.norm(projected[:, :2]/projected[:, 2:] - b, axis=1)
            kind = 'published-rotation-transfer-residual'
        result[name] = {'kind': kind, 'matches': len(a), 'median_pixels': float(np.median(residual)),
            'within_1_5_pixels_fraction': float(np.mean(residual <= POLICY['axis_audit_pixel_threshold']))}
    return {'status': 'conditional_source_compatibility_only', 'hypotheses': result,
            'selected_convention': None, 'archive_axis_contract_verified': False}


def compact(value):
    allowed = ['status', 'reason', 'relative_rotation', 'camera_displacement_direction_in_initial_frame',
        'conditional_command', 'conditional_predicted_motion', 'path_observable', 'temporal_aliasing_unresolved',
        'background_assignment_verified', 'camera_command_qualified', 'geometry_branch', 'geometry_refinement',
        'refinement_before_median_pixels', 'refinement_after_median_pixels']
    result = {k: value[k] for k in allowed if k in value}
    if 'midpoint' in value: result['midpoint'] = compact(value['midpoint'])
    diagnostics = value.get('diagnostics', {})
    if diagnostics:
        result['diagnostics'] = {k: v for k, v in diagnostics.items()
            if k not in {'correspondences', 'full_frame_geometry', 'peripheral_geometry'}}
        for kind in ['full_frame_geometry', 'peripheral_geometry']:
            if kind in diagnostics: result['diagnostics'][kind] = compact(diagnostics[kind])
    if 'segments' in value:
        result['segments'] = [{k: s[k] for k in ['start_frame', 'end_frame', 'status', 'reason'] if k in s}
                              for s in value['segments']]
    return result


def assess(root, row):
    import cv2
    import numpy as np
    from ml.ltx_lab import kubric_evaluation as v1, kubric_temporal_evaluation as v2
    try:
        decoded = v1._frames(root/row['video'], set(range(49)))
        frames = [decoded[i] for i in range(49)]
    except (ValueError, cv2.error): frames = None
    with np.load(root/row['pose'], allow_pickle=False) as arrays:
        real_k, extrinsics = arrays['intrinsics'], arrays['extrinsics']
    records = []
    for count in POLICY['windows']:
        for condition in POLICY['intrinsics_conditions']:
            known = condition == 'known_intrinsics'
            assumed = np.array([[.8*row['width'], 0, row['width']/2],
                                [0, .8*row['width'], row['height']/2], [0, 0, 1.]])
            matrices = real_k[:count] if known else np.repeat(assumed[None], count, axis=0)
            seed = int(hashlib.sha256((row['sample_id']+str(count)).encode()).hexdigest()[:6], 16)
            if frames is None:
                first = second = third = candidate.failure('video_decode_failed')
            else:
                first = v1.recover_pair(frames[0], frames[count-1], matrices[0], matrices[-1], seed=seed)
                second = v2.recover_sequence(frames[:count], matrices, intrinsics_known=known, seed=seed)
                third = candidate.recover_sequence(frames[:count], matrices, intrinsics_known=known,
                                                    seed=seed, include_correspondences=True)
            points = third.get('diagnostics', {}).get('correspondences')
            assessment = {}
            for convention in POLICY['axis_hypotheses']:
                truth = old.pose_truth(extrinsics, 0, count-1, convention)
                measured = {}
                for name, result in [('v1', first), ('v2', second), ('v3', third)]:
                    values = old.errors(result, truth)
                    recovered = result.get('relative_rotation')
                    values['axis_invariant_rotation_angle_error_degrees'] = (
                        abs(candidate.rotation_angle(np.asarray(recovered)) - candidate.rotation_angle(truth[0]))
                        if recovered is not None else None)
                    measured[name] = values
                assessment[convention] = measured
            records.append({'sample_id': row['sample_id'], 'group_id': row['group_id'],
                'frame_count': count, 'intrinsics_condition': condition,
                'truth': {'primary_camera_command': None,
                          'primary_truth_limit': 'World/subject anchors and archive optical conversion not independently established.'},
                'v1': compact(first), 'v2': compact(second), 'candidate': compact(third),
                'assessment': assessment, 'axis_audit': axis_audit(points, real_k, extrinsics, count)})
    return records


def aggregate(records):
    summary = {}
    for condition in POLICY['intrinsics_conditions']:
        part = [r for r in records if r['intrinsics_condition'] == condition]
        result = {'observations': len(part), 'independent_exposed_scene_groups': len({r['group_id'] for r in part})}
        for convention in POLICY['axis_hypotheses']:
            table = {}
            for method in ['v1', 'v2', 'v3']:
                rows = [r['assessment'][convention][method] for r in part]
                successes = sum(r['rotation_within_5_degrees'] for r in rows)
                angle_successes = sum(r['accepted_estimate'] and
                    r['axis_invariant_rotation_angle_error_degrees'] is not None and
                    r['axis_invariant_rotation_angle_error_degrees'] <= 2. for r in rows)
                grouped = {group: sum(r['assessment'][convention][method]['rotation_within_5_degrees']
                    for r in part if r['group_id'] == group)/sum(r['group_id'] == group for r in part)
                    for group in sorted({r['group_id'] for r in part})}
                table[method] = {'recovered': sum(r['accepted_estimate'] for r in rows),
                    'rotation_within_5_degrees': successes, 'all_window_rotation_success': successes/len(part),
                    'axis_invariant_angle_within_2_degrees': angle_successes,
                    'scene_group_rotation_success': grouped}
            result[convention] = table
        summary[condition] = result
    return summary


def run(plan_path, expected_sha, output):
    from ml.ltx_lab import kubric_validation_scope as scope
    frozen, observed = old.private_json(Path(plan_path))
    if observed != expected_sha: raise ValueError('CAMERA_PLAN_EXTERNAL_PIN')
    if frozen != plan(frozen['dataset_root'], frozen['import_id'], frozen['dataset_manifest_digest'],
                      frozen['controls_path'], frozen['controls_sha256']): raise ValueError('CAMERA_PLAN_CHANGED')
    output = Path(output)
    if output.exists(): raise ValueError('CAMERA_REPORT_EXISTS')
    started = time.monotonic(); rows = []; input_scope = None
    try:
        with scope.prepare(Path(frozen['dataset_root']), frozen['import_id'],
                           expected_manifest_digest=frozen['dataset_manifest_digest']) as inputs:
            input_scope = dict(inputs['input_scope'])
            records = inputs['selected_records']
            with ThreadPoolExecutor(max_workers=2) as pool:
                for offset in range(0, len(records), 2):
                    pending = [pool.submit(assess, inputs['assessment_root'], row) for row in records[offset:offset+2]]
                    for future in pending:
                        remaining = POLICY['max_wall_seconds'] - (time.monotonic()-started)
                        if remaining <= 0: raise TimeoutError('CAMERA_DEADLINE')
                        rows.extend(future.result(timeout=remaining))
                    print(json.dumps({'completed_records': offset+len(pending), 'total_records': 240}), flush=True)
            scope.assert_sources(inputs['input_scope']['source_sha256'])
        input_scope['snapshot_cleanup_completed'] = True
        if sources() != frozen['source_sha256']: raise ValueError('CAMERA_SOURCE_CHANGED')
        controls, _ = old.private_json(Path(frozen['controls_path']))
        report = {'schema_version': 'kubric-camera-command-evaluation-v3', 'method_id': candidate.METHOD,
            'status': 'completed', 'policy_digest': candidate.policy_digest(), 'benchmark_policy': POLICY,
            'source_sha256': sources(), 'dataset_manifest_digest': frozen['dataset_manifest_digest'],
            'plan_sha256': expected_sha, 'controls': controls, 'input_scope': input_scope,
            'validation': {'records': rows, 'window_observations': len(rows), 'cluster_unit': 'scene',
                           'exposed_development_only': True, 'metrics': aggregate(rows)},
            'cpu_wall_seconds': time.monotonic()-started, 'gpu_calls': 0,
            'quality_qualified': False, 'release_qualified': False}
        report['qualification'] = candidate.qualification_for_registration(report)
        old.write(output, report)
        return {'status': 'completed', 'report_sha256': hashlib.sha256(output.read_bytes()).hexdigest(),
                'cpu_wall_seconds': report['cpu_wall_seconds'], 'metrics': report['validation']['metrics'],
                'qualification': report['qualification']}
    except BaseException as error:
        if not output.exists(): old.write(output, {'schema_version': 'kubric-camera-command-evaluation-v3',
            'status': 'failed', 'error_class': type(error).__name__, 'completed_window_observations': len(rows),
            'records': rows, 'input_scope': input_scope, 'qualified': False})
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['plan', 'run'])
    parser.add_argument('--dataset-root', type=Path); parser.add_argument('--import-id')
    parser.add_argument('--expected-manifest-digest'); parser.add_argument('--controls', type=Path)
    parser.add_argument('--controls-sha256'); parser.add_argument('--plan', type=Path)
    parser.add_argument('--expected-plan-sha256'); parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    if args.action == 'plan':
        value = plan(args.dataset_root, args.import_id, args.expected_manifest_digest, args.controls, args.controls_sha256)
        old.write(args.output, value); print(json.dumps({'plan_sha256': hashlib.sha256(args.output.read_bytes()).hexdigest()}))
    else: print(json.dumps(run(args.plan, args.expected_plan_sha256, args.output)))


if __name__ == '__main__': main()
