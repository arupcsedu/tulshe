"""Native LTX text/image/audio video binding, separate from the A2V release.

This module stays importable without Torch. The caller owns source approval,
the physical device lock, consent, immutable input hashes and output publication.
The child uses upstream temporal carry, rather than independent clip assembly.
"""
from importlib import import_module
from pathlib import Path
import hashlib
import json
import logging
import math
import os
import signal
import subprocess
import tempfile
import threading
import time

from . import conditioned_ltx_profile as pins
from .conditioned_ltx import (
    DIAGNOSTIC_PREFIX, native_package_check as a2v_package_check,
    validate_diagnostic,
)
from .validation import MediaError

WIDTH, HEIGHT, FPS, STEPS = 768, 512, 24, 30
WINDOW_FRAMES, CARRY_FRAMES = 121, 25
MAX_OUTPUT_BYTES = 64 * 1024 * 1024


def placement_environment():
    selected=os.getenv('TULSHE_PRIVATE_LTX_PHYSICAL_DEVICE')
    if selected is not None and selected not in{'0','4'}:
        raise MediaError('GPU_PROFILE_MISMATCH','Unsupported private LTX physical device')
    device='4'if selected is None else selected
    expected = {'TULSHE_GPU_PROFILE': 'two-a100', 'TULSHE_STORY_PHYSICAL_DEVICE': device,
                'CUDA_VISIBLE_DEVICES': '0', 'TULSHE_STORY_RESOURCE_POOL_ID': 'gpu-image'if device=='0'else'gpu-media',
                'TULSHE_MEDIA_GPU_LOCK': '/shared/gpu'+device+'.lock',
                'HF_HUB_OFFLINE': '1', 'TRANSFORMERS_OFFLINE': '1'}
    visible = os.getenv('NVIDIA_VISIBLE_DEVICES')
    # CDI normalizes this to void on this host; the controller separately
    # attests exact physical4 and the worker still requires one logical A100.
    if visible not in {device, 'void'} or any(os.getenv(key) != value for key, value in expected.items()):
        raise MediaError('GPU_PROFILE_MISMATCH', 'LTX story requires its assigned physical A100 namespace and lock')
    return {**expected, 'NVIDIA_VISIBLE_DEVICES': visible}


def native_package_check():
    """Check both actual upstream entrypoints on CPU, without loading weights."""
    versions = a2v_package_check()
    import_module('ltx_pipelines.ti2vid_two_stages')
    return versions


def settings(prompt, parameters):
    if not isinstance(prompt, str) or not prompt.strip() or len(prompt) > 16000:
        raise MediaError('INVALID_INPUT', 'A bounded video prompt is required')
    if type(parameters) is not dict or set(parameters) - {
        'width', 'height', 'duration_seconds', 'num_inference_steps', 'seed', 'frame_rate',
        'resolution', 'aspect_ratio',
    }:
        raise MediaError('UNSUPPORTED_OPTION', 'Unsupported LTX story parameter')
    if 'resolution' in parameters or 'aspect_ratio' in parameters:
        from . import story_video_spec as spec
        if type(parameters.get('frame_rate', FPS)) is not int or parameters.get('frame_rate', FPS) != FPS:
            raise MediaError('UNSUPPORTED_PRESET', 'LTX story uses its pinned 24 fps frame rate')
        normalized = spec.settings('video-ltx25', prompt,
            {key: value for key, value in parameters.items() if key != 'frame_rate'})
        return {**normalized, 'frame_rate': FPS}
    for key, expected in [('width', WIDTH), ('height', HEIGHT),
                          ('num_inference_steps', STEPS), ('frame_rate', FPS)]:
        if type(parameters.get(key, expected)) is not int or parameters.get(key, expected) != expected:
            raise MediaError('UNSUPPORTED_PRESET', 'LTX story uses its fixed 768 by 512, 24 fps BF16 profile')
    duration = parameters.get('duration_seconds')
    seed = parameters.get('seed', 42)
    if type(duration) is not int or not 1 <= duration <= 30:
        raise MediaError('INVALID_LIMIT', 'Video duration must be 1 through 30 integer seconds')
    if type(seed) is not int or not 0 <= seed <= 2147483647:
        raise MediaError('INVALID_LIMIT', 'Video seed must be a bounded integer')
    return {'width': WIDTH, 'height': HEIGHT, 'frame_rate': FPS,
            'num_inference_steps': STEPS, 'duration_seconds': duration, 'seed': seed}


def chunk_layout(duration_seconds):
    """Mirror the pinned causal-grid window sizing, without importing Torch."""
    if type(duration_seconds) is not int or not 1 <= duration_seconds <= 30:
        raise MediaError('INVALID_LIMIT', 'Video duration must be 1 through 30 integer seconds')
    target = FPS * duration_seconds + 1
    target_latents = (target - 1) // 8 + 1
    window_latents = (WINDOW_FRAMES - 1) // 8 + 1
    carry_latents = (CARRY_FRAMES - 1) // 8 + 1
    if target_latents <= window_latents:
        lengths = [target]
    else:
        full, remainder = divmod(target_latents - window_latents, window_latents - carry_latents)
        lengths = [WINDOW_FRAMES] * (1 + full)
        if remainder:
            lengths.append((carry_latents + remainder - 1) * 8 + 1)
    start = 0
    result = []
    for index, frames in enumerate(lengths):
        incoming = CARRY_FRAMES if index else 0
        outgoing = CARRY_FRAMES if index < len(lengths) - 1 else 0
        result.append({'index': index, 'start_frame': start - incoming, 'pixel_frames': frames,
                       'incoming_carry_frames': incoming, 'outgoing_carry_frames': outgoing,
                       'blend_frames': outgoing})
        start += frames - incoming
    if start != target:
        raise MediaError('INVALID_PROFILE', 'LTX temporal window plan does not cover the requested grid')
    return result


def _source_file(value, label):
    path = Path(value)
    if path.is_symlink() or not path.is_file():
        raise MediaError('ASSET_INTEGRITY', 'The accepted ' + label + ' file is unavailable')
    return path.resolve()


def _probe(path, duration, frames, cancelled, *, width=WIDTH, height=HEIGHT):
    from services.asset_processing.client import probe, SandboxError
    try:
        data = probe(path, count_frames=True, cancelled=cancelled, timeout=90,
                     max_duration_seconds=duration + .1, max_width=width, max_height=height,
                     max_tracks=2, max_frame_rate=FPS, max_frames=frames)
        if data.get('_sandbox', {}).get('full_decode') is not True:
            raise ValueError()
        videos = [row for row in data['streams'] if row['codec_type'] == 'video']
        audios = [row for row in data['streams'] if row['codec_type'] == 'audio']
        if len(data['streams']) != 2 or len(videos) != 1 or len(audios) != 1:
            raise ValueError()
        video, audio = videos[0], audios[0]
        numerator, denominator = map(int, video['avg_frame_rate'].split('/'))
        video_duration, audio_duration = float(video['duration']), float(audio['duration'])
        if ((video['width'], video['height']) != (width, height)
                or abs(numerator / denominator - FPS) > .001
                or int(video['nb_read_frames']) != frames
                or not math.isfinite(video_duration) or not math.isfinite(audio_duration)
                or abs(video_duration - frames / FPS) > .005
                or audio_duration < duration - .1
                or abs(audio_duration - video_duration) > .1
                or video['codec_name'] != 'h264' or audio['codec_name'] != 'aac'):
            raise ValueError()
        return data['_sandbox']
    except (ValueError, KeyError, TypeError, ZeroDivisionError, SandboxError):
        raise MediaError('OUTPUT_DECODE', 'Native LTX video failed bounded frame, geometry or audio validation') from None


class NativeLTXStoryBinding:
    def __init__(self, profile, *, runner=None, asset_root=None):
        if type(profile) is not dict:
            raise MediaError('INVALID_PROFILE', 'An explicit LTX story profile is required')
        if (profile.get('checkpoint_digest') != pins.CHECKPOINT_DIGEST
                or profile.get('component_files') != pins.COMPONENT_FILES):
            raise MediaError('CHECKPOINT_MISMATCH', 'LTX story requires the six exact component roles and pins')
        budget = profile.get('max_execution_seconds')
        if type(budget) is not int or not 1 <= budget <= 18000:
            raise MediaError('INVALID_PROFILE', 'LTX story requires a bounded explicit execution envelope')
        self.model_path = Path(profile['model_path']).resolve()
        self.source_path = Path(profile['source_path']).resolve()
        self.python_path = str(profile.get('python_path', '/opt/ltx/bin/python'))
        if self.python_path != '/opt/ltx/bin/python':
            raise MediaError('RUNTIME_MISMATCH', 'LTX story requires its isolated pinned Python runtime')
        self.max_execution_seconds = budget
        self._injected_runner = runner
        self.cleanup_failed = False

    def load(self):
        native_package_check()
        return self

    def _component(self, role):
        path = self.model_path / pins.COMPONENT_FILES[role]
        try:
            resolved = path.resolve(strict=True)
            if path.is_symlink() or not path.is_file() or not resolved.is_relative_to(self.model_path):
                raise OSError()
        except OSError:
            raise MediaError('CHECKPOINT_MISMATCH', 'A pinned local LTX component is unavailable') from None
        return str(resolved)

    def command(self, prompt, parameters, output, *, reference_path=None, master_path=None, master_offset_ms=0):
        p = settings(prompt, parameters)
        from . import story_video_spec as spec
        geometry = spec.geometry('video-ltx25', {key: value for key, value in p.items() if key != 'frame_rate'})
        if type(master_offset_ms) is not int or not 0 <= master_offset_ms <= 120000:
            raise MediaError('INVALID_LIMIT', 'Master offset must be a bounded nonnegative integer')
        if master_path is None and master_offset_ms:
            raise MediaError('UNSUPPORTED_CONDITIONING', 'A master offset requires accepted master audio')
        command = [self.python_path, '-m', 'services.workers.media.native.story_ltx_worker',
                   'a2vid' if master_path is not None else 'ti2vid']
        for role, flag in [('transformer', '--transformer-path'), ('text_encoder', '--text-encoder-path'),
                           ('video_vae', '--video-vae-path'), ('audio_vae', '--audio-vae-path'),
                           ('spatial_upsampler', '--spatial-upsampler-path'), ('distilled_lora', '--distilled-lora')]:
            command.extend([flag, self._component(role)])
        # One argv element keeps leading dashes in an accepted prompt as data.
        command.extend(['--prompt=' + prompt, '--num-frames', str(FPS * p['duration_seconds'] + 1),
                        '--width', str(geometry['native_width']), '--height', str(geometry['native_height']), '--frame-rate', str(FPS),
                        '--num-inference-steps', str(STEPS), '--seed', str(p['seed']),
                        '--offload', 'cpu', '--max-batch-size', '1',
                        '--diffvae-optimization', 'chunked_eager',
                        '--chunk-pixel-frames', str(WINDOW_FRAMES), '--chunk-carry-frames', str(CARRY_FRAMES),
                        '--chunk-blend-frames', str(CARRY_FRAMES), '--output-path', str(output)])
        if reference_path is not None:
            command.extend(['--image', str(_source_file(reference_path, 'reference image')), '0', '1.0'])
        if master_path is not None:
            command.extend(['--audio-path', str(_source_file(master_path, 'master audio')),
                            '--audio-start-time', str(master_offset_ms / 1000)])
        return command

    def _environment(self):
        placement_environment()
        allowed = {'PATH', 'LD_LIBRARY_PATH', 'CUDA_VISIBLE_DEVICES', 'NVIDIA_VISIBLE_DEVICES',
                   'TULSHE_RUNTIME_IMAGE_DIGEST', 'HF_HOME', 'XDG_CACHE_HOME', 'TRITON_CACHE_DIR',
                   'FLASHINFER_WORKSPACE_BASE', 'TULSHE_GPU_PROFILE', 'TULSHE_STORY_PHYSICAL_DEVICE',
                   'TULSHE_MEDIA_GPU_LOCK', 'TULSHE_STORY_RESOURCE_POOL_ID',
                   'TULSHE_PRIVATE_LTX_PHYSICAL_DEVICE'}
        environment = {key: value for key, value in os.environ.items() if key in allowed}
        environment.update(HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1', HF_HUB_DISABLE_TELEMETRY='1',
                           WANDB_DISABLED='true', DO_NOT_TRACK='1', TOKENIZERS_PARALLELISM='false',
                           PYTHONDONTWRITEBYTECODE='1', PYTHONUNBUFFERED='1', OMP_NUM_THREADS='4',
                           MKL_NUM_THREADS='4', OPENBLAS_NUM_THREADS='4', NUMEXPR_NUM_THREADS='4',
                           TULSHE_TORCH_NUM_THREADS='4', TULSHE_TORCH_INTEROP_THREADS='2',
                           USER='tulshe-ltx25', LOGNAME='tulshe-ltx25', TORCHINDUCTOR_CACHE_DIR='/tmp/inductor',
                           PYTHONPATH=os.pathsep.join(['/app', str(self.source_path),
                               str(self.source_path / 'packages/ltx-core/src'),
                               str(self.source_path / 'packages/ltx-pipelines/src')]))
        return environment

    def _run(self, command, *, cancelled):
        if self._injected_runner is not None:
            return self._injected_runner(command, cwd=self.source_path, cancelled=cancelled,
                                         timeout_seconds=self.max_execution_seconds)
        if cancelled():
            raise InterruptedError('LTX story cancelled before dispatch')
        process = subprocess.Popen(command, cwd=self.source_path, env=self._environment(),
                                   stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, start_new_session=True)
        diagnostic = []
        def read_diagnostic():
            try:
                while True:
                    line = process.stderr.readline(8193)
                    if not line:
                        break
                    if len(line) > 8192 or not line.startswith(DIAGNOSTIC_PREFIX):
                        continue
                    try:
                        value = validate_diagnostic(json.loads(line[len(DIAGNOSTIC_PREFIX):]))
                    except (ValueError, TypeError, UnicodeError):
                        continue
                    if value is not None:
                        diagnostic[:] = [value]
            except (OSError, ValueError, AttributeError):
                pass
        reader = threading.Thread(target=read_diagnostic, daemon=True)
        reader.start()
        started = time.monotonic()
        try:
            while process.poll() is None:
                if cancelled():
                    raise InterruptedError('LTX story generation cancelled')
                if time.monotonic() - started > self.max_execution_seconds:
                    raise MediaError('INFERENCE_TIMEOUT', 'LTX story exceeded its accepted execution envelope')
                time.sleep(.025)
            if process.returncode:
                reader.join(timeout=2)
                if diagnostic:
                    logging.getLogger(__name__).error('LTX story native diagnostic %s',
                        json.dumps(diagnostic[-1], separators=(',', ':')))
                else:
                    logging.getLogger(__name__).error('LTX story native process failed with exit code %s', process.returncode)
                raise MediaError('NATIVE_FAILURE', 'Native LTX story generation failed without inference replay')
        finally:
            if process.poll() is None:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                    process.wait(timeout=10)
                except BaseException:
                    self.cleanup_failed = True
                    raise
            reader.join(timeout=2)
            if process.stderr is not None:
                process.stderr.close()

    def generate(self, prompt, parameters, output, *, reference_path=None, master_path=None,
                 master_offset_ms=0, scene_plan=None, cancelled=lambda: False):
        p = settings(prompt, parameters)
        from . import story_video_spec as spec
        geometry = spec.geometry('video-ltx25', {key: value for key, value in p.items() if key != 'frame_rate'})
        selected_format = geometry['resolution'] != 'legacy'
        plan_digest = None
        if scene_plan is not None:
            if (type(scene_plan) is not dict or scene_plan.get('schema_version') != 'video-scene-plan-v1'
                    or scene_plan.get('duration_seconds') != p['duration_seconds']
                    or scene_plan.get('source_prompt_sha256') != hashlib.sha256(prompt.encode()).hexdigest()):
                raise MediaError('SOURCE_PLAN_MISMATCH', 'The scene plan is not bound to this prompt and duration')
            plan_digest = hashlib.sha256(json.dumps(scene_plan, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
        output = Path(output)
        if output.is_symlink() or output.exists() or not output.parent.is_dir():
            raise MediaError('OUTPUT_CONFLICT', 'A fresh private output path is required')
        if cancelled():
            raise InterruptedError('LTX story cancelled before native generation')
        started = time.monotonic()
        duration = p['duration_seconds']
        frames = FPS * duration
        from services.asset_processing.client import run_ffmpeg, SandboxError
        with tempfile.TemporaryDirectory(prefix='ltx-story-', dir=output.parent) as folder:
            native = Path(folder) / 'native.mp4'
            trimmed = Path(folder) / 'trimmed.mp4'
            command = self.command(prompt, p, native, reference_path=reference_path,
                                   master_path=master_path, master_offset_ms=master_offset_ms)
            self._run(command, cancelled=cancelled)
            native_probe_geometry = {'width': geometry['native_width'], 'height': geometry['native_height']} if selected_format else {}
            final_probe_geometry = {'width': geometry['width'], 'height': geometry['height']} if selected_format else {}
            native_decode = _probe(native, duration, frames + 1, cancelled, **native_probe_geometry)
            filters = ('crop=' + str(geometry['width']) + ':' + str(geometry['height']) + ':2*floor((iw-ow)*500/2000):2*floor((ih-oh)*500/2000),fps=24,setsar=1') if selected_format else 'fps=24'
            try:
                processed = run_ffmpeg(['-i', str(native), '-map', '0:v:0', '-map', '0:a:0',
                    '-t', str(duration), '-vf', filters, '-af', 'aresample=48000,atrim=end_sample=' + str(48000 * duration),
                    '-c:v', 'libx264', '-preset', 'veryfast', '-pix_fmt', 'yuv420p', '-threads', '2',
                    '-c:a', 'aac', '-map_metadata', '-1', '-map_chapters', '-1', '-movflags', '+faststart', str(trimmed)],
                    inputs=[native], output=trimmed, cancelled=cancelled, timeout=180, max_output_bytes=MAX_OUTPUT_BYTES)
            except SandboxError:
                raise MediaError('OUTPUT_DECODE', 'Isolated exact-duration LTX encoding failed') from None
            final_decode = _probe(trimmed, duration, frames, cancelled, **final_probe_geometry)
            if cancelled():
                raise InterruptedError('LTX story cancelled before output publication')
            if not trimmed.is_file() or not 1024 <= trimmed.stat().st_size <= MAX_OUTPUT_BYTES:
                raise MediaError('OUTPUT_CAP', 'LTX story output exceeds its accepted byte envelope')
            os.link(trimmed, output, follow_symlinks=False)
        output_geometry = {**geometry, 'output_geometry_policy': 'native-64-grid-center-crop-no-rescale'} if selected_format else {}
        return {**output_geometry, 'native_pipeline': 'a2vid_two_stage' if master_path is not None else 'ti2vid_two_stages',
                'native_mode': 'audio-image-to-video' if master_path is not None and reference_path is not None else
                    'audio-to-video' if master_path is not None else 'image-to-video' if reference_path is not None else 'text-to-video',
                'native_grid_frames': frames + 1, 'trim_frames': 1, 'frame_count': frames, 'frame_rate': FPS,
                'native_chunk_pixel_frames': WINDOW_FRAMES, 'native_chunk_carry_frames': CARRY_FRAMES,
                'native_chunk_blend_frames': CARRY_FRAMES, 'native_chunk_layout': chunk_layout(duration),
                'native_continuity': 'upstream-two-stage-latent-video-audio-carry-with-overlap-crossfade',
                'model_conditions_on_audio': master_path is not None,
                'model_conditions_on_image': reference_path is not None,
                'native_audio_generated': master_path is None, 'master_audio_preserved': False,
                'scene_plan_sha256': plan_digest, 'scene_plan_prompts_applied': False,
                'native_prompt_policy': 'Original prompt used throughout the native temporal stream',
                'native_source_revision': pins.NATIVE_SOURCE_REVISION,
                'native_process_drained': not self.cleanup_failed,
                'native_execution_verified': self._injected_runner is None,
                'native_decode_sandbox': native_decode, 'duration_encoding_sandbox': processed.get('_sandbox'),
                'decode_sandbox': final_decode, 'native_completion_seconds': time.monotonic() - started}
