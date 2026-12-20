"""CPU observations of decoded RGB frames, never semantic/primary qualification.

The caller must separately authenticate retained assets and decode provenance.
This module opens source files for source pins, but no media/dataset files. It
uses no model, learned judge, network, database, credentials or GPU operation.
"""
from copy import deepcopy
import hashlib
import json
import math
from pathlib import Path
import re
from types import ModuleType

ROOT = Path(__file__).resolve().parents[1]
METHOD = 'ltx-decoded-video-observations-cpu-v1'
SCHEMA = 'ltx-decoded-video-observations-v1'
POLICY = {'maximum_frames': 240, 'maximum_pixels_per_frame': 1048576,
          'maximum_input_bytes': 192*1024**2, 'minimum_dimension': 32,
          'maximum_dimension': 2048, 'timestamp_uniform_tolerance_seconds': 1e-7,
          'maximum_timestamp_seconds': 86400,
          'camera_prefix_windows': [17, 49], 'camera_seed': 191219,
          'pixel_order': 'RGB', 'qualified': False}
SOURCES = ['tools/ltx_video_observations.py', 'ml/ltx_lab/kubric_track_evaluation.py',
           'ml/ltx_lab/kubric_command_evaluation.py', 'ml/ltx_lab/kubric_temporal_evaluation.py',
           'ml/ltx_lab/kubric_evaluation.py']
BINDING_FIELDS = {'experiment_id', 'job_id', 'sample_id', 'variant', 'seed',
                  'config_sha256', 'artifact_sha256', 'prompt_sha256', 'settings_sha256'}


def _require(condition, reason):
    if not condition: raise ValueError('VIDEO_OBSERVATIONS_'+reason)


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':'),
                                    allow_nan=False).encode()).hexdigest()


def source_pins():
    return {name: hashlib.sha256((ROOT/name).read_bytes()).hexdigest() for name in SOURCES}


def _bindings(value):
    _require(type(value) is dict and set(value) == BINDING_FIELDS, 'BINDING_FIELDS')
    for key in ['experiment_id', 'job_id', 'sample_id']:
        _require(type(value[key]) is str and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,119}', value[key]), 'IDENTITY')
    for key in ['config_sha256', 'artifact_sha256', 'prompt_sha256', 'settings_sha256']:
        _require(type(value[key]) is str and re.fullmatch(r'[0-9a-f]{64}', value[key]), 'DIGEST')
    _require(value['variant'] in ['baseline', 'candidate'] and type(value['variant']) is str
             and type(value['seed']) is int and 0 <= value['seed'] < 2**31, 'VARIANT_OR_SEED')
    return deepcopy(value)


def _timing(timestamps, count):
    if timestamps is None:
        return {'status': 'unavailable', 'reason': 'Presentation timestamps were not supplied.',
                'timestamps_sha256': None, 'uniform_rate_hz': None, 'pts_span_seconds': None,
                'nominal_frame_coverage_seconds': None}
    _require(isinstance(timestamps, (list, tuple)) and len(timestamps) == count, 'TIMESTAMPS')
    _require(all(type(v) in {int, float} and 0 <= v <= POLICY['maximum_timestamp_seconds']
                 and math.isfinite(v) for v in timestamps), 'TIMESTAMPS')
    values = [float(v) for v in timestamps]
    intervals = [b-a for a, b in zip(values, values[1:])]
    _require(all(v > 0 for v in intervals), 'TIMESTAMP_ORDER')
    mean = sum(intervals)/len(intervals)
    uniform = max(abs(v-mean) for v in intervals) <= POLICY['timestamp_uniform_tolerance_seconds']
    return {'status': 'observed', 'timestamps_sha256': _digest(values),
            'intervals_seconds': intervals, 'uniform': uniform,
            'uniform_rate_hz': 1/mean if uniform else None,
            'pts_span_seconds': values[-1]-values[0],
            'nominal_frame_coverage_seconds': count*mean if uniform else None,
            'coverage_convention': 'N equal frame intervals, not independently verified container duration.'}


def _camera(frames, intrinsics):
    import numpy as np
    if intrinsics is None:
        return {'status': 'unavailable', 'reason': 'Unknown intrinsics; no focal length is assumed.',
                'declared_intrinsics_sha256': None, 'windows': []}
    _require(isinstance(intrinsics, np.ndarray) and intrinsics.shape in [(3, 3), (len(frames), 3, 3)]
             and intrinsics.dtype.kind in 'fi' and np.isfinite(intrinsics).all(), 'INTRINSICS')
    from ml.ltx_lab import kubric_track_evaluation as camera
    from ml.ltx_lab import kubric_evaluation as original_camera
    # A cached import from another checkout must not execute while this report
    # claims source hashes from ROOT. Check before even validating K there.
    modules = [(camera, SOURCES[1]), (getattr(camera, 'v3', None), SOURCES[2]),
               (getattr(camera, 'geometry', None), SOURCES[3]), (original_camera, SOURCES[4])]
    for module, name in modules:
        _require(type(module) is ModuleType and type(getattr(module, '__file__', None)) is str
                 and Path(module.__file__).resolve() == (ROOT/name).resolve(), 'CAMERA_SOURCE_ORIGIN')
    _require(getattr(camera.v3, 'geometry', None) is camera.geometry, 'CAMERA_SOURCE_DEPENDENCY')
    matrices = (np.repeat(intrinsics[None], len(frames), axis=0) if intrinsics.shape == (3, 3) else intrinsics)
    _require(all(camera.geometry._valid_k(k) for k in matrices), 'INTRINSICS')
    import cv2
    windows = []
    for count in POLICY['camera_prefix_windows']:
        if len(frames) < count:
            windows.append({'frame_count': count, 'status': 'unavailable', 'reason': 'insufficient_prefix_frames',
                            'qualified': False, 'camera_command_qualified': False,
                            'background_assignment_verified': False})
            continue
        gray = [cv2.cvtColor(frame, cv2.COLOR_RGB2GRAY) for frame in frames[:count]]
        result = camera.recover_sequence(gray, matrices[:count], intrinsics_known=True,
                                         seed=POLICY['camera_seed'])
        windows.append({'frame_count': count, 'frame_indices': list(range(count)),
            'method_id': camera.METHOD, 'policy_digest': camera.policy_digest(),
            **{key: deepcopy(result[key]) for key in ['status', 'reason', 'relative_rotation',
                'conditional_relative_rotation', 'conditional_command', 'conditional_predicted_motion',
                'background_assignment_verified', 'camera_command_qualified'] if key in result},
            'world_orbit': None, 'metric_trajectory': None, 'qualified': False})
    return {'status': 'conditional_diagnostic_only', 'declared_intrinsics_sha256': _digest(matrices.tolist()),
            'intrinsics_independently_authenticated': False, 'opencv_version': cv2.__version__, 'windows': windows,
            'scope': 'Two fixed overlapping prefixes, initial optical coordinates. Not full-clip/world/subject motion.'}


def observe_frames(frames, bindings, *, timestamps=None, intrinsics=None):
    """Observe bounded decoded frames without loading media or estimating truth.

    Input is N,H,W,3 uint8 RGB. Metadata hashes bind caller claims; they do not
    prove that these pixels came from that encoded/canonical artifact. No pose,
    desired camera class, human label or positive qualification flag is accepted.
    """
    import numpy as np
    binding = _bindings(bindings)
    _require(isinstance(frames, np.ndarray) and frames.dtype == np.uint8 and frames.ndim == 4, 'RGB_UINT8')
    n, height, width, channels = frames.shape
    _require(2 <= n <= POLICY['maximum_frames'] and channels == 3
             and POLICY['minimum_dimension'] <= min(height, width) <= max(height, width) <= POLICY['maximum_dimension']
             and height*width <= POLICY['maximum_pixels_per_frame']
             and frames.nbytes <= POLICY['maximum_input_bytes'], 'INPUT_BOUNDS')
    hashes = []; adjacent = []; changed = []; second = []
    for index, frame in enumerate(frames):
        hashes.append(hashlib.sha256(np.ascontiguousarray(frame).tobytes()).hexdigest())
        if index:
            delta = frame.astype(np.float32)-frames[index-1].astype(np.float32)
            adjacent.append(float(np.mean(np.abs(delta), dtype=np.float64)/255))
            changed.append(float(np.any(frame != frames[index-1], axis=2).mean()))
        if index >= 2:
            delta = frame.astype(np.float32)-2*frames[index-1].astype(np.float32)+frames[index-2].astype(np.float32)
            second.append(float(np.mean(np.abs(delta), dtype=np.float64)/255))
    observations = {'adjacent_pair_count': n-1, 'identical_adjacent_pairs': sum(a == b for a, b in zip(hashes, hashes[1:])),
        'mean_absolute_rgb_delta_normalized': adjacent, 'changed_pixel_fractions': changed,
        'second_difference_triplet_count': n-2, 'mean_absolute_rgb_second_difference_normalized': second,
        'second_difference_mean': sum(second)/len(second) if second else None,
        'interpretation': 'Photometric facts only. Camera/object motion, illumination, cuts and frozen output confound quality interpretations.'}
    report = {'schema_version': SCHEMA, 'method_id': METHOD, 'policy_digest': _digest(POLICY),
        'source_sha256': source_pins(), 'bindings': binding,
        'numeric_runtime': {'numpy_version': np.__version__},
        'decoded_frames': {'shape': list(frames.shape), 'dtype': 'uint8', 'channel_order': 'RGB',
                           'bytes': frames.nbytes, 'frame_sha256': hashes, 'sequence_digest': _digest(hashes)},
        'timestamp_observations': _timing(timestamps, n), 'photometric_observations': observations,
        'camera_diagnostic': _camera(frames, intrinsics),
        'automatic_endpoints': {endpoint: {'status': 'unavailable', 'value': None, 'qualified': False, 'reason': reason}
            for endpoint, reason in {
                'primary': 'No independently qualified generated-video camera-command method or world/background references.',
                'prompt_adherence': 'No independently qualified semantic prompt evaluator or reference judgments.',
                'temporal_stability': 'Photometric differences and camera tracks do not establish qualified temporal/content quality.'}.items()},
        'canonical_binding_authenticated': False, 'encoded_artifact_bytes_verified': False,
        'generated_domain_calibration_performed': False, 'qualified': False,
        'quality_qualified': False, 'release_qualified': False}
    return {**report, 'content_sha256': _digest(report)}


def validate_report(report):
    """Check transport/source integrity; never authenticate caller asset claims."""
    _require(type(report) is dict and report.get('schema_version') == SCHEMA
             and report.get('method_id') == METHOD and report.get('policy_digest') == _digest(POLICY), 'REPORT_SCHEMA')
    _require(set(report) == {'schema_version', 'method_id', 'policy_digest', 'source_sha256', 'bindings',
        'numeric_runtime', 'decoded_frames', 'timestamp_observations', 'photometric_observations', 'camera_diagnostic',
        'automatic_endpoints', 'canonical_binding_authenticated', 'encoded_artifact_bytes_verified',
        'generated_domain_calibration_performed', 'qualified', 'quality_qualified', 'release_qualified',
        'content_sha256'}, 'REPORT_FIELDS')
    _require(report.get('content_sha256') == _digest({k: v for k, v in report.items() if k != 'content_sha256'})
             and report.get('source_sha256') == source_pins(), 'REPORT_CHANGED')
    _bindings(report.get('bindings'))
    _require(all(report.get(key) is False for key in ['canonical_binding_authenticated', 'encoded_artifact_bytes_verified',
        'generated_domain_calibration_performed', 'qualified', 'quality_qualified', 'release_qualified']), 'NO_QUALIFICATION')
    endpoints = report.get('automatic_endpoints')
    _require(type(endpoints) is dict and set(endpoints) == {'primary', 'prompt_adherence', 'temporal_stability'}
             and all(type(value) is dict and value.get('status') == 'unavailable' and value.get('value') is None
                     and value.get('qualified') is False for value in endpoints.values()), 'NO_QUALIFIED_ENDPOINT')
    camera = report.get('camera_diagnostic')
    _require(type(camera) is dict and camera.get('status') in {'unavailable', 'conditional_diagnostic_only'}
             and camera.get('intrinsics_independently_authenticated', False) is False
             and type(camera.get('windows')) is list
             and all(type(window) is dict and window.get('qualified') is False
                     and window.get('camera_command_qualified') is False
                     and window.get('background_assignment_verified', False) is False
                     and window.get('world_orbit') is None and window.get('metric_trajectory') is None
                     for window in camera['windows']), 'NO_QUALIFIED_CAMERA')
    return deepcopy(report)
