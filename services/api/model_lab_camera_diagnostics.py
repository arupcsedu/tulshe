"""Fixed camera-report readers; development diagnostics grant no qualification."""
from copy import deepcopy
import re


def qualification(report):
    if type(report) is not dict:
        raise ValueError('CAMERA_DIAGNOSTIC_REPORT')
    if report.get('schema_version') == 'kubric-camera-command-evaluation-v3':
        from ml.ltx_lab.kubric_command_evaluation import qualification_for_registration
        return qualification_for_registration(report)
    if report.get('schema_version') != 'kubric-camera-track-evaluation-v4':
        raise ValueError('CAMERA_DIAGNOSTIC_VERSION')
    validation, scope = report.get('validation'), report.get('input_scope')
    if (type(validation) is not dict or type(scope) is not dict
            or type(validation.get('records')) is not list
            or any(type(row) is not dict for row in validation['records'])):
        raise ValueError('CAMERA_DIAGNOSTIC_REPORT')
    from ml.ltx_lab import kubric_track_evaluation as candidate
    from tools import ltx_camera_v4 as driver
    result = candidate.qualification_for_registration(report)
    manifest = report.get('dataset_manifest_digest')
    if (type(manifest) is not str or not re.fullmatch(r'[0-9a-f]{64}', manifest)
            or report.get('source_sha256') != driver.sources()
            or report.get('qualification') != result
            or report.get('gpu_calls') != 0 or type(report.get('gpu_calls')) is not int
            or any(report.get(key) is not False for key in ['quality_qualified', 'release_qualified'])
            or scope.get('dataset_manifest_digest') != manifest
            or any(scope.get(key) is not False for key in ['train_records_opened', 'test_records_opened',
                'train_media_opened', 'sealed_test_media_accessed', 'archive_opened'])
            or any(scope.get(key) is not True for key in ['selection_before_asset_verification',
                'external_manifest_pin_required', 'snapshot_cleanup_completed'])
            or type(scope.get('reference_images_opened')) is not int or scope['reference_images_opened'] != 0
            or any(type(scope.get(key)) is not int or scope[key] != 240 for key in
                ['total_validation_records', 'selected_validation_records', 'selected_video_files_hashed',
                 'selected_pose_files_hashed', 'snapshot_video_files', 'snapshot_pose_files'])):
        raise ValueError('CAMERA_DIAGNOSTIC_DEVELOPMENT_SCOPE')
    # The supported method always abstains from primary qualification. A
    # caller's booleans or improved conditional geometry cannot replace the
    # missing independent background/world/axis/unknown-intrinsics evidence.
    if result['qualified'] is not False or not result['blockers']:
        raise ValueError('CAMERA_DIAGNOSTIC_PRIMARY_ABSTENTION')
    return {**deepcopy(result), 'dataset_manifest_digest': manifest,
        'development_only': True, 'fresh_independent_qualification': False}
