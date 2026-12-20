"""Original in-memory numerical controls; no corpus, generated media or GPU."""
from copy import deepcopy
from types import ModuleType
import numpy as np
import pytest

from tools import ltx_video_observations as observations


def binding():
    return {'experiment_id': 'synthetic-experiment', 'job_id': 'synthetic-job', 'sample_id': 'synthetic-sample',
            'variant': 'baseline', 'seed': 42, 'config_sha256': 'a'*64, 'artifact_sha256': 'b'*64,
            'prompt_sha256': 'c'*64, 'settings_sha256': 'd'*64}


def solid(values):
    return np.stack([np.full((32, 48, 3), value, np.uint8) for value in values])


def unknown_endpoints(report):
    assert all(v['status'] == 'unavailable' and v['value'] is None and v['qualified'] is False
               for v in report['automatic_endpoints'].values())
    assert report['qualified'] is False and report['quality_qualified'] is False and report['release_qualified'] is False
    assert report['canonical_binding_authenticated'] is False and report['encoded_artifact_bytes_verified'] is False


def test_frozen_video_exact_duplicates_do_not_become_good_temporal_or_camera_score():
    report = observations.observe_frames(solid([10, 10, 10]), binding())
    photometric = report['photometric_observations']
    assert photometric['identical_adjacent_pairs'] == 2 and photometric['adjacent_pair_count'] == 2
    assert photometric['mean_absolute_rgb_delta_normalized'] == [0, 0]
    assert photometric['second_difference_mean'] == 0
    unknown_endpoints(report)
    assert observations.validate_report(report) == report


def test_analytic_flash_retains_raw_second_difference_without_flicker_verdict():
    report = observations.observe_frames(solid([0, 255, 0]), binding())
    photometric = report['photometric_observations']
    assert photometric['mean_absolute_rgb_delta_normalized'] == [1, 1]
    assert photometric['mean_absolute_rgb_second_difference_normalized'] == [2]
    assert photometric['changed_pixel_fractions'] == [1, 1]
    unknown_endpoints(report)


def test_linear_illumination_change_has_zero_second_difference_but_no_quality_claim():
    report = observations.observe_frames(solid([0, 64, 128]), binding())
    assert report['photometric_observations']['second_difference_mean'] == 0
    assert report['photometric_observations']['mean_absolute_rgb_delta_normalized'] == pytest.approx([64/255]*2)
    unknown_endpoints(report)


def test_legitimate_object_motion_cannot_be_ranked_by_photometric_difference():
    frames = solid([0, 0, 0])
    for index, frame in enumerate(frames): frame[8:16, 4+index*4:12+index*4, 0] = 255
    report = observations.observe_frames(frames, binding())
    assert all(v > 0 for v in report['photometric_observations']['mean_absolute_rgb_delta_normalized'])
    unknown_endpoints(report)


def test_missing_timestamps_are_not_imputed_as_24fps():
    report = observations.observe_frames(solid([0, 1]), binding())
    timing = report['timestamp_observations']
    assert timing['status'] == 'unavailable' and timing['uniform_rate_hz'] is None
    assert timing['pts_span_seconds'] is None and timing['nominal_frame_coverage_seconds'] is None
    assert report['photometric_observations']['second_difference_mean'] is None


def test_pts_span_is_distinct_from_nominal_120_frame_coverage():
    report = observations.observe_frames(solid([0]*120), binding(), timestamps=[i/24 for i in range(120)])
    timing = report['timestamp_observations']
    assert timing['uniform'] is True and timing['uniform_rate_hz'] == pytest.approx(24)
    assert timing['pts_span_seconds'] == pytest.approx(119/24)
    assert timing['nominal_frame_coverage_seconds'] == pytest.approx(5)
    assert 'not independently verified container duration' in timing['coverage_convention']


def test_irregular_timestamps_do_not_become_constant_rate_or_duration():
    timing = observations.observe_frames(solid([0, 1, 2]), binding(), timestamps=[0, .03, .1])['timestamp_observations']
    assert timing['status'] == 'observed' and timing['uniform'] is False
    assert timing['uniform_rate_hz'] is None and timing['nominal_frame_coverage_seconds'] is None
    assert timing['pts_span_seconds'] == .1


@pytest.mark.parametrize('times', [[0], [0, 0], [1, 0], [-1, 0], [False, 1], [0, float('nan')], [0, 10**500]])
def test_invalid_timestamp_metadata_fails_closed(times):
    with pytest.raises(ValueError, match='TIMESTAMP'):
        observations.observe_frames(solid([0, 1]), binding(), timestamps=times)


@pytest.mark.parametrize('frames', [np.zeros((1, 32, 32, 3), np.uint8), np.zeros((2, 31, 32, 3), np.uint8),
    np.zeros((2, 32, 32), np.uint8), np.zeros((2, 32, 32, 4), np.uint8), np.zeros((2, 32, 32, 3), float),
    np.broadcast_to(np.uint8(0), (241, 32, 32, 3)), np.broadcast_to(np.uint8(0), (120, 2048, 2048, 3)), None])
def test_invalid_or_unbounded_frames_are_rejected_without_copy(frames):
    with pytest.raises(ValueError, match='VIDEO_OBSERVATIONS_'):
        observations.observe_frames(frames, binding())


def test_readonly_noncontiguous_rgb_input_is_not_modified():
    frames = solid([0, 1, 2])[:, :, ::-1]
    frames.flags.writeable = False
    before = frames.copy(); report = observations.observe_frames(frames, binding())
    assert np.array_equal(frames, before) and not frames.flags.writeable
    assert report == observations.observe_frames(before, binding())


def test_metadata_bindings_are_exact_claims_not_authenticated_asset_bytes():
    frames = solid([0, 1]); first = observations.observe_frames(frames, binding())
    other = binding(); other['artifact_sha256'] = 'e'*64
    second = observations.observe_frames(frames, other)
    assert first['decoded_frames'] == second['decoded_frames'] and first['content_sha256'] != second['content_sha256']
    unknown_endpoints(first); unknown_endpoints(second)


@pytest.mark.parametrize('key,value', [('job_id', '/private/arbitrary'), ('seed', True), ('artifact_sha256', 'bad'),
                                     ('variant', 'winner'), ('qualified', True)])
def test_binding_identity_scope_or_positive_claim_is_rejected(key, value):
    supplied = binding(); supplied[key] = value
    with pytest.raises(ValueError, match='VIDEO_OBSERVATIONS_'):
        observations.observe_frames(solid([0, 1]), supplied)


def test_unknown_k_never_invokes_camera_estimator_or_assumes_focal_length(monkeypatch):
    from ml.ltx_lab import kubric_track_evaluation as camera
    monkeypatch.setattr(camera, 'recover_sequence', lambda *a, **k: pytest.fail('Unknown K cannot recover camera'))
    report = observations.observe_frames(solid([0]*49), binding())
    assert report['camera_diagnostic']['status'] == 'unavailable' and report['camera_diagnostic']['windows'] == []
    unknown_endpoints(report)


def test_existing_actual_optical_recovery_is_reused_not_requalified():
    from ml.ltx_lab.test_kubric_track_evaluation import rotation_frames
    from ml.ltx_lab.test_kubric_command_evaluation import K
    gray = rotation_frames(degrees=3, count=17)
    frames = np.stack([np.repeat(frame[:, :, None], 3, axis=2) for frame in gray])
    report = observations.observe_frames(frames, binding(), intrinsics=K)
    camera = report['camera_diagnostic']; first, short = camera['windows']
    assert first['status'] == 'recovered' and first['frame_indices'] == list(range(17))
    assert first['camera_command_qualified'] is False and first['background_assignment_verified'] is False
    assert first['world_orbit'] is None and first['metric_trajectory'] is None
    assert short['status'] == 'unavailable' and short['reason'] == 'insufficient_prefix_frames'
    assert camera['intrinsics_independently_authenticated'] is False
    unknown_endpoints(report)


def test_two_fixed_camera_prefixes_are_not_chosen_by_better_result(monkeypatch):
    from ml.ltx_lab import kubric_track_evaluation as camera
    calls = []
    def recover(frames, k, **kwargs):
        calls.append((len(frames), np.array(k), kwargs))
        return {'status': 'failed', 'reason': 'explicit synthetic geometry failure', 'camera_command_qualified': False}
    monkeypatch.setattr(camera, 'recover_sequence', recover)
    matrices = np.repeat(np.diag([50., 50., 1.])[None], 60, axis=0)
    report = observations.observe_frames(solid([0]*60), binding(), intrinsics=matrices)
    assert [c[0] for c in calls] == [17, 49]
    assert all(c[2] == {'intrinsics_known': True, 'seed': 191219} for c in calls)
    assert [row['status'] for row in report['camera_diagnostic']['windows']] == ['failed', 'failed']
    unknown_endpoints(report)


@pytest.mark.parametrize('name', ['v4', 'v3', 'geometry', 'v1'])
def test_cached_camera_module_from_another_checkout_cannot_execute(name, monkeypatch):
    import ml.ltx_lab as package
    from ml.ltx_lab import kubric_track_evaluation as camera
    actual = {'v4': camera, 'v3': camera.v3, 'geometry': camera.geometry,
              'v1': package.kubric_evaluation}[name]
    foreign = ModuleType(actual.__name__)
    foreign.__dict__.update(actual.__dict__)
    foreign.__file__ = '/different-checkout/'+actual.__name__.split('.')[-1]+'.py'
    if name == 'v4': monkeypatch.setattr(package, 'kubric_track_evaluation', foreign)
    elif name == 'v1': monkeypatch.setattr(package, 'kubric_evaluation', foreign)
    else: monkeypatch.setattr(camera, 'v3' if name == 'v3' else 'geometry', foreign)
    monkeypatch.setattr(camera.geometry, '_valid_k', lambda *_: pytest.fail('Wrong-origin geometry executed'))
    monkeypatch.setattr(camera, 'recover_sequence', lambda *a, **k: pytest.fail('Wrong-origin recovery executed'))
    with pytest.raises(ValueError, match='CAMERA_SOURCE_ORIGIN'):
        observations.observe_frames(solid([0]*17), binding(), intrinsics=np.diag([50., 50., 1.]))


def test_camera_dependency_alias_must_be_same_pinned_geometry_module(monkeypatch):
    from ml.ltx_lab import kubric_track_evaluation as camera
    alias = ModuleType(camera.geometry.__name__)
    alias.__dict__.update(camera.geometry.__dict__)
    monkeypatch.setattr(camera.v3, 'geometry', alias)
    monkeypatch.setattr(camera.geometry, '_valid_k', lambda *_: pytest.fail('Unbound dependency executed'))
    with pytest.raises(ValueError, match='CAMERA_SOURCE_DEPENDENCY'):
        observations.observe_frames(solid([0]*17), binding(), intrinsics=np.diag([50., 50., 1.]))


@pytest.mark.parametrize('k', [np.eye(4), np.diag([-1., 1., 1.]), np.ones((3, 3))*np.nan, True])
def test_invalid_declared_intrinsics_cannot_be_repaired_by_assumption(k):
    with pytest.raises(ValueError, match='INTRINSICS'):
        observations.observe_frames(solid([0]*17), binding(), intrinsics=k)


def test_report_tamper_does_not_pass_integrity_check():
    report = observations.observe_frames(solid([0, 1]), binding())
    report['decoded_frames']['frame_sha256'][0] = 'f'*64
    with pytest.raises(ValueError, match='REPORT_CHANGED'): observations.validate_report(report)


@pytest.mark.parametrize('change', ['qualification', 'endpoint', 'extra_field', 'camera'])
def test_recomputed_caller_digest_cannot_promote_or_expand_contract(change):
    report = observations.observe_frames(solid([0, 1]), binding())
    if change == 'qualification': report['qualified'] = True
    elif change == 'endpoint': report['automatic_endpoints']['primary'].update(status='measured', value=1, qualified=True)
    elif change == 'camera':
        report['camera_diagnostic']['windows'] = [{'qualified': True, 'camera_command_qualified': True}]
    else: report['primary_camera_command_qualified'] = True
    report['content_sha256'] = observations._digest({k: v for k, v in report.items() if k != 'content_sha256'})
    with pytest.raises(ValueError, match='VIDEO_OBSERVATIONS_'): observations.validate_report(report)


def test_current_primary_registration_reader_rejects_observation_report():
    from services.api.model_lab_camera_diagnostics import qualification
    report = observations.observe_frames(solid([0, 1]), binding())
    with pytest.raises(ValueError, match='CAMERA_DIAGNOSTIC_VERSION'): qualification(report)
