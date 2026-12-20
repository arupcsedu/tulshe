"""CPU controls for native text/image/master dispatch, temporal bounds and drain."""
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
import hashlib
import io
import json
import sys

import pytest

from . import story_ltx_binding as binding, conditioned_ltx_profile as pins
from .validation import MediaError


@pytest.fixture
def native(tmp_path):
    models = tmp_path / 'models'
    source = tmp_path / 'source'
    source.mkdir()
    for relative in pins.COMPONENT_FILES.values():
        path = models / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b'CPU control only; never model weights')
    return binding.NativeLTXStoryBinding({'model_path': str(models), 'source_path': str(source),
        'checkpoint_digest': pins.CHECKPOINT_DIGEST, 'component_files': deepcopy(pins.COMPONENT_FILES),
        'max_execution_seconds': 10800})


@pytest.mark.parametrize('duration', range(1, 31))
def test_native_windows_cover_exact_duration_plus_one_without_unbounded_window(duration):
    layout = binding.chunk_layout(duration)
    assert sum(row['pixel_frames'] - row['incoming_carry_frames'] for row in layout) == duration * 24 + 1
    assert all(0 < row['pixel_frames'] <= 121 and (row['pixel_frames'] - 1) % 8 == 0 for row in layout)
    for previous, current in zip(layout, layout[1:]):
        assert current['start_frame'] == previous['start_frame'] + previous['pixel_frames'] - 25
        assert previous['outgoing_carry_frames'] == current['incoming_carry_frames'] == 25
    assert len(layout) <= 8


def test_thirty_seconds_uses_seven_full_windows_and_one_short_window():
    assert [row['pixel_frames'] for row in binding.chunk_layout(30)] == [121] * 7 + [49]


@pytest.mark.parametrize('reference,master,mode', [
    (False, False, 'ti2vid'), (True, False, 'ti2vid'),
    (False, True, 'a2vid'), (True, True, 'a2vid'),
])
def test_optional_sources_dispatch_true_native_entrypoints(native, tmp_path, reference, master, mode):
    image = tmp_path / 'accepted.png'
    audio = tmp_path / 'accepted.wav'
    image.write_bytes(b'CPU source control')
    audio.write_bytes(b'CPU source control')
    prompt = '--pipeline is literal prompt text'
    argv = native.command(prompt, {'duration_seconds': 30, 'seed': 7}, tmp_path / 'native.mp4',
        reference_path=image if reference else None, master_path=audio if master else None,
        master_offset_ms=1000 if master else 0)
    assert argv[:4] == ['/opt/ltx/bin/python', '-m', 'services.workers.media.native.story_ltx_worker', mode]
    assert '--prompt=' + prompt in argv and '--prompt' not in argv
    assert argv[argv.index('--num-frames') + 1] == '721'
    assert argv[argv.index('--chunk-pixel-frames') + 1] == '121'
    assert argv[argv.index('--chunk-carry-frames') + 1] == '25'
    assert ('--image' in argv) is reference and ('--audio-path' in argv) is master
    assert '--enhance-prompt' not in argv and '--quantization' not in argv


@pytest.mark.parametrize('change', [
    {'duration_seconds': True}, {'duration_seconds': 0}, {'duration_seconds': 31},
    {'duration_seconds': 1.5}, {'width': 1024}, {'height': True}, {'num_inference_steps': 1},
    {'frame_rate': 30}, {'seed': -1}, {'seed': True}, {'unknown': 'value'},
])
def test_unaccepted_duration_geometry_or_options_never_dispatch(native, tmp_path, change):
    with pytest.raises(MediaError):
        native.command('Synthetic prompt', {'duration_seconds': 5, **change}, tmp_path / 'out.mp4')


def test_component_roles_and_symlink_escape_are_rejected(native, tmp_path):
    bad = deepcopy(pins.COMPONENT_FILES)
    bad['audio_vae'], bad['video_vae'] = bad['video_vae'], bad['audio_vae']
    with pytest.raises(MediaError, match='six exact'):
        binding.NativeLTXStoryBinding({'model_path': native.model_path, 'source_path': native.source_path,
            'checkpoint_digest': pins.CHECKPOINT_DIGEST, 'component_files': bad, 'max_execution_seconds': 10800})
    path = native.model_path / pins.COMPONENT_FILES['audio_vae']
    path.unlink()
    external = tmp_path / 'unapproved-file'
    external.write_bytes(b'not approved')
    path.symlink_to(external)
    with pytest.raises(MediaError, match='component'):
        native.command('Synthetic prompt', {'duration_seconds': 1}, tmp_path / 'out.mp4')


def test_child_environment_excludes_credentials_and_preserves_exact_placement(native, monkeypatch):
    placement = {'TULSHE_GPU_PROFILE': 'two-a100', 'TULSHE_STORY_PHYSICAL_DEVICE': '4',
        'NVIDIA_VISIBLE_DEVICES': 'void', 'CUDA_VISIBLE_DEVICES': '0',
        'TULSHE_STORY_RESOURCE_POOL_ID': 'gpu-media', 'TULSHE_MEDIA_GPU_LOCK': '/shared/gpu4.lock',
        'HF_HUB_OFFLINE': '1', 'TRANSFORMERS_OFFLINE': '1'}
    for key, value in placement.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setenv('HF_TOKEN', 'private credential cannot pass')
    monkeypatch.setenv('AWS_SECRET_ACCESS_KEY', 'private credential cannot pass')
    environment = native._environment()
    assert not {'HF_TOKEN', 'AWS_SECRET_ACCESS_KEY'} & set(environment)
    assert all(environment[key] == value for key, value in placement.items())
    assert environment['OMP_NUM_THREADS'] == '4' and environment['TULSHE_TORCH_INTEROP_THREADS'] == '2'
    assert environment['USER'] == environment['LOGNAME'] == 'tulshe-ltx25'


@pytest.mark.parametrize('key,value', [
    ('TULSHE_STORY_PHYSICAL_DEVICE', '0'), ('NVIDIA_VISIBLE_DEVICES', 'all'),
    ('NVIDIA_VISIBLE_DEVICES', '0,4'), ('NVIDIA_VISIBLE_DEVICES', '0'),
    ('TULSHE_STORY_RESOURCE_POOL_ID', 'gpu-image'), ('CUDA_VISIBLE_DEVICES', '4'),
    ('TULSHE_MEDIA_GPU_LOCK', '/shared/gpu0.lock'), ('HF_HUB_OFFLINE', '0'),
])
def test_story_placement_never_expands_or_borrows_other_profile(monkeypatch, key, value):
    for name, expected in {'TULSHE_GPU_PROFILE': 'two-a100', 'TULSHE_STORY_PHYSICAL_DEVICE': '4',
        'NVIDIA_VISIBLE_DEVICES': '4', 'CUDA_VISIBLE_DEVICES': '0',
        'TULSHE_STORY_RESOURCE_POOL_ID': 'gpu-media', 'TULSHE_MEDIA_GPU_LOCK': '/shared/gpu4.lock',
        'HF_HUB_OFFLINE': '1', 'TRANSFORMERS_OFFLINE': '1'}.items():
        monkeypatch.setenv(name, expected)
    assert binding.placement_environment()['NVIDIA_VISIBLE_DEVICES'] == '4'
    monkeypatch.setenv(key, value)
    with pytest.raises(MediaError) as rejected:
        binding.placement_environment()
    assert rejected.value.code=='GPU_PROFILE_MISMATCH'


@pytest.mark.parametrize('change', [
    {'nb_read_frames': '720'}, {'duration': 'NaN'}, {'width': 1024},
    {'avg_frame_rate': '25/1'}, {'codec_name': 'hevc'},
])
def test_native_probe_rejects_incomplete_or_wrong_grid_outputs(tmp_path, monkeypatch, change):
    from services.asset_processing import client
    video = {'codec_type': 'video', 'codec_name': 'h264', 'width': 768, 'height': 512,
        'avg_frame_rate': '24/1', 'nb_read_frames': '721', 'duration': str(721 / 24), **change}
    audio = {'codec_type': 'audio', 'codec_name': 'aac', 'duration': '30'}
    monkeypatch.setattr(client, 'probe', lambda *args, **kwargs:
        {'streams': [video, audio], '_sandbox': {'full_decode': True}})
    with pytest.raises(MediaError, match='bounded frame'):
        binding._probe(tmp_path / 'control.mp4', 30, 721, lambda: False)


def test_cancel_kills_and_drains_single_original_process_group(native, monkeypatch):
    seen = []
    state = {'stopped': False, 'checks': 0}
    class Child:
        pid = 414141
        returncode = None
        def __init__(self, *args, **kwargs):
            self.stderr = io.BytesIO(b'')
            seen.append('dispatch')
        def poll(self):
            return -9 if state['stopped'] else None
        def wait(self, timeout):
            seen.append(('wait', timeout))
            self.returncode = -9
    def stop(pid, sig):
        seen.append(('kill', pid, sig))
        state['stopped'] = True
    def cancelled():
        state['checks'] += 1
        return state['checks'] > 1
    monkeypatch.setattr(native, '_environment', lambda: {})
    monkeypatch.setattr(binding.subprocess, 'Popen', Child)
    monkeypatch.setattr(binding.os, 'killpg', stop)
    with pytest.raises(InterruptedError):
        native._run(['synthetic'], cancelled=cancelled)
    assert seen == ['dispatch', ('kill', 414141, binding.signal.SIGKILL), ('wait', 10)]
    assert native.cleanup_failed is False


def test_drain_failure_is_exposed_for_parent_device_fence(native, monkeypatch):
    class Child:
        pid = 414142
        returncode = None
        def __init__(self, *args, **kwargs):
            self.stderr = io.BytesIO(b'')
        def poll(self):
            return None
        def wait(self, timeout):
            raise TimeoutError('CPU control drain failure')
    state = {'checks': 0}
    def cancelled():
        state['checks'] += 1
        return state['checks'] > 1
    monkeypatch.setattr(native, '_environment', lambda: {})
    monkeypatch.setattr(binding.subprocess, 'Popen', Child)
    monkeypatch.setattr(binding.os, 'killpg', lambda *args: None)
    with pytest.raises(TimeoutError):
        native._run(['synthetic'], cancelled=cancelled)
    assert native.cleanup_failed is True


def test_generate_uses_isolated_exact_duration_trim_and_honest_scene_plan(native, tmp_path, monkeypatch):
    from services.asset_processing import client
    seen = []
    def runner(argv, **kwargs):
        seen.append(('native', argv, kwargs))
        Path(argv[argv.index('--output-path') + 1]).write_bytes(b'native CPU control')
    native._injected_runner = runner
    def probe(path, duration, frames, cancelled):
        seen.append(('probe', frames))
        return {'full_decode': True, 'image_id': 'sha256:' + '1' * 64}
    def encode(args, **kwargs):
        from services.asset_processing.recipes import plan_from_arguments, arguments_from_plan
        mapped = ['/inputs/f0.mp4' if value == str(kwargs['inputs'][0]) else
                  '/work/output.mp4' if value == str(kwargs['output']) else value for value in args]
        assert arguments_from_plan(plan_from_arguments(mapped, mapped[-1])) == mapped
        seen.append(('encode', args, kwargs))
        Path(kwargs['output']).write_bytes(b'x' * 1024)
        return {'_sandbox': {'isolated': True}}
    monkeypatch.setattr(binding, '_probe', probe)
    monkeypatch.setattr(client, 'run_ffmpeg', encode)
    prompt = 'A continuous synthetic scene'
    plan = {'schema_version': 'video-scene-plan-v1', 'method': 'source-bound-shot-plan-v1',
        'source_prompt_sha256': hashlib.sha256(prompt.encode()).hexdigest(), 'duration_seconds': 30,
        'shots': [{'index': 0, 'start_ms': 0, 'duration_seconds': 5, 'prompt': 'shot', 'seed': 7}]}
    output = tmp_path / 'final.mp4'
    result = native.generate(prompt, {'duration_seconds': 30}, output, scene_plan=plan)
    assert output.read_bytes() == b'x' * 1024 and not list(tmp_path.glob('ltx-story-*'))
    assert result['native_pipeline'] == 'ti2vid_two_stages' and result['native_mode'] == 'text-to-video'
    assert result['native_grid_frames'] == 721 and result['frame_count'] == 720 and result['trim_frames'] == 1
    assert result['scene_plan_prompts_applied'] is False and result['native_execution_verified'] is False
    assert result['native_audio_generated'] is True and result['model_conditions_on_audio'] is False
    assert [row[1] for row in seen if row[0] == 'probe'] == [721, 720]
    recipe = next(row[1] for row in seen if row[0] == 'encode')
    assert recipe[recipe.index('-t') + 1] == '30'
    assert 'aresample=48000,atrim=end_sample=1440000' in recipe
    assert not any('apad' in str(argument) for argument in recipe)


def test_failed_generation_removes_private_temporary_payloads_and_never_publishes(native, tmp_path, monkeypatch):
    def fail(argv, **kwargs):
        Path(argv[argv.index('--output-path') + 1]).write_bytes(b'partial native CPU control')
        raise MediaError('NATIVE_FAILURE', 'Synthetic control')
    native._injected_runner = fail
    output = tmp_path / 'final.mp4'
    with pytest.raises(MediaError):
        native.generate('Synthetic prompt', {'duration_seconds': 1}, output)
    assert not output.exists() and not list(tmp_path.glob('ltx-story-*'))


def test_source_plan_must_match_original_prompt_and_duration(native, tmp_path):
    with pytest.raises(MediaError, match='bound'):
        native.generate('Synthetic prompt', {'duration_seconds': 1}, tmp_path / 'out.mp4',
            scene_plan={'schema_version': 'video-scene-plan-v1', 'source_prompt_sha256': '0' * 64,
                        'duration_seconds': 1})


@pytest.mark.parametrize('mode,module', [('ti2vid', 'ltx_pipelines.ti2vid_two_stages'),
                                         ('a2vid', 'ltx_pipelines.a2vid_two_stage')])
def test_worker_selects_exact_pipeline_and_drains_loaded_cuda(monkeypatch, mode, module):
    from . import story_ltx_worker as worker
    seen = []
    cuda = SimpleNamespace(is_available=lambda: True, device_count=lambda: 1,
        get_device_capability=lambda index: (8, 0), get_device_name=lambda index: 'A100-SXM4-80GB',
        is_initialized=lambda: True, synchronize=lambda: seen.append('sync'),
        empty_cache=lambda: seen.append('empty'))
    monkeypatch.setitem(sys.modules, 'torch', SimpleNamespace(cuda=cuda))
    monkeypatch.setattr(worker, 'placement_environment', lambda: None)
    monkeypatch.setattr(worker, 'configure_cpu_threads', lambda: None)
    monkeypatch.setattr(worker, 'native_package_check', lambda: None)
    monkeypatch.setattr(worker.runpy, 'run_module', lambda value, **kwargs: seen.append(value))
    monkeypatch.setattr(sys, 'argv', ['worker', mode, '--prompt=Synthetic prompt'])
    worker.run()
    assert seen == [module, 'sync', 'empty', 'sync']
    assert sys.argv == ['worker', '--prompt=Synthetic prompt']


@pytest.mark.parametrize('resolution,aspect', [(r, a) for r in ('480p', '720p', '1080p') for a in ('16:9', '9:16')])
def test_selected_formats_generate_on_native_grid_and_publish_crop_without_resizing(native, tmp_path, monkeypatch, resolution, aspect):
    from services.asset_processing import client
    from . import story_video_spec as spec
    from services.asset_processing.recipes import plan_from_arguments, arguments_from_plan
    prompt = 'A blue cube turns in warm studio light.'
    parameters = {'resolution': resolution, 'aspect_ratio': aspect, 'duration_seconds': 1}
    geometry = spec.geometry('video-ltx25', parameters)
    probes = []
    def runner(argv, **kwargs):
        assert argv[argv.index('--width') + 1] == str(geometry['native_width'])
        assert argv[argv.index('--height') + 1] == str(geometry['native_height'])
        assert '--num-frames' in argv and argv[argv.index('--num-frames') + 1] == '25'
        Path(argv[argv.index('--output-path') + 1]).write_bytes(b'CPU native control')
    def probe(path, duration, frames, cancelled, **bounds):
        probes.append((frames, bounds))
        return {'full_decode': True}
    def encode(args, **kwargs):
        assert args[args.index('-vf') + 1] == f"crop={geometry['width']}:{geometry['height']}:2*floor((iw-ow)*500/2000):2*floor((ih-oh)*500/2000),fps=24,setsar=1"
        assert not any('scale=' in arg for arg in args)
        mapped = ['/inputs/f0.mp4' if value == str(kwargs['inputs'][0]) else
                  '/work/output.mp4' if value == str(kwargs['output']) else value for value in args]
        assert arguments_from_plan(plan_from_arguments(mapped, mapped[-1])) == mapped
        assert kwargs['max_output_bytes'] == 64 * 1024 * 1024
        Path(kwargs['output']).write_bytes(b'x' * 1024)
        return {'_sandbox': {'isolated': True}}
    native._injected_runner = runner
    monkeypatch.setattr(binding, '_probe', probe)
    monkeypatch.setattr(client, 'run_ffmpeg', encode)
    output = tmp_path / 'selected.mp4'
    result = native.generate(prompt, parameters, output)
    assert probes == [(25, {'width': geometry['native_width'], 'height': geometry['native_height']}),
                      (24, {'width': geometry['width'], 'height': geometry['height']})]
    assert all(result[key] == value for key, value in geometry.items())
    assert result['output_geometry_policy'] == 'native-64-grid-center-crop-no-rescale'
    assert result['frame_count'] == 24 and output.stat().st_size == 1024


@pytest.mark.parametrize('width,height', [(896, 512), (512, 896), (1920, 1088), (1088, 1920)])
def test_native_probe_checks_selected_native_geometry_not_legacy_defaults(tmp_path, monkeypatch, width, height):
    from services.asset_processing import client
    bounds = {}
    video = {'codec_type': 'video', 'codec_name': 'h264', 'width': width, 'height': height,
             'avg_frame_rate': '24/1', 'nb_read_frames': '25', 'duration': str(25 / 24)}
    audio = {'codec_type': 'audio', 'codec_name': 'aac', 'duration': '1'}
    def probe(*args, **kwargs):
        bounds.update(kwargs)
        return {'streams': [video, audio], '_sandbox': {'full_decode': True}}
    monkeypatch.setattr(client, 'probe', probe)
    binding._probe(tmp_path / 'native.mp4', 1, 25, lambda: False, width=width, height=height)
    assert (bounds['max_width'], bounds['max_height']) == (width, height)
    video['height'] -= 2
    with pytest.raises(MediaError):
        binding._probe(tmp_path / 'native.mp4', 1, 25, lambda: False, width=width, height=height)
