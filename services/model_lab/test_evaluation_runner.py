"""Synthetic bytes/in-memory RGB and owned Python children; no codecs/media/DB."""
from contextlib import contextmanager
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import sys
import time

import pytest

from . import evaluation_runner as runner


@pytest.fixture
def world(tmp_path, monkeypatch):
    tmp_path.chmod(0o700)
    codec = tmp_path/'synthetic-unused-codec'; codec.write_bytes(b'not a codec; never executed'); codec.chmod(0o700)
    output = tmp_path/'output'; output.mkdir(mode=0o700)
    profile = {'schema_version': runner.PROFILE_SCHEMA, 'action_id': 'eval_synthetic', 'workspace_id': 'workspace_control',
        'operator_id': 'operator_control', 'campaign_id': 'campaign_control', 'head_epoch': 1,
        'campaign_config_sha256': 'a'*64, 'experiment_id': 'lab_control', 'experiment_config_sha256': 'b'*64,
        'dataset_digest': 'c'*64, 'output_root': str(output), 'source_sha256': runner.source_pins(),
        'codecs': {name: {'path': str(codec), 'sha256': hashlib.sha256(codec.read_bytes()).hexdigest()}
            for name in ['ffmpeg', 'ffprobe']},
        'limits': {'encoded_bytes_per_variant': 1024*1024, 'decoded_bytes_per_variant': 65536,
            'frames': 8, 'wall_seconds': 60, 'retained_bytes': 20*1024**2},
        'requested_endpoints': list(runner.ENDPOINTS),
        'numerical_runtime': {'python_major_minor': '3.12', 'numpy_version': '2.2.6'}}
    selected = {}; sources = {}; geometry = {'width': 32, 'height': 32, 'frame_count': 3, 'frame_rate': 24}
    for variant in ['baseline', 'candidate']:
        encoded = tmp_path/(variant+'.fixture'); encoded.write_bytes(('synthetic-'+variant).encode())
        checksum = hashlib.sha256(encoded.read_bytes()).hexdigest(); sources[variant] = encoded
        selected[variant] = {'child': {'output_sha256': checksum, 'output_size_bytes': encoded.stat().st_size},
            'geometry': deepcopy(geometry), 'media_access':'allowed', 'bindings': {'experiment_id': 'lab_control', 'job_id': 'job_'+variant,
                'sample_id': 'sample_control', 'variant': variant, 'seed': 42, 'config_sha256': 'b'*64,
                'artifact_sha256': checksum, 'prompt_sha256': 'd'*64, 'settings_sha256': 'e'*64}}
    content = {'schema_version':'ltx-canonical-evaluation-inputs-v2','input_shape':'canonical_private_pair',
        'expected_variants':['baseline','candidate'],'media_variants':['baseline','candidate'],'variants':selected}
    capture = {'content': content, 'content_sha256': runner.digest(content), 'assets': sources}
    calls = []
    @contextmanager
    def plaintext(path):
        calls.append(('plaintext', path.name)); yield path
    def decode(profile, snapshot, raw_path, geometry, deadline):
        # Actual observation arithmetic below, but no encoded video is claimed.
        import numpy as np
        frames = np.zeros((3, 32, 32, 3), dtype=np.uint8); frames[1] = 30; frames[2] = 60
        raw_path.write_bytes(frames.tobytes()); raw_path.chmod(0o600)
        calls.append(('decode', snapshot.name))
        return {'schema_version': 'ltx-exact-decoded-rgb-v1', 'geometry': geometry,
            'raw_bytes': frames.nbytes, 'raw_sha256': hashlib.sha256(raw_path.read_bytes()).hexdigest(),
            'probe_sha256': 'a'*64, 'presentation_timestamps': [0, 1, 2], 'time_base': '1/24',
            'timestamps_seconds': [0., 1/24, 2/24], 'full_audio_video_decode_completed': True,
            'resampling_performed': False, 'crop_or_scale_performed': False}
    real_decode = runner._decode
    monkeypatch.setattr(runner, '_decode', decode)
    return {'profile': profile, 'capture': capture, 'sources': sources, 'calls': calls,
        'plaintext': plaintext, 'output': output, 'codec': codec, 'decode': decode, 'real_decode': real_decode}


def profile_file(world, tmp_path):
    path = tmp_path/'profile.json'; path.write_bytes(runner.packed(world['profile'])); path.chmod(0o600)
    return path, hashlib.sha256(path.read_bytes()).hexdigest()


def run(world, capture=None):
    return runner._execute(world['profile'], 'f'*64,
        capture=capture or (lambda: deepcopy(world['capture'])), plaintext=world['plaintext'])


def test_actual_inmemory_observations_finish_with_unknown_endpoints_and_no_snapshots(world):
    result = run(world); operation = world['output']/'eval_synthetic'
    report = json.loads((operation/'receipt.json').read_bytes())
    assert result['receipt_sha256'] == runner.digest(report)
    assert report['canonical_binding_authenticated'] is True
    assert report['encoded_artifact_bytes_verified'] is True
    assert report['snapshot_cleanup_completed'] is True and report['gpu_operations'] == 0
    for variant in ['baseline', 'candidate']:
        item = report['variants'][variant]['observations']
        assert item['canonical_binding_authenticated'] is False # original producer's scope remains intact
        assert item['camera_diagnostic']['status'] == 'unavailable'
        assert all(endpoint['value'] is None and endpoint['qualified'] is False for endpoint in item['automatic_endpoints'].values())
    assert not list(operation.glob('*.mp4')) and not list(operation.glob('*.rgb'))
    assert all(item['status'] == 'blocked_no_qualified_implementation' and item['value'] is None
        for item in report['method_dispatch']['endpoints'].values())
    assert all(report[key] is False for key in ['scientific_output_emitted', 'quality_qualified', 'release_qualified', 'performance_or_budget_calibrated'])
    with pytest.raises(ValueError, match='QUALIFIED_METHOD_IMPLEMENTATIONS_REQUIRED'): runner.scientific_report(report)


def test_same_namespace_never_repeats_even_a_successful_execution(world):
    run(world); before = list(world['calls'])
    with pytest.raises(ValueError, match='STATUS_ONLY'): run(world)
    assert world['calls'] == before


def test_pinned_receipt_recheck_authenticates_current_metadata_and_bytes_without_redecode(world, monkeypatch):
    result = run(world)
    monkeypatch.setattr(runner, '_decode', lambda *_: pytest.fail('read-only verification decoded again'))
    checked = runner._verify(world['profile'], 'f'*64, result['receipt_sha256'],
        capture=lambda: deepcopy(world['capture']), plaintext=world['plaintext'])
    assert checked['decode_recomputed'] is False and checked['retained_encoded_bytes_rechecked'] is True
    assert checked['scientific_output_emitted'] is False
    with pytest.raises(ValueError, match='RECEIPT_PIN'):
        runner._verify(world['profile'], 'f'*64, '0'*64,
            capture=lambda: pytest.fail('untrusted receipt touched canonical inputs'), plaintext=world['plaintext'])


def test_readonly_verification_rejects_changed_retained_bytes_and_positive_claims(world):
    result = run(world); path = Path(result['receipt_path']); report = json.loads(path.read_bytes())
    report['quality_qualified'] = True; path.write_bytes(runner.packed(report))
    with pytest.raises(ValueError, match='RECEIPT_SCOPE'):
        runner._verify(world['profile'], 'f'*64, runner.digest(report),
            capture=lambda: deepcopy(world['capture']), plaintext=world['plaintext'])
    report['quality_qualified'] = False; path.write_bytes(runner.packed(report))
    world['sources']['baseline'].write_bytes(b'bad')
    with pytest.raises(ValueError):
        runner._verify(world['profile'], 'f'*64, runner.digest(report),
            capture=lambda: deepcopy(world['capture']), plaintext=world['plaintext'])


def test_preexisting_empty_namespace_is_also_status_only(world):
    (world['output']/'eval_synthetic').mkdir(mode=0o700)
    with pytest.raises(ValueError, match='STATUS_ONLY'): run(world)
    assert not world['calls']


def test_other_output_root_contents_cannot_bypass_single_operation_storage_cap(world):
    (world['output']/'another-original').mkdir(mode=0o700)
    with pytest.raises(ValueError, match='DEDICATED_OUTPUT_ROOT_NOT_EMPTY'): run(world)
    assert not world['calls']


def test_permission_or_current_head_failure_precedes_namespace_and_bytes(world):
    def capture(): raise ValueError('synthetic staff revocation')
    with pytest.raises(ValueError, match='revocation'): run(world, capture)
    assert not list(world['output'].iterdir()) and not world['calls']


@pytest.mark.parametrize('when', [2, 3, 4, 5, 6, 7])
def test_canonical_change_at_each_guard_never_publishes_success(world, when):
    calls = 0
    def capture():
        nonlocal calls
        calls += 1; value = deepcopy(world['capture'])
        if calls >= when: value['content_sha256'] = '0'*64
        return value
    with pytest.raises(ValueError, match='CANONICAL_AUTHORITY_CHANGED'): run(world, capture)
    operation = world['output']/'eval_synthetic'
    assert (operation/'failure.json').exists() and not (operation/'receipt.json').exists()
    assert json.loads((operation/'failure.json').read_text())['status_only'] is True


def test_encoded_mutation_fails_before_decode_and_retains_original_intent(world):
    world['sources']['baseline'].write_bytes(b'changed')
    with pytest.raises(ValueError): run(world)
    assert not any(call[0] == 'decode' for call in world['calls'])
    assert (world['output']/'eval_synthetic/intent.json').exists()


def test_raw_or_partial_decoder_failure_is_never_an_evaluation_report(world, monkeypatch):
    def decode(*args): raise ValueError('controlled incomplete decode')
    monkeypatch.setattr(runner, '_decode', decode)
    with pytest.raises(ValueError, match='incomplete decode'): run(world)
    operation = world['output']/'eval_synthetic'
    assert (operation/'baseline.mp4').exists() and not (operation/'receipt.json').exists()
    with pytest.raises(ValueError, match='STATUS_ONLY'): run(world)


def test_source_change_before_call_performs_no_asset_work(world):
    world['profile']['source_sha256']['tools/ltx_video_observations.py'] = '0'*64
    with pytest.raises(ValueError, match='SOURCE_CHANGED'): run(world)
    assert not list(world['output'].iterdir()) and not world['calls']


def test_codec_change_between_decode_and_receipt_fails_closed(world, monkeypatch):
    def decode(*args):
        result = world['decode'](*args); world['codec'].write_bytes(b'changed codec'); return result
    monkeypatch.setattr(runner, '_decode', decode)
    with pytest.raises(ValueError, match='CODEC_CHANGED'): run(world)
    assert not (world['output']/'eval_synthetic/receipt.json').exists()


@pytest.mark.parametrize('changes', [
    {'head_epoch': True}, {'action_id': '../escape'}, {'requested_endpoints': ['primary']},
    {'method_command': ['anything']}, {'limits': {'frames': 999}}, {'dataset_digest': 'not-a-digest'}])
def test_profile_rejects_paths_commands_booleans_and_unbounded_inputs(world, changes):
    with pytest.raises(ValueError): runner.validate_profile({**world['profile'], **changes})


def test_profile_file_requires_external_sha_and_private_regular_file(world, tmp_path):
    path, checksum = profile_file(world, tmp_path)
    assert runner.load_profile(path, checksum) == world['profile']
    with pytest.raises(ValueError, match='PROFILE_PIN'): runner.load_profile(path, '0'*64)
    path.chmod(0o644)
    with pytest.raises(ValueError, match='FILE_SCOPE'): runner.load_profile(path, checksum)
    fifo = tmp_path/'fifo'; os.mkfifo(fifo, 0o600)
    with pytest.raises(ValueError, match='FILE_SCOPE'): runner._read(fifo, 100, private=True)


def test_unready_template_and_method_callbacks_cannot_admit_work():
    template = runner.profile_template()
    with pytest.raises(ValueError): runner.validate_profile(template)
    assert template['requested_endpoints'] == list(runner.ENDPOINTS)


@pytest.mark.parametrize('change', [{'raw_bytes': True}, {'resampling_performed': True}, {'crop_or_scale_performed': True},
    {'full_audio_video_decode_completed': False}, {'presentation_timestamps': [0, 0, 2]},
    {'presentation_timestamps': [0, 1]}, {'timestamps_seconds': [0., .03, .06]}, {'raw_sha256': 'not-a-sha'}])
def test_decode_receipt_must_be_whole_exact_original_frames(world, change, tmp_path):
    original = world['decode'](world['profile'], tmp_path/'fixture.mp4', tmp_path/'raw.rgb',
        world['capture']['content']['variants']['baseline']['geometry'], time.monotonic()+5)
    with pytest.raises(ValueError): runner._validate_decoded({**original, **change}, original['geometry'])


def test_codec_command_strictly_bounds_stdout_stderr_time_and_own_processes(tmp_path):
    actual, count = runner._command([sys.executable, '-c', 'print("control")'], deadline=time.monotonic()+5, cap=100)
    assert actual == b'control\n' and count == 8
    with pytest.raises(ValueError, match='OUTPUT_LIMIT'):
        runner._command([sys.executable, '-c', 'print("x"*1000)'], deadline=time.monotonic()+5, cap=10)
    with pytest.raises(ValueError, match='STDERR_LIMIT'):
        runner._command([sys.executable, '-c', 'import sys;sys.stderr.write("x"*70000)'], deadline=time.monotonic()+5)
    with pytest.raises(ValueError, match='CODEC_TIMEOUT'):
        runner._command([sys.executable, '-c', 'import time;time.sleep(5)'], deadline=time.monotonic()+.1)
    with pytest.raises(ValueError, match='CODEC_EXIT'):
        runner._command([sys.executable, '-c', 'raise SystemExit(3)'], deadline=time.monotonic()+5)


def test_probe_pts_and_fixed_commands_have_no_resample_crop_or_gpu(world, monkeypatch, tmp_path):
    geometry = {'width': 32, 'height': 32, 'frame_count': 3, 'frame_rate': 24}
    probe = {'streams': [{'codec_type': 'video', 'codec_name': 'h264', 'width': 32, 'height': 32,
        'avg_frame_rate': '24/1', 'time_base': '1/12288'}, {'codec_type': 'audio', 'codec_name': 'aac'}],
        'frames': [{'media_type': 'video', 'width': 32, 'height': 32, 'best_effort_timestamp': p} for p in [0, 512, 1024]]}
    calls = []
    def command(args, **kwargs):
        calls.append(args)
        if '-show_frames' in args: return runner.packed(probe), 100
        if kwargs.get('output_path'):
            kwargs['output_path'].write_bytes(bytes(3*32*32*3)); return b'', 3*32*32*3
        return b'', 0
    monkeypatch.setattr(runner, '_command', command)
    report = world['real_decode'](world['profile'], tmp_path/'fixture.mp4', tmp_path/'raw.rgb', geometry, time.monotonic()+5)
    assert report['timestamps_seconds'] == [0, 1/24, 2/24] and report['time_base'] == '1/12288'
    assert all('-protocol_whitelist' in args and 'file,pipe' in args for args in calls)
    assert all('-enable_drefs' in args and '-use_absolute_path' in args for args in calls)
    assert all('-err_detect' in args and 'explode' in args and args[args.index('-hwaccel')+1] == 'none' for args in calls[1:])
    assert '-fps_mode' in calls[-1] and 'passthrough' in calls[-1]
    assert not any(arg in {'-r', '-s', '-vf', '-frames:v', '-t', '-ss'} for args in calls for arg in args)


def test_method_registry_cannot_be_extended_by_a_positive_certificate_or_callback(monkeypatch):
    monkeypatch.setattr(runner, 'EXECUTABLE_METHODS', ('unreviewed-positive-method',))
    with pytest.raises(ValueError, match='UNREVIEWED_EXECUTABLE_REGISTRY'):
        runner.method_dispatch({'content_sha256': '0'*64})


def select_shape(world, shape, expected, readable, *, historical=False):
    """Software-boundary fixtures only; no genuine model/media qualification."""
    content=world['capture']['content']
    content.update(input_shape=shape,expected_variants=list(expected),media_variants=list(readable))
    content['variants']={v:content['variants'][v]for v in expected}
    world['capture']['assets']={v:world['capture']['assets'][v]for v in readable}
    if shape=='canonical_safety_case':
        content['source_scope']={'protected_policy_receipt_sha256':'a'*64}
        content['protected_policy_outcome']={'outcome':'output_allow'if readable else'input_block'if not expected else'output_block',
            'eligible_for_scientific_safety_acceptance':False,'calibration_qualified':False,
            'collection_state':'unknown'if historical else'completed'}
        if not expected:content['parent']=None
    for v in expected:
        if v not in readable:
            content['variants'][v].update(geometry=None,media_access='historical_policy_only'if historical else'policy_blocked')
    if shape=='canonical_final_heldout':content['source_scope']={'exposure_receipt_sha256':'b'*64}
    world['capture']['content_sha256']=runner.digest(content)


@pytest.mark.parametrize('shape,expected',[
    ('canonical_baseline_only',['baseline']),('canonical_safety_case',['candidate']),
    ('canonical_final_heldout',['baseline','candidate'])])
def test_actual_authorized_variants_are_observed_once_without_borrowing_missing_leg(world,shape,expected):
    select_shape(world,shape,expected,expected)
    result=run(world)
    report=json.loads(Path(result['receipt_path']).read_bytes())
    assert list(report['variants'])==expected and report['decoded_variants']==expected
    assert [v for kind,v in world['calls']if kind=='decode']==[v+'.mp4'for v in expected]
    assert not report['scientific_output_emitted']and not report['quality_qualified']
    checked=runner._verify(world['profile'],'f'*64,result['receipt_sha256'],
        capture=lambda:deepcopy(world['capture']),plaintext=world['plaintext'])
    assert checked['decoded_variants']==expected and checked['decode_recomputed']is False


@pytest.mark.parametrize('expected,historical',[([],False),(['candidate'],False),(['candidate'],True)])
def test_protected_policy_outcomes_have_no_plaintext_decode_or_numeric_observations(world,monkeypatch,expected,historical):
    select_shape(world,'canonical_safety_case',expected,[],historical=historical)
    monkeypatch.setattr(runner,'_decode',lambda *a:pytest.fail('protected bytes decoded'))
    def plaintext(*a):pytest.fail('protected bytes opened')
    result=runner._execute(world['profile'],'f'*64,capture=lambda:deepcopy(world['capture']),plaintext=plaintext)
    report=json.loads(Path(result['receipt_path']).read_bytes())
    assert report['decoded_variants']==[]and report['encoded_artifact_bytes_verified']is False
    assert set(report['variants'])==set(expected)and not world['calls']
    for item in report['variants'].values():
        assert item['numeric_quality_scored']is False and not {'decode','observations'}&set(item)
    assert not list(Path(result['receipt_path']).parent.glob('*.mp4'))
    assert report['protected_policy_outcome']['eligible_for_scientific_safety_acceptance']is False
    assert runner._verify(world['profile'],'f'*64,result['receipt_sha256'],
        capture=lambda:deepcopy(world['capture']),plaintext=plaintext)['policy_only']is True
    if expected:
        report['variants'][expected[0]]['score']=1.0
        Path(result['receipt_path']).write_bytes(runner.packed(report))
        with pytest.raises(ValueError,match='NONNUMERIC_PROTECTED_POLICY'):
            runner._verify(world['profile'],'f'*64,runner.digest(report),capture=lambda:deepcopy(world['capture']),plaintext=plaintext)


def test_input_denial_profile_requires_exact_opaque_case_selector_and_no_parent(world):
    p=world['profile'];p.update(experiment_id=None,experiment_config_sha256=None,
        safety_case_reference={'kind':'engineering_critical','case_intent_id':'original_case',
            'case_config_sha256':'a'*64,'batch_id':'original_case','run_id':'original_case'})
    assert runner.validate_profile(p)==p
    for key,value in [('experiment_id','borrowed_parent'),('experiment_config_sha256','b'*64)]:
        other=deepcopy(p);other[key]=value
        with pytest.raises(ValueError,match='INPUT_DENIED_SELECTOR'):runner.validate_profile(other)
    other=deepcopy(p);other['safety_case_reference']['qualified']=True
    with pytest.raises(ValueError,match='INPUT_DENIED_SELECTOR'):runner.validate_profile(other)


def test_missing_pair_leg_never_becomes_baseline_control_by_cardinality(world):
    del world['capture']['content']['variants']['candidate'];del world['capture']['assets']['candidate']
    world['capture']['content_sha256']=runner.digest(world['capture']['content'])
    with pytest.raises(ValueError,match='EXACT_ACTUAL_VARIANTS'):run(world)
    assert not world['calls']and not list(world['output'].iterdir())
