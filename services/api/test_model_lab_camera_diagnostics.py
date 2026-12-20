"""Development-only evidence cannot promote a conditional camera diagnostic."""
from copy import deepcopy

import pytest

from .model_lab_camera_diagnostics import qualification


@pytest.fixture
def report():
    from ml.ltx_lab import kubric_track_evaluation as candidate
    from tools import ltx_camera_v4 as driver
    rows = [{'sample_id': f'scn{scene:05d}-cam{camera:02d}', 'group_id': f'scn{scene:05d}',
        'frame_count': count, 'intrinsics_condition': condition}
        for scene in range(15) for camera in range(16) for count in [17, 49]
        for condition in ['known_intrinsics', 'assumed_intrinsics']]
    value = {'schema_version': 'kubric-camera-track-evaluation-v4', 'status': 'completed',
        'method_id': candidate.METHOD, 'policy_digest': candidate.policy_digest(),
        'source_sha256': driver.sources(), 'dataset_manifest_digest': 'd' * 64,
        'validation': {'records': rows, 'cluster_unit': 'scene', 'exposed_development_only': True},
        'gpu_calls': 0, 'quality_qualified': False, 'release_qualified': False,
        'input_scope': {'dataset_manifest_digest': 'd' * 64, 'train_records_opened': False,
            'test_records_opened': False, 'train_media_opened': False, 'sealed_test_media_accessed': False,
            'archive_opened': False, 'selection_before_asset_verification': True,
            'external_manifest_pin_required': True, 'snapshot_cleanup_completed': True,
            'reference_images_opened': 0, 'total_validation_records': 240,
            'selected_validation_records': 240, 'selected_video_files_hashed': 240,
            'selected_pose_files_hashed': 240, 'snapshot_video_files': 240, 'snapshot_pose_files': 240}}
    value['qualification'] = candidate.qualification_for_registration(value)
    return value


def test_complete_development_report_remains_unqualified(report):
    result = qualification(report)
    assert result['qualified'] is False and result['primary_coverage'] == 0.
    assert result['development_only'] is True and result['fresh_independent_qualification'] is False
    assert result['dataset_manifest_digest'] == 'd' * 64
    assert 'world_orbit_subject_anchor_support' in result['blockers']


@pytest.mark.parametrize('damage', ['primary', 'source', 'training', 'test', 'cleanup',
    'references', 'subset', 'duplicate', 'dataset', 'gpu', 'version', 'missing_scope', 'bad_rows'])
def test_changed_scope_or_edited_qualification_is_rejected(report, damage):
    value = deepcopy(report)
    if damage == 'primary': value['qualification']['qualified'] = True
    elif damage == 'source': value['source_sha256']['tools/ltx_camera_v4.py'] = '0' * 64
    elif damage == 'training': value['input_scope']['train_media_opened'] = True
    elif damage == 'test': value['input_scope']['sealed_test_media_accessed'] = True
    elif damage == 'cleanup': value['input_scope']['snapshot_cleanup_completed'] = False
    elif damage == 'references': value['input_scope']['reference_images_opened'] = 1
    elif damage == 'subset': value['input_scope']['selected_validation_records'] = 239
    elif damage == 'duplicate': value['validation']['records'][-1] = value['validation']['records'][0]
    elif damage == 'dataset': value['input_scope']['dataset_manifest_digest'] = '0' * 64
    elif damage == 'gpu': value['gpu_calls'] = False
    elif damage == 'version': value['schema_version'] = 'unapproved-camera-method'
    elif damage == 'missing_scope': value['input_scope'] = None
    elif damage == 'bad_rows': value['validation']['records'] = [None]
    with pytest.raises(ValueError): qualification(value)
