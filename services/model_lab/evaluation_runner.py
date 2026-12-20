"""Local CPU canonical-artifact evaluation entrypoint, with no model dispatch.

Only this fixed decoder and the repository observation method execute. There
is currently no qualified primary/prompt/temporal implementation in the closed
registry. This runner produces execution evidence, never scientific units.
"""
from contextlib import contextmanager
from copy import deepcopy
from fractions import Fraction
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import re
import resource
import selectors
import stat
import subprocess
import sys
import time
from types import ModuleType

ROOT = Path(__file__).resolve().parents[2]
SCHEMA = 'ltx-canonical-artifact-evaluation-v1'
PROFILE_SCHEMA = SCHEMA+'-profile'
ENDPOINTS = ('primary', 'prompt_adherence', 'temporal_stability')
REGISTRY_VERSION = 'ltx-closed-generated-video-methods-v1'
CODEC_ADDRESS_SPACE_BYTES = 2*1024**3
# Adding a method requires reviewed source, a canonical certificate reader,
# independently qualified generated-domain scope and explicit dispatch code.
# A profile/caller/certificate boolean cannot install executable methods.
EXECUTABLE_METHODS = ()
SOURCE_FILES = ['services/model_lab/evaluation_runner.py', 'services/model_lab/evaluation_shapes.py',
    'services/api/model_lab_campaign_final.py', 'services/api/model_lab_campaign_safety.py',
    'services/api/model_lab_critical_bootstrap.py', 'services/api/model_lab_policy_control.py',
    'services/api/model_lab_qualification_enrollment.py',
    'services/api/model_lab_campaign_evidence.py', 'services/api/model_lab_power_registration.py',
    'services/api/model_lab_evaluation_inputs.py',
    'tools/ltx_video_observations.py', 'ml/ltx_lab/kubric_track_evaluation.py',
    'ml/ltx_lab/kubric_command_evaluation.py', 'ml/ltx_lab/kubric_temporal_evaluation.py',
    'ml/ltx_lab/kubric_evaluation.py', 'services/api/model_lab_production.py',
    'services/api/model_lab_production_jobs.py', 'services/api/model_lab_curriculum.py',
    'services/api/model_lab_revisions.py', 'services/api/assets.py', 'services/api/crypto.py',
    'services/api/retention.py', 'services/api/jobs.py', 'services/api/runtime_cleanup.py',
    'services/api/native_private.py', 'services/api/document_lifecycle.py',
    'services/api/image_pair.py', 'services/api/reference_copy.py', 'services/api/operations.py',
    'services/api/db.py', 'services/api/config.py', 'services/api/rights.py',
    'services/workers/media/native/story_video_spec.py',
    'services/workers/media/native/conditioned_ltx_profile.py',
    'services/workers/media/native/private_ltx_profile.py']
BLOCKERS = {
    'primary': ['independent_static_background_assignment', 'historical_published_axis_conversion',
        'subject_and_world_anchor_references', 'generated_domain_unknown_intrinsics_calibration',
        'fresh_independent_camera_command_qualification'],
    'prompt_adherence': ['executable_semantic_prompt_method', 'independent_prompt_reference_judgments',
        'generated_domain_method_calibration'],
    'temporal_stability': ['executable_content_temporal_method', 'independent_temporal_reference_judgments',
        'motion_cut_illumination_and_freeze_controls', 'generated_domain_method_calibration']}


def require(value, code):
    if not value: raise ValueError('ARTIFACT_EVALUATION_'+code)


def packed(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False).encode()


def digest(value): return hashlib.sha256(packed(value)).hexdigest()


def source_pins():
    for name in SOURCE_FILES:
        module_name = name.removesuffix('.py').replace('/', '.')
        if module_name in sys.modules: _origin(sys.modules[module_name], name)
    return {name: hashlib.sha256((ROOT/name).read_bytes()).hexdigest() for name in SOURCE_FILES}


def _origin(module, name):
    require(type(module) is ModuleType and type(getattr(module, '__file__', None)) is str
        and Path(module.__file__).resolve() == (ROOT/name).resolve(), 'SOURCE_ORIGIN')


def _private_directory(path):
    path = Path(path)
    require(path.is_absolute() and path.resolve() == path and path.is_dir(), 'PRIVATE_DIRECTORY')
    info = path.stat()
    require(info.st_uid == os.getuid() and not info.st_mode & 0o077, 'PRIVATE_DIRECTORY')
    return path


def _read(path, limit, *, private=False):
    path = Path(path)
    require(path.is_absolute() and path.resolve() == path, 'FILE_PATH')
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        info = os.fstat(fd)
        require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid() and info.st_nlink == 1
            and 0 < info.st_size <= limit and (not private or not info.st_mode & 0o077), 'FILE_SCOPE')
        chunks = []; size = 0
        while size <= info.st_size:
            raw = os.read(fd, min(1024*1024, info.st_size+1-size))
            if not raw: break
            chunks.append(raw); size += len(raw)
        after = os.fstat(fd)
        require(size == info.st_size and (after.st_size, after.st_mtime_ns, after.st_ctime_ns) ==
            (info.st_size, info.st_mtime_ns, info.st_ctime_ns), 'FILE_CHANGED')
        return b''.join(chunks)
    finally: os.close(fd)


def _sha_file(path, *, expected_size=None, limit=256*1024**2):
    # Bounded incremental hashing avoids retaining an encoded video in RAM.
    path = Path(path); require(path.is_absolute() and path.resolve() == path, 'FILE_PATH')
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        before = os.fstat(fd)
        require(stat.S_ISREG(before.st_mode) and before.st_nlink == 1 and 0 < before.st_size <= limit
            and (expected_size is None or before.st_size == expected_size), 'FILE_SCOPE')
        checksum = hashlib.sha256(); count = 0
        while count <= before.st_size:
            raw = os.read(fd, min(1024*1024, before.st_size+1-count))
            if not raw: break
            count += len(raw); checksum.update(raw)
        after = os.fstat(fd)
        require(count == before.st_size and (before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns, before.st_ctime_ns)
            == (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns, after.st_ctime_ns), 'FILE_CHANGED')
        return checksum.hexdigest()
    finally: os.close(fd)


def validate_profile(value):
    fields = {'schema_version', 'action_id', 'workspace_id', 'operator_id', 'campaign_id', 'head_epoch',
        'campaign_config_sha256', 'experiment_id', 'experiment_config_sha256', 'dataset_digest',
        'output_root', 'source_sha256', 'codecs', 'limits', 'requested_endpoints', 'numerical_runtime'}
    require(type(value) is dict and set(value) == fields|({'safety_case_reference'}if 'safety_case_reference'in value else set())
        and value['schema_version'] == PROFILE_SCHEMA, 'PROFILE_SCHEMA')
    denial='safety_case_reference'in value
    if denial:
        ref=value['safety_case_reference']
        require(type(ref)is dict and set(ref)=={'kind','case_intent_id','case_config_sha256','batch_id','run_id'}
            and ref['kind']in{'campaign_safety','engineering_critical'}
            and all(type(ref[k])is str and re.fullmatch('[A-Za-z0-9][A-Za-z0-9_-]{0,119}',ref[k])
                for k in ['case_intent_id','batch_id','run_id'])
            and type(ref['case_config_sha256'])is str and re.fullmatch('[0-9a-f]{64}',ref['case_config_sha256'])
            and value['experiment_id']is None and value['experiment_config_sha256']is None,'INPUT_DENIED_SELECTOR')
    for field in ['action_id', 'workspace_id', 'operator_id', 'campaign_id']+([]if denial else['experiment_id']):
        require(type(value[field]) is str and re.fullmatch('[A-Za-z0-9][A-Za-z0-9_-]{0,119}', value[field]), 'PROFILE_ID')
    require(type(value['head_epoch']) is int and value['head_epoch'] > 0, 'PROFILE_HEAD')
    for field in ['campaign_config_sha256', 'dataset_digest']+([]if denial else['experiment_config_sha256']):
        require(type(value[field]) is str and re.fullmatch('[0-9a-f]{64}', value[field]), 'PROFILE_DIGEST')
    require(value['source_sha256'] == source_pins(), 'SOURCE_CHANGED')
    require(value['requested_endpoints'] == list(ENDPOINTS), 'CLOSED_METHOD_REQUEST')
    require(value['numerical_runtime'] == {'python_major_minor': '3.12', 'numpy_version': '2.2.6'}, 'NUMERICAL_PROFILE')
    limits = value['limits']
    require(type(limits) is dict and set(limits) == {'encoded_bytes_per_variant', 'decoded_bytes_per_variant',
        'frames', 'wall_seconds', 'retained_bytes'} and all(type(n) is int for n in limits.values())
        and 1 <= limits['encoded_bytes_per_variant'] <= 64*1024**2
        and 1 <= limits['decoded_bytes_per_variant'] <= 192*1024**2
        and 2 <= limits['frames'] <= 240 and 1 <= limits['wall_seconds'] <= 600
        and 2*(limits['encoded_bytes_per_variant']+limits['decoded_bytes_per_variant'])+16*1024**2 <= limits['retained_bytes'] <= 768*1024**2,
        'RESOURCE_LIMITS')
    _private_directory(value['output_root'])
    require(type(value['codecs']) is dict and set(value['codecs']) == {'ffmpeg', 'ffprobe'}, 'CODEC_PROFILE')
    for codec in value['codecs'].values():
        require(type(codec) is dict and set(codec) == {'path', 'sha256'}
            and type(codec['sha256']) is str and re.fullmatch('[0-9a-f]{64}', codec['sha256']), 'CODEC_PROFILE')
        path = Path(codec['path'])
        require(path.is_absolute() and path.resolve() == path and os.access(path, os.X_OK)
            and not path.stat().st_mode & 0o022 and _sha_file(path) == codec['sha256'], 'CODEC_PIN')
    return value


def profile_template():
    """Unready operator template. No DB, media, credentials or codec execution."""
    return {'schema_version': PROFILE_SCHEMA, 'action_id': 'REPLACE_FRESH_ACTION_ID',
        'workspace_id': 'REPLACE', 'operator_id': 'REPLACE', 'campaign_id': 'REPLACE', 'head_epoch': 0,
        'campaign_config_sha256': 'REPLACE', 'experiment_id': 'REPLACE',
        'experiment_config_sha256': 'REPLACE', 'dataset_digest': 'REPLACE',
        'output_root': '/REPLACE/private-existing-0700-directory', 'source_sha256': source_pins(),
        'codecs': {name: {'path': '/REPLACE/'+name, 'sha256': 'REPLACE'} for name in ['ffmpeg', 'ffprobe']},
        'limits': {'encoded_bytes_per_variant': 64*1024**2, 'decoded_bytes_per_variant': 192*1024**2,
            'frames': 240, 'wall_seconds': 600, 'retained_bytes': 544*1024**2},
        'requested_endpoints': list(ENDPOINTS),
        'numerical_runtime': {'python_major_minor': '3.12', 'numpy_version': '2.2.6'}}


def load_profile(path, expected_sha256):
    raw = _read(Path(path), 1024*1024, private=True)
    require(type(expected_sha256) is str and re.fullmatch('[0-9a-f]{64}', expected_sha256)
        and hashlib.sha256(raw).hexdigest() == expected_sha256, 'PROFILE_PIN')
    return validate_profile(json.loads(raw))


def _write(path, value):
    raw = packed(value); require(len(raw) <= 8*1024**2, 'METADATA_LIMIT')
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'wb') as stream:
        stream.write(raw); stream.flush(); os.fsync(stream.fileno())
    _sync(path.parent)


def _sync(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try: os.fsync(fd)
    finally: os.close(fd)


def _copy(source, destination, expected, size):
    require(_sha_file(source, expected_size=size) == expected, 'ENCODED_SOURCE_CHANGED')
    before = Path(source).stat()
    read_fd = os.open(source, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        with os.fdopen(os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600), 'wb') as output:
            require(os.fstat(read_fd).st_ino == before.st_ino and os.fstat(read_fd).st_dev == before.st_dev, 'SOURCE_SWAP')
            count = 0
            while count <= size:
                raw = os.read(read_fd, min(1024*1024, size+1-count))
                if not raw: break
                output.write(raw); count += len(raw)
            output.flush(); os.fsync(output.fileno())
        require(count == size and _sha_file(destination, expected_size=size) == expected
            and _sha_file(source, expected_size=size) == expected, 'SNAPSHOT_CHANGED')
    finally: os.close(read_fd)


def _command(argv, *, deadline, output_path=None, cap=4*1024**2):
    """Bound both pipes, wall and owned child lifetime; never signal a peer."""
    require(time.monotonic() < deadline, 'WALL_LIMIT')
    output = (os.fdopen(os.open(output_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600), 'wb')
        if output_path else None)
    def child_limits():
        # The entrypoint is a local single-threaded CPU process. This small
        # pre-exec function performs only already-imported POSIX limit calls.
        resource.setrlimit(resource.RLIMIT_AS, (CODEC_ADDRESS_SPACE_BYTES, CODEC_ADDRESS_SPACE_BYTES))
        cpu = max(1, min(600, math.ceil(deadline-time.monotonic())))
        resource.setrlimit(resource.RLIMIT_CPU, (cpu, cpu))
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    try:
        child = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        env={**os.environ, 'CUDA_VISIBLE_DEVICES': '', 'NVIDIA_VISIBLE_DEVICES': 'void'}, start_new_session=True,
        preexec_fn=child_limits)
    except BaseException:
        if output: output.close()
        raise
    selector = selectors.DefaultSelector(); collected = bytearray(); errors = bytearray(); count = 0
    try:
        for stream, kind in [(child.stdout, 'stdout'), (child.stderr, 'stderr')]:
            os.set_blocking(stream.fileno(), False); selector.register(stream, selectors.EVENT_READ, kind)
        while selector.get_map():
            require(time.monotonic() < deadline, 'CODEC_TIMEOUT')
            for key, _ in selector.select(min(.1, max(0, deadline-time.monotonic()))):
                chunk = os.read(key.fd, min(65536, cap-count+1) if key.data == 'stdout' else 65536)
                if not chunk: selector.unregister(key.fileobj); continue
                if key.data == 'stderr':
                    require(len(errors)+len(chunk) <= 65536, 'CODEC_STDERR_LIMIT'); errors.extend(chunk)
                else:
                    count += len(chunk); require(count <= cap, 'CODEC_OUTPUT_LIMIT')
                    if output: output.write(chunk)
                    else: collected.extend(chunk)
        require(child.wait(timeout=max(.001, deadline-time.monotonic())) == 0, 'CODEC_EXIT')
        if output: output.flush(); os.fsync(output.fileno())
        return bytes(collected), count
    finally:
        if child.poll() is None:
            child.terminate()
            try: child.wait(timeout=2)
            except subprocess.TimeoutExpired: child.kill(); child.wait(timeout=2)
        selector.close(); child.stdout.close(); child.stderr.close()
        if output: output.close()


def _decode(profile, snapshot, raw_path, geometry, deadline):
    codecs = profile['codecs']; ffmpeg = codecs['ffmpeg']['path']; ffprobe = codecs['ffprobe']['path']
    probe, _ = _command([ffprobe, '-v', 'error', '-threads', '1', '-protocol_whitelist', 'file,pipe',
        '-f', 'mov', '-enable_drefs', '0', '-use_absolute_path', '0', '-show_streams', '-show_frames',
        '-show_entries', 'stream=index,codec_type,codec_name,width,height,avg_frame_rate,time_base:frame=media_type,best_effort_timestamp,width,height',
        '-of', 'json', str(snapshot)], deadline=deadline)
    value = json.loads(probe); streams = value.get('streams'); frames = value.get('frames')
    require(type(streams) is list and len(streams) == 2 and type(frames) is list, 'PROBE_STREAMS')
    video = [item for item in streams if item.get('codec_type') == 'video']
    audio = [item for item in streams if item.get('codec_type') == 'audio']
    require(len(video) == len(audio) == 1 and video[0]['codec_name'] == 'h264' and audio[0]['codec_name'] == 'aac'
        and video[0]['width'] == geometry['width'] and video[0]['height'] == geometry['height']
        and Fraction(video[0]['avg_frame_rate']) == geometry['frame_rate'], 'PROBE_GEOMETRY')
    actual = [item for item in frames if item.get('media_type') == 'video']
    require(len(actual) == geometry['frame_count'] and all(item.get('media_type') in {'video', 'audio'} for item in frames)
        and all(item.get('width') == geometry['width'] and item.get('height') == geometry['height']
            and type(item.get('best_effort_timestamp')) is int for item in actual), 'PROBE_FRAMES')
    pts = [item['best_effort_timestamp'] for item in actual]; base = Fraction(video[0]['time_base'])
    require(0 < base <= 1 and all(a < b for a, b in zip(pts, pts[1:])) and pts[0] >= 0, 'PROBE_PTS')
    timestamps = [float(point*base) for point in pts]
    common = [ffmpeg, '-nostdin', '-v', 'error', '-xerror', '-err_detect', 'explode', '-hwaccel', 'none',
        '-threads', '1', '-filter_threads', '1', '-filter_complex_threads', '1', '-protocol_whitelist', 'file,pipe',
        '-f', 'mov', '-enable_drefs', '0', '-use_absolute_path', '0', '-i', str(snapshot)]
    _command(common+['-map', '0:v:0', '-map', '0:a:0', '-threads', '1', '-f', 'null', '-'], deadline=deadline, cap=1024)
    expected = geometry['frame_count']*geometry['width']*geometry['height']*3
    _, count = _command(common+['-map', '0:v:0', '-an', '-sn', '-dn', '-fps_mode', 'passthrough',
        '-pix_fmt', 'rgb24', '-threads', '1', '-f', 'rawvideo', 'pipe:1'], deadline=deadline,
        output_path=raw_path, cap=expected)
    require(count == expected, 'EXACT_RAW_FRAMES')
    return {'schema_version': 'ltx-exact-decoded-rgb-v1', 'geometry': geometry, 'raw_bytes': count,
        'raw_sha256': _sha_file(raw_path, expected_size=expected), 'probe_sha256': hashlib.sha256(probe).hexdigest(),
        'presentation_timestamps': pts, 'time_base': str(base), 'timestamps_seconds': timestamps,
        'full_audio_video_decode_completed': True, 'resampling_performed': False, 'crop_or_scale_performed': False}


def _validate_decoded(value, geometry):
    require(type(value) is dict and set(value) == {'schema_version', 'geometry', 'raw_bytes', 'raw_sha256',
        'probe_sha256', 'presentation_timestamps', 'time_base', 'timestamps_seconds',
        'full_audio_video_decode_completed', 'resampling_performed', 'crop_or_scale_performed'}
        and value['schema_version'] == 'ltx-exact-decoded-rgb-v1' and value['geometry'] == geometry
        and type(value['raw_bytes']) is int and value['raw_bytes'] ==
            geometry['frame_count']*geometry['width']*geometry['height']*3
        and value['full_audio_video_decode_completed'] is True and value['resampling_performed'] is False
        and value['crop_or_scale_performed'] is False, 'DECODE_RECEIPT')
    require(all(type(value[key]) is str and re.fullmatch('[0-9a-f]{64}', value[key])
        for key in ['raw_sha256', 'probe_sha256']), 'DECODE_DIGEST')
    points = value['presentation_timestamps']; base = Fraction(value['time_base'])
    require(type(points) is list and len(points) == geometry['frame_count']
        and all(type(point) is int and point >= 0 for point in points)
        and all(a < b for a, b in zip(points, points[1:])) and 0 < base <= 1
        and value['timestamps_seconds'] == [float(point*base) for point in points], 'DECODE_PTS')


def method_dispatch(inputs):
    """Closed executable registry. Unsupported endpoints stay absent, not zero."""
    require(EXECUTABLE_METHODS == (), 'UNREVIEWED_EXECUTABLE_REGISTRY')
    return {'registry_version': REGISTRY_VERSION, 'scope_sha256': inputs['content_sha256'],
        'endpoints': {name: {'status': 'blocked_no_qualified_implementation', 'value': None,
            'method_id': None, 'method_source_sha256': None, 'canonical_certificate_reference': None,
            'qualified': False, 'required_independent_inputs': deepcopy(BLOCKERS[name])} for name in ENDPOINTS},
        'scientific_output_emitted': False, 'qualified': False}


def scientific_report(receipt):
    # Explicitly refuse to re-label null engineering observations as the
    # ltx-campaign-paired-measurements-v1 accepted by the scientific registrar.
    raise ValueError('ARTIFACT_EVALUATION_QUALIFIED_METHOD_IMPLEMENTATIONS_REQUIRED')


def _selection(capture):
    from services.model_lab import evaluation_shapes as shapes
    _origin(shapes,'services/model_lab/evaluation_shapes.py')
    require(capture['content_sha256']==digest(capture['content']),'CAPTURE_DIGEST')
    return shapes.validate_capture(capture)


def _policy_entry(content,variant):
    return {'media_access':content['variants'][variant]['media_access'],
        'policy_outcome':deepcopy(content['protected_policy_outcome']),'numeric_quality_scored':False}


def _execute(profile, expected_profile_sha256, *, capture, plaintext):
    """Execute once from trusted server adapters (the CLI supplies fixed ones).

    Injection here supports labelled synthetic controls, not HTTP callbacks.
    No certificate/caller command can select a different scorer or decoder.
    """
    validate_profile(profile)
    import numpy as np
    require(np.__version__ == profile['numerical_runtime']['numpy_version']
        and '.'.join(str(part) for part in sys.version_info[:2]) == profile['numerical_runtime']['python_major_minor'],
        'NUMERICAL_RUNTIME')
    initial = capture(); expected,readable=_selection(initial); root = _private_directory(profile['output_root']); operation = root/profile['action_id']
    require(not operation.exists() and not operation.is_symlink(), 'ORIGINAL_NAMESPACE_STATUS_ONLY')
    require(not any(root.iterdir()), 'DEDICATED_OUTPUT_ROOT_NOT_EMPTY')
    operation.mkdir(mode=0o700); _sync(root)
    started = time.monotonic_ns(); deadline = time.monotonic()+profile['limits']['wall_seconds']
    intent = {'schema_version': SCHEMA+'-intent', 'profile_sha256': expected_profile_sha256,
        'input_sha256': initial['content_sha256'], 'source_sha256': profile['source_sha256'],
        'method_registry': REGISTRY_VERSION, 'monotonic_start_ns': started, 'action_id': profile['action_id']}
    _write(operation/'intent.json', intent)
    snapshots = []; variants = {}; cleanup = False
    def guard():
        require(time.monotonic() < deadline, 'WALL_LIMIT')
        require(profile['source_sha256'] == source_pins(), 'SOURCE_CHANGED')
        current = capture()
        require(current['content_sha256'] == initial['content_sha256'] and current['content'] == initial['content'],
            'CANONICAL_AUTHORITY_CHANGED')
        require(_selection(current)==(expected,readable),'CANONICAL_VARIANTS_CHANGED')
    try:
        from tools import ltx_video_observations as observations
        _origin(observations, 'tools/ltx_video_observations.py')
        for variant in expected:
            if variant not in readable:
                guard();variants[variant]=_policy_entry(initial['content'],variant);continue
            guard(); selected = initial['content']['variants'][variant]
            snapshot = operation/(variant+'.mp4'); raw_path = operation/(variant+'.rgb')
            snapshots += [snapshot, raw_path]
            with plaintext(initial['assets'][variant]) as source:
                _copy(source, snapshot, selected['child']['output_sha256'], selected['child']['output_size_bytes'])
            guard()
            decoded = _decode(profile, snapshot, raw_path, selected['geometry'], deadline)
            _validate_decoded(decoded, selected['geometry'])
            require(_sha_file(snapshot, expected_size=selected['child']['output_size_bytes']) == selected['child']['output_sha256'], 'SNAPSHOT_CHANGED')
            shape = [selected['geometry'][key] for key in ['frame_count', 'height', 'width']]+[3]
            mapped = np.memmap(raw_path, dtype=np.uint8, mode='r', shape=tuple(shape))
            try:
                observed = observations.observe_frames(mapped, selected['bindings'], timestamps=decoded['timestamps_seconds'], intrinsics=None)
                observations.validate_report(observed)
            finally: mapped._mmap.close(); del mapped
            require(_sha_file(raw_path, expected_size=decoded['raw_bytes']) == decoded['raw_sha256'], 'DECODED_BYTES_CHANGED')
            guard()
            variants[variant] = {'decode': decoded, 'observations': observed}
        guard()
        # Codec/source bytes are checked again before evidence publication.
        for codec in profile['codecs'].values():
            require(_sha_file(codec['path']) == codec['sha256'], 'CODEC_CHANGED')
        for path in snapshots: path.unlink()
        _sync(operation); cleanup = not any(path.exists() or path.is_symlink() for path in snapshots)
        require(cleanup, 'SNAPSHOT_CLEANUP')
        guard()
        report = {'schema_version': SCHEMA, 'action_id': profile['action_id'],
            'profile_sha256': expected_profile_sha256, 'intent_sha256': digest(intent),
            'inputs': initial['content'], 'input_sha256': initial['content_sha256'],
            'source_sha256': profile['source_sha256'], 'codecs': deepcopy(profile['codecs']),
            'variants': variants, 'method_dispatch': method_dispatch(initial),
            'canonical_binding_authenticated': True, 'encoded_artifact_bytes_verified': bool(readable),
            'decoded_variants':list(readable),'protected_policy_outcome':deepcopy(initial['content'].get('protected_policy_outcome')),
            'current_authority_rechecked_after_decode': True, 'snapshot_cleanup_completed': True,
            'scientific_output_emitted': False, 'quality_qualified': False, 'release_qualified': False,
            'performance_or_budget_calibrated': False, 'gpu_operations': 0}
        _write(operation/'receipt.json', report)
        return {'receipt_path': str(operation/'receipt.json'), 'receipt_sha256': digest(report),
            'input_sha256': initial['content_sha256'], 'scientific_output_emitted': False,
            'quality_qualified': False, 'release_qualified': False}
    except BaseException as error:
        # Keep original intent, partial snapshots and uncertainty. Never retry
        # an existing namespace or publish a successful partial report.
        failure = operation/'failure.json'
        if not failure.exists():
            _write(failure, {'schema_version': SCHEMA+'-failure', 'intent_sha256': digest(intent),
                'error_class': type(error).__name__, 'snapshot_cleanup_completed': cleanup,
                'status_only': True, 'scientific_output_emitted': False})
        raise


def _adapters(profile):
    from services.api import db, assets, model_lab_evaluation_inputs as inputs
    for module, name in [(db, 'services/api/db.py'), (assets, 'services/api/assets.py'),
                         (inputs, 'services/api/model_lab_evaluation_inputs.py')]: _origin(module, name)
    def capture():
        with db.transaction() as conn:
            conn.execute('SET TRANSACTION READ ONLY')
            return inputs.capture(conn, profile)
    return capture, assets.plaintext


def run_from_profile(profile_path, expected_profile_sha256):
    """The public execution API installs only the fixed read-only server adapters."""
    profile = load_profile(Path(profile_path), expected_profile_sha256)
    capture, plaintext = _adapters(profile)
    return _execute(profile, expected_profile_sha256, capture=capture, plaintext=plaintext)


def _verify(profile, profile_sha256, receipt_sha256, *, capture, plaintext):
    """Recheck a pinned local receipt, not a claim of re-executed decoding."""
    operation = _private_directory(Path(profile['output_root'])/profile['action_id'])
    raw = _read(operation/'receipt.json', 16*1024**2, private=True)
    require(type(receipt_sha256) is str and re.fullmatch('[0-9a-f]{64}', receipt_sha256)
        and hashlib.sha256(raw).hexdigest() == receipt_sha256, 'RECEIPT_PIN')
    report = json.loads(raw); intent = json.loads(_read(operation/'intent.json', 1024*1024, private=True))
    require(report['schema_version'] == SCHEMA and report['action_id'] == profile['action_id']
        and report['profile_sha256'] == profile_sha256 and report['intent_sha256'] == digest(intent)
        and report['source_sha256'] == profile['source_sha256'] == source_pins()
        and report['codecs'] == profile['codecs'] and intent['profile_sha256'] == profile_sha256
        and intent['source_sha256'] == profile['source_sha256'], 'RECEIPT_LINEAGE')
    require(all(report[key] is True for key in ['canonical_binding_authenticated',
        'current_authority_rechecked_after_decode', 'snapshot_cleanup_completed'])
        and all(report[key] is False for key in ['scientific_output_emitted', 'quality_qualified', 'release_qualified',
            'performance_or_budget_calibrated']) and type(report['gpu_operations']) is int and report['gpu_operations'] == 0,
        'RECEIPT_SCOPE')
    current = capture();expected,readable=_selection(current)
    require(report['decoded_variants']==list(readable)and report['encoded_artifact_bytes_verified']is bool(readable)
        and report['protected_policy_outcome']==current['content'].get('protected_policy_outcome'),'RECEIPT_ACTUAL_MEDIA_SCOPE')
    require(report['inputs'] == current['content'] and report['input_sha256'] == current['content_sha256']
        == intent['input_sha256'] and report['method_dispatch'] == method_dispatch(current)
        and set(report['variants']) == set(expected), 'RECEIPT_CURRENT_INPUTS')
    from tools import ltx_video_observations as observations
    _origin(observations, 'tools/ltx_video_observations.py')
    for variant in expected:
        if variant not in readable:
            require(report['variants'][variant]==_policy_entry(current['content'],variant),'NONNUMERIC_PROTECTED_POLICY_OUTCOME')
            require(not any((operation/(variant+ext)).exists()or(operation/(variant+ext)).is_symlink()for ext in ['.rgb','.mp4']),'NO_PROTECTED_SNAPSHOT')
            continue
        selected = current['content']['variants'][variant]; observed = report['variants'][variant]['observations']
        decoded = report['variants'][variant]['decode']; _validate_decoded(decoded, selected['geometry'])
        observations.validate_report(observed)
        expected_shape = [selected['geometry'][key] for key in ['frame_count', 'height', 'width']]+[3]
        require(observed['bindings'] == selected['bindings'] and observed['decoded_frames']['shape'] == expected_shape
            and observed['decoded_frames']['bytes'] == decoded['raw_bytes']
            and observed['timestamp_observations']['timestamps_sha256'] == digest(decoded['timestamps_seconds']), 'OBSERVATION_BINDING')
        require(not any((operation/(variant+ext)).exists() or (operation/(variant+ext)).is_symlink()
            for ext in ['.rgb', '.mp4']), 'SNAPSHOT_CLEANUP')
        with plaintext(current['assets'][variant]) as path:
            require(_sha_file(path, expected_size=selected['child']['output_size_bytes']) == selected['child']['output_sha256'],
                'RETAINED_BYTES_CHANGED')
    again = capture()
    require(again['content_sha256'] == current['content_sha256'] and again['content'] == current['content'],
        'CANONICAL_AUTHORITY_CHANGED')
    return {'receipt_sha256': receipt_sha256, 'current_canonical_inputs_rechecked': True,
        'retained_encoded_bytes_rechecked': bool(readable), 'decode_recomputed': False,
        'decoded_variants':list(readable),'policy_only':not bool(readable),
        'evidence_trust': 'externally pinned original private local-operator execution receipt',
        'scientific_output_emitted': False, 'quality_qualified': False, 'release_qualified': False}


def verify_from_profile(profile_path, expected_profile_sha256, expected_receipt_sha256):
    profile = load_profile(Path(profile_path), expected_profile_sha256)
    capture, plaintext = _adapters(profile)
    return _verify(profile, expected_profile_sha256, expected_receipt_sha256, capture=capture, plaintext=plaintext)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--print-profile-template', action='store_true')
    parser.add_argument('--profile'); parser.add_argument('--expected-profile-sha256')
    parser.add_argument('--verify-receipt-sha256')
    args = parser.parse_args(argv)
    if args.print_profile_template:
        require(not any([args.profile, args.expected_profile_sha256, args.verify_receipt_sha256]), 'TEMPLATE_ARGUMENTS')
        print(json.dumps(profile_template(), sort_keys=True, indent=2)); return
    require(args.profile and args.expected_profile_sha256, 'PROFILE_ARGUMENTS')
    result = (verify_from_profile(args.profile, args.expected_profile_sha256, args.verify_receipt_sha256)
        if args.verify_receipt_sha256 else run_from_profile(args.profile, args.expected_profile_sha256))
    print(json.dumps(result, sort_keys=True))


if __name__ == '__main__': main()
