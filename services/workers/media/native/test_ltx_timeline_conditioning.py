"""CPU seam controls; no native model, CUDA, real video or quality claims."""
import ast
from contextlib import contextmanager
from copy import deepcopy
from dataclasses import dataclass, replace
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

import pytest

from . import ltx_timeline_conditioning as t


WINDOWS = [
    {'index': 0, 'start_frame': 0, 'pixel_frames': 121, 'incoming_carry_frames': 0, 'outgoing_carry_frames': 25, 'blend_frames': 25},
    {'index': 1, 'start_frame': 96, 'pixel_frames': 49, 'incoming_carry_frames': 25, 'outgoing_carry_frames': 0, 'blend_frames': 0},
]


def argv(path, prompts=None):
    value = ['worker', 'ti2vid', '--prompt=Original approved timeline.', '--num-frames', '145',
             '--frame-rate', '24', '--chunk-pixel-frames', '121', '--chunk-carry-frames', '25',
             '--chunk-blend-frames', '25']
    if prompts is not None:
        value.append(t.FLAG + '=' + t.packed(prompts).decode())
    return [*value, '--output-path', str(path)]


@dataclass
class Chunk:
    layout: object
    video: object
    audio: object
    video_context: object
    audio_context: object
    make_video_conditionings: object = lambda _chunk: []
    make_audio_conditionings: object = lambda _chunk: []
    incoming_keyframes: object = None
    generated_keyframes: object = None


@dataclass
class AV:
    video: object
    audio: object


class Tensor:
    def __init__(self, name):
        self.name = name
    def __getitem__(self, index):
        return Tensor(self.name + ':slice')
    def clone(self):
        return Tensor(self.name + ':clone')


class Sigma:
    def item(self):
        return 1.0


def pinned_operators():
    """Execute exact reviewed upstream operators with inert CPU tensor seams.

    The optional source asset is never imported: its AST supplies only the
    original denoise/upsample/carry function definitions, not Torch or model code.
    """
    roots = [Path('/opt/ltx-src'), Path(__file__).resolve().parents[5] / 'tulshe/.data/ltx25-activation-20261211-a352d71d85/build-v2/build-context/source']
    if os.getenv('TULSHE_LTX_PINNED_SOURCE'):
        roots.insert(0, Path(os.environ['TULSHE_LTX_PINNED_SOURCE']))
    sources = [root / 'packages/ltx-pipelines/src/ltx_pipelines/chunks/operators.py' for root in roots]
    source = next((path for path in sources if path.is_file()), None)
    if source is None:
        pytest.skip('Separate exact pinned upstream CPU seam fixture is not installed')
    raw = source.read_bytes()
    assert hashlib.sha256(raw).hexdigest() == '95356c51e691a1e774c4eee40af8160229b3054fbeaaa1e9f7590553e908e361'
    names = {'denoise_chunks', 'spatially_upsample_chunks', '_append_carry', '_append_incoming_keyframes',
             '_keyframes_for_next_chunk', '_slice_latent_tail'}
    tree = ast.parse(raw)
    nodes = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name in names]
    assert {node.name for node in nodes} == names
    class Carry:
        def __init__(self, **values):
            self.__dict__.update(values)
    scope = {'replace': replace, 'VideoAudio': AV, 'ModalitySpec': lambda **kw: SimpleNamespace(**kw),
             'SimpleDenoiser': object, 'VideoGeneratedKeyframeSlots': type('UnusedKeyframeSlots', (), {}),
             'VideoConditionByLatentIndex': Carry, 'AudioConditionByLatentIndex': Carry,
             'VIDEO_SCALE_FACTORS': SimpleNamespace(time=8),
             'AudioLatentShape': SimpleNamespace(from_duration=lambda **_kw: SimpleNamespace(frames=25))}
    module = ast.Module(body=[ast.ImportFrom(module='__future__', names=[ast.alias(name='annotations')], level=0), *nodes], type_ignores=[])
    exec(compile(ast.fix_missing_locations(module), str(source), 'exec'), scope)
    return SimpleNamespace(denoise_chunks=scope['denoise_chunks'], upsample=scope['spatially_upsample_chunks'])


@pytest.fixture(params=['inert', 'pinned-upstream'])
def seams(request):
    state = SimpleNamespace(batches=[], stages=[], tokenizer_change=False, truncate=False)
    class HF:
        bos_token_id = 1
        def __call__(self, text, **kw):
            ids = [1, *(ord(c) + 2 for c in text)]
            if kw.get('truncation'):
                ids = ids[:kw['max_length']]
            return {'input_ids': ids}
    class Tokenizer:
        max_length = 1024
        tokenizer = HF()
        def tokenize_with_weights(self, text, return_word_ids=False):
            ids = self.tokenizer(text.strip(), truncation=True, max_length=self.max_length)['input_ids']
            if state.tokenizer_change:
                ids[-1] += 1
            return {'gemma': [(0, 0)] * (self.max_length - len(ids)) + [(token, 1) for token in ids]}
    class Encoder:
        tokenizer = Tokenizer()
        def encode(self, prompts):
            state.batches.append(list(prompts))
            return [self.tokenizer.tokenize_with_weights(text) for text in prompts]
    class PromptEncoder:
        def __call__(self, prompts, **_kwargs):
            raw = Encoder().encode(prompts)
            return [SimpleNamespace(video_encoding=object(), audio_encoding=object()) for _ in raw]
    def planner(*_args, **kwargs):
        context = kwargs['context']
        for row in WINDOWS:
            layout = SimpleNamespace(start_pixel_frame=row['start_frame'], pixel_frames=row['pixel_frames'],
                                     prev_video_carry_frames=row['incoming_carry_frames'], next_video_carry_frames=row['outgoing_carry_frames'],
                                     next_video_blend_frames=row['blend_frames'])
            yield Chunk(layout, Tensor('initial-v'), Tensor('initial-a'), context.video, context.audio)
    def inert_denoise(chunks, stage, *args, **kwargs):
        for chunk in chunks:
            video = SimpleNamespace(context=chunk.video_context, latent=chunk.video, conditionings=[])
            audio = SimpleNamespace(context=chunk.audio_context, latent=chunk.audio, conditionings=[])
            result = stage(modalities=AV(video, audio))
            yield replace(chunk, video=result[0].latent, audio=chunk.audio if kwargs.get('freeze_audio') else result[1].latent)
    def inert_upsample(chunks, upsampler):
        for chunk in chunks:
            yield replace(chunk, video=upsampler(chunk.video))
    if request.param == 'pinned-upstream':
        ops = pinned_operators()
    else:
        ops = SimpleNamespace(denoise_chunks=inert_denoise, upsample=inert_upsample)
    chunks = SimpleNamespace(generate_uniform_chunks=planner, denoise_chunks=ops.denoise_chunks)
    return SimpleNamespace(prompt_encoder_class=PromptEncoder, text_encoder_class=Encoder,
                           tokenizer_class=Tokenizer, chunks=chunks, upsample=ops.upsample, state=state)


def run_seam(path, seams, prompts=None, *, damage=None):
    prompts = prompts or ['First action', 'Second action']
    originals = (seams.prompt_encoder_class.__call__, seams.text_encoder_class.encode,
                 seams.tokenizer_class.tokenize_with_weights, seams.chunks.generate_uniform_chunks, seams.chunks.denoise_chunks)
    def stage(name):
        def call(**kwargs):
            modalities = kwargs['modalities']
            seams.state.stages.append((name, modalities))
            return (SimpleNamespace(latent=Tensor(name + '-v'), generated_keyframes=None),
                    SimpleNamespace(latent=Tensor(name + '-a')))
        return call
    try:
        with t.condition_windows(prompts, argv=argv(path), seams=seams, windows=deepcopy(WINDOWS)) as active:
            positive, negative = seams.prompt_encoder_class()(['Original approved timeline.', 'Unchanged negative.'])
            chunks = seams.chunks.generate_uniform_chunks(target=SimpleNamespace(frames=145), context=AV(positive.video_encoding, positive.audio_encoding))
            if damage == 'missing':
                chunks = iter([next(chunks)])
            base = seams.chunks.denoise_chunks(chunks, stage('one'), sigmas=[Sigma()], noiser=object(), fps=24)
            upscaled = seams.upsample(base, lambda value: Tensor(value.name + ':upscaled'))
            if damage == 'context':
                def corrupt(items):
                    for item in items:
                        yield replace(item, video_context=object())
                upscaled = corrupt(upscaled)
            refined = seams.chunks.denoise_chunks(upscaled, stage('two'), sigmas=[Sigma()], noiser=object(), fps=24,
                                                  freeze_audio=damage != 'audio-policy')
            result = list(refined)
            if damage == 'failure':
                raise RuntimeError('CPU fixture failed after stages')
            path.write_bytes(b'Inert CPU output fixture; not native media.')
            return active, result, negative
    finally:
        assert originals == (seams.prompt_encoder_class.__call__, seams.text_encoder_class.encode,
                             seams.tokenizer_class.tokenize_with_weights, seams.chunks.generate_uniform_chunks, seams.chunks.denoise_chunks)


def test_both_real_operator_seams_consume_per_window_contexts_and_preserve_audio_carry(tmp_path, seams):
    active, result, _negative = run_seam(tmp_path / 'output.mp4', seams)
    receipt = json.loads((tmp_path / 'output.mp4.timeline-conditioning.json').read_text())
    assert t.validate_receipt(receipt, prompts=['First action', 'Second action'], windows=deepcopy(WINDOWS)) is receipt
    assert [len(batch) for batch in seams.state.batches] == [1, 1, 1]
    assert [row[0] for row in seams.state.stages] == ['one', 'two', 'one', 'two']
    assert seams.state.stages[0][1].video.context is not seams.state.stages[2][1].video.context
    assert seams.state.stages[0][1].video.context is seams.state.stages[1][1].video.context
    assert seams.state.stages[2][1].audio.context is seams.state.stages[3][1].audio.context
    assert all(item.audio.name == 'one-a' for item in result)  # stage2 kept original stage1 audio despite new returned audio.
    if seams.state.stages[2][1].video.conditionings:
        assert seams.state.stages[2][1].video.conditionings[-1].latent.name == 'one-v:slice:clone'
        assert seams.state.stages[3][1].video.conditionings[-1].latent.name == 'two-v:slice:clone'
    assert active.stage_rows == {1: [0, 1], 2: [0, 1]}
    assert 'First action' not in json.dumps(receipt) and 'Second action' not in json.dumps(receipt)


def test_repeated_window_prompts_reuse_processed_context_and_one_positive_encoding(tmp_path, seams):
    run_seam(tmp_path / 'repeat.mp4', seams, ['Same action', 'Same action'])
    receipt = json.loads((tmp_path / 'repeat.mp4.timeline-conditioning.json').read_text())
    assert receipt['unique_positive_prompts'] == 1 and receipt['text_encoder_forward_batches'] == 2
    assert seams.state.batches == [['Same action'], ['Unchanged negative.']]
    assert seams.state.stages[0][1].video.context is seams.state.stages[2][1].video.context


@pytest.mark.parametrize('damage', ['missing', 'context', 'audio-policy', 'failure'])
def test_incomplete_changed_or_failed_native_run_publishes_no_success_receipt(tmp_path, seams, damage):
    output = tmp_path / 'failed.mp4'
    with pytest.raises((t.TimelineConditioningError, RuntimeError)):
        run_seam(output, seams, damage=damage)
    assert not Path(str(output) + '.timeline-conditioning.json').exists()


@pytest.mark.parametrize('mutation', ['overflow', 'consumed-change', 'max-length'])
def test_actual_untruncated_token_accounting_rejects_overflow_or_changed_consumption(tmp_path, seams, mutation):
    prompts = ['A' * 1024, 'Second'] if mutation == 'overflow' else ['First', 'Second']
    if mutation == 'consumed-change':
        seams.state.tokenizer_change = True
    elif mutation == 'max-length':
        seams.tokenizer_class.max_length = 512
    with pytest.raises(t.TimelineConditioningError):
        run_seam(tmp_path / 'bad-tokenization.mp4', seams, prompts)
    assert not list(tmp_path.glob('*.timeline-conditioning.json'))
    if mutation in {'overflow', 'max-length'}:
        assert len(seams.state.batches) == 1  # Failed before the first real encoder model forward boundary.


def test_receipt_never_replaces_an_existing_unknown_sidecar(tmp_path, seams):
    path = tmp_path / 'owned.mp4'
    receipt = Path(str(path) + '.timeline-conditioning.json')
    receipt.write_text('unknown original')
    with pytest.raises(t.TimelineConditioningError):
        run_seam(path, seams)
    assert receipt.read_text() == 'unknown original' and not seams.state.stages


@pytest.mark.parametrize('change', ['unknown', 'count', 'truncation-count', 'stage', 'layout', 'digest', 'repeat-drift'])
def test_closed_receipt_validation_rejects_forged_coverage(tmp_path, seams, change):
    run_seam(tmp_path / 'receipt.mp4', seams, ['Repeated', 'Repeated'])
    value = json.loads((tmp_path / 'receipt.mp4.timeline-conditioning.json').read_text())
    if change == 'unknown': value['raw_prompt'] = 'forbidden'
    elif change == 'count': value['text_encoder_forward_batches'] = 3
    elif change == 'truncation-count': value['windows'][0]['prompt_tokens'] = 1025
    elif change == 'stage': value['windows'][1]['stage2_context_consumptions'] = 0
    elif change == 'layout': value['windows'][1]['start_frame'] = 97
    elif change == 'digest': value['window_prompts_sha256'] = 'f' * 64
    else: value['windows'][1]['prompt_token_ids_sha256'] = 'f' * 64
    with pytest.raises(t.TimelineConditioningError):
        t.validate_receipt(value, prompts=['Repeated', 'Repeated'], windows=deepcopy(WINDOWS))


def test_parser_removes_one_canonical_utf8_token_and_preserves_all_other_cli_arguments(tmp_path):
    prompts = ['প্রথম দৃশ্য', 'পরের দৃশ্য']
    original = argv(tmp_path / 'x.mp4', prompts)
    cleaned, parsed = t.parse_argv(original)
    assert parsed == prompts and cleaned == argv(tmp_path / 'x.mp4')
    assert t.prompts_digest(prompts) == hashlib.sha256(json.dumps(prompts, ensure_ascii=False, separators=(',', ':')).encode()).hexdigest()
    assert t.parse_argv(cleaned) == (cleaned, None)


@pytest.mark.parametrize('tokens', [[t.FLAG, '["a"]'], [t.FLAG + '=[]'], [t.FLAG + '=[" "]'],
    [t.FLAG + '=["a", "b"]'], [t.FLAG + '=["a"]', t.FLAG + '=["b"]'],
    [t.FLAG + '=[true]'], [t.FLAG + '=["\\u09aa"]'], [t.FLAG + '=["\\u0000"]']])
def test_malformed_noncanonical_duplicate_or_unsafe_window_arguments_fail_closed(tokens):
    with pytest.raises(t.TimelineConditioningError):
        t.parse_argv(['worker', *tokens])


def test_flag_after_output_or_oversized_argument_is_rejected(tmp_path):
    with pytest.raises(t.TimelineConditioningError):
        t.parse_argv([*argv(tmp_path / 'x'), t.FLAG + '=["a"]'])
    with pytest.raises(t.TimelineConditioningError):
        t.parse_argv([t.FLAG + '=' + t.packed(['a' * 16000] * 8).decode()])


def test_literal_flag_text_inside_the_original_prompt_remains_data(tmp_path):
    original = argv(tmp_path / 'x.mp4')
    original[2] = '--prompt=' + t.FLAG + '=["this is literal scene text"]'
    assert t.parse_argv(original) == (original, None)


def test_receipt_validator_import_does_not_import_torch_or_transformers():
    code = "import sys; from services.workers.media.native import ltx_timeline_conditioning; assert 'torch' not in sys.modules; assert 'transformers' not in sys.modules"
    result = subprocess.run([sys.executable, '-B', '-c', code], cwd=Path(__file__).resolve().parents[4],
                            env={**os.environ, 'PYTHONDONTWRITEBYTECODE': '1'}, capture_output=True, timeout=20)
    assert result.returncode == 0, result.stderr.decode()


def test_private_flag_wraps_only_story_module_reference_and_restores_it(monkeypatch, tmp_path):
    from . import private_ltx_worker as worker
    calls = []
    original = SimpleNamespace(run_module=lambda name, **kwargs: calls.append(('run', name, kwargs)))
    fake = SimpleNamespace(runpy=original)
    fake.main = lambda: (fake.runpy.run_module('ltx_pipelines.ti2vid_two_stages', run_name='__main__'), 0)[1]
    @contextmanager
    def active(prompts, *, argv):
        calls.append(('enter', prompts, list(argv)))
        yield
        calls.append(('exit',))
    monkeypatch.setattr(worker, 'story', fake)
    monkeypatch.setattr(t, 'condition_windows', active)
    monkeypatch.setattr(worker.profile, 'atomic', lambda *_args, **_kwargs: None)
    monkeypatch.setattr(sys, 'argv', argv(tmp_path / 'native.mp4', ['First', 'Second']))
    assert worker.run() == 0
    assert [item[0] for item in calls] == ['enter', 'run', 'exit']
    assert fake.runpy is original
    assert not any(item.startswith(t.FLAG) for item in sys.argv)


def test_failed_private_flag_run_restores_only_owned_story_reference(monkeypatch, tmp_path):
    from . import private_ltx_worker as worker
    def failed(*_args, **_kwargs):
        raise RuntimeError('Inert upstream failure')
    original = SimpleNamespace(run_module=failed)
    fake = SimpleNamespace(runpy=original)
    fake.main = lambda: fake.runpy.run_module('ltx_pipelines.ti2vid_two_stages', run_name='__main__')
    @contextmanager
    def active(*_args, **_kwargs):
        yield
    monkeypatch.setattr(worker, 'story', fake)
    monkeypatch.setattr(t, 'condition_windows', active)
    monkeypatch.setattr(worker.profile, 'atomic', lambda *_args, **_kwargs: pytest.fail('No success audit after failed native execution'))
    monkeypatch.setattr(sys, 'argv', argv(tmp_path / 'failed.mp4', ['First', 'Second']))
    with pytest.raises(RuntimeError, match='Inert upstream failure'):
        worker.run()
    assert fake.runpy is original


def test_invalid_native_window_count_is_rejected_before_any_encoder_or_stage(tmp_path, seams):
    with pytest.raises(t.TimelineConditioningError, match='WINDOW_PROMPT_LAYOUT_COUNT'):
        with t.condition_windows(['Only one'], argv=argv(tmp_path / 'wrong-count.mp4'), seams=seams, windows=deepcopy(WINDOWS)):
            pytest.fail('Never enter mismatched plan')
    assert not seams.state.batches and not seams.state.stages


def test_legacy_entrypoint_and_global_prompt_flags_are_never_silently_enhanced(tmp_path, seams):
    with pytest.raises(t.TimelineConditioningError):
        with t.condition_windows(['First', 'Second'], argv=[*argv(tmp_path / 'x.mp4'), '--enhance-prompt'], seams=seams, windows=deepcopy(WINDOWS)):
            pytest.fail('Enhancement is not shared frozen context')


def test_nested_hook_refusal_preserves_the_original_active_owner(tmp_path, seams):
    first = t.condition_windows(['First', 'Second'], argv=argv(tmp_path / 'one.mp4'), seams=seams, windows=deepcopy(WINDOWS))
    second = t.condition_windows(['First', 'Second'], argv=argv(tmp_path / 'two.mp4'), seams=seams, windows=deepcopy(WINDOWS))
    original = seams.prompt_encoder_class.__call__
    with pytest.raises(RuntimeError):
        with first:
            installed = seams.prompt_encoder_class.__call__
            with pytest.raises(t.TimelineConditioningError, match='WINDOW_HOOK_ALREADY_ACTIVE'):
                second.__enter__()
            assert seams.prompt_encoder_class.__call__ is installed
            raise RuntimeError('Stop original CPU owner')
    assert seams.prompt_encoder_class.__call__ is original


def test_unflagged_private_worker_never_installs_the_optional_seam(monkeypatch, tmp_path):
    from . import private_ltx_worker as worker
    original = SimpleNamespace(run_module=object())
    fake = SimpleNamespace(runpy=original, main=lambda: 0)
    monkeypatch.setattr(worker, 'story', fake)
    monkeypatch.setattr(t, 'parse_argv', lambda *_: pytest.fail('Legacy path must not inspect optional prompt arguments'))
    monkeypatch.setattr(worker.profile, 'atomic', lambda *_args, **_kwargs: None)
    original_argv = argv(tmp_path / 'legacy.mp4')
    monkeypatch.setattr(sys, 'argv', original_argv)
    assert worker.run() == 0 and fake.runpy is original and sys.argv == original_argv
